"""Production-quality asynchronous sitemap crawler for Knowledge Brain."""
import asyncio
import hashlib
import json
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from email.utils import format_datetime, parsedate_to_datetime
from typing import Any, Optional
from urllib.parse import urljoin, urlparse
from xml.etree import ElementTree as ET

import httpx
import numpy as np
import trafilatura
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db, get_db_connection
from knowledge_brain.ingestion.embeddings import get_embedder

logger = logging.getLogger(__name__)


@dataclass
class CrawlConfig:
    """Configuration for the crawler."""
    base_url: str
    sitemap_url: str
    source_type: str = "web"
    max_concurrent: int = 3
    crawl_delay: float = 2.0
    request_timeout: float = 30.0
    max_retries: int = 3
    max_articles: Optional[int] = None
    user_agent: str = "AI-Business-Assistant-Crawler/1.0"
    respect_robots_txt: bool = True
    allowed_domains: Optional[list[str]] = None
    excluded_paths: list[str] = field(default_factory=lambda: ["/login", "/admin", "/api", "/cart", "/checkout"])


@dataclass
class CrawlCheckpoint:
    """Checkpoint for resumable crawling."""
    sitemap_url: str
    discovered_urls: list[str] = field(default_factory=list)
    processed_urls: set[str] = field(default_factory=set)
    failed_urls: dict[str, str] = field(default_factory=dict)
    last_processed_index: int = 0
    started_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    updated_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


@dataclass
class ArticleData:
    """Extracted article data."""
    url: str
    title: str
    content: str
    headings: list[str]
    metadata: dict
    image_urls: list[dict] = field(default_factory=list)
    timestamp: Optional[str] = None
    content_hash: str = ""


@dataclass
class CrawlResult:
    """Result of a crawl operation."""
    total_discovered: int = 0
    total_processed: int = 0
    total_new: int = 0
    total_updated: int = 0
    total_skipped: int = 0
    total_failed: int = 0
    total_removed: int = 0
    errors: list[dict] = field(default_factory=list)
    duration_seconds: float = 0.0


class RobotsTxtParser:
    """Parse and check robots.txt rules."""

    def __init__(self):
        self._cache: dict[str, tuple[float, dict]] = {}
        self._cache_ttl = 3600  # 1 hour

    async def can_fetch(self, client: httpx.AsyncClient, url: str, user_agent: str) -> bool:
        """Check if URL can be fetched according to robots.txt."""
        parsed = urlparse(url)
        base_url = f"{parsed.scheme}://{parsed.netloc}"

        now = time.time()
        if base_url in self._cache:
            cached_time, rules = self._cache[base_url]
            if now - cached_time < self._cache_ttl:
                return self._check_rules(rules, url, user_agent)

        # Fetch robots.txt
        robots_url = urljoin(base_url, "/robots.txt")
        try:
            resp = await client.get(robots_url, timeout=10.0)
            if resp.status_code == 200:
                rules = self._parse_robots_txt(resp.text)
            elif resp.status_code in {404, 410}:
                rules = {"allow_all": True}
            else:
                return False
        except Exception as e:
            logger.warning(f"Failed to fetch robots.txt for {base_url}: {e}")
            return False

        self._cache[base_url] = (time.time(), rules)
        return self._check_rules(rules, url, user_agent)

    def _parse_robots_txt(self, content: str) -> dict:
        """Parse robots.txt content into rules."""
        rules = {"allow_all": True, "disallow": [], "crawl_delay": None}
        current_user_agent = None

        for line in content.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue

            if ":" not in line:
                continue

            key, value = line.split(":", 1)
            key = key.strip().lower()
            value = value.strip()

            if key == "user-agent":
                current_user_agent = value.lower()
            elif key == "disallow" and (current_user_agent in ["*", "ai-business-assistant-crawler"]):
                if value:
                    rules["disallow"].append(value)
                    rules["allow_all"] = False
            elif key == "crawl-delay" and current_user_agent in ["*", "ai-business-assistant-crawler"]:
                try:
                    rules["crawl_delay"] = float(value)
                except ValueError:
                    pass

        return rules

    def _check_rules(self, rules: dict, url: str, user_agent: str) -> bool:
        """Check if URL is allowed by rules."""
        if rules.get("allow_all", True):
            return True

        parsed = urlparse(url)
        path = parsed.path

        for disallow in rules.get("disallow", []):
            if path.startswith(disallow):
                return False

        return True

    def get_crawl_delay(self, client: httpx.AsyncClient, url: str, user_agent: str) -> Optional[float]:
        """Get crawl delay from robots.txt."""
        parsed = urlparse(url)
        base_url = f"{parsed.scheme}://{parsed.netloc}"

        if base_url in self._cache:
            _, rules = self._cache[base_url]
            return rules.get("crawl_delay")

        return None


class SitemapParser:
    """Parse sitemap XML and discover URLs."""

    NAMESPACE = {"sm": "http://www.sitemaps.org/schemas/sitemap/0.9"}

    def parse_sitemap(self, content: str, base_url: str, *, strict: bool = False) -> tuple[list[dict], list[str]]:
        """
        Parse sitemap content.
        Returns (urls, nested_sitemap_urls).
        Each url dict has: loc, lastmod, changefreq, priority.
        """
        urls = []
        nested_sitemaps = []

        try:
            root = ET.fromstring(content)
        except ET.ParseError as e:
            if strict:
                raise
            logger.error(f"Failed to parse sitemap XML: {e}")
            return [], []

        # Check if it's a sitemap index
        if strict and root.tag not in {
            f"{{{self.NAMESPACE['sm']}}}sitemapindex", f"{{{self.NAMESPACE['sm']}}}urlset",
        }:
            raise ValueError("Unexpected sitemap root")
        for sitemap in root.findall("sm:sitemap", self.NAMESPACE):
            loc = sitemap.find("sm:loc", self.NAMESPACE)
            if loc is not None and loc.text:
                nested_sitemaps.append(loc.text.strip())

        # Parse regular URLs
        for url_elem in root.findall("sm:url", self.NAMESPACE):
            loc = url_elem.find("sm:loc", self.NAMESPACE)
            lastmod = url_elem.find("sm:lastmod", self.NAMESPACE)
            changefreq = url_elem.find("sm:changefreq", self.NAMESPACE)
            priority = url_elem.find("sm:priority", self.NAMESPACE)

            if loc is not None and loc.text:
                url_data = {
                    "loc": loc.text.strip(),
                    "lastmod": lastmod.text.strip() if lastmod is not None and lastmod.text else None,
                    "changefreq": changefreq.text.strip() if changefreq is not None and changefreq.text else None,
                    "priority": priority.text.strip() if priority is not None and priority.text else None,
                }
                urls.append(url_data)

        return urls, nested_sitemaps


class ContentExtractor:
    """Extract clean article content from HTML."""

    def __init__(self, config: CrawlConfig):
        self.config = config

    def extract(self, html: str, url: str) -> ArticleData:
        """Extract article data from HTML."""
        # Use trafilatura for clean content extraction
        extracted = trafilatura.extract(
            html,
            include_comments=False,
            include_tables=True,
            include_formatting=False,
            favor_precision=True,
            output_format="json",
            with_metadata=True,
        )

        metadata = {}
        content = ""
        title = ""
        if extracted:
            try:
                extracted_data = json.loads(extracted)
                content = extracted_data.get("text", "")
                title = extracted_data.get("title", "")
                metadata = {
                    "author": extracted_data.get("author"),
                    "date": extracted_data.get("date"),
                    "categories": extracted_data.get("categories"),
                    "tags": extracted_data.get("tags"),
                }
            except json.JSONDecodeError:
                pass

        # Fallback to selectolax for more control
        if not content:
            tree = HTMLParser(html)
            # Remove unwanted elements
            for tag in tree.css("script, style, nav, footer, header, aside, .ads, .advertisement, .cookie-banner, .popup, .modal"):
                tag.decompose()

            # Try to find main content
            main_content = tree.css_first("main, article, .content, .post-content, .entry-content, .article-body, .solution-content, .kb-article, .help-content")
            if main_content:
                content = main_content.text(separator="\n", strip=True)
            else:
                content = tree.body.text(separator="\n", strip=True) if tree.body else ""

            # Extract title
            title_tag = tree.css_first("h1, title")
            if title_tag:
                title = title_tag.text(strip=True)

        # Extract headings
        headings = []
        tree = HTMLParser(html)
        for h in tree.css("h1, h2, h3, h4, h5, h6"):
            headings.append(h.text(strip=True))

        # Extract image URLs with context
        image_urls = []
        for img in tree.css("img"):
            src = img.attributes.get("src") or img.attributes.get("data-src")
            alt = img.attributes.get("alt", "")
            if src:
                full_url = urljoin(self.config.base_url, src) if not src.startswith("http") else src
                # Get surrounding text context
                parent = img.parent
                context = ""
                if parent:
                    context = parent.text(strip=True)[:200]
                image_urls.append({
                    "url": full_url,
                    "alt": alt,
                    "context": context,
                })

        # Compute content hash
        content_hash = hashlib.sha256(content.encode()).hexdigest() if content else ""

        # Extract timestamp from metadata or page
        timestamp = None
        for key in ["date", "published", "published_time", "article:published_time", "og:published_time"]:
            if key in metadata and metadata[key]:
                timestamp = metadata[key]
                break

        return ArticleData(
            url=url,
            title=title or "Untitled",
            content=content,
            headings=headings,
            metadata=metadata,
            image_urls=image_urls,
            timestamp=timestamp,
            content_hash=content_hash,
        )


class SitemapCrawler:
    """Production-quality asynchronous sitemap crawler."""

    def __init__(self, config: CrawlConfig, progress=None):
        self.config = config
        self.progress = progress
        self.sitemap_parser = SitemapParser()
        self.content_extractor = ContentExtractor(config)
        self.robots_parser = RobotsTxtParser()
        self.client: Optional[httpx.AsyncClient] = None
        self.semaphore: Optional[asyncio.Semaphore] = None
        self.checkpoint: Optional[CrawlCheckpoint] = None
        self._stop_requested = False
        self._discovery_complete = True
        self._next_request = 0.0

    async def __aenter__(self):
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(self.config.request_timeout),
            headers={"User-Agent": self.config.user_agent},
            follow_redirects=False,
            trust_env=False,
        )
        self.semaphore = asyncio.Semaphore(self.config.max_concurrent)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.client:
            await self.client.aclose()

    def _should_exclude(self, url: str) -> bool:
        """Check if URL should be excluded."""
        parsed = urlparse(url)
        path = parsed.path.lower()

        for excluded in self.config.excluded_paths:
            if path.startswith(excluded.lower()):
                return True

        if self.config.allowed_domains:
            if parsed.netloc not in self.config.allowed_domains:
                return True

        return False

    async def discover_urls(self, sitemap_url: Optional[str] = None) -> list[dict]:
        """Discover all URLs from sitemap, including nested sitemaps."""
        sitemap_url = sitemap_url or self.config.sitemap_url
        self._discovery_complete = True
        all_urls = []
        to_process = [sitemap_url]
        processed_sitemaps = set()

        while to_process:
            current_sitemap = to_process.pop(0)
            if current_sitemap in processed_sitemaps:
                continue
            processed_sitemaps.add(current_sitemap)

            try:
                logger.info(f"Fetching sitemap: {current_sitemap}")
                if self._should_exclude(current_sitemap):
                    raise ValueError("Sitemap is outside the approved host or path")
                resp = await self._request(current_sitemap, {})
                resp.raise_for_status()

                urls, nested = self.sitemap_parser.parse_sitemap(resp.text, current_sitemap, strict=True)
                all_urls.extend(urls)

                for nested in nested:
                    if nested not in processed_sitemaps:
                        to_process.append(nested)

            except Exception as e:
                self._discovery_complete = False
                logger.error(f"Failed to fetch sitemap {current_sitemap}: {e}")

        # Filter URLs
        filtered = []
        for url_data in all_urls:
            url = url_data["loc"]
            if not self._should_exclude(url):
                if self.config.allowed_domains:
                    parsed = urlparse(url)
                    if parsed.netloc not in self.config.allowed_domains:
                        continue
                filtered.append(url_data)

        logger.info(f"Discovered {len(filtered)} URLs from {len(processed_sitemaps)} sitemap(s)")
        return list({u["loc"]: u for u in filtered}.values())

    def _load_checkpoint(self, sitemap_url: str) -> Optional[CrawlCheckpoint]:
        """Load checkpoint from database."""
        settings = get_settings()
        with get_db(settings.knowledge_brain_db_path) as conn:
            row = conn.execute(
                "SELECT checkpoint_data FROM crawl_checkpoints WHERE sitemap_url = ?",
                (sitemap_url,)
            ).fetchone()

        if row:
            data = json.loads(row["checkpoint_data"])
            checkpoint = CrawlCheckpoint(**data)
            checkpoint.processed_urls = set(data.get("processed_urls", []))
            checkpoint.failed_urls = data.get("failed_urls", {})
            return checkpoint

        return None

    def _save_checkpoint(self, checkpoint: CrawlCheckpoint):
        """Save checkpoint to database."""
        settings = get_settings()
        data = {
            "sitemap_url": checkpoint.sitemap_url,
            "discovered_urls": checkpoint.discovered_urls,
            "processed_urls": list(checkpoint.processed_urls),
            "failed_urls": checkpoint.failed_urls,
            "last_processed_index": checkpoint.last_processed_index,
            "started_at": checkpoint.started_at,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }

        with get_db(settings.knowledge_brain_db_path) as conn:
            conn.execute("""
                INSERT INTO crawl_checkpoints (sitemap_url, checkpoint_data)
                VALUES (?, ?)
                ON CONFLICT(sitemap_url) DO UPDATE SET checkpoint_data=excluded.checkpoint_data,updated_at=CURRENT_TIMESTAMP
            """, (checkpoint.sitemap_url, json.dumps(data)))

    async def _request(self, url: str, headers: dict) -> httpx.Response:
        async with self.semaphore:
            await asyncio.sleep(max(0, self._next_request - time.monotonic()))
            delay = self.robots_parser.get_crawl_delay(self.client, url, self.config.user_agent) or 0
            self._next_request = time.monotonic() + max(delay, self.config.crawl_delay)
            return await self.client.get(url, timeout=self.config.request_timeout, headers=headers)

    async def _fetch_with_retry(self, url: str, headers: Optional[dict] = None) -> Optional[httpx.Response]:
        """Keep requests serialized within the crawl delay and retry transient failures only."""
        if self._should_exclude(url):
            return httpx.Response(451)
        if self.config.respect_robots_txt and not await self.robots_parser.can_fetch(self.client, url, self.config.user_agent):
            return httpx.Response(451)
        for attempt in range(self.config.max_retries + 1):
            try:
                response = await self._request(url, headers or {})
                if response.status_code in {200, 304, 404, 410}:
                    return response
                if response.status_code != 429 and response.status_code < 500:
                    return None
                retry_after = response.headers.get("Retry-After", "")
                if retry_after.isdigit():
                    wait = float(retry_after)
                else:
                    try:
                        wait = parsedate_to_datetime(retry_after).timestamp() - time.time()
                    except (TypeError, ValueError, OverflowError):
                        wait = 0.0
            except httpx.RequestError:
                wait = 0.0
            self._next_request = max(self._next_request, time.monotonic() + max(wait, 2 ** attempt))
        return None

    async def _process_article(self, url_data: dict) -> tuple[bool, str, Optional[ArticleData]]:
        """Process a single article URL. Returns (is_new, status, article_data)."""
        url = url_data["loc"]
        lastmod = url_data.get("lastmod")
        etag = url_data.get("etag")

        settings = get_settings()

        # Build conditional headers for incremental sync
        headers = {}
        with get_db(settings.knowledge_brain_db_path) as conn:
            existing = conn.execute(
                "SELECT last_modified, etag, status FROM documents WHERE source_uri = ?",
                (url,)
            ).fetchone()

        if existing:
            if existing["status"] != "removed" and existing["last_modified"]:
                value = existing["last_modified"]
                try:
                    timestamp = datetime.fromisoformat(value.replace("Z", "+00:00"))
                    if timestamp.tzinfo is None:
                        timestamp = timestamp.replace(tzinfo=timezone.utc)
                    headers["If-Modified-Since"] = format_datetime(timestamp.astimezone(timezone.utc), usegmt=True)
                except ValueError:
                    headers["If-Modified-Since"] = value
            if existing["status"] != "removed" and existing["etag"]:
                headers["If-None-Match"] = existing["etag"]

        # Check if already processed (by content hash after fetch)
        resp = await self._fetch_with_retry(url, headers)
        if resp is None:
            return False, "failed", None
        if resp.status_code in {304, 451}:
            return False, "skipped", None
        if resp.status_code in {404, 410}:
            with get_db(settings.knowledge_brain_db_path) as conn:
                changed = conn.execute(
                    "UPDATE documents SET status = 'removed' WHERE source_uri = ? AND status != 'removed'", (url,)
                ).rowcount
            return False, "removed" if changed else "skipped", None

        # Update lastmod/etag from response headers
        if resp.headers.get("last-modified"):
            lastmod = resp.headers["last-modified"]
        if resp.headers.get("etag"):
            etag = resp.headers["etag"]

        # Extract content
        article = self.content_extractor.extract(resp.text, url)
        if not article.content.strip():
            return False, "failed", None
        article.content_hash = hashlib.sha256(article.content.encode()).hexdigest()

        # Serialize deduplication with other ingestion writers. A duplicate new URL
        # keeps the canonical document and its evidence intact.
        with get_db(settings.knowledge_brain_db_path) as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(
                "SELECT id, content_hash, status FROM documents WHERE source_uri = ?",
                (url,)
            ).fetchone()

            owner = conn.execute(
                "SELECT id,status FROM documents WHERE content_hash=? AND (source_uri IS NULL OR source_uri!=?)",
                (article.content_hash, url),
            ).fetchone()
            if owner:
                if not existing and owner["status"] == "completed":
                    return False, "skipped", None
                logger.warning("Content hash already belongs to another document; preserving both source records")
                return False, "failed", None

            if existing:
                if existing["content_hash"] == article.content_hash:
                    conn.execute("""
                        UPDATE documents SET status = 'completed',
                            last_modified = COALESCE(?, last_modified), etag = COALESCE(?, etag)
                        WHERE id = ?
                    """, (lastmod, etag, existing["id"]))
                    self._queue_images(conn, existing["id"], article)
                    return False, "skipped", None
                else:
                    # Updated - update
                    conn.execute("""
                        UPDATE documents
                        SET title = ?, metadata = ?, content_hash = ?, status = 'completed',
                            last_modified = ?, etag = ?, updated_at = CURRENT_TIMESTAMP, completed_at = CURRENT_TIMESTAMP
                        WHERE id = ?
                    """, (article.title, json.dumps({
                        **article.metadata,
                        "source_url": article.url,
                        "headings": article.headings,
                        "image_urls": article.image_urls,
                        "extracted_timestamp": article.timestamp,
                    }), article.content_hash, lastmod, etag, existing["id"]))

                    # Update chunks (delete old, insert new)
                    conn.execute("""
                        DELETE FROM chunk_embeddings
                        WHERE chunk_id IN (SELECT id FROM chunks WHERE document_id = ?)
                    """, (existing["id"],))
                    conn.execute("DELETE FROM chunks WHERE document_id = ?", (existing["id"],))
                    self._store_chunks(conn, existing["id"], article)
                    self._queue_images(conn, existing["id"], article, refresh=True)
                    return False, "updated", article
            else:
                # New document
                document_id = str(uuid.uuid4())
                conn.execute("""
                    INSERT INTO documents (id, source_type, source_id, source_uri, title, metadata, content_hash, status, last_modified, etag)
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?)
                """, (
                    document_id,
                    "web",
                    url,
                    url,
                    article.title,
                    json.dumps({
                        **article.metadata,
                        "source_url": article.url,
                        "headings": article.headings,
                        "image_urls": article.image_urls,
                        "extracted_timestamp": article.timestamp,
                    }),
                    article.content_hash,
                    lastmod,
                    etag,
                ))
                self._store_chunks(conn, document_id, article)
                self._queue_images(conn, document_id, article)
                return True, "new", article

        return False, "failed", None

    @staticmethod
    def _queue_images(conn, document_id: str, article: ArticleData, *, refresh: bool = False):
        images = [(image.get("url") or image.get("src"), image) for image in article.image_urls]
        images = [(url, image) for url, image in images if url and urlparse(url).scheme in {"http", "https"}][:40]
        if refresh:
            conn.execute("""
                UPDATE article_images SET status='pending',reason=NULL
                WHERE document_id=? AND status='described'
            """, (document_id,))
            current = {url for url, _ in images}
            previous = conn.execute("SELECT url FROM article_images WHERE document_id = ?", (document_id,)).fetchall()
            for old in previous:
                if old["url"] not in current:
                    conn.execute("DELETE FROM article_images WHERE document_id = ? AND url = ?", (document_id, old["url"]))
        conn.executemany("""
            INSERT INTO article_images(document_id,url,alt,context) VALUES (?,?,?,?)
            ON CONFLICT(document_id,url) DO UPDATE SET alt=excluded.alt,context=excluded.context
        """, [(document_id,url,(image.get("alt") or image.get("alt_text") or "")[:300],
                (image.get("context") or "")[:300]) for url,image in images])

    def _store_chunks(self, conn, document_id: str, article: ArticleData):
        """Store bounded article chunks with embeddings."""
        chunks = self._chunk_content(article.content)
        if not chunks:
            return

        # Get embeddings for all chunks in batch
        embedder = get_embedder()
        embeddings = embedder.encode([c for c in chunks])

        for i, chunk in enumerate(chunks):
            chunk_id = str(uuid.uuid4())
            try:
                # The SQLite chunks_ai trigger updates the FTS5 index.
                conn.execute("""
                    INSERT INTO chunks (id, document_id, chunk_index, content, token_count, metadata)
                    VALUES (?, ?, ?, ?, ?, ?)
                """, (chunk_id, document_id, i, chunk, len(chunk.split()), json.dumps({"heading": ""})))

                # Store embedding
                embedding_blob = embeddings[i].astype(np.float32).tobytes()
                conn.execute("""
                    INSERT INTO chunk_embeddings (chunk_id, embedding)
                    VALUES (?, ?)
                """, (chunk_id, embedding_blob))

            except Exception as e:
                logger.error(f"Failed to store chunk {chunk_id}: {e}")
                logger.error(f"Chunk ID: {chunk_id}, Document ID: {document_id}")
                logger.error(f"Chunk length: {len(chunk)}, Chunk preview: {chunk[:100]}")
                raise

    def _chunk_content(self, content: str, max_chunk_size: int = 180) -> list[str]:
        """Split content into chunks."""
        words = content.split()
        if len(words) <= max_chunk_size:
            return [" ".join(words)] if words else []
        chunks = []
        overlap = min(30, max_chunk_size // 5)
        start = 0
        while start < len(words):
            end = min(start + max_chunk_size, len(words))
            if end < len(words):
                boundary = next((i + 1 for i in range(end - 1, start + max_chunk_size * 3 // 4, -1)
                                 if words[i].endswith((".", "?", "!"))), end)
                end = max(start + 1, boundary)
            chunks.append(" ".join(words[start:end]))
            if end == len(words):
                break
            start = max(start + 1, end - overlap)
        return chunks

    async def crawl(self, max_articles: Optional[int] = None) -> CrawlResult:
        """Main crawl method."""
        start_time = time.time()
        result = CrawlResult()

        # Initialize checkpoint
        self.checkpoint = self._load_checkpoint(self.config.sitemap_url)
        if not self.checkpoint:
            self.checkpoint = CrawlCheckpoint(sitemap_url=self.config.sitemap_url)

        # Discover URLs
        if not self.checkpoint.discovered_urls:
            logger.info("Discovering URLs from sitemap...")
            discovered = await self.discover_urls()
            if not self._discovery_complete:
                raise RuntimeError("Sitemap discovery was incomplete; checkpoint preserved")
            self.checkpoint.discovered_urls = [u["loc"] for u in discovered]
            self._save_checkpoint(self.checkpoint)
        else:
            # Reconstruct url_data from stored URLs
            discovered = [{"loc": u} for u in self.checkpoint.discovered_urls]

        logger.info(f"Total discovered URLs: {len(discovered)}")
        result.total_discovered = len(discovered)

        # Limit articles if specified
        max_art = max_articles or self.config.max_articles or len(discovered)
        to_process = [u for u in discovered if u["loc"] not in self.checkpoint.processed_urls or u["loc"] in self.checkpoint.failed_urls]
        to_process = to_process[:max_art]

        logger.info(f"Processing {len(to_process)} articles...")

        # Process articles with bounded concurrency
        for i, url_data in enumerate(to_process):
            if self._stop_requested:
                break

            url = url_data["loc"]
            self.checkpoint.last_processed_index = i

            try:
                is_new, status, article = await self._process_article(url_data)
                if status in {"new", "updated", "skipped", "removed"}:
                    self.checkpoint.processed_urls.add(url)
                    self.checkpoint.failed_urls.pop(url, None)

                if status == "new":
                    result.total_new += 1
                elif status == "updated":
                    result.total_updated += 1
                elif status == "skipped":
                    result.total_skipped += 1
                elif status == "removed":
                    result.total_removed += 1
                else:
                    result.total_failed += 1
                    self.checkpoint.failed_urls[url] = "processing_failed"

                result.total_processed += 1

            except Exception as e:
                logger.error(f"Error processing {url}: {e}")
                result.total_failed += 1
                result.errors.append({"url": url, "error": str(e)})
                self.checkpoint.failed_urls[url] = str(e)

            self.checkpoint.updated_at = datetime.now(timezone.utc).isoformat()
            self._save_checkpoint(self.checkpoint)
            if self.progress:
                self.progress(result, self.checkpoint)

            # Progress logging
            if (i + 1) % 20 == 0 or (i + 1) == len(to_process):
                logger.info(f"Progress: {i + 1}/{len(to_process)} - New: {result.total_new}, Updated: {result.total_updated}, Skipped: {result.total_skipped}, Failed: {result.total_failed}")

        # Final checkpoint save
        self.checkpoint.updated_at = datetime.now(timezone.utc).isoformat()
        self._save_checkpoint(self.checkpoint)

        result.duration_seconds = time.time() - start_time
        return result

    async def incremental_sync(self) -> CrawlResult:
        """Perform incremental synchronization."""
        logger.info("Starting incremental sync...")
        start = time.monotonic()
        discovered = await self.discover_urls()
        if not self._discovery_complete:
            return CrawlResult(total_failed=1, errors=[{"error": "Sitemap discovery incomplete; sync deferred"}])
        settings = get_settings()
        result = CrawlResult(total_discovered=len(discovered))
        by_url = {entry["loc"]: entry for entry in discovered}
        with get_db(settings.knowledge_brain_db_path) as conn:
            existing = conn.execute("SELECT source_uri, status FROM documents WHERE source_type = 'web'").fetchall()
            existing_urls = {row["source_uri"] for row in existing}
            managed_host = urlparse(self.config.base_url).hostname
            removed = [
                (row["source_uri"],) for row in existing if row["status"] != "removed"
                and row["source_uri"] and urlparse(row["source_uri"]).hostname == managed_host
                and row["source_uri"] not in by_url
            ]
            conn.executemany("UPDATE documents SET status = 'removed' WHERE source_uri = ?", removed)
            result.total_removed = len(removed)
        order = sorted(by_url, key=lambda url: (url in existing_urls, url))[:self.config.max_articles]
        fields = {"new": "total_new", "updated": "total_updated", "skipped": "total_skipped",
                  "failed": "total_failed", "removed": "total_removed"}
        for url in order:
            if self._stop_requested:
                break
            try:
                _, status, _ = await self._process_article(by_url[url])
            except Exception as exc:
                status = "failed"
                result.errors.append({"url": url, "error": type(exc).__name__})
            field = fields[status]
            setattr(result, field, getattr(result, field) + 1)
            result.total_processed += 1
            if self.progress:
                self.progress(result, None)
        result.duration_seconds = time.monotonic() - start
        return result


async def run_sitemap_crawl(config: CrawlConfig, max_articles: int | None = None) -> CrawlResult:
    """Run a sitemap crawl with the given config."""
    async with SitemapCrawler(config) as crawler:
        return await crawler.crawl(max_articles=max_articles)


async def run_incremental_sync(config: CrawlConfig) -> CrawlResult:
    """Run incremental sync with the given config."""
    async with SitemapCrawler(config) as crawler:
        return await crawler.incremental_sync()