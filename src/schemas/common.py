"""Shared Pydantic v2 schemas for citations, confidence, and telemetry."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class SourceCitation(BaseModel):
    source_type: Literal[
        "pdf", "csv", "excel", "json", "email", "schedule", "bid", "vendor_registry", "postgres"
    ]
    document: str = Field(
        ..., description="Relative path inside data_dir, e.g. specs/SPEC-26-24-13-480V-Switchgear.pdf"
    )
    locator: str = Field(
        ..., description="Exact pointer: page=2, row=14, email_id=EML-012, activity_id=ACT-104, or vendor_id=VND-001"
    )
    excerpt: str = Field(..., max_length=400, description="Short verbatim snippet from the cited source")
    verified: bool = Field(
        default=False, description="Set True ONLY after programmatic ground-truth verification passes"
    )


class ConfidenceAssessment(BaseModel):
    score: float = Field(..., ge=0.0, le=1.0)
    rationale: str
    missing_data: list[str] = Field(default_factory=list)
    requires_human_handoff: bool = False


class LLMCallTelemetry(BaseModel):
    job_id: str
    step_id: Optional[str] = None
    node_name: str
    provider: str
    model_name: str
    tier: Literal["strong", "cheap"]
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    cost_usd: float = 0.0
    cache_hit: bool = False
    degraded_from_model: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)


class RunTelemetry(BaseModel):
    models_used: list[str] = Field(default_factory=list)
    total_llm_calls: int = 0
    cache_hits: int = 0
    degraded_calls: int = 0
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_cost_usd: float = 0.0
    total_latency_ms: int = 0
    breakdown_by_model: dict[str, dict] = Field(default_factory=dict)
