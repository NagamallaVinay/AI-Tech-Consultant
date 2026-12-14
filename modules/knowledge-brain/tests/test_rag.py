from types import SimpleNamespace
from unittest.mock import AsyncMock

import json

import numpy as np
import pytest

from ai_assistant_shared.db import get_db, init_knowledge_brain_db
from knowledge_brain.api import routes_search as routes


@pytest.mark.asyncio
async def test_search_and_answer_use_document_citations_and_rank_scores(tmp_path, monkeypatch):
    path = tmp_path / "rag.db"
    init_knowledge_brain_db(path)
    monkeypatch.setattr(routes, "get_settings", lambda: SimpleNamespace(knowledge_brain_db_path=path))
    monkeypatch.setattr(routes, "_get_embedding", lambda _: [1.0] + [0.0] * 383)

    def encode_profiles(texts):
        profiles = np.zeros((len(texts), 384), dtype=np.float32)
        for index, text in enumerate(texts):
            profiles[index, 0 if "Membership" in text else 1] = 1.0
        return profiles

    monkeypatch.setattr(routes, "get_embedder", lambda: SimpleNamespace(encode=encode_profiles))
    with get_db(path) as conn:
        for index, content, status in (
            (0, "Membership pricing and membership.", "completed"),
            (1, "Account support ticket.", "completed"),
            (2, "Membership old policy.", "removed"),
        ):
            doc = str(index)
            conn.execute(
                "INSERT INTO documents(id, source_type, source_uri, title, content_hash, status) VALUES (?, 'web', ?, ?, ?, ?)",
                (doc, f"https://example.com/{doc}", f"Article {index}", doc, status),
            )
            conn.execute(
                "INSERT INTO chunks(id, document_id, chunk_index, content, token_count, metadata) VALUES (?, ?, 0, ?, ?, ?)",
                (doc, doc, content, len(content.split()), '{"heading": ""}'),
            )
            vec = np.zeros(384, dtype=np.float32)
            vec[0 if index != 1 else 1] = 1.0
            conn.execute("INSERT INTO chunk_embeddings(chunk_id, embedding) VALUES (?, ?)", (doc, vec.tobytes()))

    result = await routes.search(routes.SearchRequest(query="membership", top_k=3))
    assert [row.document_id for row in result.results] == ["0", "1"]
    assert result.results[0].score > result.results[1].score
    assert result.results[0].citation.title == "Article 0"
    assert result.results[0].citation.source_uri == "https://example.com/0"

    llm = SimpleNamespace(complete=AsyncMock(return_value=SimpleNamespace(content=json.dumps({"abstain": False, "answer": "See membership pricing.", "evidence": [{"source": 1, "quote": "Membership pricing and membership."}]}))))
    registry = SimpleNamespace(get_llm=lambda: llm)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(model_registry=registry)))
    answer = await routes.answer(routes.AnswerRequest(query="membership"), request)
    assert [hit.document_id for hit in answer.citations] == ["0"]
    assert answer.conversation_id and not answer.abstained
    assert answer.answer.endswith("[1]")
    llm.complete.assert_awaited_once()
