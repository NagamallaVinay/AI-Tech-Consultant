"""Expert feedback API routes."""
import asyncio
import hmac
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query
from pydantic import BaseModel, Field

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db
from ai_assistant_shared.security import detect_prompt_injection
from ..ingestion.documents import index_document

logger = logging.getLogger(__name__)

router = APIRouter(tags=["feedback"])


class FeedbackRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    answer: str = Field(max_length=8000)
    citations: list[dict] = Field(..., description="List of {chunk_id, relevance_score}")
    rating: int = Field(..., ge=1, le=5)
    correction: Optional[str] = Field(default=None, max_length=6000)
    tags: Optional[list[str]] = None
    created_by: str = Field(min_length=1, max_length=120)


class FeedbackResponse(BaseModel):
    id: str
    status: str
    review_id: str | None = None


def queue_review(conn, query: str, reason: str, *, conversation=None, feedback_id=None) -> str:
    if conversation:
        found = conn.execute("""
            SELECT id FROM kb_expert_reviews WHERE conversation_id=? AND query=? AND status='pending'
        """, (conversation, query)).fetchone()
        if found:
            return found["id"]
    review = str(uuid.uuid4())
    conn.execute("""
        INSERT INTO kb_expert_reviews(id,conversation_id,query,reason,feedback_id)
        VALUES(?,?,?,?,?)
    """, (review,conversation,query,reason,feedback_id))
    return review


def check_reviewer(authorization: str | None) -> None:
    secret = get_settings().kb_expert_review_token
    if not secret:
        raise HTTPException(503, "Expert review credentials are not configured")
    if not authorization or not hmac.compare_digest(authorization.encode(), ("Bearer " + secret).encode()):
        raise HTTPException(401, "Expert authorization required", headers={"WWW-Authenticate": "Bearer"})


class ReviewDecision(BaseModel):
    approve: bool
    reviewer: str = Field(min_length=1,max_length=120)
    correction: str | None = Field(default=None,max_length=6000)



@router.post("/feedback", response_model=FeedbackResponse, status_code=201)
async def submit_feedback(request: FeedbackRequest):
    """Submit expert feedback on an answer."""
    settings = get_settings()

    feedback_id = str(uuid.uuid4())
    tags = request.tags or []
    review_id = None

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

        if request.correction or request.rating <= 2:
            review_id = queue_review(conn, request.query, "feedback", feedback_id=feedback_id)

    logger.info(f"Expert feedback received: {feedback_id} (rating: {request.rating})")

    return FeedbackResponse(id=feedback_id, status="pending_review" if review_id else "recorded", review_id=review_id)


@router.get("/feedback")
async def list_feedback(limit: int = Query(default=50, ge=1, le=100), offset: int = Query(default=0, ge=0),
                        authorization: str | None = Header(default=None)):
    check_reviewer(authorization)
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
@router.get("/reviews")
def list_reviews(authorization: str | None = Header(default=None)):
    check_reviewer(authorization)
    with get_db(get_settings().knowledge_brain_db_path) as conn:
        return [dict(row) for row in conn.execute(
            "SELECT * FROM kb_expert_reviews ORDER BY status='pending' DESC, created_at DESC LIMIT 100")]


def _decide(review_id, decision):
    with get_db(get_settings().knowledge_brain_db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("""
            SELECT r.*,f.correction AS proposed FROM kb_expert_reviews r
            LEFT JOIN expert_feedback f ON f.id=r.feedback_id WHERE r.id=?
        """, (review_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Review not found")
        if row["status"] != "pending":
            raise HTTPException(409, "Review has already been resolved")
        document = None
        if decision.approve:
            correction = (decision.correction or row["proposed"] or "").strip()
            if not correction or detect_prompt_injection(correction).detected:
                raise HTTPException(422, "Supply a usable factual correction before approving")
            _, document = index_document(
                "expert_feedback", "Approved expert correction",
                [(f"Question: {row['query']}\nApproved correction: {correction}", "Expert-reviewed correction")],
                source_id=review_id, metadata={"expert_review_id": review_id}, connection=conn,
            )
        status = "approved" if decision.approve else "rejected"
        conn.execute("""
            UPDATE kb_expert_reviews SET status=?,reviewer=?,memory_document_id=?,reviewed_at=CURRENT_TIMESTAMP WHERE id=?
        """, (status,decision.reviewer,document,review_id))
        return {"id":review_id,"status":status,"memory_document_id":document}


@router.post("/reviews/{review_id}/decision")
async def decide_review(review_id: str, decision: ReviewDecision, authorization: str | None = Header(default=None)):
    check_reviewer(authorization)
    return await asyncio.to_thread(_decide, review_id, decision)
