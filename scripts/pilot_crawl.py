#!/usr/bin/env python
"""Pilot crawl script for Brilliant Directories Solution Center."""
import asyncio
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [
    str(REPO_ROOT / "shared" / "python" / "src"),
    str(REPO_ROOT / "modules" / "knowledge-brain" / "src"),
]

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import init_knowledge_brain_db

from knowledge_brain.ingestion.crawler import CrawlConfig, run_sitemap_crawl


async def main():
    """Run pilot crawl of Brilliant Directories Solution Center."""
    settings = get_settings()

    # Initialize database
    print("Initializing database...")
    init_knowledge_brain_db(settings.knowledge_brain_db_path)

    # Configure crawler for Brilliant Directories
    config = CrawlConfig(
        base_url="https://support.brilliantdirectories.com",
        sitemap_url="https://support.brilliantdirectories.com/support/sitemap.xml",
        source_type="web",
        max_concurrent=3,
        crawl_delay=2.0,
        request_timeout=30.0,
        max_retries=3,
        max_articles=20,  # Pilot: up to 20 articles
        user_agent="AI-Business-Assistant-Crawler/1.0",
        respect_robots_txt=True,
        allowed_domains=["support.brilliantdirectories.com"],
        excluded_paths=["/login", "/admin", "/api", "/cart", "/checkout", "/search", "/tag", "/category"],
    )

    print("=" * 60)
    print("PILOT CRAWL: Brilliant Directories Solution Center")
    print("=" * 60)
    print(f"Sitemap: https://support.brilliantdirectories.com/support/sitemap.xml")
    print(f"Max articles: 20")
    print(f"Concurrency: 3")
    print(f"Crawl delay: 2.0s")
    print("=" * 60)

    # Import here to avoid circular imports
    from knowledge_brain.ingestion.crawler import run_sitemap_crawl

    result = await run_sitemap_crawl(config, max_articles=20)

    print("\n" + "=" * 60)
    print("PILOT CRAWL RESULTS")
    print("=" * 60)
    print(f"Total discovered:    {result.total_discovered}")
    print(f"Total processed:     {result.total_processed}")
    print(f"New articles:        {result.total_new}")
    print(f"Updated articles:    {result.total_updated}")
    print(f"Skipped (unchanged): {result.total_skipped}")
    print(f"Failed:              {result.total_failed}")
    print(f"Duration:            {result.duration_seconds:.2f}s")

    if result.errors:
        print(f"\nErrors ({len(result.errors)}):")
        for err in result.errors[:5]:
            print(f"  - {err['url']}: {err['error']}")
        if len(result.errors) > 5:
            print(f"  ... and {len(result.errors) - 5} more")

    # Print database stats
    from ai_assistant_shared.db import get_db_connection
    settings = get_settings()
    with get_db_connection(settings.knowledge_brain_db_path) as conn:
        doc_count = conn.execute("SELECT COUNT(*) as c FROM documents WHERE source_type = 'web'").fetchone()
        chunk_count = conn.execute("SELECT COUNT(*) as c FROM chunks").fetchone()
        print(f"\nDatabase stats:")
        print(f"  Web documents: {doc_count['c']}")
        print(f"  Total chunks:  {chunk_count['c']}")

    return result


if __name__ == "__main__":
    result = asyncio.run(main())
    sys.exit(0 if result.total_failed == 0 else 1)