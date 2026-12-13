"""Inspect meeting task estimates and deterministic prices."""
import json

from fastapi import APIRouter

from ai_assistant_shared.config import get_settings
from meeting_intelligence.agents import EstimationAgent
from meeting_intelligence.workflow import insert_task, meeting_db, require_row

router = APIRouter(tags=["estimation"])


def serialize(row):
    return {**dict(row), "dependencies": json.loads(row["dependencies"] or "[]")}


def tasks_for(db, requirement_id):
    return [serialize(row) for row in db.execute(
        "SELECT * FROM task_estimates WHERE requirement_id=? ORDER BY rowid", (requirement_id,))]


def meeting_tasks(db, meeting_id):
    return [serialize(row) for row in db.execute("""SELECT t.* FROM task_estimates t JOIN requirements r
        ON t.requirement_id=r.id WHERE r.meeting_id=? AND r.version=(SELECT MAX(version)
        FROM requirements WHERE meeting_id=?) ORDER BY t.rowid""", (meeting_id, meeting_id))]


@router.post("/requirements/{requirement_id}/estimate")
async def estimate_requirement(requirement_id: str):
    settings = get_settings()
    with meeting_db(settings, write=True) as db:
        req = require_row(db, "requirements", requirement_id)
        existing = tasks_for(db, requirement_id)
        if existing or json.loads(req["metadata"] or "{}").get("verification"):
            return existing
        item = {"key": req["scope_key"] or requirement_id, "requirement": req["requirement"],
                "category": req["category"], "priority": req["priority"], "complexity": "unknown"}
        for task in EstimationAgent(settings).run(item, "supported" if req["verified"] else "unknown"):
            insert_task(db, requirement_id, task)
        return tasks_for(db, requirement_id)


@router.get("/meetings/{meeting_id}/estimates")
async def list_estimates(meeting_id: str):
    with meeting_db(get_settings()) as db:
        require_row(db, "meetings", meeting_id)
        return meeting_tasks(db, meeting_id)


@router.get("/meetings/{meeting_id}/cost-summary")
async def cost_summary(meeting_id: str):
    settings = get_settings()
    with meeting_db(settings) as db:
        require_row(db, "meetings", meeting_id)
        saved = db.execute("SELECT requirements_snapshot FROM scope_versions WHERE meeting_id=?", (meeting_id,)).fetchone()
        cost = json.loads(saved[0])["price"] if saved else EstimationAgent(settings).price(meeting_tasks(db, meeting_id))
        return {"meeting_id": meeting_id, **cost}
