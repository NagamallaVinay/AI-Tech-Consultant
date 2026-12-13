"""Tracked on-demand synchronization and scheduler status."""
import json

from fastapi import APIRouter, BackgroundTasks, HTTPException

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db
from ..ingestion.crawl_jobs import CrawlBusy, execute_job, next_sync_delay, queue_job, website_config

router = APIRouter(tags=["sync"])


@router.get("/sync/status")
def get_sync_status():
    path = get_settings().knowledge_brain_db_path
    with get_db(path) as conn:
        latest = conn.execute("SELECT * FROM crawl_runs ORDER BY rowid DESC LIMIT 1").fetchone()
        synced = conn.execute("SELECT last_sync FROM sync_checkpoints WHERE source_type='web'").fetchone()
        checkpoint = conn.execute("SELECT checkpoint_data,updated_at FROM crawl_checkpoints ORDER BY updated_at DESC LIMIT 1").fetchone()
    counts = None
    if checkpoint:
        saved = json.loads(checkpoint["checkpoint_data"])
        counts = {"discovered": len(saved["discovered_urls"]), "processed": len(saved["processed_urls"]),
                  "failed": len(saved["failed_urls"]), "updated_at": checkpoint["updated_at"]}
    return {"last_sync": synced["last_sync"] if synced else None,
            "next_sync_in_seconds": round(next_sync_delay(path)), "checkpoint": counts,
            "latest_run": dict(latest, counters=json.loads(latest["counters"])) if latest else None}


async def _sync(ident):
    try:
        await execute_job(website_config(), "sync", ident)
    except CrawlBusy:
        pass
    except Exception:
        # execute_job persists the sanitized error for polling.
        pass


@router.post("/sync/trigger", status_code=202)
async def trigger_sync(background_tasks: BackgroundTasks, source_type: str = "web"):
    if source_type != "web":
        raise HTTPException(422, "Only the configured web source supports scheduled sync")
    ident = queue_job(get_settings().knowledge_brain_db_path, "sync")
    background_tasks.add_task(_sync, ident)
    return {"job_id": ident, "status": "queued"}


@router.get("/sync/checkpoints")
def list_checkpoints():
    with get_db(get_settings().knowledge_brain_db_path) as conn:
        return [dict(row) for row in conn.execute("SELECT * FROM sync_checkpoints ORDER BY last_sync DESC")]
