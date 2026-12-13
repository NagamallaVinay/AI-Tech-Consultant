"""MCP (Model Context Protocol) tools for Knowledge Brain."""
import json
import logging
import uuid
from typing import Any

from mcp.server import Server
from mcp.server.stdio import stdio_server
from mcp.types import Tool, TextContent

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db, get_db_connection

logger = logging.getLogger(__name__)

# Create MCP server
mcp_server = Server("knowledge-brain")


def _sqlite_vec_search(conn, query_embedding: list[float], top_k: int = 10) -> list[dict]:
    """Search using sqlite-vec if available."""
    try:
        # Use sqlite-vec virtual table
        rows = conn.execute("""
            SELECT c.id, c.document_id, c.chunk_index, c.content, c.metadata,
                   vec_distance_cosine(e.embedding, ?) as distance
            FROM chunks c
            JOIN chunk_embeddings e ON c.id = e.chunk_id
            JOIN documents d ON d.id = c.document_id
            WHERE d.status = 'completed' AND e.embedding IS NOT NULL
            ORDER BY distance ASC
            LIMIT ?
        """, (json.dumps(query_embedding), top_k)).fetchall()
        return [dict(r) for r in rows]
    except Exception:
        # Fallback to NumPy-based search
        return _numpy_fallback_search(conn, query_embedding, top_k)


def _numpy_fallback_search(conn, query_embedding: list[float], top_k: int = 10) -> list[dict]:
    """NumPy-based cosine similarity fallback."""
    import numpy as np

    rows = conn.execute("""
        SELECT c.id, c.document_id, c.chunk_index, c.content, c.metadata, e.embedding
        FROM chunks c
        JOIN chunk_embeddings e ON c.id = e.chunk_id
            JOIN documents d ON d.id = c.document_id
        WHERE d.status = 'completed' AND e.embedding IS NOT NULL
    """).fetchall()

    if not rows:
        return []

    query_vec = np.array(query_embedding, dtype=np.float32)
    query_norm = np.linalg.norm(query_vec)
    if query_norm == 0:
        return []

    results = []
    for row in rows:
        emb_blob = row["embedding"]
        if isinstance(emb_blob, bytes):
            emb_vec = np.frombuffer(emb_blob, dtype=np.float32)
        else:
            emb_vec = np.array(json.loads(emb_blob), dtype=np.float32)

        emb_norm = np.linalg.norm(emb_vec)
        if emb_norm == 0:
            continue

        similarity = float(np.dot(query_vec, emb_vec) / (query_norm * emb_norm))
        results.append({
            "id": row["id"],
            "document_id": row["document_id"],
            "chunk_index": row["chunk_index"],
            "content": row["content"],
            "metadata": row["metadata"],
            "similarity": similarity,
        })

    results.sort(key=lambda x: x["similarity"], reverse=True)
    return results[:top_k]


def _keyword_search(conn, query: str, top_k: int = 10) -> list[dict]:
    """BM25 keyword search using FTS5."""
    rows = conn.execute("""
        SELECT c.id, c.document_id, c.chunk_index, c.content, c.metadata,
             bm25(chunks_fts) as rank
        FROM chunks_fts
        JOIN chunks c ON chunks_fts.rowid = c.rowid
            JOIN documents d ON d.id = c.document_id
        WHERE chunks_fts MATCH ? AND d.status = 'completed'
        ORDER BY rank ASC
        LIMIT ?
    """, (query, top_k)).fetchall()
    return [dict(r) for r in rows]


def _hybrid_search(conn, query: str, query_embedding: list[float], top_k: int = 10) -> list[dict]:
    """Hybrid search: combine vector and keyword results with RRF."""
    vec_results = _sqlite_vec_search(conn, query_embedding, top_k * 2)
    kw_results = _keyword_search(conn, query, top_k * 2)

    # Reciprocal Rank Fusion
    k = 60
    scores = {}

    for rank, result in enumerate(vec_results):
        chunk_id = result["id"]
        scores[chunk_id] = scores.get(chunk_id, 0) + 1.0 / (k + rank + 1)
        if chunk_id not in scores or "content" not in scores[chunk_id]:
            scores[chunk_id] = {"data": result, "score": scores[chunk_id]}
        else:
            scores[chunk_id]["score"] += 1.0 / (k + rank + 1)

    for rank, result in enumerate(kw_results):
        chunk_id = result["id"]
        if chunk_id in scores:
            scores[chunk_id]["score"] += 1.0 / (k + rank + 1)
        else:
            scores[chunk_id] = {"data": result, "score": 1.0 / (k + rank + 1)}

    sorted_results = sorted(scores.values(), key=lambda x: x["score"], reverse=True)
    return [r["data"] for r in sorted_results[:top_k]]


@mcp_server.tool()
async def search_knowledge_base(
    query: str,
    top_k: int = 10,
    search_mode: str = "hybrid",
) -> list[TextContent]:
    """Search the knowledge base for relevant information.

    Args:
        query: Search query text
        top_k: Number of results to return (default: 10)
        search_mode: 'hybrid', 'vector', or 'keyword' (default: hybrid)

    Returns:
        List of search results with content, citations, and scores
    """
    settings = get_settings()

    # Generate embedding for query
    from sentence_transformers import SentenceTransformer
    model = SentenceTransformer(settings.embedding_model)
    query_embedding = model.encode(query).tolist()

    with get_db_connection(settings.knowledge_brain_db_path) as conn:
        if search_mode == "vector":
            results = _sqlite_vec_search(conn, query_embedding, top_k)
        elif search_mode == "keyword":
            results = _keyword_search(conn, query, top_k)
        else:  # hybrid
            results = _hybrid_search(conn, query, query_embedding, top_k)

    # Format results with citations
    formatted = []
    for i, r in enumerate(results):
        meta = json.loads(r["metadata"]) if r.get("metadata") else {}
        citation = {
            "chunk_id": r["id"],
            "document_id": r["document_id"],
            "title": meta.get("title", "Unknown"),
            "source_uri": meta.get("source_uri", ""),
            "locator": meta.get("locator", f"Chunk {r['chunk_index']}"),
        }
        formatted.append({
            "rank": i + 1,
            "content": r["content"][:500] + ("..." if len(r["content"]) > 500 else ""),
            "score": r.get("similarity", r.get("score", 0)),
            "citation": citation,
        })

    return [TextContent(type="text", text=json.dumps(formatted, indent=2))]


@mcp_server.tool()
async def ingest_url(
    url: str,
    source_type: str = "web",
    metadata: str = "{}",
) -> TextContent:
    """Ingest a URL into the knowledge base.

    Args:
        url: URL to ingest
        source_type: Type of source (web, pdf, docx, etc.)
        metadata: Additional metadata as JSON string

    Returns:
        Job ID for tracking ingestion progress
    """
    import httpx
    from ai_assistant_shared.db import get_db

    settings = get_settings()
    job_id = str(uuid.uuid4())

    # Record job
    with get_db(settings.knowledge_brain_db_path) as conn:
        conn.execute("""
            INSERT INTO ingestion_jobs (id, document_id, stage, status, progress)
            VALUES (?, ?, 'fetch', 'running', 0)
        """, (job_id, job_id))

    # Fetch content (simplified - real implementation would be async)
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            response = await client.get(url, follow_redirects=True)
            response.raise_for_status()
            content = response.text
    except Exception as e:
        with get_db(settings.knowledge_brain_db_path) as conn:
            conn.execute("""
                UPDATE ingestion_jobs SET status = 'failed', error_message = ?
                WHERE id = ?
            """, (str(e), job_id))
        return [TextContent(type="text", text=json.dumps({"job_id": job_id, "status": "failed", "error": str(e)}))]

    # Update job status
    with get_db(settings.knowledge_brain_db_path) as conn:
        conn.execute("""
            UPDATE ingestion_jobs SET stage = 'process', progress = 50
            WHERE id = ?
        """, (job_id,))

    # Store document (simplified)
    doc_id = str(uuid.uuid4())
    import hashlib
    content_hash = hashlib.sha256(content.encode()).hexdigest()

    with get_db(settings.knowledge_brain_db_path) as conn:
        conn.execute("""
            INSERT OR IGNORE INTO documents (id, source_type, source_id, source_uri, title, content_hash, status)
            VALUES (?, ?, ?, ?, ?, ?, 'completed')
        """, (doc_id, source_type, url, url, url, content_hash))

        conn.execute("""
            UPDATE ingestion_jobs SET stage = 'index', progress = 80, document_id = ?
            WHERE id = ?
        """, (doc_id, job_id))

    return [TextContent(type="text", text=json.dumps({
        "job_id": job_id,
        "document_id": doc_id,
        "status": "processing",
        "message": "Document queued for processing"
    }))]


async def run_mcp_server():
    """Run the MCP server over stdio."""
    async with stdio_server() as (read_stream, write_stream):
        await mcp_server.run(read_stream, write_stream, mcp_server.create_initialization_options())


if __name__ == "__main__":
    import asyncio
    asyncio.run(run_mcp_server())