"""Expert feedback API routes."""
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["feedback"])


class FeedbackRequest(BaseModel):
    query: str
    answer: str
    citations: list[dict] = Field(..., description="List of {chunk_id, relevance_score}")
    rating: int = Field(..., ge=1, le=5)
    correction: Optional[str] = None
    tags: Optional[list[str]] = None
    created_by: str


class FeedbackResponse(BaseModel):
    id: str
    status: str


@router.post("/feedback", response_model=FeedbackResponse, status_code=201)
async def submit_feedback(request: FeedbackRequest):
    """Submit expert feedback on an answer."""
    settings = get_settings()

    feedback_id = str(uuid.uuid4())
    tags = request.tags or []

    with get_db(settings.knowledge_brain_db_path) as conn:
        conn.execute("""
            INSERT INTO expert_feedback (id, query, answer, citations, rating, correction, tags, created_by)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            feedback_id,
            request.query,
            request.answer,
            json.dumps(request.citations),
            request.rating,
            request.correction,
            json.dumps(tags),
            request.created_by,
        ))

    logger.info(f"Expert feedback received: {feedback_id} (rating: {request.rating})")

    return FeedbackResponse(id=feedback_id, status="recorded")


@router.get("/feedback")
async def list_feedback(limit: int = 50, offset: int = 0):
    """List expert feedback entries."""
    settings = get_settings()

    with get_db(settings.knowledge_brain_db_path) as conn:
        rows = conn.execute("""
            SELECT * FROM expert_feedback
            ORDER BY created_at DESC
            LIMIT ? OFFSET ?
        """, (limit, offset)).fetchall()

    return [
        {
            "id": row["id"],
            "query": row["query"],
            "answer": row["answer"],
            "citations": json.loads(row["citations"]),
            "rating": row["rating"],
            "correction": row["correction"],
            "tags": json.loads(row["tags"]),
            "created_by": row["created_by"],
            "created_at": row["created_at"],
        }
        for row in rows
    ]