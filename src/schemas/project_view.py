"""Pydantic schemas for the Interactive Project View (floors, products, and summary tiles)."""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field

from src.schemas.common import SourceCitation

FloorStatus = Literal["BUILT", "IN_PROGRESS", "REMAINING"]


class ProjectSummaryResponse(BaseModel):
    currency: Literal["INR"] = "INR"
    project_id: str
    project_name: str
    location: str
    simulated_day: int
    as_of_date: str
    overall_completion_pct: float
    planned_completion_pct: float
    budget_total_inr: int
    budget_committed_inr: int
    budget_spent_inr: int
    budget_remaining_inr: int
    forecast_final_cost_inr: int
    floors_built: int
    floors_in_progress: int
    floors_total: int
    project_status: Literal["On track", "At risk", "Delayed"]
    verdict_code: Literal["ON TRACK", "AT RISK", "DELAYED"]
    contract_finish_date: str
    forecast_finish_earliest: str
    forecast_finish_likely: str
    forecast_finish_latest: str
    forecast_delay_days_likely: int
    confidence_label: Literal["High confidence", "Medium confidence", "Low confidence"]
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    waiting_replies_count: int = 0
    pending_approvals_count: int = 0
    delayed_items_count: int = 0
    gst_note: str = "All amounts in ₹ (excl. GST)"


class FloorProductSummary(BaseModel):
    material_id: str
    name: str
    plain_status: str
    raw_status: str
    qty_needed: int
    qty_installed: int
    qty_on_site: int
    qty_in_transit: int
    qty_ordered: int
    qty_to_buy: int
    unit: str
    is_delayed: bool = False
    days_late: int = 0
    waiting_for_vendor_reply: bool = False


class FloorDelaySummary(BaseModel):
    delay_id: str
    material_id: str
    material_name: str
    vendor_id: str
    vendor_name: str
    days_late: int
    cause_category: str
    cause_detail: str
    cause_certainty: Literal["Confirmed", "Suspected"]
    confidence_label: Literal["High confidence", "Medium confidence", "Low confidence"]
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    needs_human_review: bool = False


class FloorOverviewItem(BaseModel):
    floor_id: str
    floor_number: int
    is_roof: bool = False
    short_label: str
    name: str
    status: FloorStatus
    plain_status: Literal["Built", "In progress", "Remaining"]
    pct_complete: float
    product_count: int
    delay_count: int
    has_delay: bool = False
    product_codes: list[str] = Field(default_factory=list)


class FloorDetailResponse(FloorOverviewItem):
    work_done: list[str] = Field(default_factory=list)
    work_remaining: list[str] = Field(default_factory=list)
    products: list[FloorProductSummary] = Field(default_factory=list)
    delays: list[FloorDelaySummary] = Field(default_factory=list)


class ProductChipItem(BaseModel):
    material_id: str
    name: str
    package_name: str
    plain_status: str
    raw_status: str
    qty_needed: int
    qty_installed: int
    qty_on_site: int
    qty_in_transit: int
    qty_ordered: int
    qty_to_buy: int
    unit: str
    total_cost_inr: int
    vendor_id: str
    vendor_name: str
    floor_ids: list[str] = Field(default_factory=list)
    floor_labels: list[str] = Field(default_factory=list)
    is_delayed: bool = False
    days_late: int = 0
    waiting_for_vendor_reply: bool = False


class ProductDetailResponse(ProductChipItem):
    currency: Literal["INR"] = "INR"
    unit_cost_inr: int
    vendor_email: Optional[str] = None
    po_number: str
    required_on_site_date: str
    expected_delivery_earliest: str
    expected_delivery_likely: str
    expected_delivery_latest: str
    expected_delivery_range: str
    latest_safe_order_date: Optional[str] = None
    delay_note: Optional[str] = None
    replan_note: Optional[str] = None
    confidence_label: Literal["High confidence", "Medium confidence", "Low confidence"]
    confidence_score: float = Field(..., ge=0.0, le=1.0)
    needs_human_review: bool = False
    suggested_question: str
    citations: list[SourceCitation] = Field(default_factory=list)
