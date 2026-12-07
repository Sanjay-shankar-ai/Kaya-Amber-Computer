"""Pydantic v2 schemas for approvals, audit logging, verification, and disagreements."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from src.schemas.common import SourceCitation, utc_now_iso


ApprovalReason = Literal["irreversible_action", "low_confidence", "specialist_conflict"]
ApprovalStatus = Literal["PENDING", "APPROVED_PENDING_SEND", "APPROVED", "REJECTED", "OVERRIDDEN"]


class ApprovalRequest(BaseModel):
    approval_id: str
    job_id: str
    step_id: str
    reason: ApprovalReason
    summary: str
    proposed_action: dict[str, Any]
    idempotency_key: Optional[str] = None
    confidence: float = Field(..., ge=0.0, le=1.0)
    citations: list[SourceCitation] = Field(default_factory=list)
    status: ApprovalStatus = "PENDING"
    human_note: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
    decided_at: Optional[str] = None


class HumanDecision(BaseModel):
    decision: Literal["approve", "reject", "override"]
    note: str = ""
    override_payload: Optional[dict[str, Any]] = None


class DisagreementRecord(BaseModel):
    conflict_id: str
    job_id: str
    entity_id: str
    specialist_a: str
    claim_a: str
    sources_a: list[SourceCitation] = Field(default_factory=list)
    specialist_b: str
    claim_b: str
    sources_b: list[SourceCitation] = Field(default_factory=list)
    status: Literal[
        "DETECTED", "RESOLVED_BY_EVIDENCE", "ESCALATED_TO_HUMAN", "HUMAN_RESOLVED"
    ] = "DETECTED"
    resolution_rationale: Optional[str] = None
    approval_id: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class VerificationRecord(BaseModel):
    step_id: str
    actor: str
    schema_valid: bool
    sources_verified: bool
    unverified_sources: list[str] = Field(default_factory=list)
    fabricated_entities_blocked: list[str] = Field(default_factory=list)
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    passed_threshold: bool
    disagreement_ids: list[str] = Field(default_factory=list)
    notes: str = ""


class ActionLogEntry(BaseModel):
    log_id: Optional[int] = None
    job_id: str
    step_id: Optional[str] = None
    simulated_day: int
    actor: str
    action_type: str
    idempotency_key: Optional[str] = None
    status: Literal["STARTED", "EXECUTED", "SKIPPED_DUPLICATE", "FAILED", "REJECTED"]
    request: dict[str, Any] = Field(default_factory=dict)
    response: Optional[dict[str, Any]] = None
    approval_id: Optional[str] = None
    latency_ms: int = 0
    cost_usd: float = 0.0
    created_at: str = Field(default_factory=utc_now_iso)
