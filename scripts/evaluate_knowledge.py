"""Measure retrieval against a fixed SQLite snapshot and independently labelled sources."""
import argparse
import hashlib
import importlib.util
import json
import math
import os
from pathlib import Path
import sqlite3
import statistics
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "shared/python/src"), str(ROOT / "modules/knowledge-brain/src")]
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"

from sentence_transformers import SentenceTransformer
from ai_assistant_shared.config import get_settings
from knowledge_brain.api import routes_search


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--reuse-snapshot", action="store_true")
    parser.add_argument("--cases", type=Path, default=ROOT / "data/eval_cases/knowledge_retrieval.jsonl")
    parser.add_argument("--legacy-module", type=Path, help="Optional routes_search.py extracted from a prior Git commit")
    parser.add_argument("--inspect", action="store_true", help="Include ranked source titles and candidate ranks")
    args = parser.parse_args()
    settings = get_settings()
    snapshot = args.snapshot.resolve()
    original = settings.knowledge_brain_db_path.resolve()
    if snapshot == original:
        parser.error("Use a separate snapshot file")
    if not args.reuse_snapshot:
        if snapshot.exists():
            parser.error("Snapshot already exists; use --reuse-snapshot or choose a fresh path")
        snapshot.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(original.as_uri() + "?mode=ro", uri=True) as src, sqlite3.connect(snapshot) as dst:
            src.backup(dst)
    cases = [json.loads(line) for line in args.cases.read_text(encoding="utf-8").splitlines() if line]
    if len(cases) < 20 or len({case["expected_source_uri"] for case in cases}) != len(cases):
        raise ValueError("Expected at least 20 independently labelled sources")
    engine = routes_search
    if args.legacy_module:
        spec = importlib.util.spec_from_file_location("knowledge_brain.api._legacy_search", args.legacy_module)
        engine = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(engine)
    model = SentenceTransformer(settings.embedding_model, local_files_only=True)
    model.encode("Retrieval warm-up")
    with sqlite3.connect(snapshot.as_uri() + "?immutable=1", uri=True) as conn:
        conn.row_factory = sqlite3.Row
        urls = {row[0] for row in conn.execute("SELECT source_uri FROM documents WHERE status='completed'")}
        if missing := [case["id"] for case in cases if case["expected_source_uri"] not in urls]:
            raise ValueError("Unindexed labelled sources: " + ", ".join(missing))
        counts = dict(zip(("documents", "chunks", "embeddings"), (
            conn.execute("SELECT COUNT(*) FROM documents WHERE status='completed'").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
            conn.execute("SELECT COUNT(*) FROM chunk_embeddings").fetchone()[0],
        )))
        results = []
        for case in cases:
            started = time.perf_counter()
            vector = model.encode(case["query"], normalize_embeddings=True).tolist()
            top = engine._hybrid_search(conn, case["query"], vector, 5)
            latency = (time.perf_counter() - started) * 1000
            target = case["expected_source_uri"]
            rank = next((index for index, row in enumerate(top, 1) if row["document_uri"] == target), None)
            result = {"id": case["id"], "rank_at_5": rank, "latency_ms": round(latency, 2)}
            if args.inspect:
                result["top"] = [row["document_title"] for row in top]
                for label, candidates in (
                        ("vector", engine._vector_search(conn, vector, 120)),
                        ("keyword", engine._keyword_search(conn, case["query"], 120, natural=True))):
                    result[label + "_candidate_rank"] = next(
                        (i for i, row in enumerate(candidates, 1) if row["document_uri"] == target), None)
            results.append(result)
    latency = sorted(row["latency_ms"] for row in results)
    print(json.dumps({
        "snapshot_sha256": hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        "labels_sha256": hashlib.sha256(args.cases.read_bytes()).hexdigest(),
        "corpus": counts, "cases": len(results),
        "recall_at_5": sum(row["rank_at_5"] is not None for row in results) / len(results),
        "mrr_at_5": sum(1 / row["rank_at_5"] if row["rank_at_5"] else 0 for row in results) / len(results),
        "latency_ms": {"median": round(statistics.median(latency), 2), "p95": latency[math.ceil(.95 * len(latency)) - 1]},
        "results": results,
    }, indent=2))


if __name__ == "__main__":
    main()
