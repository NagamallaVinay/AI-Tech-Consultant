"""Tests for shared Python configuration."""
import os
import tempfile
from pathlib import Path

import pytest

from ai_assistant_shared.config import Settings, get_settings


def test_settings_defaults(monkeypatch):
    """Test settings load with defaults when no .env."""
    # Clear any existing env vars that might interfere
    for key in list(os.environ.keys()):
        if key.startswith(("APP_", "LOG_", "KNOWLEDGE_", "INBOX_", "MEETING_", "DASHBOARD_",
                          "NVIDIA_", "OPENAI_", "ANTHROPIC_", "GEMINI_", "OLLAMA_", "VISION_",
                          "DEFAULT_", "EMBEDDING_", "KB_", "IA_", "MI_", "EVAL_",
                          "PROMPT_", "MAX_", "RATE_", "MCP_")):
            monkeypatch.delenv(key, raising=False)

    settings = Settings(_env_file=None)

    assert settings.app_env == "development"  # Default value
    assert settings.log_level == "INFO"
    assert settings.knowledge_brain_port == 8001
    assert settings.embedding_dimension == 384


def test_settings_from_env(monkeypatch):
    """Test settings load from environment variables."""
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("KNOWLEDGE_BRAIN_PORT", "9000")
    monkeypatch.setenv("DEFAULT_LLM_PROVIDER", "openai")
    monkeypatch.setenv("EMBEDDING_DIMENSION", "768")

    get_settings.cache_clear()
    settings = get_settings()

    assert settings.app_env == "production"
    assert settings.knowledge_brain_port == 9000
    assert settings.default_llm_provider == "openai"
    assert settings.embedding_dimension == 768


def test_high_risk_categories_parsing(monkeypatch):
    """Test high risk categories are parsed correctly."""
    monkeypatch.setenv("IA_HIGH_RISK_CATEGORIES", "complaint, legal, security, billing ")

    get_settings.cache_clear()
    settings = get_settings()

    assert "complaint" in settings.high_risk_categories
    assert "legal" in settings.high_risk_categories
    assert "security" in settings.high_risk_categories
    assert "billing" in settings.high_risk_categories
    assert len(settings.high_risk_categories) == 4


def test_eval_model_list_parsing(monkeypatch):
    """Test eval model list parsing."""
    monkeypatch.setenv("EVAL_MODELS", "nvidia, openai, anthropic")

    get_settings.cache_clear()
    settings = get_settings()

    assert settings.eval_model_list == ["nvidia", "openai", "anthropic"]


def test_complexity_multipliers_parsing(monkeypatch):
    """Test complexity multipliers JSON parsing."""
    monkeypatch.setenv("MI_COMPLEXITY_MULTIPLIERS", '{"simple":0.5,"medium":1.0,"complex":2.0}')

    get_settings.cache_clear()
    settings = get_settings()

    assert settings.complexity_multipliers == {"simple": 0.5, "medium": 1.0, "complex": 2.0}


def test_db_path_creation(monkeypatch, tmp_path):
    """Test database path directories are created."""
    db_path = tmp_path / "subdir" / "test.db"
    monkeypatch.setenv("KNOWLEDGE_BRAIN_DB_PATH", str(db_path))

    get_settings.cache_clear()
    settings = get_settings()

    assert settings.knowledge_brain_db_path == db_path
    assert db_path.parent.exists()


if __name__ == "__main__":
    pytest.main([__file__, "-v"])