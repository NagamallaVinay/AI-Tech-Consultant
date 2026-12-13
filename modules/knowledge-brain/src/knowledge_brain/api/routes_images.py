"""Expose image processing state without pretending queued work was described."""
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Query, Request
from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db
from ..ingestion.crawl_jobs import CrawlBusy
from ..ingestion.vision_queue import process_images

router = APIRouter(tags=["images"])


@router.get("/images/status")
def image_status():
    with get_db(get_settings().knowledge_brain_db_path) as conn:
        return {row["status"]: row["count"] for row in conn.execute("""
            SELECT a.status,COUNT(*) as count FROM article_images a JOIN documents d ON d.id=a.document_id
            WHERE d.status='completed' GROUP BY a.status
        """)}


@router.get("/documents/{document_id}/images")
def document_images(document_id: str):
    with get_db(get_settings().knowledge_brain_db_path) as conn:
        rows = conn.execute("""
            SELECT a.* FROM article_images a JOIN documents d ON d.id=a.document_id
            WHERE a.document_id=? AND d.status='completed' ORDER BY a.rowid
        """, (document_id,)).fetchall()
    return [dict(row, url=urlsplit(row["url"])._replace(query="", fragment="").geturl()) for row in rows]



@router.post("/images/process")
async def describe_images(request: Request, document_id: str | None = None, limit: int = Query(default=12, ge=1, le=30)):
    try:
        return await process_images(request.app.state.model_registry, limit=limit, document_id=document_id)
    except CrawlBusy as exc:
        raise HTTPException(409, str(exc)) from None
    except KeyError:
        raise HTTPException(503, "Gemini vision is not configured") from None
