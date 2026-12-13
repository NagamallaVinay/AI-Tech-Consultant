"""Proposal generation API routes."""
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["proposals"])


class ProposalCreate(BaseModel):
    meeting_id: str
    scope_markdown: str
    timeline_markdown: str
    cost_estimate: dict


class ProposalResponse(BaseModel):
    id: str
    meeting_id: str
    version: int
    parent_id: Optional[str]
    scope_markdown: str
    timeline_markdown: str
    cost_estimate: dict
    status: str
    approved_by: Optional[str]
    approved_at: Optional[str]
    created_at: str
    updated_at: str


@router.post("/meetings/{meeting_id}/proposal", response_model=ProposalResponse)
async def create_proposal(meeting_id: str, request: ProposalCreate):
    """Generate a proposal for a meeting."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        meeting = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()

    if not meeting:
        raise HTTPException(status_code=404, detail="Meeting not found")

    # Get next version
    with get_db(settings.meeting_intelligence_db_path) as conn:
        max_version = conn.execute("""
            SELECT COALESCE(MAX(version), 0) as v FROM proposals WHERE meeting_id = ?
        """, (meeting_id,)).fetchone()

    next_version = (max_version["v"] if max_version else 0) + 1
    proposal_id = str(uuid.uuid4())

    with get_db(settings.meeting_intelligence_db_path) as conn:
        conn.execute("""
            INSERT INTO proposals (id, meeting_id, version, scope_markdown, timeline_markdown, cost_estimate, status)
            VALUES (?, ?, ?, ?, ?, ?, 'draft')
        """, (
            proposal_id,
            meeting_id,
            next_version,
            request.scope_markdown,
            request.timeline_markdown,
            json.dumps(request.cost_estimate),
        ))

    return ProposalResponse(
        id=proposal_id,
        meeting_id=meeting_id,
        version=next_version,
        parent_id=None,
        scope_markdown=request.scope_markdown,
        timeline_markdown=request.timeline_markdown,
        cost_estimate=request.cost_estimate,
        status="draft",
        approved_by=None,
        approved_at=None,
        created_at="",
        updated_at="",
    )


@router.get("/meetings/{meeting_id}/proposals", response_model=list[ProposalResponse])
async def list_proposals(meeting_id: str):
    """List all proposals for a meeting."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        rows = conn.execute("""
            SELECT * FROM proposals WHERE meeting_id = ? ORDER BY version DESC
        """, (meeting_id,)).fetchall()

    return [
        ProposalResponse(
            id=row["id"],
            meeting_id=row["meeting_id"],
            version=row["version"],
            parent_id=row["parent_id"],
            scope_markdown=row["scope_markdown"],
            timeline_markdown=row["timeline_markdown"],
            cost_estimate=json.loads(row["cost_estimate"] or "{}"),
            status=row["status"],
            approved_by=row["approved_by"],
            approved_at=row["approved_at"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in rows
    ]


@router.post("/proposals/{proposal_id}/approve", response_model=ProposalResponse)
async def approve_proposal(proposal_id: str, approved_by: str):
    """Approve a proposal (mandatory human approval)."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Proposal not found")

    if row["status"] != "draft":
        raise HTTPException(status_code=400, detail="Proposal already processed")

    from datetime import datetime
    approved_at = datetime.utcnow().isoformat()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        conn.execute("""
            UPDATE proposals SET status = 'approved', approved_by = ?, approved_at = ?
            WHERE id = ?
        """, (approved_by, approved_at, proposal_id))

    return ProposalResponse(
        id=row["id"],
        meeting_id=row["meeting_id"],
        version=row["version"],
        parent_id=row["parent_id"],
        scope_markdown=row["scope_markdown"],
        timeline_markdown=row["timeline_markdown"],
        cost_estimate=json.loads(row["cost_estimate"] or "{}"),
        status="approved",
        approved_by=approved_by,
        approved_at=approved_at,
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.post("/proposals/{proposal_id}/reject")
async def reject_proposal(proposal_id: str, rejected_by: str, reason: str):
    """Reject a proposal."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        row = conn.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Proposal not found")

    with get_db(settings.meeting_intelligence_db_path) as conn:
        conn.execute("UPDATE proposals SET status = 'rejected' WHERE id = ?", (proposal_id,))

    return {"id": proposal_id, "status": "rejected", "rejected_by": rejected_by, "reason": reason}


@router.get("/projects/{project_id}/scope/diff")
async def get_scope_diff(project_id: str, baseline_version: int, compare_version: int):
    """Get scope diff between two versions (added/modified/removed/out-of-scope)."""
    settings = get_settings()

    # Get requirements for both versions
    with get_db(settings.meeting_intelligence_db_path) as conn:
        baseline_rows = conn.execute("""
            SELECT * FROM requirements WHERE meeting_id = ? AND version = ?
        """, (project_id, baseline_version)).fetchall()

        compare_rows = conn.execute("""
            SELECT * FROM requirements WHERE meeting_id = ? AND version = ?
        """, (project_id, compare_version)).fetchall()

    baseline_reqs = {r["requirement"]: r for r in baseline_rows}
    compare_reqs = {r["requirement"]: r for r in compare_rows}

    added = []
    modified = []
    removed = []
    out_of_scope = []

    for req_text, req in compare_reqs.items():
        if req_text not in baseline_reqs:
            added.append(req)
        elif req["category"] != baseline_reqs[req_text]["category"] or req["priority"] != baseline_reqs[req_text]["priority"]:
            modified.append({"current": req, "baseline": baseline_reqs[req_text]})

    for req_text, req in baseline_reqs.items():
        if req_text not in compare_reqs:
            removed.append(req)

    # Out of scope: requirements marked as "won't" in current version
    for req in compare_reqs.values():
        if req["priority"] == "won't":
            out_of_scope.append(req)

    return {
        "project_id": project_id,
        "baseline_version": baseline_version,
        "compare_version": compare_version,
        "added": [dict(r) for r in added],
        "modified": modified,
        "removed": [dict(r) for r in removed],
        "out_of_scope": [dict(r) for r in out_of_scope],
        "summary": {
            "added_count": len(added),
            "modified_count": len(modified),
            "removed_count": len(removed),
            "out_of_scope_count": len(out_of_scope),
        },
    }