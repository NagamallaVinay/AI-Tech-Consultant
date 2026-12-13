"""One-case synthetic comparison using the existing model registry and budgets."""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "shared/python/src"), str(ROOT / "modules/meeting-intelligence/src")]

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import init_meeting_intelligence_db
from ai_assistant_shared.model_adapter import create_model_registry
from meeting_intelligence.agents import AgentTools
from meeting_intelligence.workflow import init_workflow, meeting_db


async def compare(case):
    with TemporaryDirectory() as directory:
        settings = get_settings().model_copy(update={"meeting_intelligence_db_path": Path(directory) / "comparison.db"})
        init_meeting_intelligence_db(settings.meeting_intelligence_db_path)
        init_workflow(settings)
        registry = create_model_registry()
        failed = False
        try:
            for provider in ("gemini", "nvidia"):
                tools = AgentTools(settings, registry, provider=provider)
                start = perf_counter()
                try:
                    found = await tools.extract(case["id"], case["text"], {}, attempts=1)
                    required = case["expected_terms"]
                    matched = len(found) == case["count"] and all(
                        any(term.casefold() in item.requirement.casefold() for item in found) for term in required)
                    result = {"expected_count": case["count"], "actual_count": len(found), "matched": matched}
                except Exception as exc:
                    failed = True
                    result = {"failure": type(exc).__name__}
                with meeting_db(settings) as db:
                    metric = db.execute("""SELECT outcome,input_tokens,output_tokens,estimated_usd FROM meeting_metrics
                                        WHERE provider=? ORDER BY id DESC LIMIT 1""", (provider,)).fetchone()
                print(json.dumps({"case": case["id"], "provider": provider,
                                  "latency_ms": round(1000 * (perf_counter() - start)),
                                  **(dict(metric) if metric else {}), **result}))
        finally:
            await registry.close_all()
        return int(failed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case")
    args = parser.parse_args()
    rows = [json.loads(line) for line in (ROOT / "data/eval_cases/meeting-phase5.jsonl").read_text().splitlines()]
    case = next((row for row in rows if row["id"] == args.case and row["suite"] == "live_extraction"), None)
    if case is None:
        parser.error("Choose a live_extraction case from meeting-phase5.jsonl")
    sys.exit(asyncio.run(compare(case)))
