"""Compatibility entry points for the same citation-aware search used by Knowledge Brain."""
from contextlib import closing

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db_connection

from ..api.routes_search import _format_result, _hybrid_search, _keyword_search, _vector_search
from .embeddings import get_embedder


def hybrid_search(query: str, top_k: int = 10, search_mode: str = "hybrid") -> list[dict]:
    """Find completed chunks and source citations using the selected retrieval mode."""
    vector = [] if search_mode == "keyword" else get_embedder().encode_single(query).tolist()
    with closing(get_db_connection(get_settings().knowledge_brain_db_path)) as conn:
        if search_mode == "keyword":
            rows = _keyword_search(conn, query, top_k)
            scored = [(row, -row["rank"]) for row in rows]
        elif search_mode == "vector":
            rows = _vector_search(conn, vector, top_k)
            scored = [(row, row["similarity"]) for row in rows]
        else:
            rows = _hybrid_search(conn, query, vector, top_k)
            scored = [(row, row["score"]) for row in rows]
    return [_format_result(row, score).model_dump() for row, score in scored]


def search_knowledge_base(query: str, top_k: int = 10, search_mode: str = "hybrid") -> list[dict]:
    return hybrid_search(query, top_k, search_mode)
