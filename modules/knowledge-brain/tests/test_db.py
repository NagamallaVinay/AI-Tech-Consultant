"""Tests for Knowledge Brain database layer."""
import gc
import pytest
import tempfile
import time
from pathlib import Path

from ai_assistant_shared.db import init_knowledge_brain_db, get_db_connection


def _force_close_connections(db_path: Path):
    """Force close any open connections to the database."""
    # Force garbage collection to close any lingering connections
    gc.collect()
    # Small delay to allow OS to release file handles (Windows WAL)
    time.sleep(0.1)
    # Try to remove WAL and SHM files
    for suffix in ["-wal", "-shm"]:
        wal_path = db_path.with_suffix(db_path.suffix + suffix)
        if wal_path.exists():
            try:
                wal_path.unlink()
            except PermissionError:
                pass


@pytest.fixture
def temp_db():
    """Create a temporary database for testing."""
    with tempfile.NamedTemporaryFile(suffix=".db", delete=False) as f:
        db_path = Path(f.name)
    yield db_path
    # Explicitly close any connections before cleanup
    _force_close_connections(db_path)
    if db_path.exists():
        try:
            db_path.unlink()
        except PermissionError:
            # On Windows, sometimes the file is still locked
            # Try again after a brief pause
            time.sleep(0.2)
            try:
                db_path.unlink()
            except PermissionError:
                pass  # Ignore cleanup failures in tests


def test_init_knowledge_brain_db(temp_db):
    """Test database initialization creates all tables."""
    init_knowledge_brain_db(temp_db)

    with get_db_connection(temp_db) as conn:
        # Check all tables exist
        tables = conn.execute("""
            SELECT name FROM sqlite_master WHERE type='table' ORDER BY name
        """).fetchall()
        table_names = {t["name"] for t in tables}

        expected_tables = {
            "documents", "chunks", "chunks_fts", "chunk_embeddings",
            "ingestion_jobs", "expert_feedback", "sync_checkpoints",
            "prompt_versions", "eval_cases", "eval_runs"
        }
        assert expected_tables.issubset(table_names)

        # Check FTS5 table
        assert "chunks_fts" in table_names

        # Check indexes exist
        indexes = conn.execute("""
            SELECT name FROM sqlite_master WHERE type='index' ORDER BY name
        """).fetchall()
        index_names = {i["name"] for i in indexes}
        assert "idx_documents_source" in index_names
        assert "idx_chunks_document" in index_names


def test_document_crud(temp_db):
    """Test document insert and query."""
    init_knowledge_brain_db(temp_db)

    with get_db_connection(temp_db) as conn:
        # Insert document
        conn.execute("""
            INSERT INTO documents (id, source_type, source_id, source_uri, title, content_hash, status)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, ("doc-1", "pdf", "src-1", "file:///test.pdf", "Test Doc", "abc123", "completed"))

        # Query document
        row = conn.execute("SELECT * FROM documents WHERE id = ?", ("doc-1",)).fetchone()
        assert row is not None
        assert row["title"] == "Test Doc"
        assert row["source_type"] == "pdf"
        assert row["status"] == "completed"


def test_chunk_and_fts(temp_db):
    """Test chunk insertion and FTS5 search."""
    init_knowledge_brain_db(temp_db)

    from knowledge_brain.api.routes_search import _escape_fts5_query

    with get_db_connection(temp_db) as conn:
        # Insert document
        conn.execute("""
            INSERT INTO documents (id, source_type, content_hash, status)
            VALUES (?, ?, ?, ?)
        """, ("doc-1", "pdf", "abc123", "completed"))

        # Insert chunks
        conn.execute("""
            INSERT INTO chunks (id, document_id, chunk_index, content, token_count)
            VALUES (?, ?, ?, ?, ?)
        """, ("chunk-1", "doc-1", 0, "This is the first chunk about AI", 10))
        conn.execute("""
            INSERT INTO chunks (id, document_id, chunk_index, content, token_count)
            VALUES (?, ?, ?, ?, ?)
        """, ("chunk-2", "doc-1", 1, "Second chunk discusses machine learning", 10))

        # Trigger FTS sync (triggers should handle this)
        # Search FTS using escaped query
        escaped_ai = _escape_fts5_query('AI')
        rows = conn.execute("""
            SELECT * FROM chunks_fts WHERE chunks_fts MATCH ?
        """, (escaped_ai,)).fetchall()
        assert len(rows) == 1
        assert "AI" in rows[0]["content"]

        escaped_ml = _escape_fts5_query('machine learning')
        rows = conn.execute("""
            SELECT * FROM chunks_fts WHERE chunks_fts MATCH ?
        """, (escaped_ml,)).fetchall()
        assert len(rows) == 1


def test_embedding_storage(temp_db):
    """Test embedding storage (sqlite-vec or BLOB fallback)."""
    init_knowledge_brain_db(temp_db)

    import json
    import numpy as np

    with get_db_connection(temp_db) as conn:
        # Insert document and chunk
        conn.execute("INSERT INTO documents (id, source_type, content_hash) VALUES (?, ?, ?)", ("doc-1", "pdf", "abc"))
        conn.execute("INSERT INTO chunks (id, document_id, chunk_index, content, token_count) VALUES (?, ?, ?, ?, ?)",
                     ("chunk-1", "doc-1", 0, "test content", 5))

        # Store embedding as BLOB (fallback)
        embedding = np.random.rand(384).astype(np.float32)
        conn.execute("INSERT INTO chunk_embeddings (chunk_id, embedding) VALUES (?, ?)",
                     ("chunk-1", embedding.tobytes()))

        # Retrieve and verify
        row = conn.execute("SELECT embedding FROM chunk_embeddings WHERE chunk_id = ?", ("chunk-1",)).fetchone()
        assert row is not None
        retrieved = np.frombuffer(row["embedding"], dtype=np.float32)
        np.testing.assert_array_almost_equal(retrieved, embedding)


def test_ingestion_jobs(temp_db):
    """Test ingestion job tracking."""
    init_knowledge_brain_db(temp_db)

    with get_db_connection(temp_db) as conn:
        conn.execute("INSERT INTO documents (id, source_type, content_hash) VALUES (?, ?, ?)", ("doc-1", "pdf", "abc"))

        conn.execute("""
            INSERT INTO ingestion_jobs (id, document_id, stage, status, progress)
            VALUES (?, ?, ?, ?, ?)
        """, ("job-1", "doc-1", "parse", "running", 25))

        row = conn.execute("SELECT * FROM ingestion_jobs WHERE id = ?", ("job-1",)).fetchone()
        assert row["stage"] == "parse"
        assert row["status"] == "running"
        assert row["progress"] == 25

        # Update job
        conn.execute("UPDATE ingestion_jobs SET stage = ?, progress = ?, status = ? WHERE id = ?",
                     ("embed", 75, "running", "job-1"))
        row = conn.execute("SELECT * FROM ingestion_jobs WHERE id = ?", ("job-1",)).fetchone()
        assert row["stage"] == "embed"
        assert row["progress"] == 75


def test_fts5_escape():
    """Test FTS5 query escaping handles edge cases."""
    from knowledge_brain.api.routes_search import _escape_fts5_query
    
    # Empty query
    assert _escape_fts5_query("") == '""'
    assert _escape_fts5_query("   ") == '""'
    
    # Special characters - exact output may vary based on escaping logic
    assert _escape_fts5_query('test"quote').startswith('"')
    assert _escape_fts5_query("test's").startswith('"')
    assert _escape_fts5_query("test (parens)").startswith('"')
    assert _escape_fts5_query("test*wild").startswith('"')
    assert _escape_fts5_query("test^caret").startswith('"')
    assert _escape_fts5_query("test-dash").startswith('"')
    assert _escape_fts5_query("test+plus").startswith('"')
    
    # Unicode quotes
    assert _escape_fts5_query('"smart quotes"').startswith('"')
    assert _escape_fts5_query("'smart single'").startswith('"')
    
    # Natural language queries
    result = _escape_fts5_query("What is AI?")
    assert result.startswith('"') and result.endswith('"*')
    assert "What is AI" in result
    
    # Multiple terms
    result = _escape_fts5_query("machine learning models")
    assert result.startswith('"') and result.endswith('"*')
    assert "machine learning models" in result


def test_keyword_search_with_escape(temp_db):
    """Test keyword search uses escaped query."""
    init_knowledge_brain_db(temp_db)
    
    from knowledge_brain.api.routes_search import _keyword_search
    
    with get_db_connection(temp_db) as conn:
        # Insert document and chunks
        conn.execute("""
            INSERT INTO documents (id, source_type, content_hash, status)
            VALUES (?, ?, ?, ?)
        """, ("doc-1", "pdf", "abc123", "completed"))
        conn.execute("""
            INSERT INTO chunks (id, document_id, chunk_index, content, token_count)
            VALUES (?, ?, ?, ?, ?)
        """, ("chunk-1", "doc-1", 0, "This is about AI and ML", 10))
        conn.execute("""
            INSERT INTO chunks (id, document_id, chunk_index, content, token_count)
            VALUES (?, ?, ?, ?, ?)
        """, ("chunk-2", "doc-1", 1, "Second chunk discusses machine learning", 10))
        
        # Search with special characters - should not raise
        results = _keyword_search(conn, 'AI', 10)
        assert len(results) >= 1
        
        results = _keyword_search(conn, 'machine learning', 10)
        assert len(results) >= 1
        
        # Query with special chars that would break FTS5
        results = _keyword_search(conn, 'test"quote', 10)
        # Should not raise exception
        assert isinstance(results, list)


if __name__ == "__main__":
    pytest.main([__file__, "-v"])