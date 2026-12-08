"""Environment-driven configuration for Amber Computer."""
from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    # Provider-agnostic LLM configuration (Groq GPT-OSS 120B / Google Gemini dual-key)
    llm_provider: Literal["openai", "anthropic", "google", "groq", "openrouter", "openai_compatible"] = Field(
        default="google", alias="LLM_PROVIDER"
    )
    strong_model: str = Field(
        default="gemini-4-hydrogen",
        validation_alias=AliasChoices("LLM_STRONG_MODEL", "STRONG_MODEL"),
    )
    cheap_model: str = Field(
        default="gemini-3.5-flash-lite",
        validation_alias=AliasChoices("LLM_CHEAP_MODEL", "CHEAP_MODEL"),
    )
    fallback_model: str = Field(
        default="gemini-3.5-flash-lite",
        validation_alias=AliasChoices("LLM_FALLBACK_MODEL", "FALLBACK_MODEL"),
    )

    # API Keys (NEVER logged or committed; keep both Gemini and Groq keys supported)
    google_api_key: Optional[str] = Field(
        default=None,
        validation_alias=AliasChoices("GEMINI_API_KEY", "GOOGLE_API_KEY"),
    )
    groq_api_key: Optional[str] = Field(default=None, alias="GROQ_API_KEY")
    openai_api_key: Optional[str] = Field(default=None, alias="OPENAI_API_KEY")
    anthropic_api_key: Optional[str] = Field(default=None, alias="ANTHROPIC_API_KEY")
    openrouter_api_key: Optional[str] = Field(default=None, alias="OPENROUTER_API_KEY")
    llm_base_url: Optional[str] = Field(default=None, alias="LLM_BASE_URL")

    # Rate limits, startup validation, caching & fallback governance (#5C)
    llm_validate_models_on_startup: bool = Field(default=True, alias="LLM_VALIDATE_MODELS_ON_STARTUP")
    llm_cache_enabled: bool = Field(default=True, alias="LLM_CACHE_ENABLED")
    llm_cache_dir: Path = Field(default=Path("./data/llm_cache"), alias="LLM_CACHE_DIR")
    llm_max_concurrency: int = Field(default=3, ge=1, le=32, alias="LLM_MAX_CONCURRENCY")
    llm_max_retries: int = Field(default=3, ge=0, le=8, alias="LLM_MAX_RETRIES")
    llm_degraded_confidence_penalty: float = Field(
        default=0.15, ge=0.0, le=0.5, alias="LLM_DEGRADED_CONFIDENCE_PENALTY"
    )

    # Governance & confidence thresholds
    confidence_threshold: float = Field(default=0.75, ge=0.0, le=1.0, alias="CONFIDENCE_THRESHOLD")
    max_step_retries: int = Field(default=2, ge=0, le=5, alias="MAX_STEP_RETRIES")
    max_chat_messages: int = Field(default=6, ge=2, le=30, alias="MAX_CHAT_MESSAGES")

    # Currency & LLM cost display conversion (INR everywhere; configurable USD->INR rate)
    currency: Literal["INR"] = "INR"
    usd_inr_rate: float = Field(default=84.0, gt=0.0, alias="USD_INR_RATE")

    # Storage & workspace paths (Supabase PostgreSQL 17 ONLY — no local SQLite)
    data_dir: Path = Field(default=Path("./data"), alias="DATA_DIR")
    database_url: Optional[str] = Field(default=None, alias="DATABASE_URL")
    pg_schema: Optional[str] = Field(default=None, alias="PG_SCHEMA")
    state_db_path: Path = Field(default=Path("./data/postgres.remote"), alias="STATE_DB_PATH")
    checkpoint_db_path: Path = Field(default=Path("./data/postgres_checkpoints.remote"), alias="CHECKPOINT_DB_PATH")
    action_log_jsonl_path: Path = Field(default=Path("./logs/actions.jsonl"), alias="ACTION_LOG_JSONL_PATH")
    manifests_dir: Path = Field(default=Path("./manifests"), alias="MANIFESTS_DIR")

    @field_validator("database_url", mode="before")
    @classmethod
    def _clean_database_url(cls, v: Any) -> Optional[str]:
        if v is None:
            return None
        s = str(v).strip().strip('"').strip("'").strip()
        return s or None

    # Unified Single FastMCP Server transport (port 8100 hosts orchestrator + all 6 specialist agents)
    mcp_transport: Literal["stdio", "http"] = Field(default="stdio", alias="MCP_TRANSPORT")
    amber_mcp_url: str = Field(
        default="http://localhost:8100/mcp", alias="AMBER_MCP_URL"
    )
    spec_compliance_mcp_url: str = Field(
        default="http://localhost:8100/mcp", alias="SPEC_COMPLIANCE_MCP_URL"
    )
    schedule_risk_mcp_url: str = Field(
        default="http://localhost:8100/mcp", alias="SCHEDULE_RISK_MCP_URL"
    )
    bid_leveling_mcp_url: str = Field(
        default="http://localhost:8100/mcp", alias="BID_LEVELING_MCP_URL"
    )
    vendor_comms_mcp_url: str = Field(
        default="http://localhost:8100/mcp", alias="VENDOR_COMMS_MCP_URL"
    )

    # Simulated clock start date (Day 1)
    project_start_date: str = Field(default="2026-08-10", alias="PROJECT_START_DATE")

    # Optional real SMTP email dispatch (STRICTLY OFF by default — simulated outbox used)
    enable_real_email_send: bool = Field(default=False, alias="ENABLE_REAL_EMAIL_SEND")
    smtp_host: Optional[str] = Field(default=None, alias="SMTP_HOST")
    smtp_port: int = Field(default=587, alias="SMTP_PORT")
    smtp_user: Optional[str] = Field(default=None, alias="SMTP_USER")
    smtp_password: Optional[str] = Field(default=None, alias="SMTP_PASSWORD")
    smtp_from_email: str = Field(default="procurement@ambercomputer.in", alias="SMTP_FROM_EMAIL")

    # API settings & CORS (comma-separated origins, or * for dev/open access)
    api_host: str = Field(default="0.0.0.0", alias="API_HOST")
    api_port: int = Field(default=8100, alias="API_PORT")
    cors_origins: str = Field(default="*", alias="CORS_ORIGINS")

    def resolve_paths(self, root: Optional[Path] = None) -> "Settings":
        base = root or Path(os.getcwd())
        on_vercel = bool(os.getenv("VERCEL"))
        for attr in (
            "data_dir",
            "state_db_path",
            "checkpoint_db_path",
            "action_log_jsonl_path",
            "manifests_dir",
            "llm_cache_dir",
        ):
            val = getattr(self, attr)
            if on_vercel and attr in ("action_log_jsonl_path", "llm_cache_dir") and not val.is_absolute():
                sub = "logs/actions.jsonl" if attr == "action_log_jsonl_path" else "llm_cache"
                setattr(self, attr, Path("/tmp/amber") / sub)
            elif not val.is_absolute():
                setattr(self, attr, (base / val).resolve())
        return self


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings().resolve_paths()
