"""SQLite database connection with sqlite-vec support and fallback."""
import sqlite3
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Generator, Optional

from ai_assistant_shared.config import get_settings

logger = logging.getLogger(__name__)

# Global flag for sqlite-vec availability
_SQLITE_VEC_AVAILABLE: Optional[bool] = None


def _check_sqlite_vec() -> bool:
    """Check if sqlite-vec extension is available."""
    global _SQLITE_VEC_AVAILABLE
    if _SQLITE_VEC_AVAILABLE is not None:
        return _SQLITE_VEC_AVAILABLE

    try:
        conn = sqlite3.connect(":memory:")
        conn.enable_load_extension(True)
        conn.load_extension("sqlite_vec")
        conn.close()
        _SQLITE_VEC_AVAILABLE = True
        logger.info("sqlite-vec extension loaded successfully")
    except Exception as e:
        _SQLITE_VEC_AVAILABLE = False
        logger.warning(f"sqlite-vec not available, using NumPy fallback: {e}")
    return _SQLITE_VEC_AVAILABLE


def get_db_connection(db_path: Path) -> sqlite3.Connection:
    """Get a SQLite connection with optimizations and sqlite-vec if available."""
    conn = sqlite3.connect(str(db_path), check_same_thread=False)
    conn.row_factory = sqlite3.Row

    # Performance pragmas
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA cache_size=-32768")  # 32MB cache
    conn.execute("PRAGMA temp_store=MEMORY")
    conn.execute("PRAGMA mmap_size=268435456")  # 256MB mmap

    # Load sqlite-vec if available
    if _check_sqlite_vec():
        try:
            conn.enable_load_extension(True)
            conn.load_extension("sqlite_vec")
        except Exception as e:
            logger.warning(f"Failed to load sqlite-vec on connection: {e}")

    return conn


@contextmanager
def get_db(db_path: Path) -> Generator[sqlite3.Connection, None, None]:
    """Context manager for database connections."""
    conn = get_db_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_knowledge_brain_db(db_path: Path) -> None:
    """Initialize Knowledge Brain database schema."""
    with get_db(db_path) as conn:
        # Documents table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS documents (
                id TEXT PRIMARY KEY,
                source_type TEXT NOT NULL,
                source_id TEXT,
                source_uri TEXT,
                title TEXT,
                metadata TEXT DEFAULT '{}',
                content_hash TEXT NOT NULL UNIQUE,
                status TEXT DEFAULT 'pending',
                error_message TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                completed_at TIMESTAMP,
                last_modified TEXT,
                etag TEXT
            )
        """)

        # Chunks table with FTS5
        conn.execute("""
            CREATE TABLE IF NOT EXISTS chunks (
                id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                chunk_index INTEGER NOT NULL,
                content TEXT NOT NULL,
                token_count INTEGER NOT NULL,
                metadata TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # FTS5 virtual table for keyword search
        conn.execute("""
            CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
                content,
                content_rowid='rowid',
                content='chunks',
                tokenize='porter unicode61'
            )
        """)

        # Triggers to keep FTS5 in sync
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS chunks_ai AFTER INSERT ON chunks BEGIN
                INSERT INTO chunks_fts(rowid, content) VALUES (new.rowid, new.content);
            END
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS chunks_ad AFTER DELETE ON chunks BEGIN
                INSERT INTO chunks_fts(chunks_fts, rowid, content) VALUES ('delete', old.rowid, old.content);
            END
        """)
        conn.execute("""
            CREATE TRIGGER IF NOT EXISTS chunks_au AFTER UPDATE ON chunks BEGIN
                INSERT INTO chunks_fts(chunks_fts, rowid, content) VALUES ('delete', old.rowid, old.content);
                INSERT INTO chunks_fts(rowid, content) VALUES (new.rowid, new.content);
            END
        """)

        # Embeddings table (sqlite-vec or BLOB fallback)
        if _check_sqlite_vec():
            conn.execute("""
                CREATE VIRTUAL TABLE IF NOT EXISTS chunk_embeddings USING vec0(
                    chunk_id TEXT PRIMARY KEY,
                    embedding FLOAT[384]
                )
            """)
        else:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS chunk_embeddings (
                    chunk_id TEXT PRIMARY KEY,
                    embedding BLOB
                )
            """)

        # Ingestion jobs
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ingestion_jobs (
                id TEXT PRIMARY KEY,
                document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                stage TEXT NOT NULL,
                status TEXT DEFAULT 'pending',
                progress INTEGER DEFAULT 0,
                error_message TEXT,
                retry_count INTEGER DEFAULT 0,
                started_at TIMESTAMP,
                completed_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Expert feedback
        conn.execute("""
            CREATE TABLE IF NOT EXISTS expert_feedback (
                id TEXT PRIMARY KEY,
                query TEXT NOT NULL,
                answer TEXT NOT NULL,
                citations TEXT NOT NULL,
                rating INTEGER NOT NULL,
                correction TEXT,
                tags TEXT DEFAULT '[]',
                created_by TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Sync checkpoints
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sync_checkpoints (
                source_type TEXT PRIMARY KEY,
                source_id TEXT,
                last_modified TEXT,
                etag TEXT,
                content_hash TEXT,
                last_sync TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Crawl checkpoints
        conn.execute("""
            CREATE TABLE IF NOT EXISTS crawl_checkpoints (
                sitemap_url TEXT PRIMARY KEY,
                checkpoint_data TEXT NOT NULL,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        conn.executescript("""
            CREATE TABLE IF NOT EXISTS crawl_runs (
                id TEXT PRIMARY KEY, sitemap_url TEXT NOT NULL, mode TEXT NOT NULL,
                status TEXT NOT NULL, counters TEXT NOT NULL DEFAULT '{}',
                started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at TEXT
            );
            CREATE TABLE IF NOT EXISTS article_images (
                document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                url TEXT NOT NULL, alt TEXT NOT NULL DEFAULT '', context TEXT NOT NULL DEFAULT '',
                content_hash TEXT, status TEXT NOT NULL DEFAULT 'pending', reason TEXT,
                description TEXT, model TEXT, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (document_id, url)
            );
            CREATE INDEX IF NOT EXISTS idx_article_images_status ON article_images(status);
            CREATE TABLE IF NOT EXISTS kb_expert_reviews (
                id TEXT PRIMARY KEY, conversation_id TEXT, query TEXT NOT NULL, reason TEXT NOT NULL,
                feedback_id TEXT REFERENCES expert_feedback(id), status TEXT NOT NULL DEFAULT 'pending',
                memory_document_id TEXT REFERENCES documents(id), reviewer TEXT,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, reviewed_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_kb_reviews_status ON kb_expert_reviews(status);
            CREATE TABLE IF NOT EXISTS kb_conversation_turns (
                id INTEGER PRIMARY KEY, conversation_id TEXT NOT NULL, question TEXT NOT NULL,
                answer TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );
            CREATE INDEX IF NOT EXISTS idx_kb_turns_session ON kb_conversation_turns(conversation_id, id);
        """)

        # Prompt versions
        conn.execute("""
            CREATE TABLE IF NOT EXISTS prompt_versions (
                name TEXT PRIMARY KEY,
                version INTEGER NOT NULL,
                content TEXT NOT NULL,
                description TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Evaluation cases
        conn.execute("""
            CREATE TABLE IF NOT EXISTS eval_cases (
                id TEXT PRIMARY KEY,
                module TEXT NOT NULL,
                input TEXT NOT NULL,
                expected_output TEXT,
                metadata TEXT DEFAULT '{}',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Evaluation runs
        conn.execute("""
            CREATE TABLE IF NOT EXISTS eval_runs (
                id TEXT PRIMARY KEY,
                case_id TEXT NOT NULL REFERENCES eval_cases(id),
                model_provider TEXT NOT NULL,
                model_name TEXT NOT NULL,
                output TEXT,
                latency_ms INTEGER,
                cost_usd REAL,
                quality_score REAL,
                safety_passed BOOLEAN,
                error TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Indexes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source_type, source_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_chunks_document ON chunks(document_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_document ON ingestion_jobs(document_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_jobs_status ON ingestion_jobs(status)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_feedback_created ON expert_feedback(created_at)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_eval_cases_module ON eval_cases(module)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_eval_runs_case ON eval_runs(case_id)")

        logger.info(f"Knowledge Brain database initialized at {db_path}")


def init_inbox_agent_db(db_path: Path) -> None:
    """Initialize Inbox Agent database schema."""
    with get_db(db_path) as conn:
        # Email classifications
        conn.execute("""
            CREATE TABLE IF NOT EXISTS emails (
                id TEXT PRIMARY KEY,
                message_id TEXT NOT NULL UNIQUE,
                thread_id TEXT,
                subject TEXT,
                sender TEXT,
                recipient TEXT,
                body_text TEXT,
                body_html TEXT,
                received_at TIMESTAMP,
                category TEXT,
                confidence REAL,
                reasoning TEXT,
                labels TEXT DEFAULT '[]',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Draft responses (versioned)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS drafts (
                id TEXT PRIMARY KEY,
                email_id TEXT NOT NULL REFERENCES emails(id) ON DELETE CASCADE,
                version INTEGER NOT NULL DEFAULT 1,
                body_text TEXT NOT NULL,
                body_html TEXT,
                citations TEXT DEFAULT '[]',
                status TEXT DEFAULT 'draft',
                approved_by TEXT,
                approved_at TIMESTAMP,
                sent_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(email_id, version)
            )
        """)

        # Feedback learning
        conn.execute("""
            CREATE TABLE IF NOT EXISTS feedback_learning (
                id TEXT PRIMARY KEY,
                draft_id TEXT NOT NULL REFERENCES drafts(id) ON DELETE CASCADE,
                original_draft TEXT NOT NULL,
                edited_draft TEXT NOT NULL,
                edit_type TEXT NOT NULL,
                pattern_tags TEXT DEFAULT '[]',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Autonomy policies
        conn.execute("""
            CREATE TABLE IF NOT EXISTS autonomy_policies (
                category TEXT PRIMARY KEY,
                max_autonomy TEXT NOT NULL DEFAULT 'draft_only',
                risk_threshold REAL DEFAULT 0.7,
                required_approvers TEXT DEFAULT '[]',
                consecutive_unchanged INTEGER DEFAULT 0,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Simulated sent emails log
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sent_emails_log (
                id TEXT PRIMARY KEY,
                draft_id TEXT NOT NULL REFERENCES drafts(id),
                to_address TEXT NOT NULL,
                subject TEXT,
                body_text TEXT,
                sent_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Indexes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_emails_category ON emails(category)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_emails_thread ON emails(thread_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_drafts_email ON drafts(email_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_drafts_status ON drafts(status)")

        logger.info(f"Inbox Agent database initialized at {db_path}")


def init_meeting_intelligence_db(db_path: Path) -> None:
    """Initialize Meeting Intelligence database schema."""
    with get_db(db_path) as conn:
        # Meetings
        conn.execute("""
            CREATE TABLE IF NOT EXISTS meetings (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                transcript_uri TEXT,
                transcript_text TEXT,
                participants TEXT DEFAULT '[]',
                duration_seconds INTEGER,
                status TEXT DEFAULT 'new',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Requirements (versioned)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS requirements (
                id TEXT PRIMARY KEY,
                meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                version INTEGER NOT NULL DEFAULT 1,
                parent_id TEXT REFERENCES requirements(id),
                requirement TEXT NOT NULL,
                category TEXT,
                priority TEXT,
                source_quotes TEXT DEFAULT '[]',
                verified BOOLEAN DEFAULT FALSE,
                verification_notes TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(meeting_id, version, requirement)
            )
        """)

        # Capability verifications
        conn.execute("""
            CREATE TABLE IF NOT EXISTS capability_verifications (
                id TEXT PRIMARY KEY,
                requirement_id TEXT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
                capability_name TEXT NOT NULL,
                status TEXT NOT NULL,
                evidence TEXT DEFAULT '[]',
                gap_description TEXT,
                effort_estimate TEXT,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Task estimates
        conn.execute("""
            CREATE TABLE IF NOT EXISTS task_estimates (
                id TEXT PRIMARY KEY,
                requirement_id TEXT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
                task_name TEXT NOT NULL,
                role TEXT,
                estimate_hours REAL,
                confidence REAL,
                dependencies TEXT DEFAULT '[]',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
        """)

        # Proposals (versioned)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS proposals (
                id TEXT PRIMARY KEY,
                meeting_id TEXT NOT NULL REFERENCES meetings(id) ON DELETE CASCADE,
                version INTEGER NOT NULL DEFAULT 1,
                parent_id TEXT REFERENCES proposals(id),
                scope_markdown TEXT NOT NULL,
                timeline_markdown TEXT NOT NULL,
                cost_estimate TEXT NOT NULL,
                status TEXT DEFAULT 'draft',
                approved_by TEXT,
                approved_at TIMESTAMP,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(meeting_id, version)
            )
        """)

        # Scope versions for diffing
        conn.execute("""
            CREATE TABLE IF NOT EXISTS scope_versions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                version INTEGER NOT NULL,
                requirements_snapshot TEXT NOT NULL,
                baseline_version INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(project_id, version)
            )
        """)

        # Indexes
        conn.execute("CREATE INDEX IF NOT EXISTS idx_requirements_meeting ON requirements(meeting_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_verifications_req ON capability_verifications(requirement_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_estimates_req ON task_estimates(requirement_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_proposals_meeting ON proposals(meeting_id)")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_scope_project ON scope_versions(project_id)")

        logger.info(f"Meeting Intelligence database initialized at {db_path}")


def init_all_databases() -> None:
    """Initialize all module databases."""
    settings = get_settings()
    init_knowledge_brain_db(settings.knowledge_brain_db_path)
    init_inbox_agent_db(settings.inbox_agent_db_path)
    init_meeting_intelligence_db(settings.meeting_intelligence_db_path)
    logger.info("All databases initialized")