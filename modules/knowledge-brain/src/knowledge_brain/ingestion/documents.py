"""Parse supported files and index extracted content with verifiable source locators."""
import hashlib
import json
import uuid
from email import policy
from email.parser import BytesParser
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import numpy as np
from selectolax.lexbor import LexborHTMLParser

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db
from .crawler import ArticleData, SitemapCrawler
from .embeddings import get_embedder

MAX_FILE_BYTES = 12 * 1024 * 1024
SUPPORTED_FILES = {"pdf", "docx", "txt", "md", "html", "eml", "meeting_transcript"}


def html_text(html: str) -> str:
    page = LexborHTMLParser(html)
    for node in page.css("script,style,template,noscript,nav"):
        node.decompose()
    return page.body.text(separator=" ", strip=True) if page.body else ""


def parse_file(data: bytes, kind: str) -> list[tuple[str, str]]:
    if kind == "pdf":
        import fitz
        with fitz.open(stream=data, filetype="pdf") as document:
            if len(document) > 200:
                raise ValueError("PDF exceeds the 200-page limit")
            return [(page.get_text(), f"Page {i}") for i, page in enumerate(document, start=1)]
    if kind == "docx":
        from docx import Document
        with ZipFile(BytesIO(data)) as archive:
            if sum(item.file_size for item in archive.infolist()) > 50 * 1024 * 1024:
                raise ValueError("DOCX exceeds the expanded size limit")
        document = Document(BytesIO(data))
        return [(paragraph.text, f"Paragraph {i}") for i, paragraph in enumerate(document.paragraphs, start=1)]
    if kind == "eml":
        message = BytesParser(policy=policy.default).parsebytes(data)
        body = message.get_body(preferencelist=("plain", "html"))
        if not body:
            return []
        text = body.get_content()
        return [(html_text(text) if body.get_content_type() == "text/html" else text, "Email body")]
    text = data.decode("utf-8-sig")
    return [(html_text(text) if kind == "html" else text, "Text")]


def index_document(kind: str, title: str, sections: list[tuple[str, str]], *,
                   source_uri: str | None = None, source_id: str | None = None,
                   metadata: dict | None = None, article: ArticleData | None = None,
                   supersede: bool = False, connection=None):
    pieces = []
    settings = get_settings()
    overlap = settings.kb_chunk_overlap
    size = settings.kb_max_chunk_size
    step = max(1, size - overlap)
    for section, locator in sections:
        words = section.split()
        for i in range(0, len(words), step):
            text = " ".join(words[i:i + size])
            if text:
                pieces.append((text, locator))
            if i + size >= len(words):
                break
    if not pieces:
        raise ValueError("No readable text was found")
    if len(pieces) > 2000:
        raise ValueError("The document exceeded the chunk count limit")
    full_text = "\n".join(section.strip() for section, _ in sections)
    if len(full_text) > 2_000_000:
        raise ValueError("Extracted text exceeds the ingestion limit")
    digest = hashlib.sha256(full_text.encode()).hexdigest()
    existing_id = None
    if connection is None:
        with get_db(settings.knowledge_brain_db_path) as read:
            old = read.execute("SELECT id FROM documents WHERE content_hash=? AND status='completed'", (digest,)).fetchone()
            existing_id = old["id"] if old else None
    vectors = None if existing_id else get_embedder().encode([item[0] for item in pieces])

    def persist(conn):
        row = conn.execute("SELECT id,status FROM documents WHERE content_hash=?", (digest,)).fetchone()
        if row and row["status"] == "completed":
            document_id = row["id"]
        else:
            document_id = row["id"] if row else str(uuid.uuid4())
            uri = source_uri or f"/api/v1/documents/{document_id}/source"
            if row:
                conn.execute("UPDATE documents SET status='completed', completed_at=CURRENT_TIMESTAMP WHERE id=?", (document_id,))
            else:
                conn.execute("""
                    INSERT INTO documents(id,source_type,source_id,source_uri,title,metadata,content_hash,status,completed_at)
                    VALUES (?,?,?,?,?,?,?,'completed',CURRENT_TIMESTAMP)
                """, (document_id, kind, source_id, uri, title, json.dumps(metadata or {}), digest))
            if not conn.execute("SELECT 1 FROM chunks WHERE document_id=? LIMIT 1", (document_id,)).fetchone():
                embeddings = vectors if vectors is not None else get_embedder().encode([item[0] for item in pieces])
                for n, ((piece, locator), vector) in enumerate(zip(pieces, embeddings, strict=True)):
                    chunk_id = str(uuid.uuid4())
                    conn.execute("INSERT INTO chunks(id,document_id,chunk_index,content,token_count,metadata) VALUES(?,?,?,?,?,?)",
                                 (chunk_id, document_id, n, piece, len(piece.split()), json.dumps({"locator": locator})))
                    conn.execute("INSERT INTO chunk_embeddings(chunk_id,embedding) VALUES(?,?)",
                                 (chunk_id, np.asarray(vector, dtype=np.float32).tobytes()))
        if supersede and source_uri:
            conn.execute("UPDATE documents SET status='removed' WHERE source_type=? AND source_uri=? AND id<>?",
                         (kind, source_uri, document_id))
        if article:
            SitemapCrawler._queue_images(conn, document_id, article)
        job = str(uuid.uuid4())
        conn.execute("""
            INSERT INTO ingestion_jobs(id,document_id,stage,status,progress,started_at,completed_at)
            VALUES(?,?,'index','completed',100,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP)
        """, (job,document_id))
        return job,document_id

    if connection is not None:
        return persist(connection)
    with get_db(settings.knowledge_brain_db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        return persist(conn)
