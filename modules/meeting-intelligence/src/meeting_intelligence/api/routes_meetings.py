"""Meetings API routes."""
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["meetings"])


class MeetingCreate(BaseModel):
    title: str
    transcript_uri: Optional[str] = None
    participants: Optional[list[str]] = None
    duration_seconds: Optional[int] = None


class MeetingResponse(BaseModel):
    id: str
    title: str
    transcript_uri: Optional[str] = None
    participants: list[str]
    duration_seconds: Optional[int] = None
    status: str
    created_at: str
    updated_at: str


@router.post("/meetings", response_model=MeetingResponse)
async def create_meeting(
    title: str = Form(...),
    transcript: Optional[UploadFile] = File(None),
    transcript_uri: Optional[str] = Form(None),
    participants: Optional[str] = Form("[]"),
    duration_seconds: Optional[int] = Form(None),
):
    """Create a new meeting with optional transcript upload."""
    settings = get_settings()

    meeting_id = str(uuid.uuid4())
    participant_list = json.loads(participants) if participants else []

    transcript_text = ""
    if transcript:
        content = await transcript.read()
        transcript_text = content.decode("utf-8")
    elif transcript_uri:
        # In production, fetch from URI
        pass

    with get_db(settings.meeting_intelligence_db_path) as conn:
        conn.execute("""
            INSERT INTO meetings (id, title, transcript_uri, transcript_text, participants, duration_seconds, status)
            VALUES (?, ?, ?, ?, ?, ?, 'new')
        """, (meeting_id, title, transcript_uri, transcript_text, json.dumps(participant_list), duration_seconds))

    return MeetingResponse(
        id=meeting_id,
        title=title,
        transcript_uri=transcript_uri,
        participants=participant_list,
        duration_seconds=duration_seconds,
        status="new",
        created_at="",
        updated_at="",
    )


@router.get("/meetings", response_model=list[MeetingResponse])
async def list_meetings(limit: int = 50, offset: int = 0):
    """List all meetings."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        rows = conn.execute("""
            SELECT * FROM meetings ORDER BY created_at DESC LIMIT ? OFFSET ?
        """, (limit, offset)).fetchall()

    return [
        MeetingResponse(
            id=row["id"],
            title=row["title"],
            transcript_uri=row["transcript_uri"],
            participants=json.loads(row["participants"] or "[]"),
            duration_seconds=row["duration_seconds"],
            status=row["status"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
        )
        for row in rows
    ]


@router.get("/meetings/{meeting_id}", response_model=MeetingResponse)
async def get_meeting(meeting_id: str):
    """Get meeting details."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        row = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Meeting not found")

    return MeetingResponse(
        id=row["id"],
        title=row["title"],
        transcript_uri=row["transcript_uri"],
        participants=json.loads(row["participants"] or "[]"),
        duration_seconds=row["duration_seconds"],
        status=row["status"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
    )


@router.post("/meetings/{meeting_id}/process")
async def process_meeting(meeting_id: str):
    """Start the full meeting intelligence pipeline."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        row = conn.execute("SELECT * FROM meetings WHERE id = ?", (meeting_id,)).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Meeting not found")

    # Update status
    with get_db(settings.meeting_intelligence_db_path) as conn:
        conn.execute("UPDATE meetings SET status = 'processing' WHERE id = ?", (meeting_id,))

    # TODO: Trigger async pipeline (extractor -> clarifier -> verifier -> estimator -> proposer)
    # For now, return job ID

    job_id = str(uuid.uuid4())

    return {
        "job_id": job_id,
        "meeting_id": meeting_id,
        "status": "started",
        "message": "Meeting processing pipeline started (not fully implemented)",
    }