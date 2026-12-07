"""Strict Pydantic v2 schema for the multi-page Executive PDF & Agent-to-Agent Report JSON."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from src.schemas.common import ConfidenceAssessment, SourceCitation, utc_now_iso


class DateRangeForecast(BaseModel):
    earliest: str
    likely: str
    latest: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    needs_human_review: bool = False
    basis: str = ""


class CitedKPI(BaseModel):
    key: str
    label: str
    value: Optional[float] = None
    formatted: str
    unit: str = ""
    delta_text: str = ""
    tone: Literal["neutral", "ok", "warn", "risk"] = "neutral"
    formula: str
    citations: list[SourceCitation] = Field(default_factory=list)


class TocEntry(BaseModel):
    section_num: str
    title: str
    page_num: int = 1


class ReportMeta(BaseModel):
    report_id: str
    job_id: str
    project_id: str
    project_name: str
    client_name: str
    report_date: str
    simulated_day_range: str
    revision: str
    currency: Literal["INR"] = "INR"
    gst_note: str = "All amounts in Indian Rupees (excl. GST)."
    prepared_by: str = "Amber Computer"
    state_hash: str
    generated_at: str = Field(default_factory=utc_now_iso)


class DecisionPrompt(BaseModel):
    priority: int
    title: str
    owner: str
    deadline: str
    impact: str
    irreversible: bool = False
    citations: list[SourceCitation] = Field(default_factory=list)


class CoverSummarySection(BaseModel):
    verdict: Literal["ON TRACK", "AT RISK", "DELAYED"]
    verdict_detail: str
    contract_start_date: str
    contract_finish_date: str
    forecast_finish_range: DateRangeForecast
    forecast_delay_days_earliest: int
    forecast_delay_days_likely: int
    forecast_delay_days_latest: int
    kpis: list[CitedKPI]
    executive_summary_narrative: str
    decisions_needed: list[DecisionPrompt]
    toc: list[TocEntry] = Field(default_factory=list)


class PackageProgressRow(BaseModel):
    package_id: str
    package_name: str
    planned_pct: float
    actual_pct: float
    variance_pct: float
    activities_done: int
    activities_total: int
    status: Literal["ON_TRACK", "SLIGHT_LAG", "AT_RISK", "NOT_STARTED", "COMPLETED"]
    citations: list[SourceCitation] = Field(default_factory=list)


class SCurvePoint(BaseModel):
    month: str
    planned_pct: float
    actual_pct: Optional[float] = None


class MilestoneRow(BaseModel):
    activity_id: str
    name: str
    package_name: str
    status: Literal["DONE", "IN_PROGRESS", "NOT_STARTED"]
    planned_date: str
    actual_or_forecast_date: str
    is_critical_path: bool
    citation: SourceCitation


class FloorReportRow(BaseModel):
    floor_id: str
    floor_number: int
    is_roof: bool = False
    short_label: str
    name: str
    status: Literal["BUILT", "IN_PROGRESS", "REMAINING"]
    plain_status: str
    pct_complete: float
    product_count: int
    delay_count: int
    work_done: list[str] = Field(default_factory=list)
    work_remaining: list[str] = Field(default_factory=list)


class TodayAndToDateSection(BaseModel):
    report_date: str
    simulated_day: int
    done_today: list[str]
    done_since_beginning: list[str]
    milestones_completed_count: int
    milestones_total_count: int
    floors_built: int
    floors_in_progress: int
    floors_total: int
    deliveries_received_count: int
    pos_issued_count: int
    total_paid_inr: int
    emails_sent_count: int
    vendor_replies_received_count: int
    waiting_vendor_replies_count: int
    citations: list[SourceCitation] = Field(default_factory=list)


class WorkCompletedSection(BaseModel):
    overall_planned_pct: float
    overall_actual_pct: float
    variance_pct: float
    floors_built: int = 0
    floors_in_progress: int = 0
    floors_total: int = 6
    floors: list[FloorReportRow] = Field(default_factory=list)
    calculation_method: str
    calculation_sources: list[SourceCitation]
    packages: list[PackageProgressRow]
    s_curve: list[SCurvePoint]
    milestones: list[MilestoneRow]


class DelayItem(BaseModel):
    delay_id: str
    material_id: str = ""
    material_or_equipment: str
    package_id: str
    package_name: str
    activity_id: str
    vendor_id: str = ""
    vendor_name: str
    planned_date: str
    forecast_range: DateRangeForecast
    days_late: int
    is_critical_path: bool
    root_cause_category: str
    root_cause_detail: str
    impact_on_finish_days: int
    confidence: float = Field(..., ge=0.0, le=1.0)
    needs_human_review: bool = False
    certainty: Literal["KNOWN", "SUSPECTED"]
    evidence_summary: str
    citations: list[SourceCitation]


class DelayCauseAttribution(BaseModel):
    cause: str
    total_days_late: int
    critical_impact_days: int
    item_count: int
    contains_suspected: bool = False


class DelayVendorAttribution(BaseModel):
    vendor_id: str
    vendor_name: str
    total_days_late: int
    critical_impact_days: int
    item_count: int
    contains_suspected: bool = False


class GanttBarItem(BaseModel):
    activity_id: str
    label: str
    package_name: str
    planned_start: str
    planned_finish: str
    forecast_earliest: str
    forecast_likely: str
    forecast_latest: str
    milestone_target: str
    is_critical_path: bool
    total_float_days: int
    days_late: int


class DelayAnalysisSection(BaseModel):
    delay_narrative: str
    known_causes: list[DelayItem]
    suspected_causes: list[DelayItem]
    delay_by_cause: list[DelayCauseAttribution]
    delay_by_vendor: list[DelayVendorAttribution] = Field(default_factory=list)
    gantt_bars: list[GanttBarItem]


class MaterialStatusRow(BaseModel):
    material_id: str
    item: str
    package_id: str
    package_name: str
    quantity_display: str
    qty_needed: int = 1
    qty_installed: int = 0
    qty_on_site: int = 0
    qty_in_transit: int = 0
    qty_ordered: int = 0
    qty_to_buy: int = 0
    unit: str = "unit"
    plain_status: str = ""
    vendor_name: str
    po_number: str  # "Not issued" if none
    order_date: str  # "Not ordered" if none
    expected_delivery_range: str  # earliest -> likely -> latest or "Data not available"
    required_on_site_date: str
    float_days: int
    cost_inr: int
    status: Literal["DELIVERED", "IN_TRANSIT", "ORDERED", "SUBMITTAL_PENDING", "YET_TO_BUY"]
    status_flag: Literal["OK", "WATCH", "RISK", "PAST_ORDER_DEADLINE"]
    latest_safe_order_date: Optional[str] = None
    days_past_safe_order: Optional[int] = None
    citations: list[SourceCitation]


class MaterialsStatusSection(BaseModel):
    status_counts: dict[str, int]
    delivered: list[MaterialStatusRow]
    in_transit: list[MaterialStatusRow]
    ordered: list[MaterialStatusRow]
    submittal_pending: list[MaterialStatusRow]
    yet_to_buy: list[MaterialStatusRow]
    past_safe_order_alerts: list[MaterialStatusRow]


class VendorPriorHistoryEntry(BaseModel):
    project: str
    period: str
    po_count: int
    total_value_inr: int


class VendorDirectoryRow(BaseModel):
    vendor_id: str
    vendor_name: str
    category: str
    items_supplied: list[str]
    po_count: int
    total_po_value_inr: int
    paid_inr: int
    outstanding_inr: int
    spend_share_pct: float
    on_time_delivery_rate: Optional[float] = None
    on_time_display: str  # e.g. "88%" or "Data not available"
    avg_lead_time_days: Optional[int] = None
    open_issues_count: int
    reliability_flag: Literal["RELIABLE", "MONITOR", "AT_RISK", "INSUFFICIENT_DATA"]
    prior_history: list[VendorPriorHistoryEntry] = Field(default_factory=list)
    prior_history_note: str  # "No prior history in the dataset" if empty
    citations: list[SourceCitation]


class VendorsSection(BaseModel):
    total_vendors: int
    top_vendor_name: str
    top_vendor_share_pct: float
    directory: list[VendorDirectoryRow]


class PackageCostRow(BaseModel):
    package_id: str
    package_name: str
    budget_inr: int
    committed_inr: int
    invoiced_inr: int
    spent_inr: int
    remaining_budget_inr: int
    forecast_inr: int
    variance_inr: int
    variance_pct: float
    citations: list[SourceCitation]


class DelayCostExposure(BaseModel):
    available: bool
    daily_rate_inr: Optional[int] = None
    basis: str
    exposure_earliest_inr: Optional[int] = None
    exposure_likely_inr: Optional[int] = None
    exposure_latest_inr: Optional[int] = None
    display_text: str
    citations: list[SourceCitation] = Field(default_factory=list)


class CostBudgetSection(BaseModel):
    currency: Literal["INR"] = "INR"
    gst_note: str = "All amounts exclude GST (excl. GST)."
    total_budget_inr: int
    committed_inr: int
    invoiced_inr: int
    spent_to_date_inr: int
    remaining_budget_inr: int
    forecast_at_completion_inr: int
    variance_inr: int
    variance_pct: float
    reconciliation_verified: bool
    packages: list[PackageCostRow]
    cost_of_delay: DelayCostExposure
    citations: list[SourceCitation]


class ForecastScenario(BaseModel):
    name: str
    description: str
    finish_range: DateRangeForecast
    delay_days_likely: int
    recovered_days: int
    incremental_cost_inr: int
    within_budget: bool
    citations: list[SourceCitation] = Field(default_factory=list)


class FinishForecastSection(BaseModel):
    direct_answer: Literal["Yes", "No", "At risk"]
    contract_finish_date: str
    forecast_finish_range: DateRangeForecast
    forecast_narrative: str
    what_went_well: list[str] = Field(default_factory=list)
    main_risks: list[str] = Field(default_factory=list)
    scenarios: list[ForecastScenario]
    conditions_for_on_time: list[str]
    citations: list[SourceCitation]


class RecommendedActionRow(BaseModel):
    priority: int
    action_id: str
    title: str
    owner: str
    deadline: str
    expected_days_recovered: int
    cost_impact_display: str
    requires_human_approval: bool
    irreversible: bool
    approval_status: Literal["APPROVED", "PENDING", "NOT_REQUIRED", "REJECTED"]
    citations: list[SourceCitation]


class ApprovalSummaryRow(BaseModel):
    approval_id: str
    action_type: str
    summary: str
    status: str
    irreversible: bool
    decided_by: str
    note: str


class ActionsApprovalsSection(BaseModel):
    recommended_actions: list[RecommendedActionRow]
    approvals_given: list[ApprovalSummaryRow]
    approvals_pending: list[ApprovalSummaryRow]
    waiting_vendor_replies: list[dict[str, str]] = Field(default_factory=list)


class AgentTrailSection(BaseModel):
    plan_versions_count: int
    plan_summary: list[str]
    specialists_executed: list[dict[str, str | int | float]]
    verification_passed_count: int
    verification_flagged_count: int
    disagreements_caught: list[dict[str, str]]
    restarts_survived: int
    duplicate_actions_executed: int
    duplicates_blocked_by_lock: int
    models_used: list[str]
    total_llm_calls: int
    total_tokens_in: int
    total_tokens_out: int
    total_cost_inr: float
    fx_rate_inr: float = 84.0
    total_latency_ms: int
    sources_appendix: list[SourceCitation]
    assumptions: list[str]
    limitations: list[str]
    overall_confidence: ConfidenceAssessment


class ExecutiveReport(BaseModel):
    """Complete 10-section structured project report JSON (INR, excl. GST)."""
    schema_version: str = "3.0.0"
    currency: Literal["INR"] = "INR"
    meta: ReportMeta
    cover: CoverSummarySection
    today_and_to_date: TodayAndToDateSection
    work_completed: WorkCompletedSection
    delay_analysis: DelayAnalysisSection
    materials_status: MaterialsStatusSection
    vendors: VendorsSection
    cost_and_budget: CostBudgetSection
    finish_forecast: FinishForecastSection
    actions_and_approvals: ActionsApprovalsSection
    agent_trail: AgentTrailSection
