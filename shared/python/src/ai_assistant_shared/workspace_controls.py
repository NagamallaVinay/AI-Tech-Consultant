"""Non-secret local controls shared by the dashboard and provider transports."""
import sqlite3
from contextlib import closing
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

ProviderName = Literal["gemini", "nvidia", "anthropic"]
PROVIDERS = ("gemini", "nvidia", "anthropic")
ROLES = {"backend", "frontend", "devops", "design", "pm", "qa", "security"}


class Budget(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    requests: int = Field(ge=0, le=10000)
    tokens: int = Field(ge=0, le=100_000_000)


class WorkspaceControls(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    company: str = Field(default="Brilliant Directories", min_length=1, max_length=100)
    hourly_rate: Decimal | None = Field(default=None, gt=0, le=10_000)
    role_rates: dict[str, Decimal] | None = None
    budgets: dict[ProviderName, Budget] = Field(default_factory=dict)

    @field_validator("role_rates")
    @classmethod
    def valid_rates(cls, rates):
        if rates is not None and (set(rates) - ROLES or any(
                not rate.is_finite() or not 0 < rate <= 10000 for rate in rates.values())):
            raise ValueError("Provide positive rates for supported roles")
        return rates


def controls_path(settings):
    return settings.knowledge_brain_db_path.with_suffix(".controls.db")


def read_controls(settings):
    path = controls_path(settings)
    if not path.is_file():
        return WorkspaceControls()
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if not db.execute("SELECT 1 FROM sqlite_master WHERE name='workspace_controls'").fetchone():
            return WorkspaceControls()
        row = db.execute("SELECT payload FROM workspace_controls WHERE id=1").fetchone()
    return WorkspaceControls.model_validate_json(row[0]) if row else WorkspaceControls()


def write_controls(settings, controls):
    with closing(sqlite3.connect(controls_path(settings))) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS workspace_controls (id INTEGER PRIMARY KEY, payload TEXT NOT NULL)")
        db.execute("INSERT OR REPLACE INTO workspace_controls VALUES (1,?)", (controls.model_dump_json(),))


def environment_budget(settings, provider):
    return {"requests": getattr(settings, f"{provider}_max_requests_per_run"),
            "tokens": getattr(settings, f"{provider}_token_budget_per_run")}


def effective_budget(settings, provider, controls=None):
    maximum = environment_budget(settings, provider)
    chosen = (controls or read_controls(settings)).budgets.get(provider)
    return {field: min(limit, getattr(chosen, field)) if chosen else limit for field, limit in maximum.items()}
