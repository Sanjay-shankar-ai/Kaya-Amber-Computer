"""Floor, product inventory, cost/budget, and general project Q&A handlers."""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from src.chat.answer_enhancer import enhance_answer_with_llm
from src.chat.budget_monitor import detect_and_record_budget_event, format_budget_reminder_summary
from src.chat.document_memory import DocumentMemoryService
from src.chat.floor_progress import (
    FloorProgressCommand,
    apply_floor_progress_update,
    parse_floor_progress_update,
)
from src.chat.handlers import add_days as _add_days, stable_id as _stable_id
from src.chat.intent_router import classify_intent, infer_product_filter
from src.chat.vendor_decision import build_vendor_decision
from src.chat.vendor_simulator import process_vendor_replies_for_day, recover_in_flight_work
from src.llm.client import BaseLLMClient
from src.project.service import ProjectViewService, confidence_word
from src.reports.metrics_engine import DATA_NOT_AVAILABLE, build_executive_report_skeleton
from src.reports.service import ExecutiveReportService
from src.storage.audit_log import build_audit_log_payload, sync_audit_markdown_document
from src.schemas.chat import (
    ApprovalExecutionItem,
    BatchApprovalRequest,
    BatchApprovalResponse,
    ChatQueryRequest,
    ChatQueryResponse,
    DelayedMaterialRow,
    KeyMetricTile,
    PendingItem,
    PendingListResponse,
    ProjectHighlightTarget,
    RecoveryNotice,
    ReportCardPayload,
    StructuredAnswerPayload,
    SuggestedActionItem,
    SuspectedCauseNote,
    VendorEmailDraftApproval,
)
from src.schemas.common import ConfidenceAssessment, SourceCitation, utc_now_iso
from src.schemas.governance import ApprovalRequest
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.storage.idempotency import IdempotencyGuard
from src.tools.ground_truth import GroundTruthVerifier
from src.tools.side_effects import send_vendor_email
from src.utils.formatting import format_indian_date, format_inr


class ProjectHandlersMixin:
    def _handle_product_inventory(
        self,
        *,
        query_id: str,
        session_id: str,
        query: str,
        product_filter: str,
        cls_confidence: float,
        as_of_date: str,
        use_llm: bool,
        q_log_id: int,
    ) -> ChatQueryResponse:
        floor_cmd = parse_floor_progress_update(query)
        if floor_cmd is not None:
            return self._handle_floor_progress_update(
                query_id=query_id,
                session_id=session_id,
                sim_day=None,
                query=query,
                cmd=floor_cmd,
                q_log_id=q_log_id,
            )

        pv = ProjectViewService(
            data_dir=self.data_dir,
            store=self.store,
            confidence_threshold=self.confidence_threshold,
            default_session_id=session_id,
            usd_inr_rate=self.usd_inr_rate,
        )
        products = pv.list_products(session_id)
        details_by_id = {
            p.material_id: pv.get_product_detail(p.material_id, session_id)
            for p in products
        }

        on_site = [p for p in products if p.qty_on_site > 0]
        installed = [p for p in products if p.qty_installed > 0]
        fully_installed = [p for p in products if p.qty_installed >= p.qty_needed]
        in_transit = [p for p in products if p.qty_in_transit > 0]
        ordered = [p for p in products if p.qty_ordered > 0]
        yet_to_buy = [p for p in products if p.qty_to_buy > 0]

        if product_filter == "available_on_site":
            seen_ids = {p.material_id for p in on_site}
            matched = list(on_site) + [p for p in fully_installed if p.material_id not in seen_ids]
        elif product_filter == "installed":
            matched = installed
        elif product_filter == "in_transit":
            matched = in_transit
        elif product_filter == "ordered":
            matched = ordered
        elif product_filter == "yet_to_buy":
            matched = yet_to_buy
        else:
            matched = list(products)

        rows: list[DelayedMaterialRow] = []
        all_cites: list[SourceCitation] = [
            SourceCitation(
                source_type="json",
                document="materials_bom.json",
                locator=f"inventory_filter={product_filter}",
                excerpt=f"{len(products)} tracked products ({len(on_site)} staged on site, {len(fully_installed)} fully installed)",
                verified=True,
            )
        ]
        seen_c: set[tuple[str, str]] = {(all_cites[0].document, all_cites[0].locator)}

        for p in matched:
            det = details_by_id.get(p.material_id)
            floors_str = ", ".join(p.floor_labels) if p.floor_labels else "Sitewide"
            if p.qty_on_site > 0:
                status_reason = (
                    f"{p.qty_on_site} {p.unit} available on site right now "
                    f"({p.qty_installed} installed, {p.qty_needed} total needed) · {floors_str}."
                )
                plain_lbl = "Available on site"
            elif p.qty_installed >= p.qty_needed:
                status_reason = f"{p.qty_installed} of {p.qty_needed} {p.unit} delivered and fully installed · {floors_str}."
                plain_lbl = "Installed"
            elif p.qty_in_transit > 0:
                status_reason = f"{p.qty_in_transit} of {p.qty_needed} {p.unit} on the way · {floors_str}."
                plain_lbl = "On the way"
            elif p.qty_ordered > 0:
                status_reason = (
                    f"{p.qty_ordered} of {p.qty_needed} {p.unit} ordered"
                    + (f" ({p.days_late} days late)" if p.days_late > 0 else " (on schedule)")
                    + f" · {floors_str}."
                )
                plain_lbl = p.plain_status
            else:
                safe_dt = format_indian_date(det.latest_safe_order_date) if (det and det.latest_safe_order_date) else "Data not available"
                status_reason = f"{p.qty_to_buy} {p.unit} not ordered yet (safe order by {safe_dt}) · {floors_str}."
                plain_lbl = "Not ordered yet"

            item_cites = list(det.citations) if det else []
            for c in item_cites:
                k = (c.document, c.locator)
                if k not in seen_c:
                    seen_c.add(k)
                    all_cites.append(c)

            rows.append(
                DelayedMaterialRow(
                    material_id=p.material_id,
                    material_name=p.name,
                    package_name=p.package_name,
                    quantity_display=f"{p.qty_needed} {p.unit}",
                    vendor_id=p.vendor_id,
                    vendor_name=p.vendor_name,
                    vendor_email=str(det.vendor_email or "") if det else "",
                    po_number=det.po_number if det else "Not issued",
                    order_date=as_of_date,
                    required_on_site_date=det.required_on_site_date if det else as_of_date,
                    expected_delivery_range=det.expected_delivery_range if det else plain_lbl,
                    float_days=0,
                    days_late=p.days_late,
                    status=p.raw_status,
                    plain_status=plain_lbl,
                    status_flag="RISK" if p.is_delayed else "OK",
                    is_delayed_or_at_risk=p.is_delayed,
                    reason=status_reason,
                    confidence=det.confidence_score if det else 0.94,
                    confidence_label=det.confidence_label if det else "High confidence",
                    needs_human_review=det.needs_human_review if det else False,
                    cost_inr=p.total_cost_inr,
                    latest_safe_order_date=det.latest_safe_order_date if det else None,
                    floor_labels=list(p.floor_labels),
                    citations=item_cites,
                )
            )

        # Build crisp deterministic fallback answer & details
        if product_filter == "available_on_site":
            staged_lines = [
                f"- {p.name} ({p.material_id}): {p.qty_on_site} {p.unit} available on site "
                f"({p.qty_installed} installed, {p.qty_needed} total) · {', '.join(p.floor_labels)} · {format_inr(p.total_cost_inr)} (excl. GST)"
                for p in on_site
            ]
            inst_lines = [
                f"- {p.name} ({p.material_id}): {p.qty_installed} of {p.qty_needed} {p.unit} already installed · {', '.join(p.floor_labels)}"
                for p in fully_installed
                if p.material_id not in {x.material_id for x in on_site}
            ]
            fallback_answer = (
                f"As of {format_indian_date(as_of_date)}, {len(on_site)} products have stock staged and available on site right now "
                f"(out of {len(products)} tracked Project Alpha products), and {len(fully_installed)} more are already delivered and installed:\n"
                + "\n".join(staged_lines + inst_lines)
                + f"\nThe remaining {len(products) - len(matched)} products are still in procurement ({len(in_transit)} on the way, {len(ordered)} ordered, {len(yet_to_buy)} not ordered yet)."
            )
        elif product_filter == "installed":
            lines = [
                f"- {p.name} ({p.material_id}): {p.qty_installed} of {p.qty_needed} {p.unit} installed · {', '.join(p.floor_labels)}"
                for p in matched
            ]
            fallback_answer = f"{len(matched)} products have units installed on site as of {format_indian_date(as_of_date)}:\n" + "\n".join(lines)
        elif product_filter == "in_transit":
            lines = [
                f"- {p.name} ({p.material_id}): {p.qty_in_transit} {p.unit} on the way from {p.vendor_name} (vendor {p.vendor_id})"
                for p in matched
            ]
            fallback_answer = f"{len(matched)} products are currently on the way to site as of {format_indian_date(as_of_date)}:\n" + "\n".join(lines)
        elif product_filter == "ordered":
            lines = [
                f"- {p.name} ({p.material_id}): {p.qty_ordered} {p.unit} ordered from {p.vendor_name} (vendor {p.vendor_id}) — {p.plain_status}"
                for p in matched[:8]
            ]
            fallback_answer = f"{len(matched)} products are currently on order as of {format_indian_date(as_of_date)}:\n" + "\n".join(lines)
        elif product_filter == "yet_to_buy":
            lines = [
                f"- {p.name} ({p.material_id}): {p.qty_to_buy} {p.unit} not ordered yet · {format_inr(p.total_cost_inr)} (excl. GST)"
                for p in matched
            ]
            fallback_answer = f"{len(matched)} products have not been ordered yet as of {format_indian_date(as_of_date)}:\n" + "\n".join(lines)
        else:
            fallback_answer = (
                f"Project Alpha tracks {len(products)} products as of {format_indian_date(as_of_date)}: "
                f"{len(on_site)} currently staged on site, {len(fully_installed)} fully installed, "
                f"{len(in_transit)} on the way, {len(ordered)} ordered, and {len(yet_to_buy)} not ordered yet. "
                f"Open 'Show details' below to inspect all {len(products)} products with quantities, floors, vendors, and INR costs."
            )

        fallback_details = "\n".join(
            f"- {r.material_name} ({r.material_id}) · {r.plain_status} · {r.quantity_display} · "
            f"{r.vendor_name} (vendor {r.vendor_id}) · {format_inr(r.cost_inr)} (excl. GST)"
            for r in rows
        )

        verified_data = {
            "as_of_date": format_indian_date(as_of_date),
            "product_filter": product_filter,
            "catalog_summary": {
                "total_tracked_products": len(products),
                "available_on_site_count": len(on_site),
                "fully_installed_count": len(fully_installed),
                "on_the_way_count": len(in_transit),
                "ordered_count": len(ordered),
                "not_ordered_yet_count": len(yet_to_buy),
            },
            "matching_products": [
                {
                    "name": p.name,
                    "code": p.material_id,
                    "plain_status": (
                        "Available on site"
                        if p.qty_on_site > 0
                        else ("Installed" if p.qty_installed >= p.qty_needed else p.plain_status)
                    ),
                    "unit": p.unit,
                    "qty_needed": p.qty_needed,
                    "qty_available_on_site": p.qty_on_site,
                    "qty_installed": p.qty_installed,
                    "qty_on_the_way": p.qty_in_transit,
                    "qty_ordered": p.qty_ordered,
                    "qty_not_ordered_yet": p.qty_to_buy,
                    "floors": p.floor_labels,
                    "vendor_name": p.vendor_name,
                    "vendor_id": p.vendor_id,
                    "total_cost_inr": format_inr(p.total_cost_inr) + " (excl. GST)",
                    "po_number": details_by_id[p.material_id].po_number if details_by_id.get(p.material_id) else "Not issued",
                    "expected_delivery_range": (
                        details_by_id[p.material_id].expected_delivery_range
                        if details_by_id.get(p.material_id)
                        else p.plain_status
                    ),
                    "days_late": p.days_late,
                }
                for p in matched
            ],
        }

        answer_text, details_text = enhance_answer_with_llm(
            query=query,
            intent="materials_status",
            verified_data=verified_data,
            fallback_answer=fallback_answer,
            fallback_details=fallback_details,
            product_filter=product_filter,
            llm_client=self.llm,
            use_llm=use_llm,
            job_id=session_id,
        )

        lead = matched[0] if matched else None
        highlight = (
            ProjectHighlightTarget(kind="product", id=lead.material_id, label=f"{lead.name} ({lead.material_id})")
            if lead
            else None
        )
        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            intent="materials_status",
            intent_confidence=cls_confidence,
            answer_text=answer_text,
            details_text=details_text,
            highlight_target=highlight,
            materials_table=rows,
            email_drafts=[],
            report_card=None,
            pending_count=self.get_pending(session_id).count,
            citations=all_cites[:12],
            confidence=ConfidenceAssessment(
                score=0.95,
                rationale="Reconciled directly across all 20 tracked products in materials_bom.json, floors.json, and purchase_orders.json.",
                missing_data=[],
                requires_human_handoff=False,
            ),
            confidence_label="High confidence",
            log_id=q_log_id,
        )

    def _handle_floor_product_question(
        self,
        *,
        query_id: str,
        session_id: str,
        query: str,
        target_entity: Optional[str],
        cls_confidence: float,
        as_of_date: str,
        use_llm: bool,
        q_log_id: int,
    ) -> ChatQueryResponse:
        floor_cmd = parse_floor_progress_update(query)
        if floor_cmd is not None:
            return self._handle_floor_progress_update(
                query_id=query_id,
                session_id=session_id,
                sim_day=None,
                query=query,
                cmd=floor_cmd,
                q_log_id=q_log_id,
            )

        pv = ProjectViewService(
            data_dir=self.data_dir,
            store=self.store,
            confidence_threshold=self.confidence_threshold,
            default_session_id=session_id,
            usd_inr_rate=self.usd_inr_rate,
        )
        q_low = query.lower()
        t_up = (target_entity or "").upper()

        # Check floor match first
        floors = pv.list_floors(session_id)
        matched_floor = None
        if t_up.startswith("FLR-"):
            matched_floor = pv.get_floor_detail(t_up, session_id)
        if not matched_floor:
            for fl in floors:
                if fl.short_label.lower() in q_low or fl.floor_id.lower() in q_low:
                    matched_floor = pv.get_floor_detail(fl.floor_id, session_id)
                    break

        if matched_floor:
            delay_line = (
                f" {matched_floor.delay_count} delay(s) currently affect this level."
                if matched_floor.delay_count
                else " No delays affect this level."
            )
            fallback_answer = (
                f"{matched_floor.name} is {matched_floor.plain_status.lower()} "
                f"({matched_floor.pct_complete:.0f}% complete, {matched_floor.product_count} products assigned)."
                f"{delay_line}"
            )
            done_txt = "; ".join(matched_floor.work_done) if matched_floor.work_done else "None recorded yet"
            rem_txt = "; ".join(matched_floor.work_remaining) if matched_floor.work_remaining else "All floor work complete"
            prod_txt = ", ".join(f"{p.name} ({p.material_id}) — {p.plain_status}" for p in matched_floor.products)
            fallback_details = f"Completed: {done_txt}\nRemaining: {rem_txt}\nProducts: {prod_txt}"

            verified_floor = {
                "floor_id": matched_floor.floor_id,
                "name": matched_floor.name,
                "plain_status": matched_floor.plain_status,
                "pct_complete": f"{matched_floor.pct_complete:.0f}%",
                "product_count": matched_floor.product_count,
                "delay_count": matched_floor.delay_count,
                "work_done": matched_floor.work_done,
                "work_remaining": matched_floor.work_remaining,
                "products": [
                    {
                        "name": p.name,
                        "code": p.material_id,
                        "plain_status": p.plain_status,
                        "qty_installed": p.qty_installed,
                        "qty_on_site": p.qty_on_site,
                        "qty_needed": p.qty_needed,
                        "unit": p.unit,
                        "days_late": p.days_late,
                    }
                    for p in matched_floor.products
                ],
                "delays": [
                    {
                        "material": f"{d.material_name} ({d.material_id})",
                        "vendor": f"{d.vendor_name} (vendor {d.vendor_id})",
                        "days_late": d.days_late,
                        "cause": d.cause_detail,
                        "certainty": d.cause_certainty,
                    }
                    for d in matched_floor.delays
                ],
            }
            answer, details = enhance_answer_with_llm(
                query=query,
                intent="floor_product_question",
                verified_data=verified_floor,
                fallback_answer=fallback_answer,
                fallback_details=fallback_details,
                llm_client=self.llm,
                use_llm=use_llm,
                job_id=session_id,
            )
            return ChatQueryResponse(
                query_id=query_id,
                session_id=session_id,
                intent="floor_product_question",
                intent_confidence=cls_confidence,
                answer_text=answer,
                details_text=details,
                highlight_target=ProjectHighlightTarget(
                    kind="floor",
                    id=matched_floor.floor_id,
                    label=matched_floor.short_label,
                ),
                pending_count=self.get_pending(session_id).count,
                citations=[
                    SourceCitation(
                        source_type="schedule",
                        document="floors.json",
                        locator=f"floor_id={matched_floor.floor_id}",
                        excerpt=f"{matched_floor.name}: {matched_floor.plain_status} ({matched_floor.pct_complete:.0f}%)",
                        verified=True,
                    )
                ],
                confidence=ConfidenceAssessment(
                    score=0.94,
                    rationale="Reconciled directly from floors.json, materials_bom.json, and delay_events.json.",
                    missing_data=[],
                    requires_human_handoff=False,
                ),
                confidence_label="High confidence",
                log_id=q_log_id,
            )

        # Check "how many floors" summary question
        if "floor" in q_low and any(k in q_low for k in ("how many", "built", "all floor", "which floor", "floors")):
            summary = pv.get_summary(session_id)
            built_names = ", ".join(f.short_label for f in floors if not f.is_roof and f.status == "BUILT")
            in_prog = ", ".join(f.short_label for f in floors if not f.is_roof and f.status == "IN_PROGRESS")
            fallback_answer = (
                f"{summary.floors_built} of {summary.floors_total} floors are built ({built_names}), "
                f"with {in_prog or 'none'} currently in progress ({summary.overall_completion_pct:.1f}% overall project completion)."
            )
            fallback_details = "\n".join(
                f"- {f.name}: {f.plain_status} ({f.pct_complete:.0f}%)"
                for f in sorted(floors, key=lambda x: x.floor_number)
            )
            verified_floors = {
                "floors_built": summary.floors_built,
                "floors_total": summary.floors_total,
                "overall_completion_pct": f"{summary.overall_completion_pct:.1f}%",
                "levels": [
                    {
                        "floor_id": f.floor_id,
                        "name": f.name,
                        "plain_status": f.plain_status,
                        "pct_complete": f"{f.pct_complete:.0f}%",
                        "product_count": f.product_count,
                        "delay_count": f.delay_count,
                    }
                    for f in sorted(floors, key=lambda x: x.floor_number)
                ],
            }
            answer, details = enhance_answer_with_llm(
                query=query,
                intent="floor_product_question",
                verified_data=verified_floors,
                fallback_answer=fallback_answer,
                fallback_details=fallback_details,
                llm_client=self.llm,
                use_llm=use_llm,
                job_id=session_id,
            )
            return ChatQueryResponse(
                query_id=query_id,
                session_id=session_id,
                intent="floor_product_question",
                intent_confidence=cls_confidence,
                answer_text=answer,
                details_text=details,
                highlight_target=ProjectHighlightTarget(kind="floor", id="FLR-03", label="Floor 3"),
                pending_count=self.get_pending(session_id).count,
                citations=[
                    SourceCitation(
                        source_type="schedule",
                        document="floors.json",
                        locator="floors_summary",
                        excerpt=f"{summary.floors_built} of {summary.floors_total} floors built",
                        verified=True,
                    )
                ],
                confidence=ConfidenceAssessment(
                    score=0.95,
                    rationale="Computed directly from floors.json.",
                    missing_data=[],
                    requires_human_handoff=False,
                ),
                confidence_label="High confidence",
                log_id=q_log_id,
            )

        # Check product match (ID, keyword, or meaningful token overlap)
        products = pv.list_products(session_id)
        matched_prod = None
        if t_up.startswith("MAT-"):
            matched_prod = pv.get_product_detail(t_up, session_id)
        if not matched_prod:
            search_terms = [t for t in [target_entity or "", query] if t]
            for p in products:
                hay = f"{p.material_id} {p.name} {p.package_name}".lower()
                if any(
                    term.lower() in hay
                    or (term.lower() in ("swg-480", "480v", "switchgear") and p.material_id == "MAT-013")
                    for term in search_terms
                ):
                    matched_prod = pv.get_product_detail(p.material_id, session_id)
                    break
        if not matched_prod:
            _stop = {
                "what", "which", "where", "when", "tell", "about", "status", "product",
                "products", "material", "materials", "available", "project", "alpha",
                "floor", "floors", "show", "list", "have", "site", "current", "details",
                "check", "give", "much", "many", "from", "with", "that", "this", "there",
            }
            q_tokens = {w for w in "".join(ch if ch.isalnum() else " " for ch in q_low).split() if len(w) >= 4 and w not in _stop}
            best_score = 0
            best_mid = None
            for p in products:
                p_tokens = {w for w in "".join(ch if ch.isalnum() else " " for ch in f"{p.name} {p.package_name}".lower()).split() if len(w) >= 4}
                overlap = len(q_tokens & p_tokens)
                if overlap > best_score:
                    best_score = overlap
                    best_mid = p.material_id
            if best_score >= 1 and best_mid:
                matched_prod = pv.get_product_detail(best_mid, session_id)

        if matched_prod:
            delay_part = f" Delay note: {matched_prod.delay_note}" if matched_prod.delay_note else ""
            fallback_answer = (
                f"{matched_prod.name} ({matched_prod.material_id}) is currently {matched_prod.plain_status.lower()} "
                f"from {matched_prod.vendor_name} (vendor {matched_prod.vendor_id}), total cost {format_inr(matched_prod.total_cost_inr)} (excl. GST). "
                f"Expected delivery: {matched_prod.expected_delivery_range}.{delay_part}"
            )
            fallback_details = (
                f"Floor(s): {', '.join(matched_prod.floor_labels)}\n"
                f"Quantities ({matched_prod.unit}): {matched_prod.qty_needed} needed — "
                f"{matched_prod.qty_installed} installed, {matched_prod.qty_on_site} on site, "
                f"{matched_prod.qty_in_transit} on the way, {matched_prod.qty_ordered} ordered, {matched_prod.qty_to_buy} still to buy.\n"
                f"Required on site: {format_indian_date(matched_prod.required_on_site_date)} | PO: {matched_prod.po_number}"
            )
            verified_prod = {
                "name": matched_prod.name,
                "code": matched_prod.material_id,
                "package": matched_prod.package_name,
                "plain_status": matched_prod.plain_status,
                "vendor_name": matched_prod.vendor_name,
                "vendor_id": matched_prod.vendor_id,
                "total_cost_inr": format_inr(matched_prod.total_cost_inr) + " (excl. GST)",
                "unit_cost_inr": format_inr(matched_prod.unit_cost_inr) + " (excl. GST)",
                "floors": matched_prod.floor_labels,
                "unit": matched_prod.unit,
                "qty_needed": matched_prod.qty_needed,
                "qty_installed": matched_prod.qty_installed,
                "qty_available_on_site": matched_prod.qty_on_site,
                "qty_on_the_way": matched_prod.qty_in_transit,
                "qty_ordered": matched_prod.qty_ordered,
                "qty_not_ordered_yet": matched_prod.qty_to_buy,
                "po_number": matched_prod.po_number,
                "required_on_site_date": format_indian_date(matched_prod.required_on_site_date),
                "expected_delivery_range": matched_prod.expected_delivery_range,
                "delay_note": matched_prod.delay_note,
                "needs_human_review": matched_prod.needs_human_review,
            }
            answer, details = enhance_answer_with_llm(
                query=query,
                intent="floor_product_question",
                verified_data=verified_prod,
                fallback_answer=fallback_answer,
                fallback_details=fallback_details,
                llm_client=self.llm,
                use_llm=use_llm,
                job_id=session_id,
            )
            return ChatQueryResponse(
                query_id=query_id,
                session_id=session_id,
                intent="floor_product_question",
                intent_confidence=cls_confidence,
                answer_text=answer,
                details_text=details,
                highlight_target=ProjectHighlightTarget(
                    kind="product",
                    id=matched_prod.material_id,
                    label=f"{matched_prod.name} ({matched_prod.material_id})",
                ),
                pending_count=self.get_pending(session_id).count,
                citations=matched_prod.citations,
                confidence=ConfidenceAssessment(
                    score=matched_prod.confidence_score,
                    rationale="Reconciled from materials_bom.json, purchase_orders.json, and delay_events.json.",
                    missing_data=[] if matched_prod.vendor_email else [f"Verified contact email missing for {matched_prod.vendor_name} ({matched_prod.vendor_id})."],
                    requires_human_handoff=matched_prod.needs_human_review,
                ),
                confidence_label=matched_prod.confidence_label,
                needs_human_review=matched_prod.needs_human_review,
                log_id=q_log_id,
            )

        # Self-healing fallback: if user asked broadly about products/materials/inventory, fetch full inventory instead of dead-ending!
        if any(k in q_low for k in ("product", "material", "available", "inventory", "stock", "item", "equipment", "bom")):
            return self._handle_product_inventory(
                query_id=query_id,
                session_id=session_id,
                query=query,
                product_filter=infer_product_filter(query) or "all",
                cls_confidence=cls_confidence,
                as_of_date=as_of_date,
                use_llm=use_llm,
                q_log_id=q_log_id,
            )

        return ChatQueryResponse(
            query_id=query_id,
            session_id=session_id,
            intent="floor_product_question",
            intent_confidence=cls_confidence,
            answer_text=(
                "Not sure — I couldn't find that specific floor or equipment item in verified Project Alpha records. "
                "Please check with a human or verify the floor/item ID (you can also ask 'list all products')."
            ),
            pending_count=self.get_pending(session_id).count,
            citations=[],
            confidence=ConfidenceAssessment(
                score=0.58,
                rationale="Requested item or floor was not found in floors.json or materials_bom.json; abstaining instead of guessing.",
                missing_data=["Item or floor not present in floors.json or materials_bom.json."],
                requires_human_handoff=True,
            ),
            confidence_label=confidence_word(0.58),
            needs_human_review=True,
            log_id=q_log_id,
        )

    def _handle_cost_budget(
        self,
        *,
        query_id: str,
        session_id: str,
        query: str,
        cls_confidence: float,
        exec_data: Any,
        use_llm: bool,
        q_log_id: int,
        resolved_ctx: Optional[Any] = None,
    ) -> ChatQueryResponse:
        cb = exec_data.cost_and_budget
        conv_ctx_txt = getattr(resolved_ctx, "prompt_context_summary", None) if resolved_ctx is not None else None
        active_mid = getattr(resolved_ctx, "resolved_material_id", None) if resolved_ctx is not None else None
        active_cap = getattr(resolved_ctx, "budget_limit_inr", None) if resolved_ctx is not None else None
        active_mat_note = ""
        if active_mid:
            raw_mat = self._load_materials_raw().get(active_mid) or {}
            if raw_mat:
                active_mat_note = (
                    f"\n\nActive Material Context ({active_mid} — {raw_mat.get('item', '')}): "
                    f"Committed BOM/PO baseline cost is {format_inr(int(raw_mat.get('total_cost_inr') or 0))}."
                    + (f" User budget constraint in conversation: {format_inr(active_cap)}." if active_cap else "")
                )
        fallback_answer = (
            f"Total Project Alpha budget is {format_inr(cb.total_budget_inr)} (excl. GST). "
            f"Committed POs total {format_inr(cb.committed_inr)}, with {format_inr(cb.spent_to_date_inr)} paid to date "
            f"({format_inr(cb.invoiced_inr)} invoiced) and {format_inr(cb.remaining_budget_inr)} uncommitted. "
            f"Forecast cost at completion is {format_inr(cb.forecast_at_completion_inr)} "
            f"(variance {format_inr(cb.variance_inr, signed=True)}, {cb.variance_pct:+.2f}%). "
            f"Estimated cost of delay: {cb.cost_of_delay.display_text}."
            f"{active_mat_note}"
        )
        verified_cost = {
            "total_budget_inr": format_inr(cb.total_budget_inr) + " (excl. GST)",
            "committed_po_total_inr": format_inr(cb.committed_inr),
            "paid_to_date_inr": format_inr(cb.spent_to_date_inr),
            "invoiced_inr": format_inr(cb.invoiced_inr),
            "remaining_uncommitted_inr": format_inr(cb.remaining_budget_inr),
            "forecast_at_completion_inr": format_inr(cb.forecast_at_completion_inr),
            "variance_inr": format_inr(cb.variance_inr, signed=True),
            "variance_pct": f"{cb.variance_pct:+.2f}%",
            "cost_of_delay": cb.cost_of_delay.display_text,
            "active_material_context": active_mat_note or None,
        }
        answer, details_text = enhance_answer_with_llm(
            query=query,
            intent="cost_budget",
            verified_data=verified_cost,
            fallback_answer=fallback_answer,
            fallback_details=None,
            llm_client=self.llm,
            use_llm=use_llm,
            job_id=session_id,
            conversation_context=conv_ctx_txt,
        )
        score = 0.96 if cb.reconciliation_verified else 0.70
        needs_rev = score < self.confidence_threshold
        if needs_rev and not answer.lower().startswith("not sure"):
            answer = f"Not sure — budget reconciliation flagged a discrepancy ({answer}). Please check with a human."
        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            intent="cost_budget",
            intent_confidence=cls_confidence,
            answer_text=answer,
            details_text=details_text,
            cost_summary=cb.model_dump(),
            pending_count=self.get_pending(session_id).count,
            citations=cb.citations + cb.cost_of_delay.citations,
            confidence=ConfidenceAssessment(
                score=score,
                rationale="Budget, committed POs, paid spend, and package variances reconciled programmatically across project.json and purchase_orders.json.",
                missing_data=(
                    (["Cost of delay rate not available in project.json."] if not cb.cost_of_delay.available else [])
                    + (["Budget vs PO reconciliation mismatch requires human review."] if not cb.reconciliation_verified else [])
                ),
                requires_human_handoff=needs_rev,
            ),
            confidence_label=confidence_word(score),
            needs_human_review=needs_rev,
            log_id=q_log_id,
        )

    def _handle_general_project_question(
        self,
        *,
        query_id: str,
        session_id: str,
        query: str,
        cls_confidence: float,
        exec_data: Any,
        use_llm: bool,
        q_log_id: int,
        resolved_ctx: Optional[Any] = None,
    ) -> ChatQueryResponse:
        q_low = query.lower()
        unrecorded_detail = bool(
            re.search(
                r"\b(serial number|serial no|soil test|slump test|concrete mix|permit|inspection certificate|inspector|foreman|crane operator|shift|warranty|insurance|penalty clause)\b",
                q_low,
            )
        )
        raw_mats = self._load_materials_raw()
        unknown_id = False
        for tok in re.findall(r"\b(MAT-\d+|FLR-(?:\d{1,2}|ROOF)|PO-\d{4}-\d+|VND-\d+)\b", query, re.IGNORECASE):
            tu = tok.upper()
            if tu.startswith("MAT-") and tu not in raw_mats:
                unknown_id = True
            elif tu.startswith("FLR-") and tu not in {"FLR-01", "FLR-02", "FLR-03", "FLR-04", "FLR-05", "FLR-06", "FLR-ROOF"}:
                unknown_id = True
            elif tu.startswith("VND-") and tu not in self._load_vendor_contacts(session_id):
                unknown_id = True
        if unrecorded_detail or unknown_id:
            return ChatQueryResponse(
                query_id=query_id,
                session_id=session_id,
                intent="general_project_question",
                intent_confidence=cls_confidence,
                answer_text=(
                    "Not sure — that detail isn't recorded in Project Alpha's verified schedule, BOM, purchase orders, "
                    "or inbox files. Please check with a human before making a decision."
                ),
                pending_count=self.get_pending(session_id).count,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=0.55,
                    rationale="Requested attribute or ID is missing from Project Alpha verified workspace records; abstaining rather than guessing.",
                    missing_data=["Requested field or identifier is not recorded in Project Alpha dataset."],
                    requires_human_handoff=True,
                ),
                confidence_label=confidence_word(0.55),
                needs_human_review=True,
                log_id=q_log_id,
            )
        wk = exec_data.work_completed
        c = exec_data.cover
        cb = exec_data.cost_and_budget
        fallback_answer = (
            f"{exec_data.meta.project_name} is {wk.overall_actual_pct:.1f}% complete versus {wk.overall_planned_pct:.1f}% planned "
            f"({wk.variance_pct:+.1f}%) as of {format_indian_date(exec_data.meta.report_date)}. "
            f"Status is {c.verdict}: forecast finish ranges from {format_indian_date(c.forecast_finish_range.earliest)} to {format_indian_date(c.forecast_finish_range.latest)} "
            f"(likely {format_indian_date(c.forecast_finish_range.likely)}, {int(c.forecast_finish_range.confidence * 100)}% confidence) "
            f"against the {format_indian_date(c.contract_finish_date)} contract date."
        )
        verified_general = {
            "project_name": exec_data.meta.project_name,
            "as_of_date": format_indian_date(exec_data.meta.report_date),
            "overall_completion_pct": f"{wk.overall_actual_pct:.1f}%",
            "planned_completion_pct": f"{wk.overall_planned_pct:.1f}%",
            "schedule_variance_pct": f"{wk.variance_pct:+.1f}%",
            "floors_built": f"{wk.floors_built} of {wk.floors_total}",
            "status": c.verdict,
            "contract_finish_date": format_indian_date(c.contract_finish_date),
            "forecast_finish_earliest": format_indian_date(c.forecast_finish_range.earliest),
            "forecast_finish_likely": format_indian_date(c.forecast_finish_range.likely),
            "forecast_finish_latest": format_indian_date(c.forecast_finish_range.latest),
            "budget_total_inr": format_inr(cb.total_budget_inr) + " (excl. GST)",
            "budget_spent_inr": format_inr(cb.spent_to_date_inr),
        }
        answer, details_text = enhance_answer_with_llm(
            query=query,
            intent="general_project_question",
            verified_data=verified_general,
            fallback_answer=fallback_answer,
            fallback_details=None,
            llm_client=self.llm,
            use_llm=use_llm,
            job_id=session_id,
            conversation_context=getattr(resolved_ctx, "prompt_context_summary", None) if resolved_ctx is not None else None,
        )
        return ChatQueryResponse(
            query_id=query_id,
            session_id=session_id,
            intent="general_project_question",
            intent_confidence=cls_confidence,
            answer_text=answer,
            details_text=details_text,
            pending_count=self.get_pending(session_id).count,
            citations=wk.calculation_sources + (exec_data.delay_analysis.known_causes[0].citations[:1] if exec_data.delay_analysis.known_causes else []),
            confidence=ConfidenceAssessment(
                score=c.forecast_finish_range.confidence,
                rationale="Derived deterministically from schedule.json, project.json, and verified delay events.",
                missing_data=[],
                requires_human_handoff=False,
            ),
            confidence_label=confidence_word(c.forecast_finish_range.confidence),
            log_id=q_log_id,
        )

    def _handle_floor_progress_update(
        self,
        *,
        query_id: str,
        session_id: str,
        sim_day: Optional[int],
        query: str,
        cmd: FloorProgressCommand,
        q_log_id: Optional[int] = None,
    ) -> ChatQueryResponse:
        day = int(sim_day) if sim_day is not None else int((self.store.get_job(session_id) or {}).get("current_sim_day", 1))
        if not cmd.is_valid or cmd.floor_id is None or cmd.pct_complete is None:
            err_msg = cmd.error_message or "Please specify a valid floor (Floor 1 to Floor 6 or Roof) and completion % (0–100%)."
            log_id = q_log_id or self.logger.log(
                job_id=session_id,
                simulated_day=day,
                actor="floor_progress_updater",
                action_type="floor_progress_validation_error",
                status="REJECTED",
                request={"query_id": query_id, "query": query},
                response={"error": err_msg},
            )
            return ChatQueryResponse(
                query_id=query_id,
                session_id=session_id,
                intent="floor_product_question",
                intent_confidence=0.92,
                answer_text=err_msg,
                needs_clarification=True,
                clarifying_question=err_msg,
                pending_count=self.get_pending(session_id).count,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=0.90,
                    rationale="Validated user-provided floor completion request before mutating project view state.",
                    missing_data=[err_msg],
                    requires_human_handoff=False,
                ),
                confidence_label="High confidence",
                log_id=log_id,
            )

        prev_floor, updated_floor = apply_floor_progress_update(
            store=self.store,
            data_dir=self.data_dir,
            session_id=session_id,
            floor_id=cmd.floor_id,
            pct_complete=cmd.pct_complete,
            note=query,
        )
        from src.project.service import invalidate_project_view_cache

        invalidate_project_view_cache(session_id)
        pv = ProjectViewService(
            data_dir=self.data_dir,
            store=self.store,
            confidence_threshold=self.confidence_threshold,
            default_session_id=session_id,
            usd_inr_rate=self.usd_inr_rate,
        )
        summary = pv.get_summary(session_id)

        prev_pct = float(prev_floor.get("pct_complete", 0.0))
        new_pct = float(updated_floor.get("pct_complete", 0.0))
        prev_plain = str(prev_floor.get("plain_status", ""))
        new_plain = str(updated_floor.get("plain_status", ""))
        fid = str(updated_floor["floor_id"])
        flabel = str(updated_floor["short_label"])
        fname = str(updated_floor["name"])

        log_id = q_log_id or self.logger.log(
            job_id=session_id,
            simulated_day=day,
            actor="floor_progress_updater",
            action_type="floor_progress_updated",
            status="EXECUTED",
            request={"query_id": query_id, "floor_id": fid, "pct_complete": new_pct, "query": query},
            response={
                "previous_pct": prev_pct,
                "updated_pct": new_pct,
                "status": updated_floor["status"],
                "floors_built": summary.floors_built,
                "overall_completion_pct": summary.overall_completion_pct,
            },
        )

        if abs(prev_pct - new_pct) < 0.05:
            ans = (
                f"{fname} is already at **{new_pct:.0f}%** ({new_plain}). "
                f"Project view shows **{summary.floors_built} of {summary.floors_total}** floors built "
                f"and **{summary.overall_completion_pct:.1f}%** overall completion."
            )
        elif new_pct >= 100.0:
            ans = (
                f"Updated **{fname}** from **{prev_pct:.0f}%** ({prev_plain}) to **100%** (**Built**). "
                f"Floors built is now **{summary.floors_built} of {summary.floors_total}** "
                f"(**{summary.overall_completion_pct:.1f}%** overall project completion), and the building view has updated {flabel} to completed."
            )
        else:
            ans = (
                f"Updated **{fname}** from **{prev_pct:.0f}%** ({prev_plain}) to **{new_pct:.0f}%** ({new_plain}). "
                f"The building view now reflects **{new_pct:.0f}%** completion on {flabel} "
                f"(**{summary.floors_built} of {summary.floors_total}** floors built, **{summary.overall_completion_pct:.1f}%** overall completion)."
            )

        rem_list = updated_floor.get("work_remaining") or []
        rem_txt = "; ".join(rem_list) if rem_list else "All floor work complete"
        details = (
            f"Updated Level: {fname} ({fid})\n"
            f"Previous: {prev_pct:.0f}% ({prev_plain}) -> Current: {new_pct:.0f}% ({new_plain})\n"
            f"Building Totals: {summary.floors_built} of {summary.floors_total} floors built, "
            f"{summary.floors_in_progress} in progress, {summary.overall_completion_pct:.1f}% overall completion\n"
            f"Remaining Scope: {rem_txt}"
        )

        return ChatQueryResponse(
            query_id=query_id,
            session_id=session_id,
            intent="floor_product_question",
            intent_confidence=0.98,
            scope_note="floor_progress_updated: Persisted in SQLite and synced to Building Elevation & Reports.",
            answer_text=ans,
            details_text=details,
            steps_taken=[
                f"Parsed target level {flabel} ({fid}) and completion {new_pct:.0f}%",
                f"Saved {fid} update ({prev_pct:.0f}% -> {new_pct:.0f}%, {new_plain}) in SQLite floor_progress_updates",
                f"Recalculated project totals ({summary.floors_built}/{summary.floors_total} floors built, {summary.overall_completion_pct:.1f}% overall)",
            ],
            highlight_target=ProjectHighlightTarget(kind="floor", id=fid, label=flabel),
            pending_count=self.get_pending(session_id).count,
            citations=[
                SourceCitation(
                    source_type="schedule",
                    document="floors.json",
                    locator=f"floor_id={fid}",
                    excerpt=f"{fname}: {new_plain} ({new_pct:.0f}%)",
                    verified=True,
                )
            ],
            confidence=ConfidenceAssessment(
                score=0.98,
                rationale="Persisted user-reported floor completion to SQLite (`floor_progress_updates`) and reconciled with floors.json.",
                missing_data=[],
                requires_human_handoff=False,
            ),
            confidence_label="High confidence",
            log_id=log_id,
        )

    def _handle_audit_log_question(
        self,
        *,
        query_id: str,
        session_id: str,
        sim_day: int,
        query: str,
    ) -> ChatQueryResponse:
        checkpoint_db = self.data_dir / "langgraph_checkpoints.db"
        jsonl_path = self.logger.jsonl_path
        audit_md_path = self.logger.audit_doc_path
        sync_audit_markdown_document(
            store=self.store,
            checkpoint_db_path=checkpoint_db,
            jsonl_path=jsonl_path,
            audit_doc_path=audit_md_path,
            usd_inr_rate=self.usd_inr_rate,
        )
        payload = build_audit_log_payload(
            store=self.store,
            checkpoint_db_path=checkpoint_db,
            jsonl_path=jsonl_path,
            audit_doc_path=audit_md_path,
            session_id=session_id,
            scope="all",
            limit=250,
            usd_inr_rate=self.usd_inr_rate,
        )
        db = payload["storage"]["database"]
        docs = payload["storage"]["documents"]
        tbl_map = {t["name"]: t["rows"] for t in db["tables"]}
        action_cnt = tbl_map.get("action_log", 0)
        conv_cnt = tbl_map.get("conversations", 0)
        msg_cnt = tbl_map.get("messages", 0)
        app_cnt = tbl_map.get("approvals", 0)
        flr_cnt = tbl_map.get("floor_progress_updates", 0)

        meaningful = [e for e in payload["entries"] if e["action_type"] != "state_recovered"][:5]
        if not meaningful:
            meaningful = payload["entries"][:5]

        q_log_id = self.logger.log(
            job_id=session_id,
            simulated_day=sim_day,
            actor="audit_log_inspector",
            action_type="audit_log_inspected",
            status="EXECUTED",
            request={"query_id": query_id, "query": query},
            response={"action_log_rows": action_cnt, "jsonl_entries": docs["jsonl_entries"]},
        )

        db_engine = db["engine"]
        ans = (
            f"All past actions, decisions, chat turns, and state changes are stored persistently in **{db_engine}** "
            f"(`{db['state_db_path']}`) plus **LangGraph Checkpoints** (`{db['checkpoint_db_path']}`), and mirrored into "
            f"two append-only files: **{docs['audit_markdown_path']}** (human-readable document) and **{docs['jsonl_path']}**.\n\n"
            f"- **Database records:** {action_cnt} audit log entries, {conv_cnt} conversations, {msg_cnt} chat messages, "
            f"{app_cnt} approval drafts/emails, and {flr_cnt} floor progress update(s) across {db['total_tables']} tables.\n"
            f"- **Document trail:** {docs['jsonl_entries']} JSONL event lines and an auto-updated Markdown audit document ready to view or download."
        )
        recent_lines = "\n".join(
            f"- #{e['log_id']} [{e['timestamp'][:19].replace('T', ' ')}Z · Day {e['simulated_day']}] {e['action_type']} ({e['status']}): {e['summary']}"
            for e in meaningful
        )
        table_lines = ", ".join(f"{t['name']}={t['rows']}" for t in db["tables"] if t["rows"] > 0)
        details = (
            f"Database Engine: {db_engine} at {db['state_db_path']}\n"
            f"Active Tables: {table_lines}\n"
            f"Audit Documents: {docs['audit_markdown_path']} and {docs['jsonl_path']}\n\n"
            f"Recent Events:\n{recent_lines}"
        )

        return ChatQueryResponse(
            query_id=query_id,
            session_id=session_id,
            intent="general_project_question",
            intent_confidence=0.98,
            scope_note="audit_log_requested",
            answer_text=ans,
            details_text=details,
            steps_taken=[
                f"Inspected {db_engine} database ({db['total_tables']} tables, {db['total_rows']} total rows)",
                f"Synced human-readable document at {docs['audit_markdown_path']}",
                f"Loaded latest {len(payload['entries'])} entries from action_log & {docs['jsonl_entries']} lines from {docs['jsonl_path']}",
            ],
            pending_count=self.get_pending(session_id).count,
            citations=[],
            confidence=ConfidenceAssessment(
                score=0.98,
                rationale=f"Reconciled live {db_engine} schema/row counts with append-only JSONL and Markdown audit log files.",
                missing_data=[],
                requires_human_handoff=False,
            ),
            confidence_label="High confidence",
            log_id=q_log_id,
        )
