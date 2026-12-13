"""Inspect or validate a requirement with the shared capability agent."""
import json

import httpx
from fastapi import APIRouter, HTTPException, Request

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.model_policy import ModelLimitError
from meeting_intelligence.agents import AgentTools
from meeting_intelligence.workflow import insert_verification, meeting_db, require_row

router = APIRouter(tags=["verification"])


def serialize(row):
    return {**dict(row), "evidence": json.loads(row["evidence"] or "[]"),
            "effort_estimate": json.loads(row["effort_estimate"]) if row["effort_estimate"] else None}


def latest(db, requirement_id):
    return db.execute("SELECT * FROM capability_verifications WHERE requirement_id=? ORDER BY rowid DESC LIMIT 1",
                      (requirement_id,)).fetchone()


@router.post("/requirements/{requirement_id}/verify")
async def verify_capability(requirement_id: str, request: Request):
    workflow = request.app.state.workflow
    settings = workflow.settings
    with meeting_db(settings) as db:
        req = require_row(db, "requirements", requirement_id)
        result = latest(db, requirement_id)
        if result and req["metadata"] != "{}":
            return serialize(result)
    data = json.loads(req["metadata"])
    query = data.get("capability_query", req["requirement"][:180]) if req["category"] == "functional" else ""
    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{settings.knowledge_brain_port}",
                                 timeout=20, trust_env=False, transport=workflow.transport) as client:
        try:
            result = await AgentTools(settings, workflow.registry, client).capability(
                req["meeting_id"], req["requirement"], query)
        except (httpx.HTTPError, ModelLimitError, KeyError, TimeoutError):
            raise HTTPException(503, "Capability validation is temporarily unavailable") from None
    with meeting_db(settings, write=True) as db:
        insert_verification(db, requirement_id, req["requirement"], result)
        db.execute("UPDATE requirements SET verified=?,verification_notes=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                   (result["status"] == "supported", result["note"], requirement_id))
        return serialize(latest(db, requirement_id))


@router.get("/requirements/{requirement_id}/verifications")
async def list_verifications(requirement_id: str):
    with meeting_db(get_settings()) as db:
        require_row(db, "requirements", requirement_id)
        return [serialize(row) for row in db.execute(
            "SELECT * FROM capability_verifications WHERE requirement_id=? ORDER BY rowid", (requirement_id,))]
