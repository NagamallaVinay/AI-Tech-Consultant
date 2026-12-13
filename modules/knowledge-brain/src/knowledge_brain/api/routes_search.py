"""Search and answer API routes."""
import json
from contextlib import closing
import logging
import re
import time
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db, get_db_connection
from ai_assistant_shared.model_adapter import ModelRegistry, ModelLimitError
from ..ingestion.embeddings import get_embedder

logger = logging.getLogger(__name__)

router = APIRouter(tags=["search"])


def _escape_fts5_query(query: str) -> str:
    """
    Escape query for FTS5 MATCH expression.
    Handles punctuation, quotes, special characters, and empty queries.
    """
    if not query or not query.strip():
        return '""'
    
    # Remove or escape FTS5 special characters: ^ * " ( ) - + ~ < > @
    # Also handle unicode quotes and other problematic characters
    escaped = query.strip()
    
    # Replace unicode quotes with regular quotes
    escaped = escaped.replace('\u201c', '"').replace('\u201d', '"')
    escaped = escaped.replace('\u2018', "'").replace('\u2019', "'")
    
    # Escape double quotes by doubling them
    escaped = escaped.replace('"', '""')
    
    # Remove FTS5 operators that could cause syntax errors
    # Keep alphanumeric, spaces, and basic punctuation
    escaped = re.sub(r'[\^\*\(\)\-\+\~\<\>\@]', ' ', escaped)
    
    # Collapse multiple spaces
    escaped = re.sub(r'\s+', ' ', escaped).strip()
    
    # If empty after cleaning, return empty match
    if not escaped:
        return '""'
    
    # Wrap in quotes for phrase matching if it contains spaces, otherwise use as-is
    # For natural language queries, use prefix matching on last term
    terms = escaped.split()
    if len(terms) == 1:
        # Single term: use prefix match
        return f'"{terms[0]}"*'
    else:
        # Multiple terms: phrase match with prefix on last term
        return f'"{escaped}"*'


class SearchRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(default=10, ge=1, le=50)
    filters: Optional[dict] = None
    search_mode: str = Field(default="hybrid", pattern="^(hybrid|vector|keyword)$")
    rerank: bool = True


class Citation(BaseModel):
    chunk_id: str
    document_id: str
    title: str
    source_uri: str
    locator: str


class SearchResult(BaseModel):
    chunk_id: str
    document_id: str
    content: str
    score: float
    citation: Citation


class SearchResponse(BaseModel):
    results: list[SearchResult]
    query: str
    search_mode: str
    latency_ms: int


class AnswerRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)


class AnswerResponse(BaseModel):
    answer: str
    citations: list[SearchResult]
    abstained: bool
    confidence: float
    latency_ms: int


def _get_embedding(text: str) -> list[float]:
    """Get embedding for text using sentence-transformers."""
    return get_embedder().encode_single(text).tolist()


def _vector_search(conn, query_embedding: list[float], top_k: int) -> list[dict]:
    """Vector similarity search using sqlite-vec or NumPy fallback."""
    import numpy as np

    try:
        # Try sqlite-vec
        rows = conn.execute("""
            SELECT c.id, c.document_id, c.chunk_index, c.content, c.metadata, d.title AS document_title, d.source_uri AS document_uri,
                   vec_distance_cosine(e.embedding, ?) as distance
            FROM chunks c
            JOIN chunk_embeddings e ON c.id = e.chunk_id
            JOIN documents d ON d.id = c.document_id
            WHERE e.embedding IS NOT NULL AND d.status IS NOT 'removed'
            ORDER BY distance ASC
            LIMIT ?
        """, (json.dumps(query_embedding), top_k)).fetchall()
        return [dict(r, similarity=1.0 - r["distance"]) for r in rows]
    except Exception:
        # NumPy fallback
        rows = conn.execute("""
            SELECT c.id, c.document_id, c.chunk_index, c.content, c.metadata, d.title AS document_title, d.source_uri AS document_uri, e.embedding
            FROM chunks c
            JOIN chunk_embeddings e ON c.id = e.chunk_id
            JOIN documents d ON d.id = c.document_id
            WHERE e.embedding IS NOT NULL AND d.status IS NOT 'removed'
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
                "document_title": row["document_title"],
                "document_uri": row["document_uri"],
                "similarity": similarity,
            })

        results.sort(key=lambda x: x["similarity"], reverse=True)
        return results[:top_k]


def _keyword_search(conn, query: str, top_k: int) -> list[dict]:
    """BM25 keyword search using FTS5 with safe query escaping."""
    escaped_query = _escape_fts5_query(query)
    rows = conn.execute("""
        SELECT c.id, c.document_id, c.chunk_index, c.content, c.metadata, d.title AS document_title, d.source_uri AS document_uri,
             bm25(chunks_fts) as rank
        FROM chunks_fts
        JOIN chunks c ON chunks_fts.rowid = c.rowid
        JOIN documents d ON d.id = c.document_id
        WHERE chunks_fts MATCH ? AND d.status IS NOT 'removed'
        ORDER BY rank ASC
        LIMIT ?
    """, (escaped_query, top_k)).fetchall()
    return [dict(r) for r in rows]


def _hybrid_search(conn, query: str, query_embedding: list[float], top_k: int) -> list[dict]:
    """Hybrid search with Reciprocal Rank Fusion."""
    vec_results = _vector_search(conn, query_embedding, top_k * 2)
    kw_results = _keyword_search(conn, query, top_k * 2)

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
    max_score = 2.0 / (k + 1)
    return [dict(result["data"], score=result["score"] / max_score) for result in sorted_results[:top_k]]


def _format_result(row: dict, score: float) -> SearchResult:
    """Format database row as SearchResult with citation."""
    meta = json.loads(row["metadata"]) if row.get("metadata") else {}
    return SearchResult(
        chunk_id=row["id"],
        document_id=row["document_id"],
        content=row["content"],
        score=score,
        citation=Citation(
            chunk_id=row["id"],
            document_id=row["document_id"],
            title=meta.get("title") or row.get("document_title") or "Unknown",
            source_uri=meta.get("source_uri") or meta.get("source_url") or row.get("document_uri") or "",
            locator=meta.get("locator", f"Chunk {row['chunk_index']}"),
        ),
    )


@router.post("/search", response_model=SearchResponse)
async def search(request: SearchRequest):
    """Hybrid search across knowledge base."""
    start = time.perf_counter()
    settings = get_settings()

    query_embedding = _get_embedding(request.query) if request.search_mode != "keyword" else []

    with closing(get_db_connection(settings.knowledge_brain_db_path)) as conn:
        if request.search_mode == "vector":
            rows = _vector_search(conn, query_embedding, request.top_k)
            results = [_format_result(r, r.get("similarity", 0)) for r in rows]
        elif request.search_mode == "keyword":
            rows = _keyword_search(conn, request.query, request.top_k)
            results = [_format_result(r, -r["rank"]) for r in rows]
        else:  # hybrid
            rows = _hybrid_search(conn, request.query, query_embedding, request.top_k)
            results = [_format_result(r, r["score"]) for r in rows]

    latency_ms = int((time.perf_counter() - start) * 1000)

    return SearchResponse(
        results=results,
        query=request.query,
        search_mode=request.search_mode,
        latency_ms=latency_ms,
    )


@router.post("/answer", response_model=AnswerResponse)
async def answer(request: AnswerRequest, http_request: Request):
    """Generate grounded answer with citations."""
    start = time.perf_counter()
    settings = get_settings()

    # Get model registry from app state
    model_registry: ModelRegistry = http_request.app.state.model_registry

    # Search for relevant chunks
    query_embedding = _get_embedding(request.query)

    with closing(get_db_connection(settings.knowledge_brain_db_path)) as conn:
        rows = _hybrid_search(conn, request.query, query_embedding, request.top_k)

    if not rows:
        return AnswerResponse(
            answer="I don't have enough information to answer this question.",
            citations=[],
            abstained=True,
            confidence=0.0,
            latency_ms=int((time.perf_counter() - start) * 1000),
        )

    # Build context from top chunks
    context_parts = []
    citations = []
    for i, row in enumerate(rows):
        context_parts.append(f"[{i+1}] {row['content']}")
        citations.append(_format_result(row, row["score"]))

    context = "\n\n".join(context_parts)

    # Generate answer
    system_prompt = """You are a helpful assistant that answers questions based ONLY on the provided context.
    If the context doesn't contain enough information to answer, say "I don't have enough information to answer this question."
    Always cite your sources using the format [1], [2], etc. corresponding to the context passages."""

    user_prompt = f"""Context:
    {context}

    Question: {request.query}

    Answer:"""

    try:
        llm = model_registry.get_llm()
        response = await llm.complete(user_prompt, system_prompt=system_prompt, temperature=0.0, max_tokens=1024)
    except ModelLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from None
    except (KeyError, RuntimeError):
        raise HTTPException(status_code=503, detail="The configured text provider is unavailable") from None

    # Check for abstention
    abstained = "don't have enough information" in response.content.lower() or "cannot answer" in response.content.lower()
    confidence = 0.0 if abstained else 0.8  # Placeholder

    latency_ms = int((time.perf_counter() - start) * 1000)

    return AnswerResponse(
        answer=response.content,
        citations=citations,
        abstained=abstained,
        confidence=confidence,
        latency_ms=latency_ms,
    )