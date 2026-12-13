"""Ingestion API routes."""
import asyncio
import hashlib
import json
import logging
from dataclasses import asdict
from zipfile import BadZipFile
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field, HttpUrl

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db

from knowledge_brain.ingestion.crawler import ContentExtractor, CrawlConfig
from knowledge_brain.ingestion.crawl_jobs import SITEMAP, CrawlBusy, execute_job, queue_job, website_config
from knowledge_brain.ingestion.documents import MAX_FILE_BYTES, SUPPORTED_FILES, index_document, parse_file
from knowledge_brain.ingestion.public_http import FetchError, public_fetch

logger = logging.getLogger(__name__)

router = APIRouter(tags=["ingest"])


class IngestResponse(BaseModel):
    job_id: str
    document_id: str
    status: str


class IngestUrlRequest(BaseModel):
    url: HttpUrl
    source_type: str = "web"
    source_id: Optional[str] = None
    metadata: Optional[dict] = None


class IngestJobStatus(BaseModel):
    job_id: str
    document_id: str
    stage: str
    status: str
    progress: int
    error_message: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None


class SitemapCrawlRequest(BaseModel):
    sitemap_url: HttpUrl
    max_articles: Optional[int] = Field(default=None, ge=1)
    max_concurrent: int = 3
    crawl_delay: float = 2.0
    request_timeout: float = Field(default=25.0, gt=0, le=45)
    max_retries: int = Field(default=2, ge=0, le=3)
    user_agent: str = "AI-Business-Assistant-Crawler/1.0"
    respect_robots_txt: bool = True
    allowed_domains: Optional[list[str]] = None


class CrawlResultResponse(BaseModel):
    total_discovered: int
    total_processed: int
    total_new: int
    total_updated: int
    total_skipped: int
    total_failed: int
    errors: list[dict]
    duration_seconds: float


def _website(request: SitemapCrawlRequest):
    if str(request.sitemap_url) != SITEMAP or not request.respect_robots_txt:
        raise HTTPException(422, "Use the configured public sitemap with robots.txt enabled")
    return website_config(max_articles=request.max_articles, crawl_delay=request.crawl_delay,
                          max_retries=request.max_retries, request_timeout=request.request_timeout)


@router.post("/ingest", response_model=IngestResponse)
async def ingest_file(file: UploadFile = File(...), source_type: str = Form(...),
                      source_id: str | None = Form(None), metadata: str = Form("{}")):
    filename = Path((file.filename or "Upload").replace(chr(92), "/")).name
    normalized_filename = filename.casefold().replace(" ", "").replace("_", "")
    # Keep the private filename out of source while retaining the upload exclusion.
    if hashlib.sha256(normalized_filename.encode("utf-8", "surrogatepass")).hexdigest() == (
        "3808c996c4847983d80c2242a118b1fe6e1ac04559a217f0bb4e8cbfb10b343b"
    ):
        raise HTTPException(403, "The confidential assignment file is excluded")
    if source_type not in SUPPORTED_FILES:
        raise HTTPException(415, "Unsupported file type")
    try:
        payload = await file.read(MAX_FILE_BYTES + 1)
    finally:
        await file.close()
    if len(payload) > MAX_FILE_BYTES:
        raise HTTPException(413, "File exceeds the 12 MiB ingest limit")
    try:
        fields = json.loads(metadata)
        if not isinstance(fields, dict):
            raise ValueError
        sections = await asyncio.to_thread(parse_file, payload, source_type)
        job, document = await asyncio.to_thread(index_document, source_type, filename, sections, source_id=source_id,
                                                metadata={**fields, "original_filename": filename})
    except (ValueError, RuntimeError, OSError, BadZipFile):
        raise HTTPException(422, "Unable to read or index a supported document") from None
    return IngestResponse(job_id=job, document_id=document, status="completed")


@router.post("/ingest/url", response_model=IngestResponse)
async def ingest_url(request: IngestUrlRequest):
    url = str(request.url)
    try:
        reply = await public_fetch(url, max_bytes=3 * 1024 * 1024)
    except FetchError as exc:
        raise HTTPException(422, str(exc)) from None
    mime = reply.headers.get("content-type", "").split(";", 1)[0].lower()
    final_url = str(reply.request.url)
    article = None
    if mime in {"text/html", "application/xhtml+xml"}:
        article = ContentExtractor(CrawlConfig(base_url=final_url, sitemap_url=final_url)).extract(reply.text, final_url)
        sections, title = [(article.content, "Web article")], article.title
    elif mime in {"text/plain", "text/markdown"}:
        sections, title = [(reply.text, "Web page")], final_url
    else:
        raise HTTPException(415, "URL ingestion accepts public HTML and text")
    try:
        job, doc = await asyncio.to_thread(
            index_document, "url", title, sections, source_uri=final_url, source_id=request.source_id,
            metadata=request.metadata, article=article, supersede=True,
        )
    except ValueError:
        raise HTTPException(422, "The page contained no indexable text") from None
    return IngestResponse(job_id=job, document_id=doc, status="completed")


@router.get("/documents/{document_id}/source", response_class=PlainTextResponse)
def document_source(document_id: str):
    with get_db(get_settings().knowledge_brain_db_path) as conn:
        rows = conn.execute("""
            SELECT c.content FROM chunks c JOIN documents d ON d.id=c.document_id
            WHERE d.id=? AND d.status='completed' ORDER BY c.chunk_index
        """, (document_id,)).fetchall()
    if not rows:
        raise HTTPException(404, "Document not found")
    return "\n\n".join(row["content"] for row in rows)


async def _background(config, ident):
    try:
        await execute_job(config, "full", ident)
    except CrawlBusy:
        pass
    except Exception:
        logger.exception("Background crawl failed")


@router.post("/ingest/sitemap", status_code=202)
async def ingest_sitemap(request: SitemapCrawlRequest, background_tasks: BackgroundTasks):
    config = _website(request)
    ident = queue_job(get_settings().knowledge_brain_db_path, "full")
    background_tasks.add_task(_background, config, ident)
    return {"job_id": ident, "status": "queued"}


@router.get("/crawl/jobs/{job_id}")
def crawl_job(job_id: str):
    with get_db(get_settings().knowledge_brain_db_path) as conn:
        row = conn.execute("SELECT * FROM crawl_runs WHERE id=?", (job_id,)).fetchone()
    if not row:
        raise HTTPException(404, "Crawl job not found")
    return dict(row, counters=json.loads(row["counters"]))


@router.post("/crawl/run", response_model=CrawlResultResponse)
async def run_crawl(request: SitemapCrawlRequest):
    try:
        result = await execute_job(_website(request), "full")
    except CrawlBusy as exc:
        raise HTTPException(409, str(exc)) from None
    return asdict(result)


@router.post("/sync/incremental", response_model=CrawlResultResponse)
async def run_incremental_sync(request: SitemapCrawlRequest):
    try:
        result = await execute_job(_website(request), "sync")
    except CrawlBusy as exc:
        raise HTTPException(409, str(exc)) from None
    return asdict(result)


@router.get("/ingest/{job_id}", response_model=IngestJobStatus)
async def get_ingest_status(job_id: str):
    """Get ingestion job status."""
    settings = get_settings()

    with get_db(settings.knowledge_brain_db_path) as conn:
        row = conn.execute(
            "SELECT * FROM ingestion_jobs WHERE id = ?", (job_id,)
        ).fetchone()

    if not row:
        raise HTTPException(status_code=404, detail="Job not found")

    return IngestJobStatus(
        job_id=row["id"],
        document_id=row["document_id"],
        stage=row["stage"],
        status=row["status"],
        progress=row["progress"],
        error_message=row["error_message"],
        created_at=row["created_at"],
        completed_at=row["completed_at"],
    )