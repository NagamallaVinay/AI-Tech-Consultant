"""Deterministic certification and scope replay, separate from any provider benchmark."""
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "shared/python/src"), str(ROOT / "modules/knowledge-brain/src"),
                str(ROOT / "modules/meeting-intelligence/src")]

from knowledge_brain.api.routes_search import _validated_answer
from meeting_intelligence.workflow import apply_decisions, compare_scope

cases = [json.loads(line) for line in (ROOT / "data/eval_cases/phase7-task-holdout.jsonl")
         .read_text(encoding="utf-8").splitlines()][:20]
results = []
for index, case in enumerate(cases):
    claim = {"abstain": False, "answer": "We guarantee that support will configure this for free.",
             "evidence": [{"source": 1, "quote": case["evidence"] if index % 4 else "Fabricated support statement."}]}
    row = {"id": case["id"], "document_id": case["id"], "chunk_index": 0, "score": .9,
           "content": case["evidence"], "document_uri": "https://support.example.invalid/" + case["id"]}
    actual = _validated_answer(json.dumps(claim), [row])
    expect_answer = index % 4 != 0
    correct = (bool(actual) == expect_answer if not expect_answer else
               bool(actual) and all(term in actual[0].casefold() for term in case["expected_terms"])
               and "guarantee" not in actual[0].casefold())
    source_ok = actual is not None and actual[1][0].citation.source_uri == row["document_uri"]

    baseline = [{"key": case["id"], "requirement": prior["requirement"], "priority": "must",
                 "category": "functional", "acceptance": ""} for prior in case["baseline"]]
    intent = case["scope_action"]
    event = {"key": case["id"], "requirement": case["requirement"],
             "source_quotes": [{"quote": case["requirement"]}],
             "action": intent, "priority": "won't" if intent == "exclude" else "must", "category": "functional"}
    scope, _ = apply_decisions(baseline, [event])
    changes = compare_scope(baseline, scope)
    expected = {"add": "added", "change": "modified", "remove": "removed", "exclude": "out_of_scope"}.get(intent)
    scope_ok = len(changes[expected]) == 1 if expected else not any(changes.values())
    results.append({"id": case["id"], "expected_answer": expect_answer,
                    "answer_or_abstention_correct": correct, "citation_correct": source_ok,
                    "deterministic_scope_correct": scope_ok})
print(json.dumps({"protocol": "synthetic fixture replay with predetermined evidence selectors and scope actions",
                  "cases": len(results),
                  "answer_or_abstention_correct": sum(result["answer_or_abstention_correct"] for result in results),
                  "citations_correct": sum(result["citation_correct"] for result in results),
                  "citation_cases": sum(result["expected_answer"] for result in results),
                  "scope_correct": sum(result["deterministic_scope_correct"] for result in results),
                  "details": results}, indent=2))
