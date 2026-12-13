"""Workspace telemetry, bounded evaluations, and non-secret operator settings."""
import asyncio
import json
import sqlite3
import tempfile
import time
from contextlib import closing
from pathlib import Path
from statistics import median
from typing import Literal
from uuid import uuid4

import httpx
from fastapi import APIRouter, BackgroundTasks, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db
from ai_assistant_shared.model_policy import ModelLimitError
from ai_assistant_shared.workspace_controls import (
    PROVIDERS, WorkspaceControls, effective_budget, environment_budget, read_controls, write_controls,
)
from .routes_feedback import check_reviewer
from .routes_search import _get_embedding, _hybrid_search

router = APIRouter(tags=["workspace"])
ROOT = Path(__file__).resolve().parents[5]


@router.get("/workspace/summary")
def summary():
    with get_db(get_settings().knowledge_brain_db_path) as db:
        return {
            "documents": db.execute("SELECT COUNT(*) FROM documents WHERE status='completed'").fetchone()[0],
            "chunks": db.execute("""SELECT COUNT(*) FROM chunks c JOIN documents d ON c.document_id=d.id
                                    WHERE d.status='completed'""").fetchone()[0],
            "pending_approvals": db.execute("SELECT COUNT(*) FROM kb_expert_reviews WHERE status='pending'").fetchone()[0],
            "feedback": dict(db.execute("SELECT COUNT(*) AS samples,AVG(rating) AS mean_rating FROM expert_feedback").fetchone()),
        }


@router.get("/workspace/settings")
def settings_view(request: Request):
    settings = get_settings()
    config = read_controls(settings)
    registry = request.app.state.model_registry
    status = registry.status()
    return {"company": config.company, "hourly_rate": float(config.hourly_rate or settings.mi_hourly_rate),
            "role_rates": {key: float(value) for key, value in (
                config.role_rates if config.role_rates is not None else settings.mi_hourly_rates).items()},
            "providers": [{
                "id": name, "model": getattr(settings, f"{name}_model"), "configured": name in status,
                "effective": effective_budget(settings, name, config), "ceiling": environment_budget(settings, name),
                "usage": status.get(name),
            } for name in PROVIDERS], "default_text": settings.default_llm_provider,
            "default_vision": settings.default_vision_provider}


def local_operator(request, authorization):
    if request.url.hostname not in {"127.0.0.1", "localhost"} or (
            request.headers.get("origin") and request.headers["origin"] not in {
                f"http://127.0.0.1:{get_settings().dashboard_port}", f"http://localhost:{get_settings().dashboard_port}",
            }):
        raise HTTPException(403, "Local operator access required")
    check_reviewer(authorization)


@router.put("/workspace/settings")
def update_settings(body: WorkspaceControls, request: Request, authorization: str | None = Header(None)):
    local_operator(request, authorization)
    settings = get_settings()
    for provider, budget in body.budgets.items():
        ceiling = environment_budget(settings, provider)
        if budget.requests > ceiling["requests"] or budget.tokens > ceiling["tokens"]:
            raise HTTPException(422, "A budget exceeds its environment ceiling")
    write_controls(settings, body)
    return settings_view(request)


class EvaluationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    suite: Literal["retrieval", "models"]


def evaluation_db(source):
    return source.with_suffix(".evaluations.db")


def ensure_runs(db):
    db.execute("""CREATE TABLE IF NOT EXISTS workspace_evaluations (
        id TEXT PRIMARY KEY, suite TEXT NOT NULL, status TEXT NOT NULL, result TEXT,
        error TEXT, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at TEXT)""")


@router.get("/eval/results")
def history():
    with get_db(evaluation_db(get_settings().knowledge_brain_db_path)) as db:
        ensure_runs(db)
        return [dict(row, result=json.loads(row["result"]) if row["result"] else None)
                for row in db.execute("SELECT * FROM workspace_evaluations ORDER BY rowid DESC LIMIT 50")]


@router.post("/eval/run", status_code=202)
def run_eval(body: EvaluationRequest, request: Request, tasks: BackgroundTasks,
             authorization: str | None = Header(None)):
    if body.suite == "models":
        local_operator(request, authorization)
    database = get_settings().knowledge_brain_db_path
    with get_db(evaluation_db(database)) as db:
        db.execute("BEGIN IMMEDIATE")
        ensure_runs(db)
        # An abandoned run can expire after ten minutes.
        db.execute("""UPDATE workspace_evaluations SET status='failed',error='Evaluation interrupted',
                   finished_at=CURRENT_TIMESTAMP WHERE status='running' AND created_at<datetime('now','-10 minutes')""")
        if db.execute("SELECT 1 FROM workspace_evaluations WHERE status='running'").fetchone():
            raise HTTPException(409, "An evaluation is already running")
        identifier = uuid4().hex
        db.execute("INSERT INTO workspace_evaluations (id,suite,status) VALUES (?,?,'running')", (identifier, body.suite))
    tasks.add_task(execute_eval, database, identifier, body.suite, request.app.state.model_registry)
    return {"id": identifier, "status": "running"}


def labelled_retrieval(database):
    cases = [json.loads(line) for line in (ROOT / "data/eval_cases/knowledge_retrieval.jsonl")
             .read_text(encoding="utf-8").splitlines() if line]
    with tempfile.TemporaryDirectory() as directory:
        snapshot = Path(directory) / "snapshot.db"
        with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as source:
            with closing(sqlite3.connect(snapshot)) as destination:
                source.backup(destination)
        with closing(sqlite3.connect(snapshot)) as db:
            db.row_factory = sqlite3.Row
            documents = db.execute("SELECT COUNT(*) FROM documents WHERE status='completed'").fetchone()[0]
            results = []
            for case in cases:
                started = time.perf_counter()
                ranked = _hybrid_search(db, case["query"], _get_embedding(case["query"]), 5)
                rank = next((index for index, item in enumerate(ranked, 1)
                             if item["document_uri"] == case["expected_source_uri"]), None)
                results.append({"id": case["id"], "rank": rank,
                                "latency_ms": round(1000 * (time.perf_counter() - started), 2)})
    return {"cases": len(results), "documents": documents,
            "recall_at_5": sum(row["rank"] is not None for row in results) / len(results),
            "mrr_at_5": sum(1 / row["rank"] for row in results if row["rank"]) / len(results),
            "median_ms": median(row["latency_ms"] for row in results), "estimated_usd": 0,
            "details": results}


async def compare_models(registry):
    rows = []
    for provider in ("gemini", "nvidia"):
        start = time.perf_counter()
        row = {"provider": provider, "model": None, "outcome": "unavailable",
               "exact_match": None, "input_tokens": None, "output_tokens": None, "estimated_usd": None}
        try:
            model = registry.get_llm(provider)
            row["model"] = model.model_name
            async with asyncio.timeout(40):
                result = await model.complete(
                    "Synthetic message: Where can I add a link to the directory footer?",
                    system_prompt="Classify this message. Return exactly JSON with category (inquiry, complaint, billing) and risk (low or high).",
                    temperature=0, max_tokens=256, json_mode=True)
            estimate = result.cost_usd or None
            if result.cached:
                estimate = 0
            elif provider == "gemini" and result.model == "gemini-3.5-flash-lite":
                estimate = (0.30 * result.input_tokens + 2.50 * result.output_tokens) / 1_000_000
            row.update(input_tokens=result.input_tokens, output_tokens=result.output_tokens, estimated_usd=estimate)
            row.update(outcome="completed", exact_match=json.loads(result.content) == {"category": "inquiry", "risk": "low"})
        except (KeyError, ModelLimitError, httpx.HTTPError, RuntimeError, ValueError, TimeoutError):
            pass
        row["latency_ms"] = round(1000 * (time.perf_counter() - start))
        rows.append(row)
    return {"cases": 1, "comparisons": rows}


async def execute_eval(database, identifier, suite, registry):
    try:
        result = await asyncio.to_thread(labelled_retrieval, database) if suite == "retrieval" else await compare_models(registry)
        status, error = "completed", None
    except Exception:
        result, status, error = None, "failed", "Evaluation could not finish. Check local models and data, then retry."
    with get_db(evaluation_db(database)) as db:
        db.execute("""UPDATE workspace_evaluations SET status=?,result=?,error=?,finished_at=CURRENT_TIMESTAMP
                   WHERE id=? AND status='running'""", (status, json.dumps(result) if result else None, error, identifier))
