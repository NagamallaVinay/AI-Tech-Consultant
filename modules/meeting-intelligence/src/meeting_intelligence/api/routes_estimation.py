"""Task estimation API routes."""
import json
import logging
import uuid
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ai_assistant_shared.config import get_settings
from ai_assistant_shared.db import get_db

logger = logging.getLogger(__name__)

router = APIRouter(tags=["estimation"])


# Role rates (hours per complexity unit)
ROLE_RATES = {
    "backend": 1.0,
    "frontend": 1.0,
    "devops": 0.8,
    "design": 0.6,
    "pm": 0.4,
    "qa": 0.5,
    "security": 1.2,
}

COMPLEXITY_MULTIPLIERS = {
    "simple": 0.5,
    "medium": 1.0,
    "complex": 2.0,
    "unknown": 1.5,
}


class TaskEstimateCreate(BaseModel):
    requirement_id: str
    task_name: str
    role: str
    complexity: str = Field(pattern="^(simple|medium|complex|unknown)$", default="medium")
    confidence: float = Field(default=0.8, ge=0, le=1)
    dependencies: list[str] = Field(default_factory=list)


class TaskEstimateResponse(BaseModel):
    id: str
    requirement_id: str
    task_name: str
    role: str
    estimate_hours: float
    confidence: float
    dependencies: list[str]
    created_at: str


@router.post("/requirements/{requirement_id}/estimate", response_model=list[TaskEstimateResponse])
async def estimate_requirement(requirement_id: str):
    """Generate deterministic task estimates for a requirement."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        req = conn.execute("SELECT * FROM requirements WHERE id = ?", (requirement_id,)).fetchone()

    if not req:
        raise HTTPException(status_code=404, detail="Requirement not found")

    # Deterministic estimation based on requirement category and priority
    base_hours = settings.mi_estimation_base_hours
    complexity = "medium"  # Could be derived from requirement analysis

    # Define standard tasks per role
    standard_tasks = [
        {"role": "backend", "task_name": f"Implement {req['requirement'][:50]}", "complexity": complexity},
        {"role": "frontend", "task_name": f"UI for {req['requirement'][:50]}", "complexity": complexity},
        {"role": "qa", "task_name": f"Test {req['requirement'][:50]}", "complexity": "simple"},
        {"role": "devops", "task_name": f"Deploy {req['requirement'][:50]}", "complexity": "simple"},
    ]

    # Adjust for priority
    priority_multiplier = {"must": 1.0, "should": 0.8, "could": 0.5, "won't": 0}.get(req["priority"], 1.0)

    estimates = []
    for task in standard_tasks:
        role_rate = ROLE_RATES.get(task["role"], 1.0)
        complexity_mult = COMPLEXITY_MULTIPLIERS.get(task["complexity"], 1.0)

        estimate_hours = base_hours * role_rate * complexity_mult * priority_multiplier

        task_id = str(uuid.uuid4())
        with get_db(settings.meeting_intelligence_db_path) as conn:
            conn.execute("""
                INSERT INTO task_estimates (id, requirement_id, task_name, role, estimate_hours, confidence, dependencies)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (
                task_id,
                requirement_id,
                task["task_name"],
                task["role"],
                round(estimate_hours, 2),
                0.8,
                json.dumps(task.get("dependencies", [])),
            ))

        estimates.append(TaskEstimateResponse(
            id=task_id,
            requirement_id=requirement_id,
            task_name=task["task_name"],
            role=task["role"],
            estimate_hours=round(estimate_hours, 2),
            confidence=0.8,
            dependencies=task.get("dependencies", []),
            created_at="",
        ))

    return estimates


@router.get("/meetings/{meeting_id}/estimates", response_model=list[TaskEstimateResponse])
async def list_estimates(meeting_id: str):
    """List all task estimates for a meeting."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        rows = conn.execute("""
            SELECT te.* FROM task_estimates te
            JOIN requirements r ON te.requirement_id = r.id
            WHERE r.meeting_id = ?
            ORDER BY te.created_at
        """, (meeting_id,)).fetchall()

    return [
        TaskEstimateResponse(
            id=row["id"],
            requirement_id=row["requirement_id"],
            task_name=row["task_name"],
            role=row["role"],
            estimate_hours=row["estimate_hours"],
            confidence=row["confidence"],
            dependencies=json.loads(row["dependencies"] or "[]"),
            created_at=row["created_at"],
        )
        for row in rows
    ]


@router.get("/meetings/{meeting_id}/cost-summary")
async def get_cost_summary(meeting_id: str):
    """Get deterministic cost summary for a meeting."""
    settings = get_settings()

    with get_db(settings.meeting_intelligence_db_path) as conn:
        rows = conn.execute("""
            SELECT te.role, SUM(te.estimate_hours) as total_hours, COUNT(*) as task_count
            FROM task_estimates te
            JOIN requirements r ON te.requirement_id = r.id
            WHERE r.meeting_id = ?
            GROUP BY te.role
        """, (meeting_id,)).fetchall()

    breakdown = {}
    total_hours = 0
    for row in rows:
        breakdown[row["role"]] = {
            "hours": round(row["total_hours"], 2),
            "tasks": row["task_count"],
        }
        total_hours += row["total_hours"]

    # Assume $150/hour blended rate
    hourly_rate = 150
    total_cost = total_hours * hourly_rate

    return {
        "meeting_id": meeting_id,
        "total_hours": round(total_hours, 2),
        "total_cost_usd": round(total_cost, 2),
        "hourly_rate": hourly_rate,
        "breakdown": breakdown,
        "assumptions": [
            "Blended rate of $150/hour",
            "Estimates are deterministic based on requirement attributes",
            "No contingency buffer included",
        ],
    }