"""Tests for the sitemap crawler."""
import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import numpy as np
import pytest
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

from ai_assistant_shared.db import get_db, init_knowledge_brain_db
from knowledge_brain.ingestion import crawler as crawler_module
from knowledge_brain.ingestion.crawler import (
    SitemapCrawler,
    CrawlConfig,
    CrawlCheckpoint,
    SitemapParser,
    ContentExtractor,
    RobotsTxtParser,
)


class TestSitemapParser:
    """Tests for SitemapParser."""

    def test_parse_simple_sitemap(self):
        """Parse a simple sitemap with URLs."""
        parser = SitemapParser()
        sitemap_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url>
        <loc>https://example.com/page1</loc>
        <lastmod>2024-01-01</lastmod>
    </url>
    <url>
        <loc>https://example.com/page2</loc>
    </url>
</urlset>'''
        urls, nested = parser.parse_sitemap(sitemap_xml, "https://example.com/sitemap.xml")
        assert len(urls) == 2
        assert urls[0]["loc"] == "https://example.com/page1"
        assert urls[0]["lastmod"] == "2024-01-01"
        assert urls[1]["loc"] == "https://example.com/page2"
        assert urls[1]["lastmod"] is None
        assert nested == []

    def test_parse_sitemap_index(self):
        """Parse a sitemap index with nested sitemaps."""
        parser = SitemapParser()
        sitemap_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <sitemap>
        <loc>https://example.com/sitemap1.xml</loc>
    </sitemap>
    <sitemap>
        <loc>https://example.com/sitemap2.xml</loc>
    </sitemap>
</sitemapindex>'''
        urls, nested = parser.parse_sitemap(sitemap_xml, "https://example.com/sitemap.xml")
        assert len(urls) == 0
        assert len(nested) == 2
        assert "sitemap1.xml" in nested[0]
        assert "sitemap2.xml" in nested[1]

    def test_parse_mixed_sitemap(self):
        """Parse sitemap with both URLs and nested sitemaps."""
        parser = SitemapParser()
        sitemap_xml = '''<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url><loc>https://example.com/page1</loc></url>
</urlset>'''
        urls, nested = parser.parse_sitemap(sitemap_xml, "https://example.com/sitemap.xml")
        assert len(urls) == 1
        assert nested == []

    def test_parse_malformed_xml(self):
        """Handle malformed XML gracefully."""
        parser = SitemapParser()
        urls, nested = parser.parse_sitemap("not xml", "https://example.com/sitemap.xml")
        assert urls == []
        assert nested == []


class TestContentExtractor:
    """Tests for ContentExtractor."""

    def setup_method(self):
        self.config = type('Config', (), {
            'base_url': 'https://example.com',
        })()
        self.extractor = ContentExtractor(self.config)

    def test_extract_simple_html(self):
        """Extract content from simple HTML."""
        html = '''<html><body><h1>Test Title</h1><p>Test content here.</p></body></html>'''
        article = self.extractor.extract(html, "https://example.com/page")
        assert article.title == "Test Title"
        assert "Test content" in article.content
        assert article.url == "https://example.com/page"

    def test_extract_with_images(self):
        """Extract images with context."""
        html = '''<html><body><img src="/image.jpg" alt="Test image"><p>Content</p></body></html>'''
        article = self.extractor.extract(html, "https://example.com/page")
        assert len(article.image_urls) >= 1
        img = article.image_urls[0]
        assert "image.jpg" in img["url"]
        assert img["alt"] == "Test image"

    def test_extract_removes_scripts_styles(self):
        """Scripts and styles are removed."""
        html = '<html><body><script>alert(1)</script><style>body{color:red}</style><p>Content</p></body></html>'
        article = self.extractor.extract(html, "https://example.com/page")
        assert "alert" not in article.content
        assert "color:red" not in article.content
        assert "Content" in article.content


class TestRobotsTxtParser:
    """Tests for RobotsTxtParser."""

    @pytest.mark.asyncio
    async def test_allows_all_when_no_robots(self):
        """Allow all when no robots.txt."""
        parser = RobotsTxtParser()
        mock_client = AsyncMock()
        mock_client.get = AsyncMock(return_value=AsyncMock(status_code=404))
        result = await parser.can_fetch(mock_client, "https://example.com/page", "Bot")
        assert result is True

    @pytest.mark.asyncio
    async def test_blocks_disallowed_path(self):
        """Block disallowed paths."""
        parser = RobotsTxtParser()
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "User-agent: *\nDisallow: /private/\n"
        mock_client.get = AsyncMock(return_value=mock_response)
        
        result = await parser.can_fetch(mock_client, "https://example.com/private/page", "Bot")
        assert result is False

    @pytest.mark.asyncio
    async def test_allows_allowed_path(self):
        """Allow paths not in disallow."""
        parser = RobotsTxtParser()
        mock_client = AsyncMock()
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "User-agent: *\nDisallow: /private/\n"
        mock_client.get = AsyncMock(return_value=mock_response)
        
        result = await parser.can_fetch(mock_client, "https://example.com/public/page", "Bot")
        assert result is True


class TestCrawlerIntegration:
    """Integration tests for the crawler."""

    @pytest.fixture
    def mock_crawler_config(self):
        return CrawlConfig(
            base_url="https://example.com",
            sitemap_url="https://example.com/sitemap.xml",
            max_concurrent=2,
            crawl_delay=0.1,
            max_articles=5,
        )

    @pytest.mark.asyncio
    async def test_discover_urls_from_sitemap(self, mock_crawler_config):
        """Discover URLs from a simple sitemap."""
        with patch('httpx.AsyncClient.get') as mock_get:
            mock_response = MagicMock()
            mock_response.status_code = 200
            mock_response.text = '''<?xml version="1.0" encoding="UTF-8"?>
<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">
    <url><loc>https://example.com/page1</loc></url>
    <url><loc>https://example.com/page2</loc></url>
</urlset>'''
            mock_get.return_value = mock_response

            async with SitemapCrawler(mock_crawler_config) as crawler:
                urls = await crawler.discover_urls()
                
            assert len(urls) == 2
            assert urls[0]["loc"] == "https://example.com/page1"

@pytest.fixture
def crawl_db(tmp_path, monkeypatch):
    path = tmp_path / "crawl.db"
    init_knowledge_brain_db(path)
    monkeypatch.setattr(crawler_module, "get_settings", lambda: SimpleNamespace(knowledge_brain_db_path=path))

    class FakeEmbedder:
        def encode(self, texts):
            return np.ones((len(texts), 384), dtype=np.float32)

    monkeypatch.setattr(crawler_module, "get_embedder", FakeEmbedder)
    return path


SITEMAP = "https://example.com/sitemap.xml"
ARTICLE = "https://example.com/article"
MODIFIED = "Wed, 09 Dec 2026 10:00:00 GMT"


def sitemap(*urls):
    items = "".join(f"<url><loc>{url}</loc></url>" for url in urls)
    return f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{items}</urlset>'


def page(content):
    return f"<html><head><title>Article</title></head><body><main><p>{content}</p></main></body></html>"


@asynccontextmanager
async def isolated_crawler(handler):
    config = CrawlConfig(
        base_url="https://example.com", sitemap_url=SITEMAP, max_articles=5,
        crawl_delay=0, max_retries=0, respect_robots_txt=False,
    )
    async with SitemapCrawler(config) as crawler:
        await crawler.client.aclose()
        crawler.client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        yield crawler


def stored(path, table):
    with get_db(path) as connection:
        return [dict(row) for row in connection.execute(f"SELECT * FROM {table}")]


@pytest.mark.asyncio
async def test_incremental_sync_new_articles(crawl_db):
    def handler(request):
        if str(request.url) == SITEMAP:
            return httpx.Response(200, text=sitemap(ARTICLE))
        return httpx.Response(200, text=page("A new article about membership plans."))

    async with isolated_crawler(handler) as crawler:
        result = await crawler.incremental_sync()
    assert (result.total_new, result.total_processed, result.total_failed) == (1, 1, 0)
    assert stored(crawl_db, "documents")[0]["source_uri"] == ARTICLE
    assert len(stored(crawl_db, "chunks")) == len(stored(crawl_db, "chunk_embeddings")) == 1


@pytest.mark.asyncio
async def test_unchanged_content_preserves_chunks_and_refreshes_etag(crawl_db):
    current_etag = '"v1"'

    def handler(request):
        if str(request.url) == SITEMAP:
            return httpx.Response(200, text=sitemap(ARTICLE))
        return httpx.Response(200, text=page("Content stays the same."), headers={"ETag": current_etag})

    async with isolated_crawler(handler) as crawler:
        await crawler.incremental_sync()
        original_chunks = stored(crawl_db, "chunks")
        current_etag = '"v2"'
        second = await crawler.incremental_sync()
    assert second.total_skipped == 1
    assert stored(crawl_db, "chunks") == original_chunks
    assert stored(crawl_db, "documents")[0]["etag"] == '"v2"'


@pytest.mark.asyncio
async def test_updated_content_replaces_chunks_and_index(crawl_db):
    content = "Grapefruit billing rules for old subscriptions."

    def handler(request):
        if str(request.url) == SITEMAP:
            return httpx.Response(200, text=sitemap(ARTICLE))
        return httpx.Response(200, text=page(content))

    async with isolated_crawler(handler) as crawler:
        await crawler.incremental_sync()
        old_chunk = stored(crawl_db, "chunks")[0]["id"]
        content = "Watermelon billing rules for current subscriptions."
        result = await crawler.incremental_sync()
    chunks = stored(crawl_db, "chunks")
    assert result.total_updated == 1 and len(chunks) == 1
    assert chunks[0]["id"] != old_chunk and "Watermelon" in chunks[0]["content"]
    assert [row["chunk_id"] for row in stored(crawl_db, "chunk_embeddings")] == [chunks[0]["id"]]
    with get_db(crawl_db) as connection:
        assert connection.execute("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH 'grapefruit'").fetchone()[0] == 0
        assert connection.execute("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH 'watermelon'").fetchone()[0] == 1


@pytest.mark.asyncio
async def test_sync_removes_only_after_complete_discovery(crawl_db):
    sitemap_response = httpx.Response(200, text=sitemap(ARTICLE))

    def handler(request):
        if str(request.url) == SITEMAP:
            return sitemap_response
        assert str(request.url) == ARTICLE
        return httpx.Response(200, text=page("A document that will be removed."))

    async with isolated_crawler(handler) as crawler:
        await crawler.incremental_sync()
        sitemap_response = httpx.Response(503)
        await crawler.incremental_sync()
        assert stored(crawl_db, "documents")[0]["status"] == "completed"
        sitemap_response = httpx.Response(200, text=sitemap())
        await crawler.incremental_sync()
    assert stored(crawl_db, "documents")[0]["status"] == "removed"


@pytest.mark.parametrize("header,value,validator", [("Last-Modified", MODIFIED, "If-Modified-Since"), ("ETag", '"v1"', "If-None-Match")])
@pytest.mark.parametrize("status", [304, 503])
@pytest.mark.asyncio
async def test_conditional_headers_only_skip_actual_304(crawl_db, header, value, validator, status):
    requests = []

    def handler(request):
        if str(request.url) == SITEMAP:
            return httpx.Response(200, text=sitemap(ARTICLE))
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(200, text=page("Cached documentation."), headers={header: value})
        return httpx.Response(status)

    async with isolated_crawler(handler) as crawler:
        await crawler.incremental_sync()
        original_chunks = stored(crawl_db, "chunks")
        second = await crawler.incremental_sync()
    assert validator not in requests[0].headers
    assert requests[1].headers[validator] == value
    assert (second.total_skipped, second.total_failed) == ((1, 0) if status == 304 else (0, 1))
    assert stored(crawl_db, "chunks") == original_chunks


@pytest.mark.asyncio
async def test_resume_retries_failure_and_keeps_completed_urls(crawl_db):
    calls = []
    second_url = "https://example.com/second"
    fail_once = True

    def handler(request):
        nonlocal fail_once
        url = str(request.url)
        calls.append(url)
        if url == SITEMAP:
            return httpx.Response(200, text=sitemap(ARTICLE, second_url))
        if url == second_url and fail_once:
            fail_once = False
            return httpx.Response(503)
        return httpx.Response(200, text=page(f"Documentation for {url}."))

    async with isolated_crawler(handler) as crawler:
        first = await crawler.crawl()
        assert first.total_failed == 1 and crawler.checkpoint.processed_urls == {ARTICLE}
        assert second_url in crawler.checkpoint.failed_urls
    async with isolated_crawler(handler) as crawler:
        result = await crawler.crawl()
        assert result.total_new == 1 and crawler.checkpoint.failed_urls == {}
        assert crawler.checkpoint.processed_urls == {ARTICLE, second_url}
    assert calls == [SITEMAP, ARTICLE, second_url, second_url]


@pytest.mark.asyncio
async def test_duplicate_url_keeps_existing_content_and_conflicting_update(crawl_db):
    alias = "https://example.com/alias"
    separate = "https://example.com/separate"
    docs = {ARTICLE: "The canonical article explains directory member accounts.",
            separate: "A separate article explains membership renewals."}
    docs[alias] = docs[ARTICLE]

    def handler(request):
        return httpx.Response(200, text=page(docs[str(request.url)]))

    async with isolated_crawler(handler) as crawler:
        assert (await crawler._process_article({"loc": ARTICLE}))[1] == "new"
        assert (await crawler._process_article({"loc": separate}))[1] == "new"
        before = stored(crawl_db, "documents")
        chunks = stored(crawl_db, "chunks")
        assert (await crawler._process_article({"loc": alias}))[1] == "skipped"
        docs[separate] = docs[ARTICLE]
        assert (await crawler._process_article({"loc": separate}))[1] == "failed"
        assert stored(crawl_db, "documents") == before
        assert stored(crawl_db, "chunks") == chunks


@pytest.mark.asyncio
async def test_daily_scheduler_persists_incremental_run_and_excludes_removed_source(crawl_db, monkeypatch):
    import asyncio
    from knowledge_brain.ingestion import crawl_jobs
    from knowledge_brain.api.routes_search import _hybrid_search

    removed = "https://example.com/obsolete"
    pages = {ARTICLE: "Current directory profile branding.", removed: "Obsolete deprecated content reference."}
    delays = []

    def handler(request):
        if str(request.url) == SITEMAP:
            return httpx.Response(200, text=sitemap(*pages))
        return httpx.Response(200, text=page(pages[str(request.url)]))

    class EndSchedule(BaseException):
        pass

    async def timer(delay):
        delays.append(delay)
        if len(delays) > 1:
            raise EndSchedule()

    monkeypatch.setattr(crawl_jobs, "get_settings", lambda: SimpleNamespace(knowledge_brain_db_path=crawl_db))
    monkeypatch.setattr(crawl_jobs, "website_config", lambda: None)
    monkeypatch.setattr(crawl_jobs, "SitemapCrawler", lambda config, progress: isolated_crawler(handler))
    monkeypatch.setattr(crawl_jobs, "asyncio", SimpleNamespace(sleep=timer, CancelledError=asyncio.CancelledError))

    await crawl_jobs.execute_job(SimpleNamespace(sitemap_url=SITEMAP), "full")
    monkeypatch.setattr(crawl_jobs, "website_config", lambda: SimpleNamespace(sitemap_url=SITEMAP))
    pages.pop(removed)
    with pytest.raises(EndSchedule):
        await crawl_jobs.scheduled_worker(resume=False)

    assert all(delay > 23 * 3600 for delay in delays)
    recorded = stored(crawl_db, "sync_checkpoints")
    assert recorded[0]["source_type"] == "web"
    assert stored(crawl_db, "crawl_runs")[-1]["status"] == "completed"
    with get_db(crawl_db) as db:
        assert db.execute("SELECT status FROM documents WHERE source_uri=?", (removed,)).fetchone()[0] == "removed"
        assert all(row["document_uri"] != removed for row in
                   _hybrid_search(db, "obsolete deprecated content", [1.0] * 384, 5, rerank=False))
