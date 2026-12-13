"""Durable crawl jobs shared by the scheduler and the API."""
import asyncio
import json
import logging
import os
import uuid
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlsplit

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db
from .crawler import CrawlConfig, SitemapCrawler

logger = logging.getLogger(__name__)
SITEMAP = "https://support.brilliantdirectories.com/support/sitemap.xml"
HOST = urlsplit(SITEMAP).hostname


class CrawlBusy(RuntimeError):
    pass


def website_config(*, max_articles=None, crawl_delay=2.0, max_retries=2, request_timeout=25.0):
    return CrawlConfig(
        base_url=f"https://{HOST}", sitemap_url=SITEMAP, max_concurrent=1,
        crawl_delay=max(2.0, crawl_delay), max_retries=min(3, max_retries),
        request_timeout=min(45.0, request_timeout), max_articles=max_articles,
        allowed_domains=[HOST],
        excluded_paths=["/login", "/admin", "/api", "/cart", "/checkout", "/search", "/tag", "/category"],
    )


@contextmanager
def exclusive_job(path: Path):
    """Use a process-owned OS lock. A stopped worker releases it automatically."""
    lock = Path(path).with_suffix(".crawl.lock")
    with lock.open("a+b") as handle:
        if lock.stat().st_size == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        try:
            if os.name == "nt":
                import msvcrt
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise CrawlBusy("A crawl or sync is already active") from None
        yield


def queue_job(path: Path, mode: str) -> str:
    job_id = str(uuid.uuid4())
    with get_db(path) as conn:
        conn.execute("INSERT INTO crawl_runs(id,sitemap_url,mode,status) VALUES (?,?,?,'queued')",
                     (job_id, SITEMAP, mode))
    return job_id


def _record(path, job_id, status, counters, *, finished=False):
    with get_db(path) as conn:
        conn.execute("""
            UPDATE crawl_runs SET status=?, counters=?,
                finished_at=CASE WHEN ? THEN CURRENT_TIMESTAMP ELSE NULL END WHERE id=?
        """, (status, json.dumps(counters), finished, job_id))


async def execute_job(config, mode, job_id=None):
    path = get_settings().knowledge_brain_db_path
    job_id = job_id or queue_job(path, mode)
    try:
        with exclusive_job(path):
            with get_db(path) as conn:
                conn.execute("UPDATE crawl_runs SET status='interrupted', finished_at=CURRENT_TIMESTAMP WHERE status='running'")
            _record(path, job_id, "running", {})

            def progress(result, checkpoint):
                counters = asdict(result)
                if checkpoint:
                    counters["checkpoint_processed"] = len(checkpoint.processed_urls)
                    counters["checkpoint_failed"] = len(checkpoint.failed_urls)
                _record(path, job_id, "running", counters)

            async with SitemapCrawler(config, progress=progress) as crawler:
                result = await (crawler.crawl() if mode == "full" else crawler.incremental_sync())
            counters = asdict(result)
            status = "partial" if result.total_failed else "completed"
            if mode == "sync" and not result.total_discovered and result.total_failed:
                status = "failed"
            _record(path, job_id, status, counters, finished=True)
            if mode == "sync" and status in {"completed", "partial"}:
                with get_db(path) as conn:
                    conn.execute("""
                        INSERT INTO sync_checkpoints(source_type,source_id,last_sync)
                        VALUES ('web',?,CURRENT_TIMESTAMP)
                        ON CONFLICT(source_type) DO UPDATE SET source_id=excluded.source_id,last_sync=excluded.last_sync
                    """, (config.sitemap_url,))
            logger.info("Job %s %s: %s", mode, status, {k: v for k, v in counters.items() if k != "errors"})
            return result
    except CrawlBusy:
        _record(path, job_id, "busy", {}, finished=True)
        raise
    except (Exception, asyncio.CancelledError) as exc:
        _record(path, job_id, "failed", {"error": type(exc).__name__}, finished=True)
        raise


def next_sync_delay(path: Path) -> float:
    with get_db(path) as conn:
        row = conn.execute("""
            SELECT MAX(finished_at) AS last_run FROM crawl_runs
            WHERE status IN ('completed','partial','failed') AND mode IN ('sync','full')
        """).fetchone()
    if not row["last_run"]:
        return 0.0
    last = datetime.fromisoformat(row["last_run"]).replace(tzinfo=timezone.utc)
    return max(0.0, (last + timedelta(days=1) - datetime.now(timezone.utc)).total_seconds())


async def scheduled_worker(*, resume: bool):
    path = get_settings().knowledge_brain_db_path
    if resume:
        await execute_job(website_config(), "full")
    while True:
        delay = next_sync_delay(path)
        logger.info("Next daily sync in %.0f seconds", delay)
        await asyncio.sleep(delay)
        try:
            await execute_job(website_config(), "sync")
        except CrawlBusy:
            await asyncio.sleep(300)
        except Exception:
            logger.exception("Scheduled sync failed")
            await asyncio.sleep(300)
