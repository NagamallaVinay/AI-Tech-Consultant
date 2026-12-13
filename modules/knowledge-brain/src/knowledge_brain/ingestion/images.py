"""Image ingestion, hashing, caching and article linkage."""
import asyncio
import hashlib
import json
import logging
import os
import pickle
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urljoin, urlparse

import httpx
import trafilatura
from PIL import Image
from selectolax.lexbor import LexborHTMLParser as HTMLParser

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db, get_db_connection

logger = logging.getLogger(__name__)


@dataclass
class ImageData:
    """Extracted image data with metadata."""
    url: str
    article_url: str
    content_hash: str
    alt_text: str = ""
    context: str = ""
    width: Optional[int] = None
    height: Optional[int] = None
    mime_type: Optional[str] = None
    file_size: Optional[int] = None
    local_path: Optional[str] = None
    downloaded_at: Optional[str] = None
    description: Optional[str] = None
    description_source: str = "none"  # "none", "llava", "manual"
    downloaded: bool = False

    def __dict__(self):
        """Convert to dict for serialization."""
        return {
            "url": self.url,
            "article_url": self.article_url,
            "content_hash": self.content_hash,
            "alt_text": self.alt_text,
            "context": self.context,
            "width": self.width,
            "height": self.height,
            "mime_type": self.mime_type,
            "file_size": self.file_size,
            "local_path": self.local_path,
            "downloaded_at": self.downloaded_at,
            "description": self.description,
            "description_source": self.description_source,
            "downloaded": self.downloaded,
        }


class ImageCache:
    """Persistent image cache with hash-based deduplication."""

    def __init__(self, cache_dir: Path, max_size_gb: float = 1.0):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_bytes = int(max_size_gb * 1024 * 1024 * 1024)
        self.db_path = cache_dir / "image_cache.db"
        self._init_db()
        self._lock = asyncio.Lock()

    def _init_db(self):
        """Initialize image cache database."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS image_cache (
                    content_hash TEXT PRIMARY KEY,
                    url TEXT NOT NULL,
                    local_path TEXT,
                    mime_type TEXT,
                    file_size INTEGER,
                    width INTEGER,
                    height INTEGER,
                    alt_text TEXT,
                    context TEXT,
                    description TEXT,
                    description_source TEXT DEFAULT 'none',
                    downloaded_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    downloaded INTEGER DEFAULT 1
                )
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_image_cache_url ON image_cache(url)
            """)
            conn.execute("""
                CREATE INDEX IF NOT EXISTS idx_image_cache_hash ON image_cache(content_hash)
            """)

    def get(self, content_hash: str) -> Optional[dict]:
        """Get cached image metadata."""
        with sqlite3.connect(self.db_path) as conn:
            row = conn.execute(
                "SELECT * FROM image_cache WHERE content_hash = ?", (content_hash,)
            ).fetchone()
            if row:
                cols = [d[0] for d in self._get_cursor_description(self.db_path)]
                return dict(zip(cols, row))
        return None

    def _get_cursor_description(self, db_path: str) -> list:
        with sqlite3.connect(db_path) as conn:
            return conn.execute("SELECT * FROM image_cache LIMIT 0").description

    def set(self, image_data: ImageData):
        """Cache image metadata."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO image_cache
                (content_hash, url, local_path, mime_type, file_size, width, height,
                 alt_text, context, description, description_source, downloaded_at, downloaded)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                image_data.content_hash,
                image_data.url,
                image_data.local_path,
                image_data.mime_type,
                image_data.file_size,
                image_data.width,
                image_data.height,
                image_data.alt_text,
                image_data.context,
                image_data.description,
                image_data.description_source,
                image_data.downloaded_at,
                1 if image_data.downloaded else 0,
            ))

    def mark_downloaded(self, content_hash: str, local_path: str, file_size: int,
                        width: int, height: int, mime_type: str):
        """Mark image as downloaded with metadata."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                UPDATE image_cache SET
                    local_path = ?, file_size = ?, width = ?, height = ?, mime_type = ?,
                    downloaded = 1, downloaded_at = CURRENT_TIMESTAMP
                WHERE content_hash = ?
            """, (local_path, file_size, width, height, mime_type, content_hash))

    def mark_failed(self, content_hash: str):
        """Mark image download as failed."""
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                UPDATE image_cache SET downloaded = 0, downloaded_at = CURRENT_TIMESTAMP
                WHERE content_hash = ?
            """, (content_hash,))

    def cleanup_old(self):
        """Remove old cached files if over size limit."""
        try:
            total_size = sum(f.stat().st_size for f in self.cache_dir.glob("*.*"))
            if total_size > self.max_bytes:
                with sqlite3.connect(self.db_path) as conn:
                    rows = conn.execute("""
                        SELECT local_path FROM image_cache
                        WHERE downloaded = 1 AND local_path IS NOT NULL
                        ORDER BY downloaded_at ASC
                    """).fetchall()
                    for row in rows:
                        path = Path(row[0])
                        if path.exists():
                            path.unlink()
                            total_size -= path.stat().st_size
                            if total_size <= self.max_bytes:
                                break
        except Exception as e:
            logger.warning(f"Cache cleanup failed: {e}")


class ImageIngestion:
    """Handles image downloading, processing, and article linkage."""

    def __init__(self, config: Optional[dict] = None):
        settings = get_settings()
        self.cache_dir = Path(settings.knowledge_brain_db_path).parent / "image_cache"
        self.cache = ImageCache(self.cache_dir)
        self.client = None
        self.max_concurrent = 3
        self.crawl_delay = 2.0
        self.request_timeout = 30.0
        if config:
            self.max_concurrent = config.get("max_concurrent", 3)
            self.crawl_delay = config.get("crawl_delay", 2.0)
            self.request_timeout = config.get("request_timeout", 30.0)

        # Local storage for images
        self.images_dir = self.cache_dir / "images"
        self.images_dir.mkdir(parents=True, exist_ok=True)

    async def __aenter__(self):
        self.client = httpx.AsyncClient(
            timeout=httpx.Timeout(self.request_timeout),
            headers={"User-Agent": "AI-Business-Assistant-Crawler/1.0"},
            follow_redirects=True,
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.client:
            await self.client.aclose()

    def _should_exclude(self, url: str) -> bool:
        """Check if URL should be excluded."""
        excluded_paths = ["/ads", "/advert", "/tracking", "/analytics", "/pixel", "/beacon"]
        parsed = urlparse(url)
        path = parsed.path.lower()
        for excluded in ["/ads", "/advert", "/tracking", "/analytics", "/pixel", "/beacon"]:
            if path.startswith(excluded):
                return True
        return False

    async def _fetch_image(self, url: str) -> Optional[httpx.Response]:
        """Fetch image with retries."""
        for attempt in range(3):
            try:
                resp = await self.client.get(url, timeout=30.0, follow_redirects=True)
                if resp.status_code == 200:
                    return resp
                elif resp.status_code in (404, 403):
                    return None
            except Exception as e:
                logger.warning(f"Image fetch failed for {url}: {e}")
                if attempt < 2:
                    await asyncio.sleep(2 ** attempt)
        return None

    def _compute_hash(self, content: bytes) -> str:
        """Compute SHA-256 hash of image content."""
        return hashlib.sha256(content).hexdigest()

    def _extract_image_info(self, resp: httpx.Response) -> tuple[str, str, int, int, str]:
        """Extract image metadata from response."""
        content = resp.content
        content_hash = self._compute_hash(resp.content)
        mime_type = resp.headers.get("content-type", "image/jpeg")
        file_size = len(content)

        # Try to get dimensions from PIL
        width = height = 0
        try:
            from io import BytesIO
            img = Image.open(BytesIO(resp.content))
            width, height = img.size
        except Exception:
            pass

        return content_hash, mime_type, file_size, width, height

    def _get_extension(self, mime_type: str) -> str:
        """Get file extension from MIME type."""
        extensions = {
            "image/jpeg": "jpg",
            "image/jpg": "jpg",
            "image/png": "png",
            "image/gif": "gif",
            "image/webp": "webp",
            "image/bmp": "bmp",
            "image/tiff": "tiff",
            "image/svg+xml": "svg",
        }
        return extensions.get(mime_type.lower(), "jpg")

    async def download_image(self, url: str, article_url: str) -> Optional[ImageData]:
        """Download and process a single image."""
        if self._should_exclude(url):
            return None

        # Check cache first
        resp = await self._fetch_image(url)
        if not resp:
            return None

        content_hash, mime_type, file_size, width, height = self._extract_image_info(resp)
        
        # Check cache
        cached = self.cache.get(content_hash)
        if cached and cached.get("downloaded"):
            return ImageData(
                url=url,
                article_url=article_url,
                content_hash=content_hash,
                alt_text=cached.get("alt_text", ""),
                context=cached.get("context", ""),
                width=cached.get("width"),
                height=cached.get("height"),
                mime_type=cached.get("mime_type"),
                file_size=cached.get("file_size"),
                local_path=cached.get("local_path"),
                downloaded_at=cached.get("downloaded_at"),
                description=cached.get("description"),
                description_source=cached.get("description_source", "none"),
                downloaded=True,
            )

        # Download and save
        ext = self._get_extension(mime_type)
        filename = f"{hashlib.sha256(url.encode()).hexdigest()[:16]}.{ext}"
        local_path = self.images_dir / filename
        
        try:
            local_path.write_bytes(await self.client.aread())
            
            # Get dimensions
            width = height = 0
            try:
                img = Image.open(local_path)
                width, height = img.size
            except Exception:
                pass

            # Save to cache
            self.cache.set(ImageData(
                url=url,
                article_url=article_url,
                content_hash=content_hash,
                alt_text="",
                context="",
                width=width,
                height=height,
                mime_type=resp.headers.get("content-type", "image/jpeg"),
                file_size=len(resp.content),
                local_path=str(local_path),
                downloaded_at=datetime.now(timezone.utc).isoformat(),
                downloaded=True,
            ))
            self.cache.mark_downloaded(content_hash, str(local_path), len(resp.content), 0, 0, "")

            return ImageData(
                url=url,
                article_url=article_url,
                content_hash=content_hash,
                alt_text="",
                context="",
                width=width,
                height=height,
                mime_type=resp.headers.get("content-type", "image/jpeg"),
                file_size=len(resp.content),
                local_path=str(local_path),
                downloaded_at=datetime.now(timezone.utc).isoformat(),
                downloaded=True,
            )
        except Exception as e:
            logger.error(f"Failed to process image {url}: {e}")
            return None

    async def extract_images_from_article(self, article_html: str, article_url: str) -> list[ImageData]:
        """Extract and download all images from an article."""
        images = []
        tree = HTMLParser(article_html)
        
        for img in tree.css("img"):
            src = img.attributes.get("src") or img.attributes.get("data-src")
            alt = img.attributes.get("alt", "")
            
            if not src:
                continue
            
            # Get context from parent
            parent = img.parent
            context = parent.text(strip=True)[:200] if parent else ""
            
            # Resolve relative URLs
            full_url = urljoin(article_url, src) if not src.startswith("http") else src
            
            # Download
            image_data = await self.download_image(full_url, article_url)
            if image_data:
                image_data.alt_text = alt
                image_data.context = context
                images.append(image_data)
            
            # Rate limiting
            await asyncio.sleep(0.5)
        
        return images

    async def process_article_images(self, article_data: dict, article_html: str) -> dict:
        """Process all images for an article and update article metadata."""
        images = await self.extract_images_from_article(article_html, article_data.get("source_uri", ""))
        
        return {
            "images": [img.__dict__ for img in images],
            "image_count": len(images),
            "processed_at": datetime.now(timezone.utc).isoformat(),
        }


async def process_article_images(article_data: dict, article_html: str, article_url: str) -> dict:
    """Convenience function to process article images."""
    async with ImageIngestion() as ingestion:
        return await ingestion.process_article_images({"source_uri": article_url}, article_html, article_url)