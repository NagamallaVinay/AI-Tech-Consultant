# AI Business Assistant Prototype

A local prototype with three independently testable modules. See [Development status](DEVELOPMENT_STATUS.md) for the verified baseline and remaining workflows.

1. **Knowledge Brain** (Python/FastAPI) - Multimodal document ingestion, hybrid RAG, grounded answers with citations
2. **Inbox Agent** (TypeScript/Fastify) - Email classification, grounded response drafting, human approval workflows
3. **Meeting Intelligence** (Python/FastAPI) - Multi-agent requirement extraction, verification, estimation, proposal generation

## Architecture Overview

```
┌─────────────────────────────────────────────────────────────────────────────┐
│                        UNIFIED DASHBOARD (React/Vite)                        │
│  http://localhost:5173  —  Tabs: Knowledge | Inbox | Meeting | Eval | MCP   │
└─────────────────────────────────┬───────────────────────────────────────────┘
                                  │ HTTP (internal)
          ┌───────────────────────┼───────────────────────┐
          ▼                       ▼                       ▼
┌─────────────────────┐ ┌─────────────────────┐ ┌─────────────────────┐
│  MODULE 1           │ │  MODULE 2           │ │  MODULE 3           │
│  Knowledge Brain    │ │  Inbox Agent        │ │  Meeting Intelligence│
│  (FastAPI:8001)     │ │  (Fastify:8002)     │ │  (FastAPI:8003)     │
└──────────┬──────────┘ └──────────┬──────────┘ └──────────┬──────────┘
           │                       │                       │
           │   REST (Module 1 only)│   REST (Module 1 only)│
           ▼                       ▼                       ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│                         SEPARATE SQLITE DATABASES                            │
│  knowledge_brain.db  |  inbox_agent.db  |  meeting_intelligence.db          │
│  - FTS5 + sqlite-vec  |  - better-sqlite3  |  - FTS5 + sqlite-vec           │
└─────────────────────────────────────────────────────────────────────────────┘
```

## Quick Start

### Prerequisites
- Python 3.11+
- Node.js 20+
- Windows (native), macOS, or Linux

### Installation

```powershell
# Clone and navigate
cd ai-tech-consultant

# Run setup (installs dependencies, initializes databases)
.\scripts\setup.ps1

# Edit .env with your API keys
notepad .env

# Start all services on loopback
.\scripts\start.ps1

# Open dashboard
# http://localhost:5173
```

### Service URLs
| Service | URL | Health Check |
|---------|-----|--------------|
| Knowledge Brain | http://localhost:8001 | http://localhost:8001/health |
| Inbox Agent | http://localhost:8002 | http://localhost:8002/health |
| Meeting Intelligence | http://localhost:8003 | http://localhost:8003/health |
| Dashboard | http://localhost:5173 | N/A |

## Module Details

### Knowledge Brain (Module 1)
**Port:** 8001 | **Tech:** Python, FastAPI, SQLite + FTS5 + sqlite-vec, sentence-transformers

**Capabilities:**
- Web sitemap ingestion. File, URL, and Gemini image processing still need workflow integration.
- Sitemap-based web crawling with polite delays, retries, resumable checkpoints
- Hybrid retrieval: BM25 (FTS5) + vector (sqlite-vec/NumPy) with RRF
- Grounded answers with citations and abstention
- Expert feedback loop with correction injection
- Manual incremental synchronization with removal detection and a pilot cap on existing pages
- MCP tools: `search_knowledge_base`, `ingest_url`

**API Endpoints:**
- `POST /api/v1/ingest` - Upload file
- `POST /api/v1/ingest/url` - Ingest URL
- `POST /api/v1/ingest/sitemap` - Batch sitemap ingestion
- `GET /api/v1/ingest/{job_id}` - Check ingestion status
- `POST /api/v1/search` - Hybrid search
- `POST /api/v1/answer` - Grounded answer with citations
- `POST /api/v1/feedback` - Expert feedback
- `GET /api/v1/sync/status` - Sync status

### Inbox Agent (Module 2)
**Port:** 8002 | **Tech:** TypeScript, Fastify, Zod, better-sqlite3

**Capabilities:**
- 50 realistic email fixtures across 5 categories
- Rule-based classification (extensible to LLM)
- Grounded response drafting via Module 1 API
- Versioned drafts with human edit tracking
- 20-consecutive-unchanged autonomy gate per category
- Deterministic autonomy revocation and high-risk approval
- Simulated email delivery (logs to database)
- Feedback learning with pattern extraction

**API Endpoints:**
- `GET /api/v1/emails` - List emails (paginated, filterable)
- `POST /api/v1/emails/{id}/classify` - Classify email
- `POST /api/v1/emails/{id}/draft` - Generate draft
- `GET /api/v1/drafts/{id}` - Get draft
- `PATCH /api/v1/drafts/{id}` - Edit draft (creates new version)
- `POST /api/v1/drafts/{id}/approve` - Approve & send
- `POST /api/v1/drafts/{id}/reject` - Reject draft
- `GET /api/v1/policies` - Autonomy policies
- `PATCH /api/v1/policies/{category}` - Update policy
- `POST /api/v1/policies/{category}/revoke` - Emergency revocation
- `GET /api/v1/learning/stats` - Feedback learning stats

### Meeting Intelligence (Module 3)
**Port:** 8003 | **Tech:** Python, FastAPI, SQLite + FTS5 + sqlite-vec

**Capabilities:**
- Transcript storage and requirement evidence fields. The extraction and orchestration pipeline is pending.
- Requirement extraction with source quotes
- Capability verification against Knowledge Brain
- Deterministic cost estimation (role × complexity × priority)
- Proposal generation with scope versioning
- Mandatory human approval gate
- Scope diffing: added/modified/removed/out-of-scope

**API Endpoints:**
- `POST /api/v1/meetings` - Create meeting with transcript
- `POST /api/v1/meetings/{id}/process` - Start pipeline
- `GET /api/v1/meetings/{id}/requirements` - List requirements
- `POST /api/v1/requirements` - Create requirement
- `POST /api/v1/requirements/{id}/verify` - Verify capability
- `GET /api/v1/meetings/{id}/estimates` - Task estimates
- `GET /api/v1/meetings/{id}/cost-summary` - Deterministic cost
- `POST /api/v1/meetings/{id}/proposal` - Generate proposal
- `POST /api/v1/proposals/{id}/approve` - Approve (mandatory)
- `GET /api/v1/projects/{id}/scope/diff` - Scope diff

## Configuration

Copy `.env.example` to the ignored root `.env` and set `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, and `NVIDIA_API_KEY` locally. Gemini is the explicitly configured development provider for text and vision. The official Claude adapter stays available for explicit selection when credits permit. Nemotron is selected explicitly for comparisons. MiniLM provides local embeddings.

Each provider has a request cap, a per-request output cap, and a total estimated token reservation budget per registry lifetime. The request cap counts retries. Completed non-stream responses can be reused from a bounded in-memory cache. Automatic fallback is disabled. Set a provider's request cap to zero for offline startup and health checks.

## Development

### Run Tests
```powershell
.\scripts\test.ps1
```

Run the dashboard production build from its directory with `npm run build`. The startup script accepts `-NoBrowser`, `-PassThru`, and `-LogDirectory`. The four service port environment variables can override the local defaults.

For the public Knowledge Brain source, run "python scripts/knowledge_crawler.py full-and-daily" as a separate worker. Resume uses the saved checkpoint. The API exposes crawl progress, optional bounded image processing, and a token-protected expert review queue.

### Project Structure
```
ai-business-assistant/
├── modules/
│   ├── knowledge-brain/       # Python FastAPI service
│   ├── inbox-agent/           # TypeScript Fastify service
│   └── meeting-intelligence/  # Python FastAPI service
├── dashboard/                 # React + TypeScript + Vite
├── shared/
│   ├── python/                # Shared Python utilities
│   └── typescript/            # Shared TypeScript utilities
├── config/                    # Configuration files
├── data/                      # Databases, eval cases, prompts
├── scripts/                   # setup.ps1, start.ps1, test.ps1
├── .env.example               # Configuration template
└── .gitignore
```

### Key Design Decisions
- **No Docker** - Windows-native, single-command startup
- **SQLite per module** - Zero-config, portable, FTS5 + sqlite-vec for hybrid search
- **Provider-independent LLMs** - official Claude text, Gemini vision, and explicit Nemotron evaluation
- **Typed state machines** - Explicit orchestration, no heavy frameworks
- **MCP integration** - Knowledge Brain exposes tools via stdio
- **Prompt versioning** - Git-tracked `data/prompts/v{N}/`

## Evaluation

The shared evaluation runner supports explicit provider comparisons. The evaluation cases, retrieval benchmark, and dashboard evaluation API are pending. Automated tests use mocked provider responses.

## Security

- No secrets in code (`.env` gitignored)
- Prompt injection detection on all inputs
- Input validation and sanitization
- Simulated email delivery by default
- Rate limiting ready

## License

MIT