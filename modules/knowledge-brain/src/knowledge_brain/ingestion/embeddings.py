"""Local sentence-transformer embeddings with batch processing and caching."""
import asyncio
import hashlib
import logging
import os
import tempfile
import threading
from pathlib import Path
from typing import Optional

import numpy as np
from sentence_transformers import SentenceTransformer

from ai_assistant_shared.config import get_settings

logger = logging.getLogger(__name__)


class EmbeddingCache:
    """Persistent embedding cache with LRU eviction."""

    def __init__(self, cache_dir: Path, max_size: int = 10000):
        self.cache_dir = cache_dir
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.max_size = max_size
        self._cache: dict[str, np.ndarray] = {}
        self._access_order: list[str] = []
        self._lock = threading.RLock()
        self._load()

    def _cache_path(self, text_hash: str) -> Path:
        return self.cache_dir / f"{text_hash}.npy"

    def _load(self):
        # Legacy pickle files are deliberately ignored. SQLite embeddings are independent.
        for path in sorted(self.cache_dir.glob("*.npy"), key=lambda item: item.name)[:self.max_size]:
            try:
                if not path.is_file() or path.stat().st_size > 65536:
                    continue
                data = np.load(path, allow_pickle=False)
                if isinstance(data, np.ndarray) and data.dtype == np.float32 and data.ndim == 1 and np.all(np.isfinite(data)):
                    self._cache[path.stem] = data
                    self._access_order.append(path.stem)
                elif hasattr(data, "close"):
                    data.close()
            except (OSError, ValueError, EOFError):
                logger.warning("Ignoring an invalid embedding cache entry")

    def _save(self, text_hash: str, embedding: np.ndarray):
        cache_path = self._cache_path(text_hash)
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.cache_dir, delete=False) as temp:
                temporary_path = Path(temp.name)
                np.save(temp, embedding, allow_pickle=False)
            os.replace(temporary_path, cache_path)
        except OSError:
            logger.warning("Unable to update an embedding cache entry")
        finally:
            if temporary_path:
                temporary_path.unlink(missing_ok=True)

    def get(self, text: str) -> Optional[np.ndarray]:
        """Get cached embedding for text."""
        text_hash = hashlib.sha256(text.encode()).hexdigest()
        with self._lock:
            if text_hash in self._cache:
                # Move to end (LRU)
                self._access_order.remove(text_hash)
                self._access_order.append(text_hash)
                return self._cache[text_hash].copy()
        return None

    def set(self, text: str, embedding: np.ndarray):
        """Cache embedding for text."""
        text_hash = hashlib.sha256(text.encode()).hexdigest()
        with self._lock:
            if text_hash not in self._cache:
                if len(self._cache) >= self.max_size:
                    # Evict LRU
                    oldest = self._access_order.pop(0)
                    del self._cache[oldest]
                    try:
                        self._cache_path(oldest).unlink(missing_ok=True)
                    except Exception:
                        pass

            self._cache[text_hash] = embedding.copy()
            self._access_order.append(text_hash)
            self._save(text_hash, embedding)

    def get_batch(self, texts: list[str]) -> dict[str, np.ndarray]:
        """Get cached embeddings for multiple texts."""
        results = {}
        for text in texts:
            emb = self.get(text)
            if emb is not None:
                results[text] = emb
        return results


class LocalEmbedder:
    """Local sentence-transformer embeddings with batching and caching."""

    def __init__(
        self,
        model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
        batch_size: int = 32,
        cache_dir: Optional[Path] = None,
        device: Optional[str] = None,
    ):
        self.model_name = model_name
        self.batch_size = batch_size
        self.device = device

        settings = get_settings()
        if cache_dir is None:
            cache_dir = Path(settings.knowledge_brain_db_path).parent / "embedding_cache"

        namespace = hashlib.sha256(model_name.encode()).hexdigest()[:16]
        self.cache = EmbeddingCache(cache_dir / namespace)
        self._model: Optional[SentenceTransformer] = None
        self._model_lock = threading.Lock()
        self._embedding_dim: Optional[int] = None

    def _load_model(self) -> SentenceTransformer:
        """Lazy load the model."""
        if self._model is None:
            with self._model_lock:
                if self._model is None:
                    logger.info(f"Loading embedding model: {self.model_name}")
                    try:
                        model = SentenceTransformer(self.model_name, device=self.device, local_files_only=True)
                    except OSError:
                        logger.info("Embedding model unavailable locally, trying model download")
                        model = SentenceTransformer(self.model_name, device=self.device)
                    self._embedding_dim = model.get_sentence_embedding_dimension()
                    self._model = model
                    logger.info(f"Model loaded, embedding dim: {self._embedding_dim}")
        return self._model

    @property
    def embedding_dim(self) -> int:
        if self._embedding_dim is None:
            self._load_model()
        return self._embedding_dim

    def encode(self, texts: str | list[str], show_progress_bar: bool = False) -> np.ndarray:
        """Encode texts to embeddings with caching."""
        if isinstance(texts, str):
            texts = [texts]

        # Check cache first
        cached = self.cache.get_batch(texts)
        to_encode = list(dict.fromkeys(t for t in texts if t not in cached))

        if to_encode:
            model = self._load_model()
            embeddings = model.encode(
                to_encode,
                batch_size=self.batch_size,
                show_progress_bar=show_progress_bar,
                convert_to_numpy=True,
                normalize_embeddings=True,
            )

            # Cache new embeddings
            for text, emb in zip(to_encode, embeddings):
                self.cache.set(text, emb)
                cached[text] = emb

        # Return in original order
        return np.array([cached[text] for text in texts])

    def encode_single(self, text: str) -> np.ndarray:
        """Encode a single text."""
        return self.encode([text])[0]


# Global embedder instance
_embedder: Optional[LocalEmbedder] = None
_embedder_lock = threading.Lock()


def get_embedder(
    model_name: str = "sentence-transformers/all-MiniLM-L6-v2",
    batch_size: int = 32,
) -> LocalEmbedder:
    """Get or create global embedder instance."""
    global _embedder
    with _embedder_lock:
        if _embedder is None:
            settings = get_settings()
            _embedder = LocalEmbedder(
                model_name=model_name,
                batch_size=batch_size,
                device=None,  # Auto-detect
            )
        return _embedder


async def embed_chunks_async(chunks: list[str]) -> np.ndarray:
    """Async wrapper for embedding chunks."""
    embedder = get_embedder()
    loop = asyncio.get_event_loop()
    return await loop.run_in_executor(None, embedder.encode, chunks)
