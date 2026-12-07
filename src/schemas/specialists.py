"""Pydantic v2 contracts for independent MCP specialist servers."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from src.schemas.common import ConfidenceAssessment, SourceCitation


# ---------------------------------------------------------------------------
# Specialist (a): spec-compliance-checker
# ---------------------------------------------------------------------------
class RequirementCheck(BaseModel):
    requirement_id: str
    requirement_name: str
    spec_requirement: str
    submittal_value: Optional[str] = Field(
        default=None, description="Verbatim value from submittal/bid, or None if missing (never fabricated)"
    )
    status: Literal["COMPLIES", "DEVIATES", "MISSING_DATA"]
    severity: Literal["CRITICAL", "MAJOR", "MINOR"]
    spec_citation: SourceCitation
    submittal_citation: Optional[SourceCitation] = None
    notes: str


class ComplianceReport(BaseModel):
    specialist_id: Literal["spec-compliance-checker"] = "spec-compliance-checker"
    entity_id: str
    spec_document: str
    submittal_document: str
    overall_status: Literal["COMPLIES", "DEVIATES", "INCOMPLETE"]
    checks: list[RequirementCheck]
    citations: list[SourceCitation]
    confidence: ConfidenceAssessment


# ---------------------------------------------------------------------------
# Specialist (b): schedule-risk-scorer
# ---------------------------------------------------------------------------
class ScheduleRiskItem(BaseModel):
    entity_id: str
    item_name: str
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = None
    linked_activity_ids: list[str] = Field(default_factory=list)
    is_critical_path: bool = False
    days_overdue: int = 0
    total_float_days: int = 0
    projected_slip_days: int = 0
    breaches_target_milestone: bool = False
    target_milestone_date: Optional[str] = None
    projected_delivery_date: Optional[str] = None
    risk_level: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    risk_score: float = Field(..., ge=0.0, le=100.0)
    reason: str
    citations: list[SourceCitation]


class ScheduleRiskReport(BaseModel):
    specialist_id: Literal["schedule-risk-scorer"] = "schedule-risk-scorer"
    as_of_date: str
    scope_description: str
    ranked_risks: list[ScheduleRiskItem]
    critical_path_threats: list[str] = Field(default_factory=list)
    citations: list[SourceCitation]
    confidence: ConfidenceAssessment


# ---------------------------------------------------------------------------
# Specialist (c): bid-leveling-specialist
# ---------------------------------------------------------------------------
class CitedNumber(BaseModel):
    """Per-number provenance record linking a commercial/technical figure to exact source citations."""

    metric: str
    label: str
    value_display: str
    numeric_value: Optional[int] = None
    formula: Optional[str] = None
    citations: list[SourceCitation] = Field(default_factory=list)


class HiddenExclusion(BaseModel):
    item: str
    allowance_key: Optional[str] = None
    estimated_add_cost_inr: Optional[int] = Field(
        default=None, description="Estimated integer-rupee cost add if documented in project allowance; None if unpriced"
    )
    impact_note: str
    citation: SourceCitation
    allowance_citation: Optional[SourceCitation] = None


class LeveledBid(BaseModel):
    bid_id: str
    vendor_id: str
    vendor_name: str
    model_number: Optional[str] = None
    base_price_inr: Optional[int] = None
    total_exclusions_inr: int = 0
    leveled_price_inr: Optional[int] = None
    within_budget: Optional[bool] = None
    quoted_delivery_date: Optional[str] = None
    meets_target_date: Optional[bool] = None
    scope_completeness_pct: float = Field(..., ge=0.0, le=100.0)
    hidden_exclusions: list[HiddenExclusion] = Field(default_factory=list)
    spec_flags: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    cited_numbers: list[CitedNumber] = Field(default_factory=list)
    citations: list[SourceCitation] = Field(default_factory=list)


class BidLevelingReport(BaseModel):
    specialist_id: Literal["bid-leveling-specialist"] = "bid-leveling-specialist"
    currency: Literal["INR"] = "INR"
    package_id: str
    budget_limit_inr: int
    budget_citation: Optional[SourceCitation] = None
    target_date: str
    common_scope_items: list[str]
    leveled_bids: list[LeveledBid]
    recommended_vendor_id: Optional[str] = Field(
        default=None, description="None if incomplete data or unresolved trade-off requires human review"
    )
    recommended_vendor_name: Optional[str] = None
    recommendation_rationale: str
    cited_numbers: list[CitedNumber] = Field(default_factory=list)
    citations: list[SourceCitation] = Field(default_factory=list)
    confidence: ConfidenceAssessment


# ---------------------------------------------------------------------------
# Optional Specialist (d): vendor-comms-drafter
# ---------------------------------------------------------------------------
class VendorEmailDraft(BaseModel):
    specialist_id: Literal["vendor-comms-drafter"] = "vendor-comms-drafter"
    entity_id: str
    vendor_id: str
    vendor_name: str
    to_email: str
    subject: str
    body: str
    referenced_facts: list[str]
    citations: list[SourceCitation]
    confidence: ConfidenceAssessment


# ---------------------------------------------------------------------------
# Specialist (e): risk-assessment-agent
# ---------------------------------------------------------------------------
class RiskFinding(BaseModel):
    risk_id: str
    category: Literal[
        "SCHEDULE_CASCADE",
        "COST_OVERRUN",
        "PRICE_HIKE",
        "VENDOR_RELIABILITY",
        "SAFETY_COMPLIANCE",
        "APPROVAL_BLOCKER",
    ]
    entity_id: str
    title: str
    severity: Literal["CRITICAL", "HIGH", "MEDIUM", "LOW"]
    financial_exposure_inr: int = 0
    schedule_impact_days: int = 0
    root_cause: Optional[str] = None
    owner: Optional[str] = None
    linked_dependencies: list[str] = Field(default_factory=list)
    mitigation: str
    citations: list[SourceCitation] = Field(default_factory=list)


class RiskAssessmentReport(BaseModel):
    specialist_id: Literal["risk-assessment-agent"] = "risk-assessment-agent"
    as_of_date: str
    scope_query: str
    findings: list[RiskFinding]
    total_exposure_inr: int = 0
    summary: str
    citations: list[SourceCitation] = Field(default_factory=list)
    confidence: ConfidenceAssessment


# ---------------------------------------------------------------------------
# Specialist (f): document-intelligence-agent
# ---------------------------------------------------------------------------
class DocumentFinding(BaseModel):
    doc_id: str
    document: str
    finding_type: Literal["SPEC_FACT", "MISSING_DOCUMENT", "SAFETY_INSPECTION", "EXCEL_ROW", "EMAIL_EVIDENCE", "RAG_MATCH"]
    title: str
    details: str
    status: Optional[str] = None
    citations: list[SourceCitation] = Field(default_factory=list)


class DocumentIntelligenceReport(BaseModel):
    specialist_id: Literal["document-intelligence-agent"] = "document-intelligence-agent"
    query: str
    findings: list[DocumentFinding]
    missing_documents: list[str] = Field(default_factory=list)
    summary: str
    citations: list[SourceCitation] = Field(default_factory=list)
    confidence: ConfidenceAssessment
