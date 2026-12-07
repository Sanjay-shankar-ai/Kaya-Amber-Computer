"""Pydantic v2 schema for the final structured JobReport deliverable."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from src.schemas.common import ConfidenceAssessment, RunTelemetry, SourceCitation, utc_now_iso
from src.schemas.governance import ApprovalRequest, DisagreementRecord, VerificationRecord
from src.schemas.planning import TaskGraph


class StepExecutionTrailItem(BaseModel):
    step_id: str
    plan_version: int
    title: str
    step_kind: str
    actor: str
    status: str
    confidence: Optional[float] = None
    idempotency_key: Optional[str] = None
    output_summary: Optional[str] = None
    citations_count: int = 0


class JobReport(BaseModel):
    job_id: str
    objective: str
    status: Literal["COMPLETED", "WAITING_HUMAN", "PARTIAL_HANDOFF", "FAILED"]
    simulated_days_elapsed: int
    as_of_sim_day: int
    as_of_date: str
    executive_summary: str = Field(
        ..., description="Concise next-day action brief a site PM or procurement lead can act on immediately"
    )
    recommended_next_day_actions: list[str] = Field(default_factory=list)
    plan_versions: list[TaskGraph] = Field(default_factory=list)
    step_execution_trail: list[StepExecutionTrailItem] = Field(default_factory=list)
    verification_trail: list[VerificationRecord] = Field(default_factory=list)
    disagreements: list[DisagreementRecord] = Field(default_factory=list)
    executed_actions: list[dict[str, Any]] = Field(default_factory=list)
    skipped_duplicate_actions: list[dict[str, Any]] = Field(default_factory=list)
    pending_human_handoffs: list[ApprovalRequest] = Field(default_factory=list)
    structured_findings: dict[str, Any] = Field(default_factory=dict)
    missing_data_flags: list[str] = Field(default_factory=list)
    citations: list[SourceCitation] = Field(default_factory=list)
    overall_confidence: ConfidenceAssessment
    telemetry: RunTelemetry
    generated_at: str = Field(default_factory=utc_now_iso)
