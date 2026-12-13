"""Requirement snapshots and version history."""
import json
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ai_assistant_shared.config import get_settings
from meeting_intelligence.agents import blocked
from meeting_intelligence.workflow import meeting_db, require_row

router = APIRouter(tags=["requirements"])


class RequirementCreate(BaseModel):
    meeting_id: str
    requirement: str = Field(min_length=10, max_length=5000)
    category: Literal["functional", "non_functional", "constraint", "assumption"]
    priority: Literal["must", "should", "could", "won't"]
    source_quotes: list[dict] = Field(default_factory=list, max_length=16)


def serialize(row):
    details = json.loads(row["metadata"] or "{}")
    return {**dict(row), "source_quotes": json.loads(row["source_quotes"] or "[]"),
            "verified": bool(row["verified"]), "metadata": details, "questions": details.get("questions", [])}


@router.get("/meetings/{meeting_id}/requirements")
async def list_requirements(meeting_id: str, version: int | None = Query(None, ge=1)):
    with meeting_db(get_settings()) as db:
        require_row(db, "meetings", meeting_id)
        rows = db.execute("""SELECT * FROM requirements WHERE meeting_id=? AND version=COALESCE(
                          ?, (SELECT MAX(version) FROM requirements WHERE meeting_id=?)) ORDER BY rowid""",
                          (meeting_id, version, meeting_id))
        return [serialize(row) for row in rows]


@router.post("/requirements", status_code=201)
async def create_requirement(payload: RequirementCreate):
    if blocked(payload.requirement) or payload.source_quotes:
        raise HTTPException(422, "Manual requirements cannot claim transcript evidence")
    with meeting_db(get_settings(), write=True) as db:
        meeting = require_row(db, "meetings", payload.meeting_id)
        if meeting["status"] not in ("new", "draft"):
            raise HTTPException(409, "Use a follow-up transcript to change processed scope")
        current = db.execute("SELECT COALESCE(MAX(version),0) FROM requirements WHERE meeting_id=?",
                             (payload.meeting_id,)).fetchone()[0]
        rows = db.execute("SELECT * FROM requirements WHERE meeting_id=? AND version=?", (payload.meeting_id, current))
        existing = list(rows)
        if any(row["requirement"] == payload.requirement for row in existing):
            raise HTTPException(409, "Requirement already exists")
        sql = """INSERT INTO requirements (id,meeting_id,version,parent_id,requirement,category,priority,
                source_quotes,scope_key,metadata) VALUES (?,?,?,?,?,?,?,?,?,?)"""
        for row in existing:
            db.execute(sql, (str(uuid4()), payload.meeting_id, current + 1, row["id"], row["requirement"],
                            row["category"], row["priority"], row["source_quotes"], row["scope_key"], row["metadata"]))
        identifier = str(uuid4())
        db.execute(sql, (identifier, payload.meeting_id, current + 1, None, payload.requirement,
                        payload.category, payload.priority, "[]", "manual-" + identifier, "{}"))
        return serialize(require_row(db, "requirements", identifier))


@router.get("/requirements/{requirement_id}")
async def get_requirement(requirement_id: str):
    with meeting_db(get_settings()) as db:
        return serialize(require_row(db, "requirements", requirement_id))


@router.get("/requirements/{requirement_id}/versions")
async def get_requirement_versions(requirement_id: str):
    with meeting_db(get_settings()) as db:
        root = require_row(db, "requirements", requirement_id)
        meeting = require_row(db, "meetings", root["meeting_id"])
        return [serialize(row) for row in db.execute("""SELECT r.* FROM requirements r
            JOIN meetings m ON m.id=r.meeting_id WHERE COALESCE(m.project_id,m.id)=?
            AND COALESCE(r.scope_key,r.requirement)=? ORDER BY r.rowid""",
            (meeting["project_id"] or meeting["id"], root["scope_key"] or root["requirement"]))]
