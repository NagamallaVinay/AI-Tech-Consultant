"""Immutable priced proposals and token-gated simulated delivery."""
import hmac
import json
from urllib.parse import urlsplit

from fastapi import APIRouter, Header, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ai_assistant_shared.config import get_settings
from meeting_intelligence.agents import ProposalAgent
from meeting_intelligence.workflow import (
    add_proposal, compare_scope, latest_scope, meeting_db, meeting_scope, require_row, snapshot,
)

router = APIRouter(tags=["proposals"])


class Review(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approved_by: str = Field(min_length=1, max_length=100)


def human(request: Request, token: str | None):
    configured = get_settings().mi_review_token
    origin = request.headers.get("origin")
    if (request.url.hostname not in {"localhost", "127.0.0.1", "::1"}
            or (origin and urlsplit(origin).hostname not in {"localhost", "127.0.0.1", "::1"})
            or not configured or not token or not hmac.compare_digest(configured.encode(), token.encode())):
        raise HTTPException(403, "Local reviewer token required")


def serialize(row):
    return {**dict(row), "cost_estimate": json.loads(row["cost_estimate"]), "simulated": True}


def current_proposal(db, proposal_id):
    row = require_row(db, "proposals", proposal_id)
    latest = db.execute("SELECT id FROM proposals WHERE meeting_id=? ORDER BY version DESC LIMIT 1",
                        (row["meeting_id"],)).fetchone()
    meeting = require_row(db, "meetings", row["meeting_id"])
    scope = latest_scope(db, meeting["project_id"] or meeting["id"])
    if latest["id"] != proposal_id or not scope or row["scope_version"] != scope["version"]:
        raise HTTPException(409, "Only the current proposal and project scope can be reviewed")
    return row


@router.post("/meetings/{meeting_id}/proposal")
async def create_proposal(meeting_id: str):
    """Publish a draft from the saved scope and deterministic task price."""
    with meeting_db(get_settings(), write=True) as db:
        meeting = require_row(db, "meetings", meeting_id)
        scope, data = meeting_scope(db, meeting_id)
        latest = latest_scope(db, scope["project_id"])
        if scope["id"] != latest["id"]:
            raise HTTPException(409, "Generate from the current scope")
        if not data["items"] and not data["decisions"]:
            raise HTTPException(409, "No requirements to propose")
        existing = db.execute("SELECT * FROM proposals WHERE meeting_id=? ORDER BY version DESC LIMIT 1",
                              (meeting_id,)).fetchone()
        if existing and existing["status"] != "rejected":
            return serialize(existing)
        previous = snapshot(db, scope["project_id"], scope["baseline_version"])["items"] if scope["baseline_version"] else []
        diff = compare_scope(previous, data["items"])
        quoted = diff["added"] + [row["current"] for row in diff["modified"]]
        scope_text, timeline = ProposalAgent().run(meeting["title"], meeting["source_kind"], quoted, diff,
                                                   data["tasks"], data["price"], scope["baseline_version"] is not None)
        return serialize(add_proposal(db, meeting_id, scope["version"], scope_text, timeline, data["price"]))


@router.get("/meetings/{meeting_id}/proposals")
async def list_proposals(meeting_id: str):
    with meeting_db(get_settings()) as db:
        require_row(db, "meetings", meeting_id)
        return [serialize(row) for row in db.execute(
            "SELECT * FROM proposals WHERE meeting_id=? ORDER BY version DESC", (meeting_id,))]


@router.get("/proposals/{proposal_id}")
async def get_proposal(proposal_id: str):
    with meeting_db(get_settings()) as db:
        return serialize(require_row(db, "proposals", proposal_id))


@router.post("/proposals/{proposal_id}/approve")
async def approve_proposal(proposal_id: str, request: Request, review: Review | None = None,
                           approved_by: str | None = Query(None, max_length=100),
                           x_mi_review_token: str | None = Header(None)):
    human(request, x_mi_review_token)
    reviewer = (review.approved_by if review else approved_by or "").strip()
    if not reviewer:
        raise HTTPException(422, "Reviewer name required")
    with meeting_db(get_settings(), write=True) as db:
        if current_proposal(db, proposal_id)["status"] != "draft":
            raise HTTPException(409, "Only a draft can be approved")
        db.execute("""UPDATE proposals SET status='approved',approved_by=?,approved_at=CURRENT_TIMESTAMP,
                   updated_at=CURRENT_TIMESTAMP WHERE id=?""", (reviewer, proposal_id))
        return serialize(require_row(db, "proposals", proposal_id))


@router.post("/proposals/{proposal_id}/reject")
async def reject_proposal(proposal_id: str, request: Request, rejected_by: str = Query(min_length=1, max_length=100),
                          reason: str = Query(min_length=1, max_length=500),
                          x_mi_review_token: str | None = Header(None)):
    human(request, x_mi_review_token)
    if not rejected_by.strip() or not reason.strip():
        raise HTTPException(422, "Reviewer and reason required")
    with meeting_db(get_settings(), write=True) as db:
        if current_proposal(db, proposal_id)["status"] != "draft":
            raise HTTPException(409, "Only a draft can be rejected")
        db.execute("""UPDATE proposals SET status='rejected',rejected_by=?,rejection_reason=?,
                   updated_at=CURRENT_TIMESTAMP WHERE id=?""", (rejected_by.strip(), reason.strip(), proposal_id))
        return serialize(require_row(db, "proposals", proposal_id))


@router.post("/proposals/{proposal_id}/deliver")
async def simulate_delivery(proposal_id: str, request: Request, x_mi_review_token: str | None = Header(None)):
    human(request, x_mi_review_token)
    with meeting_db(get_settings(), write=True) as db:
        proposal = require_row(db, "proposals", proposal_id)
        existing = db.execute("SELECT * FROM proposal_deliveries WHERE proposal_id=?", (proposal_id,)).fetchone()
        if existing:
            return {**dict(existing), "simulated": True}
        if (current_proposal(db, proposal_id)["status"] != "approved"
                or not proposal["approved_by"] or not proposal["approved_at"]):
            raise HTTPException(409, "Human approval is required before simulated delivery")
        db.execute("INSERT INTO proposal_deliveries (proposal_id,simulated) VALUES (?,1)", (proposal_id,))
        db.execute("UPDATE proposals SET status='delivered',updated_at=CURRENT_TIMESTAMP WHERE id=?", (proposal_id,))
        delivery = db.execute("SELECT * FROM proposal_deliveries WHERE proposal_id=?", (proposal_id,)).fetchone()
        return {**dict(delivery), "simulated": True}


@router.get("/projects/{project_id}/scope/diff")
async def get_scope_diff(project_id: str, baseline_version: int = Query(ge=1), compare_version: int = Query(ge=1)):
    with meeting_db(get_settings()) as db:
        diff = compare_scope(snapshot(db, project_id, baseline_version)["items"],
                             snapshot(db, project_id, compare_version)["items"])
        return {"project_id": project_id, "baseline_version": baseline_version, "compare_version": compare_version,
                **diff, "summary": {key + "_count": len(value) for key, value in diff.items()}}
