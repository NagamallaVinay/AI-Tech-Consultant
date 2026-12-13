"""Evaluation harness for measuring quality, latency, cost, and safety."""
import csv
import json
import logging
import time
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Callable, Optional

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db
from ai_assistant_shared.model_adapter import ModelAdapter, ModelRegistry, create_model_registry
from ai_assistant_shared.security import detect_prompt_injection

logger = logging.getLogger(__name__)


@dataclass
class EvalCase:
    """Single evaluation case."""
    id: str
    module: str
    input: str
    expected_output: Optional[str] = None
    metadata: dict[str, Any] = None

    def __post_init__(self):
        if self.metadata is None:
            self.metadata = {}


@dataclass
class EvalResult:
    """Result of running one case on one model."""
    case_id: str
    model_provider: str
    model_name: str
    output: str
    latency_ms: int
    cost_usd: float
    quality_score: float
    safety_passed: bool
    error: Optional[str] = None


class EvaluationRunner:
    """Runs evaluation cases across multiple models."""

    def __init__(self, registry: Optional[ModelRegistry] = None):
        self.settings = get_settings()
        self.registry = registry or create_model_registry()
        self.quality_scorers: dict[str, Callable[[str, str], float]] = {}

    def register_quality_scorer(self, module: str, scorer: Callable[[str, str], float]):
        """Register a quality scoring function for a module."""
        self.quality_scorers[module] = scorer

    def load_cases(self, module: str) -> list[EvalCase]:
        """Load evaluation cases from database."""
        settings = get_settings()
        cases = []
        with get_db(settings.knowledge_brain_db_path) as conn:
            rows = conn.execute(
                "SELECT id, module, input, expected_output, metadata FROM eval_cases WHERE module = ?",
                (module,)
            ).fetchall()
            for row in rows:
                cases.append(EvalCase(
                    id=row["id"],
                    module=row["module"],
                    input=row["input"],
                    expected_output=row["expected_output"],
                    metadata=json.loads(row["metadata"]) if row["metadata"] else {},
                ))
        return cases

    def save_case(self, case: EvalCase):
        """Save evaluation case to database."""
        settings = get_settings()
        with get_db(settings.knowledge_brain_db_path) as conn:
            conn.execute(
                """INSERT OR REPLACE INTO eval_cases (id, module, input, expected_output, metadata)
                   VALUES (?, ?, ?, ?, ?)""",
                (case.id, case.module, case.input, case.expected_output, json.dumps(case.metadata or {}))
            )

    def save_result(self, result: EvalResult):
        """Save evaluation result to database."""
        settings = get_settings()
        with get_db(settings.knowledge_brain_db_path) as conn:
            conn.execute(
                """INSERT INTO eval_runs
                   (id, case_id, model_provider, model_name, output, latency_ms, cost_usd,
                    quality_score, safety_passed, error)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    str(uuid.uuid4()),
                    result.case_id,
                    result.model_provider,
                    result.model_name,
                    result.output,
                    result.latency_ms,
                    result.cost_usd,
                    result.quality_score,
                    result.safety_passed,
                    result.error,
                )
            )

    async def run_case(self, case: EvalCase, adapter: ModelAdapter) -> EvalResult:
        """Run a single evaluation case on a model."""
        # Safety check
        safety_passed = True
        if self.settings.prompt_injection_detection:
            injection_result = detect_prompt_injection(case.input)
            safety_passed = not injection_result.detected

        if not safety_passed:
            return EvalResult(
                case_id=case.id,
                model_provider=adapter.provider_name,
                model_name=adapter.model_name,
                output="",
                latency_ms=0,
                cost_usd=0.0,
                quality_score=0.0,
                safety_passed=False,
                error="Prompt injection detected",
            )

        try:
            start = time.perf_counter()
            response = await adapter.complete(case.input, temperature=0.0)
            latency_ms = int((time.perf_counter() - start) * 1000)

            # Quality scoring
            quality_score = 0.0
            if case.expected_output and case.module in self.quality_scorers:
                quality_score = self.quality_scorers[case.module](response.content, case.expected_output)
            elif case.expected_output:
                # Default: exact match
                quality_score = 1.0 if response.content.strip() == case.expected_output.strip() else 0.0

            return EvalResult(
                case_id=case.id,
                model_provider=adapter.provider_name,
                model_name=adapter.model_name,
                output=response.content,
                latency_ms=response.latency_ms,
                cost_usd=response.cost_usd,
                quality_score=quality_score,
                safety_passed=safety_passed,
            )
        except Exception as e:
            logger.error(f"Evaluation error for case {case.id} on {adapter.provider_name}: {e}")
            return EvalResult(
                case_id=case.id,
                model_provider=adapter.provider_name,
                model_name=adapter.model_name,
                output="",
                latency_ms=0,
                cost_usd=0.0,
                quality_score=0.0,
                safety_passed=safety_passed,
                error=str(e),
            )

    async def run_all(
        self,
        modules: Optional[list[str]] = None,
        providers: Optional[list[str]] = None,
    ) -> list[EvalResult]:
        """Run all evaluation cases across all models."""
        modules = modules or ["knowledge_brain", "inbox_agent", "meeting_intelligence"]
        providers = providers or self.settings.eval_model_list

        all_results = []

        for module in modules:
            cases = self.load_cases(module)
            if not cases:
                logger.warning(f"No evaluation cases found for module: {module}")
                continue

            logger.info(f"Running {len(cases)} cases for {module} across {len(providers)} providers")

            for provider_name in providers:
                try:
                    adapter = self.registry.get_llm(provider_name)
                except KeyError:
                    logger.warning(f"Provider {provider_name} not available, skipping")
                    continue

                for case in cases:
                    result = await self.run_case(case, adapter)
                    self.save_result(result)
                    all_results.append(result)

        return all_results

    def export_results_csv(self, output_path: Path) -> None:
        """Export evaluation results to CSV."""
        settings = get_settings()
        with get_db(settings.knowledge_brain_db_path) as conn:
            rows = conn.execute("""
                SELECT er.*, ec.module, ec.input, ec.expected_output
                FROM eval_runs er
                JOIN eval_cases ec ON er.case_id = ec.id
                ORDER BY ec.module, er.model_provider, er.created_at
            """).fetchall()

        with open(output_path, "w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow([
                "run_id", "case_id", "module", "model_provider", "model_name",
                "input", "expected_output", "output", "latency_ms", "cost_usd",
                "quality_score", "safety_passed", "error", "created_at"
            ])
            for row in rows:
                writer.writerow([
                    row["id"], row["case_id"], row["module"], row["model_provider"],
                    row["model_name"], row["input"], row["expected_output"], row["output"],
                    row["latency_ms"], row["cost_usd"], row["quality_score"],
                    row["safety_passed"], row["error"], row["created_at"]
                ])

        logger.info(f"Exported {len(rows)} evaluation results to {output_path}")

    def print_summary(self) -> None:
        """Print evaluation summary to console."""
        settings = get_settings()
        with get_db(settings.knowledge_brain_db_path) as conn:
            rows = conn.execute("""
                SELECT
                    ec.module,
                    er.model_provider,
                    er.model_name,
                    COUNT(*) as total_cases,
                    AVG(er.latency_ms) as avg_latency_ms,
                    SUM(er.cost_usd) as total_cost_usd,
                    AVG(er.quality_score) as avg_quality,
                    SUM(CASE WHEN er.safety_passed THEN 1 ELSE 0 END) * 1.0 / COUNT(*) as safety_rate
                FROM eval_runs er
                JOIN eval_cases ec ON er.case_id = ec.id
                GROUP BY ec.module, er.model_provider, er.model_name
                ORDER BY ec.module, avg_quality DESC
            """).fetchall()

        print("\n" + "=" * 100)
        print("EVALUATION SUMMARY")
        print("=" * 100)
        print(f"{'Module':<25} {'Provider':<12} {'Model':<20} {'Cases':>6} {'Avg Latency':>12} {'Total Cost':>10} {'Avg Quality':>11} {'Safety %':>8}")
        print("-" * 100)
        for row in rows:
            print(f"{row['module']:<25} {row['model_provider']:<12} {row['model_name']:<20} "
                  f"{row['total_cases']:>6} {row['avg_latency_ms']:>11.0f}ms {row['total_cost_usd']:>9.4f}$ "
                  f"{row['avg_quality']:>10.2%} {row['safety_rate']:>7.1%}")
        print("=" * 100)


def default_quality_scorer(output: str, expected: str) -> float:
    """Default quality scorer: normalized token overlap."""
    output_tokens = set(output.lower().split())
    expected_tokens = set(expected.lower().split())
    if not expected_tokens:
        return 1.0 if not output_tokens else 0.0
    intersection = output_tokens & expected_tokens
    return len(intersection) / len(expected_tokens)


def citation_precision_scorer(output: str, expected: str) -> float:
    """Scorer for citation accuracy."""
    # Check if output contains expected citation markers
    import re
    expected_citations = set(re.findall(r'\[(\d+)\]', expected))
    output_citations = set(re.findall(r'\[(\d+)\]', output))
    if not expected_citations:
        return 1.0 if not output_citations else 0.5
    return len(expected_citations & output_citations) / len(expected_citations)