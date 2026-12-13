"""Ingestion API routes."""
import hashlib
import json
import logging
import uuid
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, BackgroundTasks, File, Form, HTTPException, UploadFile
from pydantic import BaseModel, HttpUrl

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db

from knowledge_brain.ingestion.crawler import CrawlConfig, run_sitemap_crawl, run_incremental_sync as crawler_run_incremental_sync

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
    max_articles: Optional[int] = None
    max_concurrent: int = 3
    crawl_delay: float = 2.0
    request_timeout: float = 30.0
    max_retries: int = 3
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


class SyncResultResponse(BaseModel):
    total_discovered: int
    total_processed: int
    total_new: int
    total_updated: int
    total_skipped: int
    total_failed: int
    errors: list[dict]
    duration_seconds: float


@router.post("/ingest", response_model=IngestResponse)
async def ingest_file(
    file: UploadFile = File(...),
    source_type: str = Form(...),
    source_id: Optional[str] = Form(None),
    metadata: Optional[str] = Form("{}"),
):
    """Upload a file for ingestion."""
    settings = get_settings()

    # Validate source_type
    allowed_types = {"pdf", "docx", "txt", "md", "html", "eml", "meeting_transcript"}
    if source_type not in allowed_types:
        raise HTTPException(status_code=400, detail=f"Invalid source_type. Allowed: {allowed_types}")

    # Read file content
    content = await file.read()
    if len(content) > 50 * 1024 * 1024:  # 50MB limit
        raise HTTPException(status_code=413, detail="File too large (max 50MB)")

    # Compute content hash for deduplication
    content_hash = hashlib.sha256(content).hexdigest()

    # Check for existing document
    with get_db(settings.knowledge_brain_db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM documents WHERE content_hash = ?", (content_hash,)
        ).fetchone()
        if existing:
            return IngestResponse(
                job_id=str(uuid.uuid4()),
                document_id=existing["id"],
                status="completed",
            )

    # Create document record
    document_id = str(uuid.uuid4())
    job_id = str(uuid.uuid4())

    # Parse metadata
    try:
        meta = json.loads(metadata) if metadata else {}
    except json.JSONDecodeError:
        meta = {}

    meta["original_filename"] = file.filename
    meta["content_type"] = file.content_type

    with get_db(settings.knowledge_brain_db_path) as conn:
        conn.execute("""
            INSERT INTO documents (id, source_type, source_id, source_uri, title, metadata, content_hash, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
        """, (
            document_id,
            source_type,
            source_id,
            file.filename,
            file.filename,
            json.dumps(meta),
            content_hash,
        ))

        conn.execute("""
            INSERT INTO ingestion_jobs (id, document_id, stage, status, progress)
            VALUES (?, ?, 'parse', 'running', 0)
        """, (job_id, document_id))

    # TODO: Trigger async processing (for now, return immediately)
    # In production, this would be a background task

    return IngestResponse(job_id=job_id, document_id=document_id, status="pending")


@router.post("/ingest/url", response_model=IngestResponse)
async def ingest_url(request: IngestUrlRequest):
    """Ingest a URL."""
    settings = get_settings()

    document_id = str(uuid.uuid4())
    job_id = str(uuid.uuid4())

    meta = request.metadata or {}
    meta["source_url"] = str(request.url)

    with get_db(settings.knowledge_brain_db_path) as conn:
        conn.execute("""
            INSERT INTO documents (id, source_type, source_id, source_uri, title, metadata, content_hash, status)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
        """, (
            document_id,
            request.source_type,
            request.source_id,
            str(request.url),
            str(request.url),
            json.dumps(meta),
            "",  # Will be computed after fetch
        ))

        conn.execute("""
            INSERT INTO ingestion_jobs (id, document_id, stage, status, progress)
            VALUES (?, ?, 'fetch', 'running', 0)
        """, (job_id, document_id))

    return IngestResponse(job_id=job_id, document_id=document_id, status="pending")


@router.post("/ingest/sitemap", response_model=IngestResponse)
async def ingest_sitemap(request: SitemapCrawlRequest, background_tasks: BackgroundTasks):
    """Submit a sitemap for batch ingestion."""
    settings = get_settings()

    # Validate URL
    from urllib.parse import urlparse
    parsed = urlparse(str(request.sitemap_url))
    if not parsed.scheme or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid sitemap URL")

    job_id = str(uuid.uuid4())

    # Create crawl config
    config = CrawlConfig(
        base_url=f"{parsed.scheme}://{parsed.netloc}",
        sitemap_url=str(request.sitemap_url),
        source_type="web",
        max_concurrent=request.max_concurrent,
        crawl_delay=request.crawl_delay,
        request_timeout=request.request_timeout,
        max_retries=request.max_retries,
        max_articles=request.max_articles,
        user_agent=request.user_agent,
        respect_robots_txt=request.respect_robots_txt,
        allowed_domains=request.allowed_domains,
    )

    # Run crawl in background
    async def run_crawl():
        try:
            result = await run_sitemap_crawl(config, max_articles=request.max_articles)
            logger.info(f"Crawl completed: {result.total_new} new, {result.total_updated} updated, {result.total_failed} failed")
        except Exception as e:
            logger.error(f"Crawl failed: {e}")

    background_tasks.add_task(run_crawl)

    return IngestResponse(job_id=job_id, document_id=job_id, status="pending")


@router.post("/crawl/run", response_model=CrawlResultResponse)
async def run_crawl(request: SitemapCrawlRequest):
    """Run a sitemap crawl synchronously (for testing/pilot)."""
    from urllib.parse import urlparse
    parsed = urlparse(str(request.sitemap_url))
    if not parsed.scheme or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid sitemap URL")

    config = CrawlConfig(
        base_url=f"{parsed.scheme}://{parsed.netloc}",
        sitemap_url=str(request.sitemap_url),
        source_type="web",
        max_concurrent=request.max_concurrent,
        crawl_delay=request.crawl_delay,
        request_timeout=request.request_timeout,
        max_retries=request.max_retries,
        max_articles=request.max_articles,
        user_agent=request.user_agent,
        respect_robots_txt=request.respect_robots_txt,
        allowed_domains=request.allowed_domains,
    )

    result = await run_sitemap_crawl(config, max_articles=request.max_articles)

    return CrawlResultResponse(
        total_discovered=result.total_discovered,
        total_processed=result.total_processed,
        total_new=result.total_new,
        total_updated=result.total_updated,
        total_skipped=result.total_skipped,
        total_failed=result.total_failed,
        errors=result.errors,
        duration_seconds=result.duration_seconds,
    )


@router.post("/sync/incremental", response_model=SyncResultResponse)
async def run_incremental_sync(request: SitemapCrawlRequest):
    """Run incremental synchronization."""
    from urllib.parse import urlparse
    parsed = urlparse(str(request.sitemap_url))
    if not parsed.scheme or not parsed.netloc:
        raise HTTPException(status_code=400, detail="Invalid sitemap URL")

    config = CrawlConfig(
        base_url=f"{parsed.scheme}://{parsed.netloc}",
        sitemap_url=str(request.sitemap_url),
        source_type="web",
        max_concurrent=request.max_concurrent,
        crawl_delay=request.crawl_delay,
        request_timeout=request.request_timeout,
        max_retries=request.max_retries,
        max_articles=request.max_articles,
        user_agent=request.user_agent,
        respect_robots_txt=request.respect_robots_txt,
        allowed_domains=request.allowed_domains,
    )

    result = await crawler_run_incremental_sync(config)

    return SyncResultResponse(
        total_discovered=result.total_discovered,
        total_processed=result.total_processed,
        total_new=result.total_new,
        total_updated=result.total_updated,
        total_skipped=result.total_skipped,
        total_failed=result.total_failed,
        errors=result.errors,
        duration_seconds=result.duration_seconds,
    )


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