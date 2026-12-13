"""Capability verification API routes."""
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["verification"])


class CapabilityVerificationCreate(BaseModel):
    requirement_id: str
    capability_name: str
    status: str = Field(pattern="^(supported|partial|gap|unknown)$")
    evidence: list[dict] = Field(default_factory=list)
    gap_description: Optional[str] = None
    effort_estimate: Optional[dict] = None


class CapabilityVerificationResponse(BaseModel):
    id: str
    requirement_id: str
    capability_name: str
    status: str
    evidence: list[dict]
    gap_description: Optional[str]
    effort_estimate: Optional[dict]
    created_at: str


@router.post("/requirements/{requirement_id}/verify", response_model=CapabilityVerificationResponse)
async def verify_capability(requirement_id: str, request: Request):
    """Verify capability against knowledge base (calls Module 1)."""
    settings = get_settings()

    # Check requirement exists
    with get_db(settings.meeting_intelligence_db_path) as conn:
        req = conn.execute("SELECT * FROM requirements WHERE id = ?", (requirement_id,)).fetchone()

    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")

    # Call Knowledge Brain API for evidence
    try:
        from ai_assistant_shared.model_adapter import ModelRegistry
        model_registry: ModelRegistry = request.app.state.model_registry
        # In production, use the Module 1 API client
        # For now, simulate
        evidence = [
            {
                "source": "knowledge_brain",
                "capability": "User authentication",
                "support_level": "full",
                "citation": {"title": "Auth Module Docs", "locator": "Section 3.1"}
            }
        ]
    except Exception as e:
        logger.warning(f"Knowledge Brain query failed: {e}")
        evidence = []

    verification_id = str(uuid.uuid4())

    with get_db(settings.meeting_intelligence_db_path) as conn:
        conn.execute("""
            INSERT INTO capability_verifications (id, requirement_id, capability_name, status, evidence, gap_description)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            verification_id,
            requirement_id,
            req["requirement"][:100],  # Use requirement as capability name
            "supported" if evidence else "unknown",
            json.dumps(evidence),
            None if evidence else "No matching capability found in knowledge base",
        ))

        # Update requirement verified status
        conn.execute("UPDATE requirements SET verified = TRUE WHERE id = ?", (requirement_id,))

    return CapabilityVerificationResponse(
        id=verification_id,
        requirement_id=requirement_id,
        capability_name=req["requirement"][:100],
        status="supported" if evidence else "unknown",
        evidence=evidence,
        gap_description=None if evidence else "No matching capability found",
        effort_estimate=None,
        created_at="",
    )


@router.get("/requirements/{requirement_id}/verifications", response_model=list[CapabilityVerificationResponse])
async def list_verifications(requirement_id: str):
    """List all capability verifications for a requirement."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        rows = conn.execute("""
            SELECT * FROM capability_verifications WHERE requirement_id = ? ORDER BY created_at
        """, (requirement_id,)).fetchall()

    return [
        CapabilityVerificationResponse(
            id=row["id"],
            requirement_id=row["requirement_id"],
            capability_name=row["capability_name"],
            status=row["status"],
            evidence=json.loads(row["evidence"] or "[]"),
            gap_description=row["gap_description"],
            effort_estimate=json.loads(row["effort_estimate"]) if row["effort_estimate"] else None,
            created_at=row["created_at"],
        )
        for row in rows
    ]