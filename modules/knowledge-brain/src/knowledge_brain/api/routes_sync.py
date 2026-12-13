"""Incremental synchronization API routes."""
import logging
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["sync"])


class SyncStatusResponse(BaseModel):
    last_sync: Optional[str] = None
    sources_checked: int = 0
    new_documents: int = 0
    updated_documents: int = 0
    removed_documents: int = 0
    errors: list[str] = []


@router.get("/sync/status", response_model=SyncStatusResponse)
async def get_sync_status():
    """Get last sync status."""
    settings = get_settings()

    with get_db(settings.knowledge_brain_db_path) as conn:
        row = conn.execute("""
            SELECT * FROM sync_checkpoints ORDER BY last_sync DESC LIMIT 1
        """).fetchone()

    if not row:
        return SyncStatusResponse()

    return SyncStatusResponse(
        last_sync=row["last_sync"],
        sources_checked=0,  # Would be tracked in a real implementation
        new_documents=0,
        updated_documents=0,
        removed_documents=0,
        errors=[],
    )


@router.post("/sync/trigger")
async def trigger_sync(source_type: Optional[str] = None):
    """Trigger incremental synchronization."""
    settings = get_settings()

    # TODO: Implement actual sync logic
    # This would:
    # 1. Check each source for changes (using Last-Modified, ETag, content hash)
    # 2. Detect new, updated, and removed documents
    # 3. Process changes through ingestion pipeline
    # 4. Update sync_checkpoints table

    return {
        "status": "started",
        "message": "Sync triggered (not yet implemented)",
        "source_type": source_type,
    }


@router.get("/sync/checkpoints")
async def list_checkpoints():
    """List all sync checkpoints."""
    settings = get_settings()

    with get_db(settings.knowledge_brain_db_path) as conn:
        rows = conn.execute("SELECT * FROM sync_checkpoints ORDER BY last_sync DESC").fetchall()

    return [
        {
            "source_type": row["source_type"],
            "source_id": row["source_id"],
            "last_modified": row["last_modified"],
            "etag": row["etag"],
            "content_hash": row["content_hash"],
            "last_sync": row["last_sync"],
        }
        for row in rows
    ]