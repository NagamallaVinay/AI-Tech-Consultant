"""Hybrid retrieval: FTS5 keyword search + vector similarity with RRF fusion."""
import json
import logging
import numpy as np

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db_connection

logger = logging.getLogger(__name__)


def _vector_search(conn, query_embedding: np.ndarray, top_k: int = 10) -> list[dict]:
    """Vector similarity search using cosine similarity."""
    try:
        rows = conn.execute("""
            SELECT c.id, c.document_id, c.chunk_index, c.content, c.metadata, e.embedding
            FROM chunks c
            JOIN chunk_embeddings e ON c.id = e.chunk_id
            WHERE e.embedding IS NOT NULL
        """).fetchall()

        if not rows:
            return []

        query_vec = np.frombuffer(query_embedding.tobytes(), dtype=np.float32)
        query_norm = np.linalg.norm(query_vec)
        if query_norm == 0:
            return []

        results = []
        for row in rows:
            emb_blob = row["embedding"]
            if emb_blob is None:
                continue
            emb_vec = np.frombuffer(emb_blob, dtype=np.float32)
            emb_norm = np.linalg.norm(emb_vec)
            if emb_norm == 0:
                continue

            similarity = float(np.dot(query_vec, emb_vec) / (query_norm * emb_norm))
            meta = json.loads(row["metadata"]) if row.get("metadata") else {}
            results.append({
                "id": row["id"],
                "document_id": row["document_id"],
                "chunk_index": row["chunk_index"],
                "content": row["content"],
                "metadata": meta,
                "similarity": similarity,
            })

        results.sort(key=lambda x: x["similarity"], reverse=True)
        return results[:top_k]

    except Exception as e:
        logger.error(f"Vector search failed: {e}")
        return []


def _keyword_search(conn, query: str, top_k: int = 10) -> list[dict]:
    """BM25 keyword search using FTS5."""
    try:
        rows = conn.execute("""
            SELECT c.id, c.document_id, c.chunk_index, c.content, c.metadata,
                 bm25(chunks_fts) as rank
            FROM chunks_fts
            JOIN chunks c ON chunks_fts.rowid = c.rowid
            WHERE chunks_fts MATCH ?
            ORDER BY rank ASC
            LIMIT ?
        """, (query, top_k)).fetchall()

        results = []
        for row in rows:
            meta = json.loads(row["metadata"]) if row.get("metadata") else {}
            # BM25 rank: lower is better, convert to similarity-like score
            rank = row["rank"]
            score = 1.0 / (1.0 + rank) if rank >= 0 else 0.0
            results.append({
                "id": row["id"],
                "document_id": row["document_id"],
                "chunk_index": row["chunk_index"],
                "content": row["content"],
                "metadata": meta,
                "score": score,
            })
        return results
    except Exception as e:
        logger.error(f"Keyword search failed: {e}")
        return []


def _hybrid_search(conn, query: str, query_embedding: np.ndarray, top_k: int = 10) -> list[dict]:
    """Hybrid search with Reciprocal Rank Fusion (RRF)."""
    vec_results = _vector_search(conn, query_embedding, top_k * 2)
    kw_results = _keyword_search(conn, query, top_k * 2)

    # Reciprocal Rank Fusion
    k = 60
    scores = {}

    for rank, result in enumerate(vec_results):
        chunk_id = result["id"]
        if chunk_id not in scores:
            scores[chunk_id] = {"data": result, "score": 0}
        scores[chunk_id]["score"] += 1.0 / (k + rank + 1)

    for rank, result in enumerate(kw_results):
        chunk_id = result["id"]
        if chunk_id not in scores:
            scores[chunk_id] = {"data": result, "score": 0}
        scores[chunk_id]["score"] += 1.0 / (k + rank + 1)

    sorted_results = sorted(scores.values(), key=lambda x: x["score"], reverse=True)
    return [r["data"] for r in sorted_results[:top_k]]


def hybrid_search(
    query: str,
    top_k: int = 10,
    search_mode: str = "hybrid",
) -> list[dict]:
    """
    Hybrid search across knowledge base.

    Args:
        query: Search query
        top_k: Number of results to return
        search_mode: 'hybrid', 'vector', or 'keyword'

    Returns:
        List of search results with citations
    """
    settings = get_settings()

    # Generate query embedding
    from .embeddings import get_embedder
    embedder = get_embedder()
    query_embedding = embedder.encode(query)

    with get_db_connection(settings.knowledge_brain_db_path) as conn:
        if search_mode == "vector":
            rows = _vector_search(conn, embedder.encode(query), top_k)
            results = [_format_result(r, r.get("similarity", 0)) for r in rows]
        elif search_mode == "keyword":
            rows = _keyword_search(conn, query, top_k)
            results = [_format_result(r, r.get("score", 0)) for r in rows]
        else:  # hybrid
            rows = _hybrid_search(conn, query, embedder.encode(query), top_k)
            results = [_format_result(r, r.get("score", 0)) for r in rows]

    return results


def _format_result(row: dict, score: float) -> dict:
    """Format search result with citation."""
    meta = row.get("metadata", {})
    return {
        "chunk_id": row["id"],
        "document_id": row["document_id"],
        "content": row["content"],
        "score": score,
        "citation": {
            "title": meta.get("title", "Unknown"),
            "source_uri": meta.get("source_uri", meta.get("source_url", "")),
            "locator": meta.get("locator", f"Chunk {row.get('chunk_index', '?')}"),
        },
    }


def search_knowledge_base(
    query: str,
    top_k: int = 10,
    search_mode: str = "hybrid",
) -> list[dict]:
    """Public API for hybrid search."""
    return hybrid_search(query, top_k, search_mode)