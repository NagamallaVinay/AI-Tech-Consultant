"""Security and retrieval regressions introduced by Phase 7."""
import json

import numpy as np

from knowledge_brain.api.routes_search import _requires_navigation, _validated_answer
from knowledge_brain.ingestion.crawler import SitemapCrawler
from knowledge_brain.ingestion.embeddings import EmbeddingCache


def test_cached_embeddings_ignore_pickle_and_reject_malformed_numpy(tmp_path):
    (tmp_path / "legacy.pkl").write_bytes(b"legacy cache content")
    (tmp_path / "corrupt.npy").write_bytes(b"broken")
    np.save(tmp_path / "object.npy", np.asarray([{"x": 1}], dtype=object), allow_pickle=True)
    cache = EmbeddingCache(tmp_path)
    vector = np.ones(8, dtype=np.float32)
    cache.set("test sentence", vector)
    assert np.array_equal(EmbeddingCache(tmp_path).get("test sentence"), vector)
    assert cache.get("unseen sentence") is None


def test_grounded_answer_cannot_publish_extra_model_claims():
    row = {"id": "chunk", "document_id": "document", "chunk_index": 0,
           "content": "The directory can show member logos in their listing profiles.",
           "document_uri": "https://support.example.invalid/article", "score": .8}
    payload = {"abstain": False, "answer": "Every account receives unlimited free storage.",
               "evidence": [{"source": 1, "quote": row["content"]}]}
    answer, citations = _validated_answer(json.dumps(payload), [row])
    assert answer == row["content"] + " [1]"
    assert citations[0].citation.source_uri == row["document_uri"]


def test_grounded_answer_keeps_each_verified_step_from_one_chunk():
    first = "Open the membership plan."
    second = "Set the trial duration and save changes."
    row = {"id": "chunk", "document_id": "document", "chunk_index": 0, "content": f"{first} {second}",
           "document_uri": "https://support.example.invalid/article", "score": .8}
    payload = {"abstain": False, "evidence": [{"source": 1, "quote": first}, {"source": 1, "quote": second}]}

    answer, citations = _validated_answer(json.dumps(payload), [row])
    assert answer == f"{first} [1]\n\n{second} [1]"
    assert len(citations) == 1


def test_shorter_chunks_keep_boundary_context_and_cover_every_word():
    words = [f"word{i}" + ("." if i % 20 == 19 else "") for i in range(420)]
    chunks = SitemapCrawler._chunk_content(None, " ".join(words))
    assert max(len(chunk.split()) for chunk in chunks) <= 180
    assert set(words) == set(word for chunk in chunks for word in chunk.split())
    assert set(chunks[0].split()) & set(chunks[1].split())


def test_navigation_bias_is_limited_to_entry_point_queries():
    assert _requires_navigation("Where can a member find the settings?")
    assert not _requires_navigation("How does the recurring payment calculation work?")
