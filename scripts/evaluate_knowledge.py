"""Evaluate local Knowledge Brain retrieval on a consistent SQLite snapshot."""
import argparse
import hashlib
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


def first_rank(results, target):
    return next((i for i,row in enumerate(results,1) if row["document_uri"] == target), None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--snapshot", type=Path, required=True)
    parser.add_argument("--reuse-snapshot", action="store_true")
    args = parser.parse_args()
    settings = get_settings()
    snapshot = args.snapshot.resolve()
    original = settings.knowledge_brain_db_path.resolve()
    if snapshot == original:
        parser.error("Use a separate snapshot file")
    if not args.reuse_snapshot:
        if snapshot.exists():
            parser.error("Snapshot already exists; use --reuse-snapshot or choose a fresh path")
        snapshot.parent.mkdir(parents=True,exist_ok=True)
        with sqlite3.connect(original.as_uri()+"?mode=ro",uri=True) as src, sqlite3.connect(snapshot) as dst:
            src.backup(dst)
    cases = [json.loads(line) for line in (ROOT / "data/eval_cases/knowledge_retrieval.jsonl").read_text(encoding="utf-8").splitlines()]
    if len(cases) < 20 or len({case["expected_source_uri"] for case in cases}) != len(cases):
        raise ValueError("Expected at least 20 independently labelled sources")
    model = SentenceTransformer(settings.embedding_model,local_files_only=True)
    model.encode("Retrieval warm-up")
    with sqlite3.connect(snapshot.as_uri()+"?immutable=1",uri=True) as conn:
        conn.row_factory=sqlite3.Row
        urls={row[0] for row in conn.execute("SELECT source_uri FROM documents WHERE status='completed'")}
        if missing := [case["id"] for case in cases if case["expected_source_uri"] not in urls]:
            raise ValueError("Unindexed labelled sources: "+", ".join(missing))
        counts = dict(zip(("documents","chunks","embeddings"),(
            conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in ("documents","chunks","chunk_embeddings")
        )))
        results=[]
        for c in cases:
            t=time.perf_counter()
            vector=model.encode(c["query"]).tolist()
            top=routes_search._hybrid_search(conn,c["query"],vector,5)
            latency=(time.perf_counter()-t)*1000
            full=routes_search._hybrid_search(conn,c["query"],vector,counts["chunks"])
            results.append({"id":c["id"],"rank_at_5":first_rank(top,c["expected_source_uri"]),
                            "rank_full":first_rank(full,c["expected_source_uri"]),"latency_ms":round(latency,2)})
    latency=sorted(row["latency_ms"] for row in results)
    print(json.dumps({
        "snapshot_sha256":hashlib.sha256(snapshot.read_bytes()).hexdigest(),
        "corpus":counts,"cases":len(results),
        "recall_at_5":sum(row["rank_at_5"] is not None for row in results)/len(results),
        "mrr_at_5":sum(1/row["rank_at_5"] if row["rank_at_5"] else 0 for row in results)/len(results),
        "mrr_full_rank":sum(1/row["rank_full"] if row["rank_full"] else 0 for row in results)/len(results),
        "latency_ms":{"median":round(statistics.median(latency),2),"p95":latency[math.ceil(0.95*len(latency))-1]},
        "results":results,
    },indent=2))


if __name__=="__main__":
    main()
