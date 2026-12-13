from decimal import Decimal

import pytest

from ai_assistant_shared.config import Settings
from ai_assistant_shared.model_policy import ModelLimitError, ModelRequestPolicy
from ai_assistant_shared.workspace_controls import Budget, WorkspaceControls, read_controls, write_controls


def test_saved_controls_tighten_live_outbound_budget_without_resetting_usage(tmp_path):
    settings = Settings(KNOWLEDGE_BRAIN_DB_PATH=tmp_path / "knowledge.db", GEMINI_MAX_REQUESTS_PER_RUN=3,
                        GEMINI_TOKEN_BUDGET_PER_RUN=8000)
    policy = ModelRequestPolicy(settings, "gemini")
    policy.reserve({"prompt": "synthetic test"}, 10)
    control = WorkspaceControls(company="Synthetic company", hourly_rate=Decimal("175.25"),
                                role_rates={"qa": Decimal("95.50")}, budgets={"gemini": Budget(requests=1, tokens=1000)})
    write_controls(settings, control)
    assert read_controls(settings) == control
    with pytest.raises(ModelLimitError):
        policy.reserve({"prompt": "too many requests"}, 10)
    assert policy.requests == 1
    write_controls(settings, WorkspaceControls(budgets={"gemini": Budget(requests=9, tokens=9000)}))
    policy.reserve({}, 10)
    policy.reserve({}, 10)
    with pytest.raises(ModelLimitError):
        policy.reserve({}, 10)
