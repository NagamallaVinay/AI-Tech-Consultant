"""Actual local APIs with deterministic test-only model and embedding adapters."""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import uvicorn

root = Path(__file__).resolve().parents[2]
module = {"kb": "knowledge-brain", "mi": "meeting-intelligence"}[sys.argv[1]]
sys.path[:0] = [str(root / "shared/python/src"), str(root / "modules" / module / "src")]

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.model_adapter import ModelRegistry
import main

DOC = "Members can upload a profile logo in the directory design settings. The directory footer can include a privacy link."


class SyntheticAdapter:
    model_name = "synthetic-e2e"

    def __init__(self, provider):
        self.provider = provider

    async def complete(self, prompt, system_prompt="", **kwargs):
        try:
            data = json.loads(prompt)
        except ValueError:
            data = {}
        if system_prompt.startswith("Classify a Brilliant"):
            value = {"category": "inquiry", "confidence": 0.96, "risk": "low", "flags": [],
                     "reasoning": "Synthetic fixture assessment.", "lookup_query": "directory profile logo"}
        elif system_prompt.startswith("Select"):
            value = {"source": 0, "quote": data["excerpts"][0][:130].strip()}
        elif system_prompt.startswith("Extract"):
            follow_up = "Clients need a privacy link in the directory footer." in data.get("transcript_chunk", "")
            quote = ("Clients need a privacy link in the directory footer." if follow_up else
                     "Members must be able to upload a logo to their profile.")
            value = {"items": [{
                "key": "footer-link" if follow_up else "member-logo",
                "requirement": "Add a privacy link to the directory footer." if follow_up else "Members can upload a profile logo.",
                "category": "functional", "priority": "must", "action": "add", "quote": quote,
                "acceptance": "", "capability_query": "directory footer privacy link" if follow_up else "directory profile logo",
                "complexity": "simple",
            }] if quote in data.get("transcript_chunk", "") else []}
        elif system_prompt.startswith("Assess"):
            value = {"status": "supported", "source": 0, "quote": data["excerpts"][0][:130].strip()}
        elif system_prompt.startswith("Answer"):
            value = {"abstain": False, "answer": "Members can upload a profile logo in the design settings.",
                     "evidence": [{"source": 1, "quote": data["evidence"][0]["passage"][:120].strip()}]}
        else:
            value = {"category": "inquiry", "risk": "low"}
        return SimpleNamespace(content=json.dumps(value), model=self.model_name, provider=self.provider,
                               latency_ms=1, input_tokens=0, output_tokens=0, cost_usd=0, cached=False)


class SyntheticEmbedding:
    def encode(self, values):
        return np.ones((len(values), 384), dtype=np.float32)


registry = ModelRegistry()
for provider in ("gemini", "nvidia"):
    registry.register_llm(provider, SyntheticAdapter(provider), default=provider == "gemini")

settings = get_settings()
if module == "knowledge-brain":
    from ai_assistant_shared.db import init_knowledge_brain_db
    from knowledge_brain.api import routes_search, routes_workspace
    from knowledge_brain.ingestion import documents

    documents.get_embedder = SyntheticEmbedding
    routes_search.get_embedder = SyntheticEmbedding
    routes_search._get_embedding = lambda text: [1.0] * 384
    routes_workspace._get_embedding = routes_search._get_embedding
    main.create_model_registry = lambda: registry
    init_knowledge_brain_db(settings.knowledge_brain_db_path)
    documents.index_document("web", "Synthetic directory guide", [(DOC, "Profile settings")],
                             source_uri="https://support.brilliantdirectories.com/support/synthetic-e2e")
    app, port = main.app, settings.knowledge_brain_port
else:
    app, port = main.create_app(registry=registry), settings.meeting_intelligence_port

uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
