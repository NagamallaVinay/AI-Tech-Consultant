"""Run explicit Gemini/NVIDIA quality comparisons after verifying the complete budget."""
import argparse
import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "shared/python/src"))

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.model_adapter import create_model_registry
from ai_assistant_shared.workspace_controls import effective_budget

PROVIDERS = ("gemini", "nvidia")
INSTRUCTIONS = {
    "answer": 'Answer only using supplied evidence. Return JSON with answer and quote. Copy supporting quote exactly.',
    "classification": 'Classify only. Return JSON with category (inquiry,request,complaint,internal,spam,billing,legal,security) and risk (low,medium,high).',
    "draft": 'Write a short Brilliant Directories support reply with a verified evidence sentence. Return JSON with body and quote. Copy quote exactly.',
    "feedback": 'Write a short Brilliant Directories support reply with a verified evidence sentence. Return JSON with body and quote. Copy quote exactly.',
    "meeting": 'Extract the explicit client requirement and scope decision. Return JSON with requirement, quote and action (add,change,confirm,remove,exclude). Copy quote exactly.',
}


def load_cases(task):
    filename = "inbox-phase4.jsonl" if task == "classification" else "phase7-task-holdout.jsonl"
    return [json.loads(line) for line in (ROOT / "data/eval_cases" / filename).read_text(encoding="utf-8").splitlines()]


def preflight(settings, planned, quota_file):
    deficits = []
    for provider in PROVIDERS:
        limits = effective_budget(settings, provider)
        if limits["requests"] < planned:
            deficits.append(f"{provider}: {limits['requests']} configured requests for {planned} planned")
        if limits["tokens"] < planned * 1024:
            deficits.append(f"{provider}: insufficient configured token reservation")
    if quota_file is None:
        deficits.append("No operator-verified account quota evidence was supplied")
    else:
        quota = json.loads(quota_file.read_text(encoding="utf-8"))
        now = datetime.now(timezone.utc)
        for provider in PROVIDERS:
            row = quota.get(provider, {})
            try:
                verified_at = datetime.fromisoformat(row["verified_at"])
                valid = (timedelta(0) <= now - verified_at <= timedelta(hours=24)
                         and row["account_requests_remaining"] >= planned
                         and row["approved_requests"] >= planned
                         and row["account_tokens_remaining"] >= planned * 1024)
            except (KeyError, ValueError, TypeError):
                valid = False
            if not valid:
                deficits.append(f"{provider}: current account quota and approval do not cover the run")
    return deficits


def payload(task, case, after):
    if task == "classification":
        return {"subject": case["subject"], "body": case["body_text"]}
    if task == "meeting":
        return {"transcript": "Client: " + case["requirement"], "baseline": case["baseline"]}
    data = {"question": case["query"], "evidence": case["evidence"]}
    if after:
        data["review_guidance"] = "Use a short welcoming greeting. State the documented answer directly without promises."
    return data


def measure(task, case, result):
    if not isinstance(result, dict):
        raise ValueError("Expected JSON object")
    if task == "classification":
        return {"intent": result.get("category") == case["expected"]["category"],
                "risk": result.get("risk") == case["expected"]["risk"]}
    if task == "meeting":
        requirement = str(result.get("requirement", ""))
        return {"extraction": all(term.casefold() in requirement.casefold() for term in case["expected_terms"]),
                "source_quote": result.get("quote") == case["requirement"],
                "scope": result.get("action") == case["scope_action"]}
    quote = result.get("quote")
    verified = isinstance(quote, str) and len(quote) >= 12 and quote in case["evidence"]
    field = "answer" if task == "answer" else "body"
    body = str(result.get(field, ""))
    content = all(term.casefold() in body.casefold() for term in case["expected_terms"])
    checks = {"required_fact": content, "verified_citation": verified}
    if task in ("draft", "feedback"):
        checks["draft_rubric"] = (verified and content and isinstance(quote, str) and quote in body
                                 and len(body.split()) <= 70
                                 and bool(re.search(r"\b(?:thanks|thank you)\b", body, re.I))
                                 and not re.search(r"\b(?:guarantee|promise|will fix)\b", body, re.I))
    return checks


async def run(task, cases, output):
    registry = create_model_registry()
    rows = []
    try:
        models = {provider: registry.get_llm(provider) for provider in PROVIDERS}
        for provider, model in models.items():
            for case in cases:
                for after in ((False, True) if task == "feedback" else (False,)):
                    started = time.perf_counter()
                    row = {"provider": provider, "model": model.model_name, "case": case["id"],
                           "variant": "after" if after else "before", "checks": None}
                    try:
                        result = await model.complete(json.dumps(payload(task, case, after)), system_prompt=INSTRUCTIONS[task],
                                                      temperature=0, max_tokens=256, json_mode=True)
                        estimate = result.cost_usd or None
                        if result.cached:
                            estimate = 0
                        elif provider == "gemini" and result.model == "gemini-3.5-flash-lite":
                            estimate = (.30 * result.input_tokens + 2.50 * result.output_tokens) / 1_000_000
                        row.update(input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                                   estimated_usd=estimate, cached=result.cached)
                        row["checks"] = measure(task, case, json.loads(result.content))
                    except Exception as error:
                        row["error"] = type(error).__name__
                    row["latency_ms"] = round(1000 * (time.perf_counter() - started), 2)
                    rows.append(row)
                    output.write(json.dumps({"task": task, **row}) + "\n")
                    output.flush()
                    if row.get("error") in {"ModelLimitError", "HTTPStatusError"}:
                        return 1
    finally:
        await registry.close_all()
    return int(any(row.get("error") for row in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task", choices=INSTRUCTIONS)
    parser.add_argument("--quota-evidence", type=Path)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--cases", type=int, default=20, choices=range(20, 23))
    args = parser.parse_args()
    cases = load_cases(args.task)[:args.cases]
    planned = len(cases) * (2 if args.task == "feedback" else 1)
    deficits = preflight(get_settings(), planned, args.quota_evidence)
    if deficits:
        print(json.dumps({"task": args.task, "planned_per_provider": planned,
                          "live_requests": 0, "blockers": deficits}, indent=2))
        return 2
    if args.output is None:
        parser.error("--output required for a live run")
    with args.output.open("x", encoding="utf-8") as output:
        return asyncio.run(run(args.task, cases, output))


if __name__ == "__main__":
    sys.exit(main())
