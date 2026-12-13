"""Meeting intake and resumable workflow endpoints."""
import json
from time import time
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, Query, Request, UploadFile
from pydantic import TypeAdapter, ValidationError

from ai_assistant_shared.config import get_settings
from meeting_intelligence.workflow import latest_scope, meeting_db, meeting_scope, require_row

router = APIRouter(tags=["meetings"])
MAX_BYTES = 240_000
participants_type = TypeAdapter(list[str])


def serialize(row):
    return {"id": row["id"], "title": row["title"], "transcript_uri": row["transcript_uri"],
            "participants": json.loads(row["participants"] or "[]"), "duration_seconds": row["duration_seconds"],
            "source_kind": row["source_kind"], "project_id": row["project_id"] or row["id"],
            "baseline_version": row["baseline_version"], "status": row["status"], "created_at": row["created_at"],
            "updated_at": row["updated_at"]}


@router.post("/meetings", status_code=201)
async def create_meeting(
    title: str = Form(min_length=1, max_length=200),
    transcript: list[UploadFile] | None = File(None),
    transcript_uri: str | None = Form(None, max_length=500),
    participants: str = Form("[]", max_length=4000),
    duration_seconds: int | None = Form(None, ge=0),
    source_kind: Literal["recorded", "synthetic", "unlabeled"] = Form("unlabeled"),
    follow_up_to: str | None = Form(None, max_length=36),
):
    """Accept repeated UTF-8 transcript parts in conversation order."""
    try:
        people = participants_type.validate_json(participants)
    except ValidationError:
        raise HTTPException(422, "Participants must be a JSON list of names") from None
    if not title.strip() or len(transcript or []) > 16:
        raise HTTPException(422, "Provide a meeting title and at most sixteen transcript parts")
    remaining = MAX_BYTES
    texts = []
    for upload in transcript or []:
        content = await upload.read(remaining + 1)
        remaining -= len(content)
        if remaining < 0:
            raise HTTPException(413, "Combined transcripts exceed 240 KB")
        try:
            text = content.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            raise HTTPException(422, "Upload UTF-8 text transcripts") from None
        if not text.strip() or "\0" in text:
            raise HTTPException(422, "Transcript parts must contain text")
        texts.append(text)

    identifier = str(uuid4())
    with meeting_db(get_settings(), write=True) as db:
        project_id, baseline_version = identifier, None
        if follow_up_to:
            parent = require_row(db, "meetings", follow_up_to)
            project_id = parent["project_id"] or parent["id"]
            scope, _ = meeting_scope(db, follow_up_to)
            latest = latest_scope(db, project_id)
            if latest["version"] != scope["version"]:
                raise HTTPException(409, "Select the most recent processed meeting as the baseline")
            baseline_version = scope["version"]
        db.execute("""INSERT INTO meetings (id,title,transcript_uri,participants,duration_seconds,status,
                   project_id,baseline_version,source_kind) VALUES (?,?,?,?,?,'new',?,?,?)""",
                   (identifier, title.strip(), transcript_uri, json.dumps(people), duration_seconds,
                    project_id, baseline_version, source_kind))
        db.executemany("INSERT INTO meeting_transcripts VALUES (?,?,?)",
                       ((identifier, index, text) for index, text in enumerate(texts)))
        return serialize(require_row(db, "meetings", identifier))


@router.get("/meetings")
async def list_meetings(limit: int = Query(50, ge=1, le=100), offset: int = Query(0, ge=0)):
    with meeting_db(get_settings()) as db:
        return [serialize(row) for row in db.execute(
            "SELECT * FROM meetings ORDER BY created_at DESC,rowid DESC LIMIT ? OFFSET ?", (limit, offset))]


@router.get("/meetings/{meeting_id}")
async def get_meeting(meeting_id: str):
    with meeting_db(get_settings()) as db:
        return serialize(require_row(db, "meetings", meeting_id))


@router.post("/meetings/{meeting_id}/process", status_code=202)
async def process_meeting(meeting_id: str, request: Request, background: BackgroundTasks):
    workflow = request.app.state.workflow
    job, token = workflow.claim(meeting_id)
    if token:
        background.add_task(workflow.run, meeting_id, job["id"], token)
    return {"job_id": job["id"], "meeting_id": meeting_id, "status": job["status"], "stage": job["stage"]}


@router.get("/meetings/{meeting_id}/job")
async def meeting_job(meeting_id: str):
    with meeting_db(get_settings()) as db:
        require_row(db, "meetings", meeting_id)
        row = db.execute("""SELECT id,status,stage,error,updated_at,lease_until,
            (SELECT COUNT(*) FROM meeting_checkpoints WHERE job_id=meeting_jobs.id AND step LIKE 'chunk:%') AS chunks
            FROM meeting_jobs WHERE meeting_id=?""", (meeting_id,)).fetchone()
        if not row:
            return {"status": "new", "chunks": 0}
        job = dict(row)
        lease_until = job.pop("lease_until")
        if job["status"] == "running" and lease_until is not None and lease_until <= time():
            job.update(status="paused", error="Job lease expired. Resume to use the saved progress.")
        return job


@router.get("/meetings/{meeting_id}/scope")
async def get_scope(meeting_id: str):
    with meeting_db(get_settings()) as db:
        row, data = meeting_scope(db, meeting_id)
        return {"project_id": row["project_id"], "scope_version": row["version"],
                "baseline_version": row["baseline_version"], **data}


@router.get("/meetings/{meeting_id}/metrics")
async def metrics(meeting_id: str):
    with meeting_db(get_settings()) as db:
        require_row(db, "meetings", meeting_id)
        operations = db.execute("""SELECT operation,prompt_version,provider,model,outcome,COUNT(*) AS samples,
            AVG(latency_ms) AS mean_latency_ms, MAX(latency_ms) AS max_latency_ms, SUM(input_tokens) AS input_tokens,
            SUM(output_tokens) AS output_tokens,SUM(estimated_usd) AS estimated_usd,SUM(cached) AS cache_hits
            FROM meeting_metrics WHERE meeting_id=? GROUP BY operation,prompt_version,provider,model,outcome""",
            (meeting_id,)).fetchall()
        quality = db.execute("""SELECT COUNT(*) AS requirements,SUM(verified) AS supported
            FROM requirements WHERE meeting_id=? AND version=(SELECT MAX(version) FROM requirements WHERE meeting_id=?)""",
            (meeting_id, meeting_id)).fetchone()
        states = db.execute("SELECT status,COUNT(*) AS count FROM proposals WHERE meeting_id=? GROUP BY status",
                            (meeting_id,)).fetchall()
        return {"operations": [dict(row) for row in operations], "quality": dict(quality),
                "proposal_states": [dict(row) for row in states]}


@router.get("/summary")
async def summary(request: Request):
    with meeting_db(get_settings()) as db:
        counts = db.execute("""SELECT
            (SELECT COUNT(*) FROM meetings) AS meetings,
            (SELECT COUNT(*) FROM proposals p JOIN meetings m ON p.meeting_id=m.id
              JOIN scope_versions sv ON sv.meeting_id=m.id AND p.scope_version=sv.version
              WHERE p.status='draft' AND NOT EXISTS (SELECT 1 FROM scope_versions newer
                WHERE newer.project_id=sv.project_id AND newer.version>sv.version)) AS pending_approvals,
            (SELECT COUNT(*) FROM proposal_deliveries) AS simulated_proposals,
            (SELECT COALESCE(SUM(input_tokens+output_tokens),0) FROM meeting_metrics) AS model_tokens,
            (SELECT SUM(estimated_usd) FROM meeting_metrics) AS estimated_model_usd""").fetchone()
        operations = db.execute("""SELECT operation,provider,model,outcome,COUNT(*) AS samples,
            AVG(latency_ms) AS mean_latency_ms,SUM(input_tokens) AS input_tokens,SUM(output_tokens) AS output_tokens,
            SUM(estimated_usd) AS estimated_usd FROM meeting_metrics GROUP BY operation,provider,model,outcome""").fetchall()
        registry = request.app.state.workflow.registry
        return {**dict(counts), "operations": [dict(row) for row in operations],
                "usage": registry.status() if callable(getattr(type(registry), "status", None)) else {}}