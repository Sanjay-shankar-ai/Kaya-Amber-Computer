"""Pydantic v2 schemas for Amber Computer's Query-Driven Chat, Conversations & Pending Proactivity API."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from src.schemas.common import ConfidenceAssessment, SourceCitation, utc_now_iso

ChatIntent = Literal[
    "conversational",
    "reminders",
    "materials_status",
    "delay_analysis",
    "vendor_decision",
    "product_sourcing",
    "vendor_followup_email",
    "generate_report",
    "vendor_info",
    "cost_budget",
    "floor_product_question",
    "document_memory_question",
    "general_project_question",
    "out_of_scope",
]


class ProjectHighlightTarget(BaseModel):
    """Points the interactive Project View to highlight/open a floor or product."""

    kind: Literal["floor", "product"]
    id: str
    label: str


class RecoveryNotice(BaseModel):
    """Subtle plain-language notice emitted after a process restart/crash recovery."""

    resumed: bool = False
    boot_id: Optional[str] = None
    badge: Optional[str] = None
    summary: Optional[str] = None
    recovered_sends: int = 0
    duplicates_prevented: int = 0
    waiting_items: list[dict[str, Any]] = Field(default_factory=list)


ProductFilter = Literal[
    "available_on_site",
    "installed",
    "yet_to_arrive",
    "in_transit",
    "ordered",
    "yet_to_buy",
    "delayed",
    "all",
]


class GroundedChatAnswer(BaseModel):
    """Structured LLM output for grounded, plain-English chat responses."""

    answer_text: str = Field(
        ...,
        min_length=10,
        description=(
            "Direct, plain-English answer strictly from VERIFIED_PROJECT_DATA. "
            "Use plain names with codes in parentheses, INR (₹) excl. GST, and DD-MM-YYYY dates. "
            "Concise 2-4 sentences or a 1-line summary plus short '- ' bullets."
        ),
    )
    details_text: Optional[str] = Field(
        default=None,
        description="Optional structured supporting breakdown shown when the user clicks 'Show details'.",
    )


class IntentClassification(BaseModel):
    """Structured output returned by the LLM Intent Router."""

    intent: ChatIntent = Field(
        ...,
        description=(
            "Single best intent matching the user query: "
            "conversational (greetings like 'hello'/'hi', thanks, farewells, check-ins, or asking who Amber is / what Amber can do), "
            "reminders (asking to view, fetch, or check active reminders, pending items, waiting approvals, RFQs, budget alerts, or 'what I missed while away' — including typos like 'remainder'), "
            "materials_status (plural/inventory questions: what products are available, on site, installed, yet to arrive, in transit, ordered, not ordered yet, or full product list), "
            "delay_analysis (which items are delayed, taking too long, slipping, and why), "
            "vendor_decision (analyze vendor lists or quotes, compare prices/lead times, pick lowest-cost or fastest alternate vendor for delayed products, and draft approval email to contact them), "
            "vendor_followup_email (draft or send email to a vendor), "
            "generate_report (explicit request to generate/create/download a project report), "
            "vendor_info (vendor directory, reliability, lead times, past purchase history), "
            "cost_budget (budget, committed POs, spent so far, variance, cost of delay), "
            "floor_product_question (asking about ONE specific building floor, roof, floors built count, or ONE specific product/material code/equipment), "
            "document_memory_question (asking about uploaded PDFs/documents, notes, contracts, brochures, or saved vendor contact numbers/emails from uploaded files), "
            "general_project_question (other factual questions about Project Alpha schedule/specs/finish date), "
            "out_of_scope (unrelated to Project Alpha or asks for data absent from workspace)."
        ),
    )
    confidence: float = Field(..., ge=0.0, le=1.0)
    scope_summary: str = Field(
        default="",
        description="Short one-line description of what the user asked for.",
    )
    normalized_query: Optional[str] = Field(
        default=None,
        description="Clean corrected plain-English restatement fixing any spelling, shorthand, or grammar mistakes in the user message.",
    )
    target_entity: Optional[str] = Field(
        default=None,
        description="Optional floor ID/number (e.g. Floor 3, FLR-03, Roof), vendor name/ID, material code (MAT-013), or equipment keyword referenced.",
    )
    product_filter: Optional[ProductFilter] = Field(
        default=None,
        description="When asking about products/materials inventory, which subset the user asked for: available_on_site, installed, yet_to_arrive, in_transit, ordered, yet_to_buy, delayed, or all.",
    )
    report_period: Optional[str] = Field(
        default=None,
        description="Only when intent is generate_report: requested date or simulated day scope.",
    )
    needs_clarification: bool = Field(
        default=False,
        description="True ONLY when the query is genuinely ambiguous and needs one short clarifying question.",
    )
    clarifying_question: Optional[str] = Field(
        default=None,
        description="One concise plain-English clarifying question when needs_clarification is True.",
    )


class DelayedMaterialRow(BaseModel):
    material_id: str
    material_name: str
    package_name: str
    quantity_display: str
    vendor_id: str
    vendor_name: str
    vendor_email: str  # "" if missing in dataset
    po_number: str
    order_date: str
    required_on_site_date: str
    expected_delivery_range: str
    float_days: int
    days_late: int
    status: str
    plain_status: str = ""
    status_flag: str
    is_delayed_or_at_risk: bool
    reason: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    confidence_label: str = "High confidence"
    needs_human_review: bool = False
    cost_inr: int = 0
    latest_safe_order_date: Optional[str] = None
    floor_labels: list[str] = Field(default_factory=list)
    impact_tier: Literal["drives_finish", "watch", "has_float"] = "watch"
    drives_finish_date: bool = False
    impact_on_finish_days: int = 0
    is_confirmed: bool = True
    citations: list[SourceCitation] = Field(default_factory=list)


class KeyMetricTile(BaseModel):
    label: str
    value: str
    tone: Literal["default", "risk", "warning", "success"] = "default"


class SuspectedCauseNote(BaseModel):
    material_id: Optional[str] = None
    material_name: str
    vendor_name: str = "No vendor linked"
    vendor_id: Optional[str] = None
    summary: str
    missing_evidence: str = ""
    citations: list[SourceCitation] = Field(default_factory=list)


class SuggestedActionItem(BaseModel):
    action_id: Literal["draft_emails", "show_cost_impact", "generate_report", "review_pending"]
    label: str
    query: Optional[str] = None
    count: Optional[int] = None


class StructuredAnswerPayload(BaseModel):
    """5-part executive schedule/materials card sorted by finish-date impact."""

    card_kind: Literal["delay_analysis", "materials_status"]
    verdict_line: str
    forecast_finish_date: str = ""
    contract_finish_date: str = ""
    forecast_delay_days: int = 0
    key_numbers: list[KeyMetricTile] = Field(default_factory=list)
    top_drivers: list[DelayedMaterialRow] = Field(default_factory=list)
    other_items: list[DelayedMaterialRow] = Field(default_factory=list)
    suspected_causes: list[SuspectedCauseNote] = Field(default_factory=list)
    amber_suggests_text: str = ""
    suggested_actions: list[SuggestedActionItem] = Field(default_factory=list)
    pending_approvals_notice: Optional[str] = None
    follow_up_chips: list[str] = Field(default_factory=list)


class VendorEmailDraftApproval(BaseModel):
    approval_id: str
    material_id: str
    material_name: str
    quantity_display: str
    po_number: str
    vendor_id: str
    vendor_name: str
    to_email: Optional[str] = None
    subject: str
    body: str
    why: str
    response_deadline: str
    idempotency_key: str
    confidence: float = Field(..., ge=0.0, le=1.0)
    confidence_label: str = "High confidence"
    irreversible: bool = True
    needs_human_review: bool = False
    missing_contact: bool = False
    human_review_prompt: Optional[str] = None
    status: Literal["PENDING", "SENT", "REJECTED", "NEEDS_HUMAN_REVIEW", "WAITING_REPLY"] = "PENDING"
    sent_log_id: Optional[int] = None
    sent_message_id: Optional[str] = None
    citations: list[SourceCitation] = Field(default_factory=list)


class PendingItem(BaseModel):
    item_id: str
    kind: Literal["approval_email", "approval_gate", "vendor_reply"]
    title: str
    summary: str
    vendor_id: Optional[str] = None
    vendor_name: Optional[str] = None
    material_id: Optional[str] = None
    material_name: Optional[str] = None
    created_at: str = Field(default_factory=utc_now_iso)
    draft: Optional[VendorEmailDraftApproval] = None
    reply_email: Optional[dict[str, Any]] = None
    replan_summary: Optional[str] = None
    updated_range: Optional[dict[str, Any]] = None
    citations: list[SourceCitation] = Field(default_factory=list)


class ReportCardPayload(BaseModel):
    currency: Literal["INR"] = "INR"
    report_id: str
    job_id: str
    state_hash: str
    verdict: Literal["ON TRACK", "AT RISK", "DELAYED"]
    scope_confirmation: str
    report_date: str
    simulated_day_range: str
    contract_finish_date: str
    forecast_finish_range: str
    will_finish_on_time: str
    kpis: list[dict[str, str]]
    pdf_url: str
    docx_url: str = ""
    json_url: str
    title: str = ""
    project_name: str = ""
    filename: str = ""
    file_size_bytes: int = 0
    report_json: dict[str, Any]


class ChatQueryRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=2000)
    session_id: str = Field(default="CHAT-ALPHA-MAIN")
    conversation_id: Optional[str] = None
    user_id: Optional[str] = None
    use_llm: bool = Field(default=True)


class BidExclusionDetail(BaseModel):
    item: str
    estimated_add_cost_inr: Optional[int] = None
    impact_note: str
    citation: SourceCitation
    allowance_citation: Optional[SourceCitation] = None


class BidComparisonNumberCite(BaseModel):
    metric: str
    label: str
    value_display: str
    numeric_value: Optional[int] = None
    formula: Optional[str] = None
    citations: list[SourceCitation] = Field(default_factory=list)


class BidComparisonRow(BaseModel):
    rank: int
    bid_id: str
    vendor_id: str
    vendor_name: str
    model_number: Optional[str] = None
    status_label: str
    base_price_inr: Optional[int] = None
    exclusions_add_inr: int = 0
    leveled_price_inr: Optional[int] = None
    budget_delta_inr: Optional[int] = None
    within_budget: Optional[bool] = None
    quoted_delivery_date: Optional[str] = None
    meets_target_date: Optional[bool] = None
    scope_completeness_pct: float = 100.0
    exclusions: list[BidExclusionDetail] = Field(default_factory=list)
    spec_flags: list[str] = Field(default_factory=list)
    missing_fields: list[str] = Field(default_factory=list)
    cited_numbers: list[BidComparisonNumberCite] = Field(default_factory=list)
    citations: list[SourceCitation] = Field(default_factory=list)


class BidLevelingComparisonPayload(BaseModel):
    package_id: str
    bid_count: int
    currency: Literal["INR"] = "INR"
    budget_limit_inr: int
    target_date: str
    recommended_vendor_id: Optional[str] = None
    recommended_vendor_name: Optional[str] = None
    rationale: str
    common_scope_items: list[str] = Field(default_factory=list)
    bids: list[BidComparisonRow] = Field(default_factory=list)
    cited_numbers: list[BidComparisonNumberCite] = Field(default_factory=list)


class ChatQueryResponse(BaseModel):
    currency: Literal["INR"] = "INR"
    query_id: str
    session_id: str
    conversation_id: Optional[str] = None
    intent: ChatIntent
    intent_confidence: float = Field(..., ge=0.0, le=1.0)
    answer_text: str
    details_text: Optional[str] = None
    scope_note: Optional[str] = None
    needs_clarification: bool = False
    clarifying_question: Optional[str] = None
    highlight_target: Optional[ProjectHighlightTarget] = None
    materials_table: list[DelayedMaterialRow] = Field(default_factory=list)
    vendors_table: list[dict[str, Any]] = Field(default_factory=list)
    bid_comparison: Optional[BidLevelingComparisonPayload] = None
    cost_summary: Optional[dict[str, Any]] = None
    email_drafts: list[VendorEmailDraftApproval] = Field(default_factory=list)
    sourcing_result: Optional[dict[str, Any]] = None
    vendor_ranking: Optional[dict[str, Any]] = None
    risk_assessment: Optional[dict[str, Any]] = None
    po_preview: Optional[dict[str, Any]] = None
    report_card: Optional[ReportCardPayload] = None
    structured_card: Optional[StructuredAnswerPayload] = None
    steps_taken: list[str] = Field(default_factory=list)
    orchestrator_job_id: Optional[str] = None
    execution_trail: list[dict[str, Any]] = Field(default_factory=list)
    cost_meter: Optional[dict[str, Any]] = None
    rfq_barrier: Optional[dict[str, Any]] = None
    pending_count: int = 0
    citations: list[SourceCitation] = Field(default_factory=list)
    confidence: ConfidenceAssessment
    confidence_label: str = "High confidence"
    needs_human_review: bool = False
    log_id: Optional[int] = None
    created_at: str = Field(default_factory=utc_now_iso)


class SingleApprovalDecision(BaseModel):
    approval_id: str
    decision: Literal["send", "reject"]
    edited_subject: Optional[str] = None
    edited_body: Optional[str] = None
    note: str = ""


class BatchApprovalRequest(BaseModel):
    session_id: str = Field(default="CHAT-ALPHA-MAIN")
    conversation_id: Optional[str] = None
    user_id: Optional[str] = None
    decisions: list[SingleApprovalDecision] = Field(..., min_length=1)


class ApprovalExecutionItem(BaseModel):
    approval_id: str
    status: Literal["SENT", "REJECTED", "SKIPPED_DUPLICATE", "NEEDS_HUMAN_REVIEW"]
    vendor_id: str
    vendor_name: str
    to_email: Optional[str] = None
    confirmation_text: str
    waiting_status: Optional[str] = None
    log_id: Optional[int] = None
    message_id: Optional[str] = None
    idempotency_key: str


class BatchApprovalResponse(BaseModel):
    results: list[ApprovalExecutionItem]
    remaining_pending_count: int


class PendingListResponse(BaseModel):
    count: int
    items: list[PendingItem]
    waiting_replies_count: int = 0
    waiting_replies: list[dict[str, Any]] = Field(default_factory=list)
    recovery_notice: Optional[RecoveryNotice] = None
    simulated_day: int
    as_of_date: str


class CreateConversationRequest(BaseModel):
    conversation_id: Optional[str] = None
    session_id: str = Field(default="CHAT-ALPHA-MAIN")
    title: str = Field(default="New conversation", max_length=120)
    user_id: Optional[str] = None


class RenameConversationRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


class ConversationRecord(BaseModel):
    conversation_id: str
    session_id: str
    user_id: Optional[str] = "guest"
    title: str
    created_at: str
    updated_at: str
    message_count: int = 0


class ConversationMemoryState(BaseModel):
    """Persistent user-scoped conversation memory across multi-turn chats, restarts & LLM failovers."""

    conversation_id: str
    user_id: str = "guest"
    session_id: str = "CHAT-ALPHA-MAIN"
    active_vendor_ids: list[str] = Field(default_factory=list)
    active_vendor_names: list[str] = Field(default_factory=list)
    original_vendor_ids: list[str] = Field(default_factory=list)
    original_vendor_names: list[str] = Field(default_factory=list)
    recommended_vendor_ids: list[str] = Field(default_factory=list)
    recommended_offers: list[dict[str, Any]] = Field(default_factory=list)
    recommendation_order: list[str] = Field(default_factory=list)
    selected_offer: Optional[dict[str, Any]] = None
    last_po_preview: Optional[dict[str, Any]] = None
    last_rfq_ids: list[str] = Field(default_factory=list)
    last_eligibility_evaluation: Optional[dict[str, Any]] = None
    last_mitigation_strategies: list[dict[str, Any]] = Field(default_factory=list)
    last_citations: list[dict[str, Any]] = Field(default_factory=list)
    active_material_ids: list[str] = Field(default_factory=list)
    active_material_specs: list[dict[str, Any]] = Field(default_factory=list)
    active_po_numbers: list[str] = Field(default_factory=list)
    active_package_ids: list[str] = Field(default_factory=list)
    active_floor_ids: list[str] = Field(default_factory=list)
    delivery_schedules: dict[str, dict[str, Any]] = Field(default_factory=dict)
    budget_limit_inr: Optional[int] = None
    required_quantity: Optional[int] = None
    required_unit: Optional[str] = None
    delivery_deadline: Optional[str] = None
    urgency_days: Optional[int] = None
    user_preferences: list[str] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)
    last_intent: Optional[str] = None
    last_topic: Optional[str] = None
    last_recommendation: Optional[str] = None
    last_alternatives: list[dict[str, Any]] = Field(default_factory=list)
    last_tool_results: list[dict[str, Any]] = Field(default_factory=list)
    pending_approval_ids: list[str] = Field(default_factory=list)
    unresolved_questions: list[str] = Field(default_factory=list)
    last_provider: Optional[str] = None
    last_model: Optional[str] = None
    active_sourcing_req: Optional[dict[str, Any]] = None
    last_sourcing_evaluation: Optional[dict[str, Any]] = None
    last_vendor_ranking: Optional[dict[str, Any]] = None
    last_risk_assessment: Optional[dict[str, Any]] = None
    active_daily_report: Optional[dict[str, Any]] = None
    updated_at: str = Field(default_factory=utc_now_iso)


class MessageRecord(BaseModel):
    message_id: str
    conversation_id: str
    role: Literal["user", "assistant", "system"]
    content: str
    payload: Optional[dict[str, Any]] = None
    created_at: str


class ConversationDetailResponse(BaseModel):
    conversation: ConversationRecord
    messages: list[MessageRecord]
    recovery_notice: Optional[RecoveryNotice] = None


class ExtractedVendorContact(BaseModel):
    """Structured vendor contact & commercial quote extracted from an uploaded PDF or document."""

    vendor_name: str
    contact_person: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    role_or_trade: Optional[str] = None
    offered_product: Optional[str] = None
    quoted_price_inr: Optional[int] = None
    lead_time_days: Optional[int] = None
    notes: Optional[str] = None


class DocumentMemoryExtraction(BaseModel):
    """Structured Gemini understanding + vendor contact extraction for an uploaded document."""

    document_title: str = Field(..., min_length=2)
    executive_summary: str = Field(
        ...,
        min_length=15,
        description="Clear 2-4 sentence plain-English summary of what this document says.",
    )
    key_facts: list[str] = Field(
        default_factory=list,
        description="Important dates, rupee prices (₹ excl. GST), materials, lead times, commitments, or risks stated in the document.",
    )
    extracted_vendors: list[ExtractedVendorContact] = Field(
        default_factory=list,
        description="Every vendor/company name, contact person, email address, phone/mobile number, and trade found in the document.",
    )


class UploadedDocumentRecord(BaseModel):
    doc_id: str
    session_id: str
    filename: str
    file_type: str
    file_size_bytes: int
    page_count: int
    summary: str
    structured_facts: list[str] = Field(default_factory=list)
    vendor_contacts: list[ExtractedVendorContact] = Field(default_factory=list)
    created_at: str


class VendorContactMemoryItem(BaseModel):
    contact_id: str
    session_id: str
    vendor_name: str
    vendor_id: Optional[str] = None
    contact_person: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    role_or_trade: Optional[str] = None
    offered_product: Optional[str] = None
    quoted_price_inr: Optional[int] = None
    lead_time_days: Optional[int] = None
    notes: Optional[str] = None
    source_doc_id: Optional[str] = None
    source_doc_name: str
    created_at: str
    updated_at: str


class MemoryListResponse(BaseModel):
    session_id: str
    documents_count: int
    contacts_count: int
    documents: list[UploadedDocumentRecord] = Field(default_factory=list)
    vendor_contacts: list[VendorContactMemoryItem] = Field(default_factory=list)


class DocumentUploadResponse(BaseModel):
    document: UploadedDocumentRecord
    assistant_turn: Optional[ChatQueryResponse] = None
    documents_count: int
    contacts_count: int


class VendorBudgetAlert(BaseModel):
    alert_id: str
    session_id: str
    vendor_name: str
    vendor_id: Optional[str] = None
    product_or_scope: str
    sent_budget_inr: Optional[int] = None
    revised_budget_inr: Optional[int] = None
    increase_inr: Optional[int] = None
    increase_pct: Optional[float] = None
    reason: Optional[str] = None
    source_channel: str = "upload"
    source_ref: Optional[str] = None
    status: Literal["SENT_BUDGET", "PENDING_REMINDER", "ACKNOWLEDGED"] = "PENDING_REMINDER"
    created_at: str
    updated_at: str


class BudgetAlertsListResponse(BaseModel):
    session_id: str
    pending_count: int
    alerts: list[VendorBudgetAlert] = Field(default_factory=list)
