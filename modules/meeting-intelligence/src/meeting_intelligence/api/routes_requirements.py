"""Requirements API routes."""
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["requirements"])


class RequirementCreate(BaseModel):
    meeting_id: str
    requirement: str = Field(..., min_length=10, max_length=5000)
    category: str = Field(pattern="^(functional|non_functional|constraint|assumption)$")
    priority: str = Field(pattern="^(must|should|could|won't)$")
    source_quotes: list[dict] = Field(default_factory=list)


class RequirementResponse(BaseModel):
    id: str
    meeting_id: str
    version: int
    parent_id: Optional[str]
    requirement: str
    category: str
    priority: str
    source_quotes: list[dict]
    verified: bool
    verification_notes: Optional[str]
    created_at: str
    updated_at: str


@router.get("/meetings/{meeting_id}/requirements", response_model=list[RequirementResponse])
async def list_requirements(meeting_id: str, version: Optional[int] = None):
    """List requirements for a meeting."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        if version:
            rows = conn.execute("""
                SELECT * FROM requirements WHERE meeting_id = ? AND version = ?
                ORDER BY created_at
            """, (meeting_id, version)).fetchall()
        else:
            # Get latest version
            rows = conn.execute("""
                SELECT * FROM requirements WHERE meeting_id = ?
                AND version = (SELECT MAX(version) FROM requirements WHERE meeting_id = ?)
                ORDER BY created_at
            """, (meeting_id, meeting_id)).fetchall()

    return [
        RequirementResponse(
            id=row["id"],
            meeting_id=row["meeting_id"],
            version=row["version"],
            parent_id=row["parent_id"],
            requirement=row["requirement"],
            category=row["category"],
            priority=row["priority"],
            source_quotes=json.loads(row["source_quotes"] or "[]"),
            verified=bool(row["verified"]),
            verification_notes=row["verification_notes"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in rows
    ]


@router.post("/requirements", response_model=RequirementResponse, status_code=201)
async def create_requirement(request: RequirementCreate):
    """Create a new requirement (versioned)."""
    settings = get_settings()

    # Get next version number
    with get_db(settings.meeting_intelligence_db_path) as conn:
        max_version = conn.execute("""
            SELECT COALESCE(MAX(version), 0) as v FROM requirements WHERE meeting_id = ?
        """, (request.meeting_id,)).fetchone()

    next_version = (max_version["v"] if max_version else 0) + 1
    req_id = str(uuid.uuid4())

    with get_db(settings.meeting_intelligence_db_path) as conn:
        conn.execute("""
            INSERT INTO requirements (id, meeting_id, version, requirement, category, priority, source_quotes)
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            req_id,
            request.meeting_id,
            next_version,
            request.requirement,
            request.category,
            request.priority,
            json.dumps(request.source_quotes),
        ))

    return RequirementResponse(
        id=req_id,
        meeting_id=request.meeting_id,
        version=next_version,
        parent_id=None,
        requirement=request.requirement,
        category=request.category,
        priority=request.priority,
        source_quotes=request.source_quotes,
        verified=False,
        verification_notes=None,
        created_at="",
        updated_at="",
    )


@router.get("/requirements/{requirement_id}", response_model=RequirementResponse)
async def get_requirement(requirement_id: str):
    """Get requirement details with version history."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        row = conn.execute("SELECT * FROM requirements WHERE id = ?", (requirement_id,)).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Requirement not found")

    return RequirementResponse(
        id=row["id"],
        meeting_id=row["meeting_id"],
        version=row["version"],
        parent_id=row["parent_id"],
        requirement=row["requirement"],
        category=row["category"],
        priority=row["priority"],
        source_quotes=json.loads(row["source_quotes"] or "[]"),
        verified=bool(row["verified"]),
        verification_notes=row["verification_notes"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.get("/requirements/{requirement_id}/versions")
async def get_requirement_versions(requirement_id: str):
    """Get all versions of a requirement."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        # First get the meeting_id
        row = conn.execute("SELECT meeting_id FROM requirements WHERE id = ?", (requirement_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="Requirement not found")

        meeting_id = row["meeting_id"]
        rows = conn.execute("""
            SELECT * FROM requirements WHERE meeting_id = ? AND requirement = (
                SELECT requirement FROM requirements WHERE id = ?
            ) ORDER BY version
        """, (meeting_id, requirement_id)).fetchall()

    return [
        RequirementResponse(
            id=row["id"],
            meeting_id=row["meeting_id"],
            version=row["version"],
            parent_id=row["parent_id"],
            requirement=row["requirement"],
            category=row["category"],
            priority=row["priority"],
            source_quotes=json.loads(row["source_quotes"] or "[]"),
            verified=bool(row["verified"]),
            verification_notes=row["verification_notes"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in rows
    ]