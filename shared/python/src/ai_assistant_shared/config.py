"""Typed configuration using pydantic-settings."""
from functools import lru_cache
from decimal import Decimal
from pathlib import Path
from typing import Literal

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


Provider = Literal["nvidia", "openai", "anthropic", "gemini", "ollama"]


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    model_config = SettingsConfigDict(
        env_file=str(Path(__file__).parent.parent.parent.parent.parent / ".env"),
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
        hide_input_in_errors=True,
    )

    # Application
    app_env: str = Field(default="development", alias="APP_ENV")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")
    log_format: str = Field(default="json", alias="LOG_FORMAT")

    # Service ports
    knowledge_brain_port: int = Field(default=8001, alias="KNOWLEDGE_BRAIN_PORT")
    inbox_agent_port: int = Field(default=8002, alias="INBOX_AGENT_PORT")
    meeting_intelligence_port: int = Field(default=8003, alias="MEETING_INTELLIGENCE_PORT")
    dashboard_port: int = Field(default=5173, alias="DASHBOARD_PORT")

    # Database paths
    knowledge_brain_db_path: Path = Field(default=Path("data/knowledge_brain.db"), alias="KNOWLEDGE_BRAIN_DB_PATH")
    inbox_agent_db_path: Path = Field(default=Path("data/inbox_agent.db"), alias="INBOX_AGENT_DB_PATH")
    meeting_intelligence_db_path: Path = Field(default=Path("data/meeting_intelligence.db"), alias="MEETING_INTELLIGENCE_DB_PATH")

    # LLM Provider - NVIDIA (comparison)
    nvidia_api_key: str | None = Field(default=None, alias="NVIDIA_API_KEY", repr=False)
    nvidia_base_url: str = Field(default="https://integrate.api.nvidia.com/v1", alias="NVIDIA_BASE_URL")
    nvidia_model: str = Field(default="nvidia/nemotron-3-ultra-550b-a55b", alias="NVIDIA_MODEL")

    # LLM Provider - OpenAI
    openai_api_key: str | None = Field(default=None, alias="OPENAI_API_KEY", repr=False)
    openai_base_url: str = Field(default="https://api.openai.com/v1", alias="OPENAI_BASE_URL")
    openai_model: str = Field(default="gpt-4o-mini", alias="OPENAI_MODEL")

    # LLM Provider - Anthropic
    anthropic_api_key: str | None = Field(default=None, alias="ANTHROPIC_API_KEY", repr=False)
    anthropic_base_url: str = Field(default="https://api.anthropic.com", alias="ANTHROPIC_BASE_URL")
    anthropic_model: str = Field(default="claude-haiku-4-5", alias="ANTHROPIC_MODEL")

    # LLM Provider - Gemini (supporting text and vision)
    gemini_api_key: str | None = Field(default=None, validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY"), repr=False)
    gemini_base_url: str = Field(default="https://generativelanguage.googleapis.com/v1beta", alias="GEMINI_BASE_URL")
    gemini_model: str = Field(default="gemini-2.5-flash", alias="GEMINI_MODEL")
    gemini_vision_model: str | None = Field(default=None, alias="GEMINI_VISION_MODEL")

    # LLM Provider - Ollama (local)
    ollama_base_url: str = Field(default="http://localhost:11434", alias="OLLAMA_BASE_URL")
    ollama_model: str = Field(default="llama3.1:8b", alias="OLLAMA_MODEL")

    # Vision model
    nvidia_vision_model: str = Field(default="llava-1.5-7b", alias="NVIDIA_VISION_MODEL")
    openai_vision_model: str = Field(default="gpt-4o-mini", alias="OPENAI_VISION_MODEL")
    anthropic_vision_model: str = Field(default="claude-haiku-4-5", alias="ANTHROPIC_VISION_MODEL")

    # Default providers
    default_llm_provider: Provider = Field(default="anthropic", alias="DEFAULT_LLM_PROVIDER")
    default_vision_provider: Provider = Field(default="gemini", validation_alias=AliasChoices("DEFAULT_VISION_PROVIDER", "VISION_MODEL_PROVIDER"))

    # Conservative limits for one provider registry lifetime. A zero request limit disables outbound calls.
    anthropic_max_requests_per_run: int = Field(default=12, ge=0, alias="ANTHROPIC_MAX_REQUESTS_PER_RUN")
    anthropic_max_output_tokens: int = Field(default=1024, ge=1, alias="ANTHROPIC_MAX_OUTPUT_TOKENS")
    anthropic_token_budget_per_run: int = Field(default=60000, ge=0, alias="ANTHROPIC_TOKEN_BUDGET_PER_RUN")
    gemini_max_requests_per_run: int = Field(default=12, ge=0, alias="GEMINI_MAX_REQUESTS_PER_RUN")
    gemini_max_output_tokens: int = Field(default=1024, ge=1, alias="GEMINI_MAX_OUTPUT_TOKENS")
    gemini_token_budget_per_run: int = Field(default=60000, ge=0, alias="GEMINI_TOKEN_BUDGET_PER_RUN")
    nvidia_max_requests_per_run: int = Field(default=12, ge=0, alias="NVIDIA_MAX_REQUESTS_PER_RUN")
    nvidia_max_output_tokens: int = Field(default=1024, ge=1, alias="NVIDIA_MAX_OUTPUT_TOKENS")
    nvidia_token_budget_per_run: int = Field(default=60000, ge=0, alias="NVIDIA_TOKEN_BUDGET_PER_RUN")
    model_response_cache_size: int = Field(default=64, ge=0, le=256, alias="MODEL_RESPONSE_CACHE_SIZE")
    model_response_cache_ttl_seconds: int = Field(default=900, ge=0, alias="MODEL_RESPONSE_CACHE_TTL_SECONDS")
    auto_provider_fallback: bool = Field(default=False, alias="AUTO_PROVIDER_FALLBACK")

    @field_validator("auto_provider_fallback")
    @classmethod
    def require_explicit_provider(cls, enabled: bool) -> bool:
        if enabled:
            raise ValueError("Automatic provider fallback is disabled")
        return enabled

    # Embeddings
    embedding_model: str = Field(default="sentence-transformers/all-MiniLM-L6-v2", alias="EMBEDDING_MODEL")
    embedding_dimension: int = Field(default=384, alias="EMBEDDING_DIMENSION")
    embedding_batch_size: int = Field(default=32, alias="EMBEDDING_BATCH_SIZE")

    # Knowledge Brain
    kb_max_chunk_size: int = Field(default=512, alias="KB_MAX_CHUNK_SIZE")
    kb_chunk_overlap: int = Field(default=50, alias="KB_CHUNK_OVERLAP")
    kb_top_k: int = Field(default=10, alias="KB_TOP_K")
    kb_rerank_top_k: int = Field(default=5, alias="KB_RERANK_TOP_K")
    kb_abstention_threshold: float = Field(default=0.35, alias="KB_ABSTENTION_THRESHOLD")
    kb_crawl_delay_seconds: float = Field(default=2.0, alias="KB_CRAWL_DELAY_SECONDS")
    kb_crawl_timeout_seconds: int = Field(default=30, alias="KB_CRAWL_TIMEOUT_SECONDS")
    kb_max_retries: int = Field(default=3, alias="KB_MAX_RETRIES")
    kb_sitemap_batch_size: int = Field(default=20, alias="KB_SITEMAP_BATCH_SIZE")

    kb_expert_review_token: str | None = Field(default=None, alias="KB_EXPERT_REVIEW_TOKEN", repr=False)
    kb_vision_daily_limit: int = Field(default=3, ge=0, le=20, alias="KB_VISION_DAILY_LIMIT")

    # Inbox Agent
    ia_autonomy_threshold: int = Field(default=20, alias="IA_AUTONOMY_THRESHOLD")
    ia_risk_threshold: float = Field(default=0.7, alias="IA_RISK_THRESHOLD")
    ia_high_risk_categories: str = Field(default="complaint,legal,security,billing", alias="IA_HIGH_RISK_CATEGORIES")
    ia_simulated_delivery: bool = Field(default=True, alias="IA_SIMULATED_DELIVERY")

    # Meeting Intelligence
    mi_transcript_chunk_size: int = Field(default=6500, ge=500, le=10000, alias="MI_TRANSCRIPT_CHUNK_SIZE")
    mi_transcript_overlap: int = Field(default=350, ge=0, le=3000, alias="MI_TRANSCRIPT_OVERLAP")
    mi_estimation_base_hours: float = Field(default=1.0, gt=0, le=1000, alias="MI_ESTIMATION_BASE_HOURS")
    mi_hourly_rate: Decimal = Field(default=Decimal("150.00"), gt=0, le=10000, alias="MI_HOURLY_RATE")
    mi_hourly_rates: dict[str, Decimal] = Field(default_factory=dict, alias="MI_HOURLY_RATES")
    mi_review_token: str | None = Field(default=None, min_length=16, alias="MI_REVIEW_TOKEN", repr=False)

    @field_validator("mi_hourly_rates")
    @classmethod
    def validate_mi_hourly_rates(cls, rates: dict[str, Decimal]) -> dict[str, Decimal]:
        roles = {"backend", "frontend", "devops", "design", "pm", "qa", "security"}
        if set(rates) - roles or any(not rate.is_finite() or not 0 < rate <= 10000 for rate in rates.values()):
            raise ValueError("Provide positive Meeting Intelligence rates for known roles")
        return rates

    mi_complexity_multipliers: str = Field(
        default='{"simple":0.5,"medium":1.0,"complex":2.0,"unknown":1.5}',
        alias="MI_COMPLEXITY_MULTIPLIERS"
    )

    # Evaluation
    eval_num_cases: int = Field(default=20, alias="EVAL_NUM_CASES")
    eval_models: str = Field(default="anthropic,nvidia", alias="EVAL_MODELS")
    eval_timeout_seconds: int = Field(default=120, alias="EVAL_TIMEOUT_SECONDS")

    # Security
    prompt_injection_detection: bool = Field(default=True, alias="PROMPT_INJECTION_DETECTION")
    max_prompt_length: int = Field(default=8000, alias="MAX_PROMPT_LENGTH")
    rate_limit_requests: int = Field(default=100, alias="RATE_LIMIT_REQUESTS")
    rate_limit_window_seconds: int = Field(default=60, alias="RATE_LIMIT_WINDOW_SECONDS")

    # MCP
    mcp_enabled: bool = Field(default=True, alias="MCP_ENABLED")
    mcp_transport: Literal["stdio", "sse"] = Field(default="stdio", alias="MCP_TRANSPORT")

    @field_validator("knowledge_brain_db_path", "inbox_agent_db_path", "meeting_intelligence_db_path", mode="before")
    @classmethod
    def ensure_data_dir(cls, v: str | Path) -> Path:
        path = Path(v)
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    @property
    def high_risk_categories(self) -> set[str]:
        return {c.strip() for c in self.ia_high_risk_categories.split(",") if c.strip()}

    @property
    def eval_model_list(self) -> list[str]:
        return [m.strip() for m in self.eval_models.split(",") if m.strip()]

    @property
    def complexity_multipliers(self) -> dict[str, float]:
        import json
        return json.loads(self.mi_complexity_multipliers)


@lru_cache
def get_settings() -> Settings:
    """Get cached settings instance."""
    return Settings()