"""Materials, delay root-cause, vendor info, draft composition, and vendor comparison handlers."""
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
from src.chat.handlers import add_days as _add_days, stable_id as _stable_id
from src.chat.intent_router import classify_intent, infer_product_filter
from src.chat.memory_manager import parse_delay_scope
from src.chat.procurement_intelligence import (
    build_consolidated_vendor_followups,
    build_mitigation_options,
    compare_compatible_vendors,
    investigate_delivery_delay,
    select_and_rank_delayed_deliveries,
)
from src.chat.vendor_decision import build_vendor_decision
from src.chat.vendor_simulator import process_vendor_replies_for_day, recover_in_flight_work
from src.llm.client import BaseLLMClient
from src.project.service import ProjectViewService, confidence_word
from src.reports.metrics_engine import DATA_NOT_AVAILABLE, build_executive_report_skeleton
from src.reports.service import ExecutiveReportService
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


class ProcurementHandlersMixin:
    def _handle_materials_and_delays(
        self,
        *,
        query_id: str,
        session_id: str,
        query: str,
        intent: str,
        target_entity: Optional[str],
        cls_confidence: float,
        exec_data: Any,
        as_of_date: str,
        sim_day: int,
        use_llm: bool,
        q_log_id: int,
        resolved_ctx: Optional[Any] = None,
    ) -> ChatQueryResponse:
        from src.chat.vendor_ranking import resolve_vendor_ranking_followup

        ranking_mem = getattr(getattr(resolved_ctx, "memory", None), "last_vendor_ranking", None)
        if intent == "vendor_followup_email" and ranking_mem and re.search(
            r"\b(last|lowest|worst|poorest|bottom|weakest|lowest-performing|first|top)\b",
            query,
            re.IGNORECASE,
        ):
            r_fu = resolve_vendor_ranking_followup(
                self,
                query=query,
                ranking=ranking_mem,
                session_id=session_id,
                as_of_date=as_of_date,
            )
            if r_fu.get("handled"):
                draft_objs = [VendorEmailDraftApproval.model_validate(d) for d in (r_fu.get("email_drafts") or [])]
                cits_fu = [SourceCitation.model_validate(c) for c in (r_fu.get("citations") or [])[:8]]
                return ChatQueryResponse(
                    currency="INR",
                    query_id=query_id,
                    session_id=session_id,
                    intent="vendor_followup_email",
                    intent_confidence=cls_confidence,
                    scope_note="Follow-up draft prepared from verified vendor performance ranking — requires your approval before sending.",
                    answer_text=r_fu["answer_text"],
                    vendors_table=r_fu.get("vendors_table") or [],
                    email_drafts=draft_objs,
                    needs_human_review=bool(r_fu.get("needs_human_review")),
                    pending_count=self.get_pending(session_id).count,
                    citations=cits_fu,
                    confidence=ConfidenceAssessment(
                        score=0.92 if not r_fu.get("needs_human_review") else 0.72,
                        rationale="Drafted targeted follow-up email based on persisted vendor performance ranking metrics.",
                        missing_data=[],
                        requires_human_handoff=bool(r_fu.get("needs_human_review")),
                    ),
                    confidence_label=confidence_word(0.92),
                    log_id=q_log_id,
                )

        vendors_by_id = self._load_vendor_contacts(session_id)
        mats_raw = self._load_materials_raw()
        is_overview_and_delay = target_entity == "OVERVIEW_AND_DELAY"
        eff_target = None if is_overview_and_delay else target_entity
        if not eff_target and resolved_ctx is not None:
            if re.search(r"\b(this vendor|this supplier|this material|it|delayed supplier|that vendor)\b", query, re.IGNORECASE):
                eff_target = resolved_ctx.resolved_material_id or resolved_ctx.resolved_vendor_id
        conv_ctx_txt = getattr(resolved_ctx, "prompt_context_summary", None) if resolved_ctx is not None else None

        # Index delay events by material_id (pick highest severity per material)
        delays_all = exec_data.delay_analysis.known_causes + exec_data.delay_analysis.suspected_causes
        delay_by_mat: dict[str, Any] = {}
        for d in delays_all:
            # Match by explicit material_id first, then fall back to item name / activity_id
            matched_mid = d.material_id if (d.material_id and d.material_id in mats_raw) else None
            if not matched_mid:
                matched_mid = next(
                    (mid for mid, mr in mats_raw.items() if mr["item"] == d.material_or_equipment),
                    None,
                )
            if not matched_mid:
                matched_mid = next(
                    (mid for mid, mr in mats_raw.items() if mr["activity_id"] == d.activity_id),
                    None,
                )
            if matched_mid and (matched_mid not in delay_by_mat or d.days_late > delay_by_mat[matched_mid].days_late):
                delay_by_mat[matched_mid] = d

        # Gather non-delivered materials (yet to arrive) from computed section 4
        non_delivered = (
            exec_data.materials_status.yet_to_buy
            + exec_data.materials_status.submittal_pending
            + exec_data.materials_status.ordered
            + exec_data.materials_status.in_transit
        )

        rows: list[DelayedMaterialRow] = []
        for m in non_delivered:
            raw_m = mats_raw.get(m.material_id, {})
            vid = str(raw_m.get("vendor_id") or "").strip()
            vrec = vendors_by_id.get(vid, {}) if vid else {}
            vemail = str(vrec.get("email") or "").strip()
            raw_vname = str(m.vendor_name or vrec.get("vendor_name") or "").strip()
            vname_display = raw_vname if raw_vname else "No vendor linked"
            vid_display = vid if (vid and vid != "UNKNOWN" and raw_vname) else "No vendor linked"
            d_hit = delay_by_mat.get(m.material_id)

            days_late = (
                int(d_hit.days_late)
                if d_hit
                else (
                    int(m.days_past_safe_order)
                    if (m.days_past_safe_order and m.days_past_safe_order > 0)
                    else 0
                )
            )
            is_delayed = bool(
                d_hit is not None
                or m.status_flag in ("RISK", "PAST_ORDER_DEADLINE")
                or (m.days_past_safe_order is not None and m.days_past_safe_order > 0)
            )
            impact_days = (
                int(d_hit.impact_on_finish_days)
                if d_hit
                else (days_late if m.float_days <= 0 else max(0, days_late - max(0, m.float_days)))
            )
            is_crit = bool((d_hit and d_hit.is_critical_path) or m.float_days <= 0 or impact_days > 0)
            is_confirmed = bool((d_hit is None) or (d_hit.certainty == "KNOWN"))
            drives_finish = bool(is_delayed and (impact_days > 0 or is_crit))
            impact_tier = (
                "drives_finish"
                if drives_finish
                else ("watch" if is_delayed else "has_float")
            )

            conf = float(d_hit.confidence) if d_hit else 0.90
            needs_review = bool(
                (d_hit and d_hit.needs_human_review)
                or conf < self.confidence_threshold
                or (is_delayed and not vemail)
                or not is_confirmed
            )

            if d_hit:
                reason = f"{d_hit.root_cause_category}: {d_hit.root_cause_detail}"
            elif m.status_flag == "PAST_ORDER_DEADLINE":
                reason = f"Past latest safe order date ({format_indian_date(m.latest_safe_order_date)}) by {m.days_past_safe_order} days."
            elif m.status == "IN_TRANSIT":
                reason = "In transit from factory — tracking within schedule float."
            elif m.status == "ORDERED":
                reason = "PO issued — in factory production within float."
            else:
                reason = f"Yet to buy — safe order window closes {format_indian_date(m.latest_safe_order_date)}."

            cites = list(m.citations)
            if d_hit:
                seen = {(c.document, c.locator) for c in cites}
                for dc in d_hit.citations:
                    if (dc.document, dc.locator) not in seen:
                        cites.append(dc)
                        seen.add((dc.document, dc.locator))

            rows.append(
                DelayedMaterialRow(
                    material_id=m.material_id,
                    material_name=m.item,
                    package_name=m.package_name,
                    quantity_display=m.quantity_display,
                    vendor_id=vid_display,
                    vendor_name=vname_display,
                    vendor_email=vemail,
                    po_number=m.po_number,
                    order_date=m.order_date,
                    required_on_site_date=m.required_on_site_date,
                    expected_delivery_range=m.expected_delivery_range,
                    float_days=m.float_days,
                    days_late=days_late,
                    status=m.status,
                    plain_status=str(raw_m.get("plain_status") or ("Delayed" if is_delayed else "Ordered")),
                    status_flag=m.status_flag,
                    is_delayed_or_at_risk=is_delayed,
                    reason=reason,
                    confidence=conf,
                    confidence_label=confidence_word(conf),
                    needs_human_review=needs_review,
                    cost_inr=m.cost_inr,
                    latest_safe_order_date=m.latest_safe_order_date,
                    floor_labels=list(raw_m.get("floor_ids") or []),
                    impact_tier=impact_tier,  # type: ignore[arg-type]
                    drives_finish_date=drives_finish,
                    impact_on_finish_days=impact_days,
                    is_confirmed=is_confirmed,
                    citations=cites,
                )
            )

        # Sort by impact on finish date first (drives_finish -> impact_on_finish_days -> days_late -> low float)
        impact_sort_key = lambda r: (
            not r.is_delayed_or_at_risk,
            not r.drives_finish_date,
            -r.impact_on_finish_days,
            -r.days_late,
            r.float_days,
        )

        # Extract strict query constraints (e.g. 'more than 7 days' -> delay_gt_days = 7)
        from src.orchestrator.nodes.intake import extract_query_constraints

        q_constraints = extract_query_constraints(query)
        delay_scope = (
            getattr(resolved_ctx, "delay_scope", None)
            if resolved_ctx is not None
            else None
        ) or parse_delay_scope(query)
        min_delay_days = (
            delay_scope.min_delay_gt_days
            if delay_scope.min_delay_gt_days is not None
            else q_constraints.get("delay_gt_days")
        )
        allow_single_ctx = delay_scope.scope_mode == "single"
        eff_single_target = eff_target if allow_single_ctx else None

        # Filter rows depending on asked intent & dynamic multi-entity scope / ranking criteria
        missing_contacts_info: list[dict[str, Any]] = []
        if intent in ("delay_analysis", "vendor_followup_email"):
            te_lookup = eff_single_target
            if not te_lookup and allow_single_ctx and intent == "vendor_followup_email" and resolved_ctx is not None:
                te_lookup = resolved_ctx.resolved_vendor_id or resolved_ctx.resolved_material_id
            row_by_mid = {r.material_id: r for r in rows}
            delayed_dicts = [
                {
                    "material_id": r.material_id,
                    "material_name": r.material_name,
                    "vendor_id": r.vendor_id,
                    "vendor_name": r.vendor_name,
                    "vendor_email": r.vendor_email,
                    "po_number": r.po_number,
                    "quantity_display": r.quantity_display,
                    "required_on_site_date": r.required_on_site_date,
                    "expected_delivery_range": r.expected_delivery_range,
                    "days_late": r.days_late,
                    "float_days": r.float_days,
                    "impact_on_finish_days": r.impact_on_finish_days,
                    "is_critical_path": bool((delay_by_mat.get(r.material_id) and delay_by_mat[r.material_id].is_critical_path) or r.float_days <= 0),
                    "cost_inr": r.cost_inr,
                    "confidence": r.confidence,
                    "reason": r.reason,
                    "is_delayed_or_at_risk": r.is_delayed_or_at_risk,
                }
                for r in rows
                if r.is_delayed_or_at_risk
            ]
            selected_dicts, _sel_meta = select_and_rank_delayed_deliveries(
                delayed_dicts,
                delay_scope,
                min_delay_fallback=q_constraints.get("delay_gt_days"),
                explicit_target=te_lookup,
                resolved_ctx=resolved_ctx,
            )
            display_rows = [row_by_mid[d["material_id"]] for d in selected_dicts if d["material_id"] in row_by_mid]
        else:
            # materials_status: show all materials yet to arrive, critical drivers first
            display_rows = sorted(rows, key=impact_sort_key)
            if min_delay_days is not None:
                display_rows = [r for r in display_rows if r.days_late > int(min_delay_days)]

        delay_investigation: Optional[dict[str, Any]] = None
        if intent in ("delay_analysis", "vendor_followup_email") and allow_single_ctx and (eff_single_target or (len(display_rows) == 1)):
            probe_mid = (
                eff_single_target
                if (eff_single_target and str(eff_single_target).upper().startswith("MAT-"))
                else (display_rows[0].material_id if len(display_rows) >= 1 and eff_single_target else None)
            )
            probe_vid = eff_single_target if (eff_single_target and str(eff_single_target).upper().startswith("VND-")) else None
            delay_investigation = investigate_delivery_delay(
                self.store,
                self.data_dir,
                material_id=probe_mid,
                vendor_id=probe_vid,
                query=query,
                session_id=session_id,
                as_of_date=as_of_date,
            )

        # Draft consolidated per-vendor emails ONLY for selected delayed / at-risk items!
        delayed_rows = [r for r in display_rows if r.is_delayed_or_at_risk]
        delayed_payloads = [
            {
                "material_id": r.material_id,
                "material_name": r.material_name,
                "vendor_id": r.vendor_id,
                "vendor_name": r.vendor_name,
                "vendor_email": r.vendor_email,
                "po_number": r.po_number,
                "quantity_display": r.quantity_display,
                "required_on_site_date": r.required_on_site_date,
                "expected_delivery_range": r.expected_delivery_range,
                "days_late": r.days_late,
                "float_days": r.float_days,
                "impact_on_finish_days": r.impact_on_finish_days,
                "confidence": r.confidence,
                "reason": r.reason,
            }
            for r in delayed_rows
        ]
        all_row_cites: list[SourceCitation] = []
        seen_rc: set[tuple[str, str]] = set()
        for r in delayed_rows:
            for c in r.citations:
                ck = (c.document, c.locator)
                if ck not in seen_rc:
                    seen_rc.add(ck)
                    all_row_cites.append(c)
        drafts, missing_contacts_info = build_consolidated_vendor_followups(
            delayed_payloads,
            store=self.store,
            session_id=session_id,
            as_of_date=as_of_date,
            citations=all_row_cites,
            min_delay=min_delay_days,
            key_prefix="chat_vendor_followup",
            confidence_threshold=self.confidence_threshold,
            guard=self.guard,
        )

        # Deduplicate citations
        all_cites: list[SourceCitation] = []
        seen_c: set[tuple[str, str]] = set()
        for r in display_rows:
            for c in r.citations:
                k = (c.document, c.locator)
                if k not in seen_c:
                    seen_c.add(k)
                    all_cites.append(c)

        actionable_drafts = [d for d in drafts if not d.missing_contact]
        flagged_drafts = [d for d in drafts if d.needs_human_review]

        # Exact report-matched forecast dates & variance
        contract_raw = str(exec_data.finish_forecast.contract_finish_date or "2027-05-14")
        forecast_raw = str(exec_data.finish_forecast.forecast_finish_range.likely or contract_raw)
        try:
            forecast_delay_days = max(
                0,
                (date.fromisoformat(forecast_raw[:10]) - date.fromisoformat(contract_raw[:10])).days,
            )
        except Exception:
            forecast_delay_days = 0
        contract_str = format_indian_date(contract_raw)
        forecast_str = format_indian_date(forecast_raw)

        # Suspected causes separated cleanly ("What we don't know yet")
        suspected_notes: list[SuspectedCauseNote] = []
        for sc in exec_data.delay_analysis.suspected_causes:
            raw_m = mats_raw.get(sc.material_id, {}) if sc.material_id else {}
            svid = str(sc.vendor_id or raw_m.get("vendor_id") or "").strip()
            svname = str(sc.vendor_name or "").strip()
            suspected_notes.append(
                SuspectedCauseNote(
                    material_id=sc.material_id or None,
                    material_name=sc.material_or_equipment,
                    vendor_name=svname if svname else "No vendor linked",
                    vendor_id=svid if (svid and svid != "UNKNOWN" and svname) else None,
                    summary=f"{sc.root_cause_category}: {sc.root_cause_detail}",
                    missing_evidence=sc.evidence_summary or "Unconfirmed — missing signed vendor or factory proof.",
                    citations=list(sc.citations),
                )
            )
        # Merge suspected cites into all_cites so inline source drawer always resolves
        for sn in suspected_notes:
            for c in sn.citations:
                k = (c.document, c.locator)
                if k not in seen_c:
                    seen_c.add(k)
                    all_cites.append(c)

        # Top 3 finish-date drivers + remaining collapsed items
        top_drivers = display_rows[:3]
        top_ids = {r.material_id for r in top_drivers}
        other_items = [r for r in display_rows if r.material_id not in top_ids]
        lead_row = top_drivers[0] if top_drivers else None

        distinct_vendors_count = len(
            {r.vendor_name for r in delayed_rows if r.vendor_name and r.vendor_name != "No vendor linked"}
        )
        delayed_cost_inr = sum(int(r.cost_inr or 0) for r in delayed_rows)

        if intent == "materials_status":
            verdict_line = (
                f"{len(display_rows)} materials have not arrived on site yet as of {format_indian_date(as_of_date)}: "
                f"{len(delayed_rows)} are delayed or at risk and {len(display_rows) - len(delayed_rows)} have float. "
                f"Forecast finish is {forecast_str} ({forecast_delay_days} days after the {contract_str} contract date)."
            )
            fallback_answer = verdict_line
        elif intent == "delay_analysis":
            lead_txt = f"{lead_row.material_name} ({lead_row.material_id})" if lead_row else "critical-path materials"
            if is_overview_and_delay:
                wk = exec_data.work_completed
                cb = exec_data.cost_and_budget
                overview_prefix = (
                    f"**Project Alpha Overview (24MW Tier III Data Center):** Currently **{wk.overall_actual_pct:.1f}% complete** "
                    f"(vs **{wk.overall_planned_pct:.1f}% planned**, variance **{wk.variance_pct:+.1f}%**), with "
                    f"**{wk.floors_built} of {wk.floors_total} floors** built, **{format_inr(cb.total_budget_inr)}** approved budget "
                    f"and **{format_inr(cb.committed_inr)}** committed across POs.\n\n"
                    f"**Why It Is Delayed:** "
                )
            else:
                overview_prefix = ""

            if delay_investigation and delay_investigation.get("found") and allow_single_ctx and (eff_single_target or len(display_rows) == 1):
                mat_d = delay_investigation["material"]
                po_d = delay_investigation["purchase_order"]
                ven_d = delay_investigation["vendor"]
                sched_d = delay_investigation["schedule_impact"]
                rc_status = delay_investigation["root_cause_status"]
                conf_causes = delay_investigation["confirmed_causes"]
                prob_causes = delay_investigation["probable_causes"]
                gaps = delay_investigation["missing_evidence_gaps"]
                causes_block = []
                if conf_causes:
                    causes_block.append("**Confirmed Root Cause(s):** " + "; ".join(c["summary"] for c in conf_causes))
                if prob_causes:
                    causes_block.append("**Probable / Suspected Cause(s):** " + "; ".join(c["summary"] for c in prob_causes))
                if rc_status == "UNKNOWN" or not (conf_causes or prob_causes):
                    causes_block.append(
                        "**Root Cause Status:** `UNKNOWN` — No confirmed delay reason is recorded in delay logs, emails, or submittal logs."
                    )
                if gaps:
                    causes_block.append("**Missing / Unverified Evidence:** " + "; ".join(gaps))
                verdict_line = (
                    f"**{mat_d['item']} (`{mat_d['material_id']}`)** from **{ven_d['vendor_name']} (`{ven_d['vendor_id']}`)** "
                    f"(PO `{po_d.get('po_number') or 'Pending'}`, status `{po_d.get('po_status')}`): promised on site "
                    f"**{format_indian_date(po_d.get('promised_delivery_date'))}**, currently expected "
                    f"**{format_indian_date(po_d.get('expected_delivery_date'))}** (**{sched_d['days_late']} days late**, "
                    f"float `{sched_d['total_float_days']}d`).\n\n"
                    + "\n".join(causes_block)
                    + f"\n\n**Downstream Impact:** {delay_investigation['downstream_impact']}"
                    + f"\n**Recommended Next Action:** {delay_investigation['recommended_verification_action']}"
                )
                for dc in delay_investigation.get("citations") or []:
                    try:
                        sc_obj = SourceCitation.model_validate(dc)
                        k = (sc_obj.document, sc_obj.locator)
                        if k not in seen_c:
                            seen_c.add(k)
                            all_cites.append(sc_obj)
                    except Exception:
                        pass
            elif forecast_delay_days > 0 or len(delayed_rows) > 0:
                verdict_line = (
                    f"{overview_prefix}Forecast finish is **{forecast_str}**, "
                    f"**{forecast_delay_days} days** after the contract date ({contract_str}), "
                    f"mainly driven by **{lead_txt}** (plus {max(0, len(delayed_rows) - 1)} additional delayed/at-risk item(s))."
                )
            else:
                verdict_line = (
                    f"{overview_prefix}No finish-date delay forecast as of {format_indian_date(as_of_date)} "
                    f"against contract {contract_str}."
                )
            fallback_answer = verdict_line
        else:
            missing_note = (
                " Missing verified email for: "
                + "; ".join(f"{mc['vendor_name']} ({mc['vendor_id']} — {', '.join(mc['material_ids'])})" for mc in missing_contacts_info)
                + "."
                if missing_contacts_info
                else ""
            )
            verdict_line = (
                f"Prepared {len(actionable_drafts)} consolidated vendor follow-up email(s) across {len(delayed_rows)} selected delayed material(s) using verified contacts"
                + (f" ({len(flagged_drafts)} item(s) marked Needs human review)." if flagged_drafts else ".")
                + missing_note
            )
            fallback_answer = verdict_line + " Review, edit, or send below — nothing sends without your approval."

        # Key metrics tiles (keep concise: 3 schedule tiles on delay_analysis; add cost tile only if non-delay / cost relevant)
        key_tiles: list[KeyMetricTile] = [
            KeyMetricTile(
                label="Delayed items",
                value=str(len(delayed_rows)),
                tone="risk" if len(delayed_rows) > 0 else "success",
            ),
            KeyMetricTile(
                label="Forecast delay",
                value=f"+{forecast_delay_days} days" if forecast_delay_days > 0 else "On time",
                tone="risk" if forecast_delay_days > 0 else "success",
            ),
            KeyMetricTile(
                label="Vendors involved",
                value=str(distinct_vendors_count),
                tone="default",
            ),
        ]
        if intent == "materials_status" and delayed_cost_inr > 0:
            key_tiles.append(
                KeyMetricTile(
                    label="Cost exposure",
                    value=format_inr(delayed_cost_inr, compact=True),
                    tone="warning",
                )
            )

        actionable_vendor_count = len(
            {d.vendor_id for d in actionable_drafts if d.vendor_id and d.status == "PENDING"}
        )
        pending_ready_count = sum(
            1 for d in actionable_drafts if d.status == "PENDING"
        )
        steps_taken = [
            f"Checked {len(mats_raw)} materials in materials_bom.json (found {len(display_rows)} non-delivered / tracked).",
            f"Matched {len(vendors_by_id)} vendor profiles in vendors.json across delayed items.",
            f"Checked schedule dates against baseline & forecast finish ({forecast_str} vs contract {contract_str}).",
            f"Separated {len(exec_data.delay_analysis.known_causes)} confirmed cause(s) from {len(suspected_notes)} suspected cause(s).",
            f"Verified {len(all_cites)} source citation(s) across project records and inbox.",
        ]

        structured_card: Optional[StructuredAnswerPayload] = None
        if intent in ("delay_analysis", "materials_status"):
            top_vendor_name = lead_row.vendor_name if lead_row else "top vendor"
            suggest_count = actionable_vendor_count or pending_ready_count
            structured_card = StructuredAnswerPayload(
                card_kind=intent,  # type: ignore[arg-type]
                verdict_line=verdict_line,
                forecast_finish_date=forecast_str,
                contract_finish_date=contract_str,
                forecast_delay_days=forecast_delay_days,
                key_numbers=key_tiles,
                top_drivers=top_drivers,
                other_items=other_items,
                suspected_causes=suspected_notes,
                amber_suggests_text=(
                    f"I can draft follow-up emails to the {suggest_count} "
                    f"vendor{'s' if suggest_count != 1 else ''} whose items are late."
                ),
                pending_approvals_notice=(
                    f"{pending_ready_count} follow-up email{'s' if pending_ready_count != 1 else ''} "
                    f"{'are' if pending_ready_count != 1 else 'is'} waiting for your approval"
                    if pending_ready_count > 0
                    else None
                ),
                suggested_actions=[
                    SuggestedActionItem(
                        action_id="draft_emails",
                        label="Draft emails",
                        count=pending_ready_count,
                    ),
                    SuggestedActionItem(
                        action_id="show_cost_impact",
                        label="Show cost impact",
                        query="What is the cost impact and budget exposure of these delayed materials?",
                    ),
                    SuggestedActionItem(
                        action_id="generate_report",
                        label="Generate today's report",
                        query="Generate today's report",
                    ),
                ],
                follow_up_chips=[
                    "Which of these can recover with an expedite?",
                    f"Compare cheaper alternate vendors for {lead_row.material_name}" if lead_row else "Which vendor is the most delayed?",
                    f"Draft emails to all {pending_ready_count or len(actionable_drafts)} delayed vendors",
                ],
            )

        if structured_card is not None:
            if is_overview_and_delay and use_llm:
                verified_compound = {
                    "project_overview": {
                        "project_name": exec_data.meta.project_name,
                        "actual_pct": f"{exec_data.work_completed.overall_actual_pct:.1f}%",
                        "planned_pct": f"{exec_data.work_completed.overall_planned_pct:.1f}%",
                        "floors_built": f"{exec_data.work_completed.floors_built}/{exec_data.work_completed.floors_total}",
                        "total_budget_inr": format_inr(exec_data.cost_and_budget.total_budget_inr),
                        "committed_inr": format_inr(exec_data.cost_and_budget.committed_inr),
                        "contract_finish": contract_str,
                        "forecast_finish": forecast_str,
                        "delay_days": forecast_delay_days,
                    },
                    "top_delays": [
                        {
                            "material": f"{r.material_name} ({r.material_id})",
                            "vendor": f"{r.vendor_name} ({r.vendor_id})",
                            "days_late": r.days_late,
                            "reason": r.reason,
                        }
                        for r in display_rows[:5]
                    ],
                }
                answer, details_text = enhance_answer_with_llm(
                    query=query,
                    intent=intent,
                    verified_data=verified_compound,
                    fallback_answer=verdict_line,
                    fallback_details="\n".join(f"- {s}" for s in steps_taken),
                    llm_client=self.llm,
                    use_llm=use_llm,
                    job_id=session_id,
                    conversation_context=conv_ctx_txt,
                )
                structured_card.verdict_line = answer
            elif delay_investigation and delay_investigation.get("found") and use_llm:
                answer, details_text = enhance_answer_with_llm(
                    query=query,
                    intent=intent,
                    verified_data=delay_investigation,
                    fallback_answer=verdict_line,
                    fallback_details="\n".join(f"- {s}" for s in steps_taken),
                    llm_client=self.llm,
                    use_llm=use_llm,
                    job_id=session_id,
                    conversation_context=conv_ctx_txt,
                )
            else:
                answer = verdict_line
                details_text = "\n".join(f"- {s}" for s in steps_taken)
        else:
            verified_delay_payload = {
                "as_of_date": format_indian_date(as_of_date),
                "intent": intent,
                "total_shown": len(display_rows),
                "delayed_or_at_risk_count": len(delayed_rows),
                "on_track_count": len(display_rows) - len(delayed_rows),
                "drafted_emails_ready_for_approval": len(actionable_drafts),
                "needs_human_review_count": len(flagged_drafts),
                "items": [
                    {
                        "name": r.material_name,
                        "code": r.material_id,
                        "vendor_name": r.vendor_name,
                        "vendor_id": r.vendor_id,
                        "quantity": r.quantity_display,
                        "cost_inr": format_inr(r.cost_inr) + " (excl. GST)",
                        "plain_status": r.plain_status,
                        "days_late": r.days_late,
                        "required_on_site": format_indian_date(r.required_on_site_date),
                        "expected_delivery": format_indian_date(r.expected_delivery_range),
                        "reason": r.reason,
                        "needs_human_review": r.needs_human_review,
                    }
                    for r in display_rows[:12]
                ],
            }
            answer, details_text = enhance_answer_with_llm(
                query=query,
                intent=intent,
                verified_data=verified_delay_payload,
                fallback_answer=fallback_answer,
                fallback_details="\n".join(f"- {s}" for s in steps_taken),
                product_filter="delayed" if intent == "delay_analysis" else "yet_to_arrive",
                llm_client=self.llm,
                use_llm=use_llm,
                job_id=session_id,
                conversation_context=conv_ctx_txt,
            )

        min_conf = min((r.confidence for r in display_rows), default=0.90)
        suspected_cnt = len(suspected_notes)
        total_causes_cnt = max(len(delayed_rows), len(delays_all), suspected_cnt)
        if suspected_cnt > 0:
            eff_conf = round(min(min_conf, 0.78), 2)
            conf_rationale = (
                f"{suspected_cnt} of {total_causes_cnt} delay causes are suspected, not confirmed by a vendor/document source."
            )
            if flagged_drafts:
                conf_rationale += f" {len(flagged_drafts)} item(s) also require human contact/document verification."
        elif flagged_drafts:
            eff_conf = round(min_conf, 2)
            conf_rationale = (
                f"Verified against PO, schedule, and delay sources; {len(flagged_drafts)} vendor/item flagged for human verification."
            )
        else:
            eff_conf = round(min_conf, 2)
            conf_rationale = (
                f"All {len(display_rows)} item(s) verified directly against BOM, PO, schedule, and delay records."
            )

        pending_cnt = self.get_pending(session_id).count
        highlight = (
            ProjectHighlightTarget(
                kind="product",
                id=lead_row.material_id,
                label=f"{lead_row.material_name} ({lead_row.material_id})",
            )
            if lead_row
            else None
        )
        return ChatQueryResponse(
            query_id=query_id,
            session_id=session_id,
            intent=intent,  # type: ignore[arg-type]
            intent_confidence=cls_confidence,
            answer_text=answer,
            details_text=details_text,
            highlight_target=highlight,
            materials_table=display_rows,
            email_drafts=drafts,
            report_card=None,  # NEVER attach report unless generate_report was asked!
            structured_card=structured_card,
            steps_taken=steps_taken,
            pending_count=pending_cnt,
            citations=all_cites[:14],
            confidence=ConfidenceAssessment(
                score=eff_conf,
                rationale=conf_rationale,
                missing_data=[d.human_review_prompt for d in flagged_drafts if d.human_review_prompt],
                requires_human_handoff=bool(flagged_drafts or suspected_cnt > 0),
            ),
            confidence_label=confidence_word(eff_conf),
            needs_human_review=bool(flagged_drafts or suspected_cnt > 0),
            log_id=q_log_id,
        )

    def _compose_vendor_draft(
        self,
        r: DelayedMaterialRow,
        *,
        deadline: str,
        as_of_date: str,
    ) -> tuple[str, str, str]:
        po_ref = r.po_number if r.po_number != "Not issued" else "PO pending release"
        req_ind = format_indian_date(r.required_on_site_date)
        exp_ind = format_indian_date(r.expected_delivery_range)
        asof_ind = format_indian_date(as_of_date)
        dl_ind = format_indian_date(deadline)
        safe_ind = format_indian_date(r.latest_safe_order_date)

        if r.status_flag == "PAST_ORDER_DEADLINE":
            subject = f"URGENT: Quote & Expedite Lead Time Needed — {r.material_id} ({r.material_name})"
            request_line = (
                f"Please confirm current pricing in INR (excl. GST), earliest firm delivery date, and any expedite option so we can issue the PO immediately "
                f"to meet our {req_ind} required-on-site date."
            )
            why = f"{r.material_id} is past its latest safe order date ({safe_ind}); required on site {req_ind}."
        elif r.days_late >= 30:
            subject = f"ACTION REQUIRED: Delivery Slip & Expedite Options — {r.material_id} ({r.material_name})"
            request_line = (
                f"Please confirm a binding delivery schedule and provide a formal expedite quote in INR (excl. GST) to recover the {r.days_late}-day slip "
                f"and achieve delivery on or before {req_ind}."
            )
            why = f"{r.material_id} projects {r.days_late} days late ({exp_ind}) against critical milestone {req_ind}."
        else:
            subject = f"Follow-Up Required: {r.material_id} {r.material_name} ({po_ref})"
            request_line = (
                f"Please submit the pending documentation and confirm your firm delivery range so fabrication stays aligned "
                f"with our {req_ind} required-on-site date."
            )
            why = f"{r.material_id} is delayed/at risk ({r.days_late}d late, {r.float_days}d float) — {r.reason[:110]}"

        body = (
            f"Hello {r.vendor_name} Project Team,\n\n"
            f"Regarding Project Alpha — 24MW Tier III Data Center ({po_ref}):\n"
            f"- Material: {r.material_name} ({r.material_id}), Qty: {r.quantity_display}, Value: {format_inr(r.cost_inr)} (excl. GST)\n"
            f"- Required on site: {req_ind}\n"
            f"- Current expected delivery range: {exp_ind}\n"
            f"- Issue identified as of {asof_ind}: {r.reason}\n\n"
            f"{request_line}\n\n"
            f"Please respond by {dl_ind} with your confirmed dates and next steps.\n\n"
            f"Best regards,\n"
            f"Project Alpha Procurement Team"
        )
        return subject, body, why

    def _handle_vendor_info(
        self,
        *,
        query_id: str,
        session_id: str,
        query: str,
        target_entity: Optional[str],
        cls_confidence: float,
        exec_data: Any,
        use_llm: bool,
        q_log_id: int,
        resolved_ctx: Optional[Any] = None,
    ) -> ChatQueryResponse:
        rows = exec_data.vendors.directory
        eff_target = target_entity or (
            getattr(resolved_ctx, "resolved_vendor_id", None) if resolved_ctx is not None else None
        )
        q_low = (eff_target or query).lower()
        filtered = [v for v in rows if v.vendor_name.lower() in q_low or v.vendor_id.lower() in q_low]
        show_rows = filtered or rows

        cites = [c for v in show_rows for c in v.citations]
        missing = [
            f"{v.vendor_name} ({v.vendor_id}): on-time rate {DATA_NOT_AVAILABLE}"
            for v in show_rows
            if v.on_time_delivery_rate is None
        ]
        fallback_answer = (
            f"Showing {len(show_rows)} verified vendor record(s) from vendors.json and purchase_orders.json. "
            f"Top committed spend share is {exec_data.vendors.top_vendor_name} ({exec_data.vendors.top_vendor_share_pct:.1f}%)."
        )
        contacts = self._load_vendor_contacts(session_id)
        mem_contacts = self.store.list_vendor_contacts_memory(session_id)
        # Merge saved contact-memory records matched to query or shown alongside project vendors
        mem_filtered = [
            mc
            for mc in mem_contacts
            if mc.get("vendor_name", "").lower() in q_low
            or (mc.get("vendor_id") or "").lower() in q_low
            or (mc.get("contact_person") or "").lower() in q_low
        ]
        if (target_entity or re.search(r"\bvnd-\d{3}\b", query, re.IGNORECASE)) and not filtered and not mem_filtered:
            return ChatQueryResponse(
                query_id=query_id,
                session_id=session_id,
                intent="vendor_info",
                intent_confidence=cls_confidence,
                answer_text=(
                    "Not sure — I couldn't find a matching vendor in verified Project Alpha records or uploaded documents. "
                    "Please check the vendor name or ID with a human."
                ),
                pending_count=self.get_pending(session_id).count,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=0.55,
                    rationale="Targeted vendor not found in vendors.json or uploaded document memory; abstaining instead of guessing.",
                    missing_data=["Requested vendor not found in workspace records."],
                    requires_human_handoff=True,
                ),
                confidence_label=confidence_word(0.55),
                needs_human_review=True,
                log_id=q_log_id,
            )
        show_mem_contacts = mem_filtered or (mem_contacts if not filtered else [])

        # Enrich project vendor dict with remembered contact fields
        mem_by_vid = {str(mc["vendor_id"]): mc for mc in mem_contacts if mc.get("vendor_id")}
        mem_by_name = {mc["vendor_name"].lower(): mc for mc in mem_contacts if mc.get("vendor_name")}

        vendor_rows_for_llm: list[dict[str, Any]] = []
        for v in show_rows:
            base_c = contacts.get(v.vendor_id) or {}
            mc = mem_by_vid.get(v.vendor_id) or mem_by_name.get(v.vendor_name.lower()) or {}
            vendor_rows_for_llm.append(
                {
                    "vendor_name": v.vendor_name,
                    "vendor_id": v.vendor_id,
                    "category": v.category,
                    "items_supplied": v.items_supplied,
                    "total_po_value_inr": format_inr(v.total_po_value_inr) + " (excl. GST)",
                    "on_time_rate": v.on_time_display,
                    "prior_history": v.prior_history_note,
                    "contact_person": mc.get("contact_person") or base_c.get("contact_name") or DATA_NOT_AVAILABLE,
                    "contact_email": mc.get("email") or base_c.get("email") or DATA_NOT_AVAILABLE,
                    "contact_phone": mc.get("phone") or base_c.get("phone") or DATA_NOT_AVAILABLE,
                }
            )

        extra_uploaded_rows: list[dict[str, Any]] = []
        shown_names = {r["vendor_name"].lower() for r in vendor_rows_for_llm}
        for mc in show_mem_contacts:
            if mc["vendor_name"].lower() in shown_names:
                continue
            extra_uploaded_rows.append(
                {
                    "vendor_id": mc.get("vendor_id") or "UPLOADED",
                    "vendor_name": mc["vendor_name"],
                    "category": mc.get("role_or_trade") or "Uploaded document vendor",
                    "contact_person": mc.get("contact_person") or DATA_NOT_AVAILABLE,
                    "email": mc.get("email") or DATA_NOT_AVAILABLE,
                    "phone": mc.get("phone") or DATA_NOT_AVAILABLE,
                    "total_po_value_inr": 0,
                    "on_time_display": DATA_NOT_AVAILABLE,
                    "prior_history_note": f"Saved in memory from {mc.get('source_doc_name', 'uploaded document')}",
                }
            )
            vendor_rows_for_llm.append(
                {
                    "vendor_name": mc["vendor_name"],
                    "vendor_id": mc.get("vendor_id") or "Uploaded",
                    "category": mc.get("role_or_trade") or "From uploaded document",
                    "contact_person": mc.get("contact_person") or DATA_NOT_AVAILABLE,
                    "contact_email": mc.get("email") or DATA_NOT_AVAILABLE,
                    "contact_phone": mc.get("phone") or DATA_NOT_AVAILABLE,
                    "source_document": mc.get("source_doc_name"),
                }
            )
            if mc.get("source_doc_id"):
                cites.append(
                    SourceCitation(
                        source_type="json",
                        document=f"uploads/{mc['source_doc_id']}",
                        locator=f"doc={mc.get('source_doc_name', 'uploaded')}",
                        excerpt=f"{mc['vendor_name']} | Email: {mc.get('email') or 'N/A'} | Phone: {mc.get('phone') or 'N/A'}",
                        verified=True,
                    )
                )

        if show_mem_contacts and extra_uploaded_rows:
            fallback_answer = (
                f"Showing {len(show_rows)} Project Alpha vendor(s) and {len(extra_uploaded_rows)} remembered vendor contact(s) "
                f"from your uploaded documents."
            )
        else:
            fallback_answer = (
                f"Showing {len(show_rows)} verified vendor record(s) from vendors.json and purchase_orders.json. "
                f"Top committed spend share is {exec_data.vendors.top_vendor_name} ({exec_data.vendors.top_vendor_share_pct:.1f}%)."
            )

        verified_vendors = {
            "total_shown": len(vendor_rows_for_llm),
            "top_vendor": exec_data.vendors.top_vendor_name,
            "top_vendor_share_pct": f"{exec_data.vendors.top_vendor_share_pct:.1f}%",
            "vendors": vendor_rows_for_llm,
        }
        answer, details_text = enhance_answer_with_llm(
            query=query,
            intent="vendor_info",
            verified_data=verified_vendors,
            fallback_answer=fallback_answer,
            fallback_details=None,
            llm_client=self.llm,
            use_llm=use_llm,
            job_id=session_id,
            conversation_context=getattr(resolved_ctx, "prompt_context_summary", None) if resolved_ctx else None,
        )
        score = 0.92 if not missing else 0.80
        combined_table = [
            {
                **v.model_dump(),
                "contact_person": (mem_by_vid.get(v.vendor_id) or mem_by_name.get(v.vendor_name.lower()) or {}).get("contact_person")
                or (contacts.get(v.vendor_id) or {}).get("contact_name")
                or DATA_NOT_AVAILABLE,
                "email": (mem_by_vid.get(v.vendor_id) or mem_by_name.get(v.vendor_name.lower()) or {}).get("email")
                or (contacts.get(v.vendor_id) or {}).get("email")
                or DATA_NOT_AVAILABLE,
                "phone": (mem_by_vid.get(v.vendor_id) or mem_by_name.get(v.vendor_name.lower()) or {}).get("phone")
                or (contacts.get(v.vendor_id) or {}).get("phone")
                or DATA_NOT_AVAILABLE,
            }
            for v in show_rows
        ] + extra_uploaded_rows

        wants_contact = bool(re.search(r"\b(email|mail|phone|mobile|contact|reach|call)\b", query, re.IGNORECASE))
        targeted_missing_contact = bool(
            filtered
            and wants_contact
            and any(
                (r.get("email") in (None, "", DATA_NOT_AVAILABLE))
                for r in combined_table[: len(filtered)]
            )
        )
        if targeted_missing_contact:
            score = min(score, 0.68)
            missing.append("Verified email address is missing for the requested vendor — check with a human.")
            if not answer.lower().startswith("not sure"):
                answer = (
                    f"Not sure about the missing contact details — verified email is missing for this vendor in "
                    f"Project Alpha records; please check with a human.\n\n{answer}"
                )

        return ChatQueryResponse(
            query_id=query_id,
            session_id=session_id,
            intent="vendor_info",
            intent_confidence=cls_confidence,
            answer_text=answer,
            details_text=details_text,
            vendors_table=combined_table,
            pending_count=self.get_pending(session_id).count,
            citations=cites[:12],
            confidence=ConfidenceAssessment(
                score=score,
                rationale=(
                    "Requested vendor is missing verified contact email/details; flagged for human verification."
                    if targeted_missing_contact
                    else "All vendor totals, contacts, and prior history verified across vendors.json, purchase_orders.json, and uploaded document memory."
                ),
                missing_data=missing,
                requires_human_handoff=targeted_missing_contact,
            ),
            confidence_label=confidence_word(score),
            needs_human_review=targeted_missing_contact,
            log_id=q_log_id,
        )

    def _handle_vendor_decision(
        self,
        *,
        query_id: str,
        session_id: str,
        query: str,
        target_entity: Optional[str],
        cls_confidence: float,
        exec_data: Any,
        as_of_date: str,
        use_llm: bool,
        q_log_id: int,
        resolved_ctx: Optional[Any] = None,
    ) -> ChatQueryResponse:
        from src.chat.risk_intelligence import (
            aggregate_project_risk_assessment,
            format_project_risk_markdown,
            resolve_risk_and_approval_followup,
        )
        from src.chat.vendor_ranking import (
            evaluate_project_vendor_ranking,
            format_vendor_ranking_markdown,
            resolve_vendor_ranking_followup,
        )

        ranking_mem = getattr(getattr(resolved_ctx, "memory", None), "last_vendor_ranking", None)
        risk_mem = getattr(getattr(resolved_ctx, "memory", None), "last_risk_assessment", None)
        q_low = (query or "").lower()
        is_multi_risk_q = bool(
            re.search(r"\b(most\s+critical\s+risks?|five\s+most\s+critical|identify.{0,25}risks?|project\s+risks?)\b", q_low)
            or (re.search(r"\brisks?\b", q_low) and re.search(r"\b(missing\s+approvals?|budget\s+overruns?|schedule\s+dependenc|mitigat)\b", q_low))
        )
        if not is_multi_risk_q and (risk_mem or (resolved_ctx and getattr(resolved_ctx, "is_followup", False))) and re.search(
            r"\b(missing\s+approvals?|which\s+risk|resolve\s+first|without\s+increasing|budget[- ]?neutral)\b",
            q_low,
        ):
            rf_res = resolve_risk_and_approval_followup(
                self,
                query=query,
                resolved_ctx=resolved_ctx,
                risk_mem=risk_mem,
                session_id=session_id,
                as_of_date=as_of_date,
            )
            if rf_res.get("handled"):
                cits_rf = [SourceCitation.model_validate(c) for c in (rf_res.get("citations") or [])[:12]]
                return ChatQueryResponse(
                    currency="INR",
                    query_id=query_id,
                    session_id=session_id,
                    intent="vendor_decision",
                    intent_confidence=cls_confidence,
                    scope_note="Resolved contextual follow-up across persisted risk, approval, and budget records.",
                    answer_text=rf_res["answer_text"],
                    vendors_table=rf_res.get("vendors_table") or [],
                    needs_human_review=False,
                    pending_count=self.get_pending(session_id).count,
                    citations=cits_rf,
                    confidence=ConfidenceAssessment(
                        score=0.92,
                        rationale="Resolved risk, approval, and budget-neutral mitigation follow-up from verified project state.",
                        missing_data=[],
                        requires_human_handoff=False,
                    ),
                    confidence_label=confidence_word(0.92),
                    log_id=q_log_id,
                )

        from src.chat.risk_intelligence import is_project_risk_assessment_query

        if is_project_risk_assessment_query(q_low):
            r_assess = aggregate_project_risk_assessment(
                self.store,
                self.data_dir,
                query=query,
                as_of_date=as_of_date,
                session_id=session_id,
                budget_limit_inr=getattr(resolved_ctx, "budget_limit_inr", None) if resolved_ctx else None,
            )
            md_r = format_project_risk_markdown(r_assess)
            if use_llm:
                md_r, _ = enhance_answer_with_llm(
                    query=query,
                    intent="vendor_decision",
                    verified_data={"project_risk_assessment": r_assess},
                    fallback_answer=md_r,
                    fallback_details=None,
                    llm_client=self.llm,
                    use_llm=True,
                    job_id=session_id,
                    conversation_context=getattr(resolved_ctx, "prompt_context_summary", None) if resolved_ctx else None,
                )
            cits_ra = [SourceCitation.model_validate(c) for c in (r_assess.get("citations") or [])[:16]]
            r_conf = float(r_assess.get("evidence_confidence") or 0.91)
            r_gaps = list(r_assess.get("missing_evidence_notes") or [])
            cov_cnt = sum(1 for v in (r_assess.get("domains_covered") or {}).values() if v)
            return ChatQueryResponse(
                currency="INR",
                query_id=query_id,
                session_id=session_id,
                intent="vendor_decision",
                intent_confidence=cls_confidence,
                scope_note=(
                    f"Synthesized across {len(r_assess['specialists_contributed'])} specialist engines "
                    f"({r_assess['total_risks_identified']} correlated project-level risks from "
                    f"{r_assess.get('raw_findings_count', r_assess['total_risks_identified'])} verified findings)."
                ),
                answer_text=md_r,
                risk_assessment=r_assess,
                needs_human_review=False,
                pending_count=self.get_pending(session_id).count,
                citations=cits_ra,
                confidence=ConfidenceAssessment(
                    score=r_conf,
                    rationale=f"Aggregated across {cov_cnt}/4 verified domains (schedule, approvals, budget, procurement).",
                    missing_data=r_gaps,
                    requires_human_handoff=False,
                ),
                confidence_label=confidence_word(r_conf),
                log_id=q_log_id,
            )

        if ranking_mem and re.search(
            r"\b(first\s+vendor|last\s+vendor|lowest[- ]?performing|lowest\s+ranked|worst\s+vendor|top\s+vendor|"
            r"why\s+is\s+(?:the\s+)?(?:first|last|top|lowest)|performing\s+poorly|prioritize|"
            r"caused\s+their|their\s+delivery\s+delays?|better\s+alternative)\b",
            q_low,
        ):
            r_fu = resolve_vendor_ranking_followup(
                self,
                query=query,
                ranking=ranking_mem,
                session_id=session_id,
                as_of_date=as_of_date,
            )
            if r_fu.get("handled"):
                draft_objs = [VendorEmailDraftApproval.model_validate(d) for d in (r_fu.get("email_drafts") or [])]
                cits_fu = [SourceCitation.model_validate(c) for c in (r_fu.get("citations") or [])[:10]]
                return ChatQueryResponse(
                    currency="INR",
                    query_id=query_id,
                    session_id=session_id,
                    intent=str(r_fu.get("intent") or "vendor_decision"),  # type: ignore[arg-type]
                    intent_confidence=cls_confidence,
                    scope_note="Resolved follow-up directly from persisted project vendor performance ranking.",
                    answer_text=r_fu["answer_text"],
                    vendors_table=r_fu.get("vendors_table") or [],
                    email_drafts=draft_objs,
                    needs_human_review=bool(r_fu.get("needs_human_review")),
                    pending_count=self.get_pending(session_id).count,
                    citations=cits_fu,
                    confidence=ConfidenceAssessment(
                        score=0.93,
                        rationale="Resolved vendor comparison follow-up using persisted performance & communication metrics.",
                        missing_data=[],
                        requires_human_handoff=False,
                    ),
                    confidence_label=confidence_word(0.93),
                    log_id=q_log_id,
                )

        if any(k in q_low for k in ("rank", "ranking", "communication", "associated with this project", "on-time delivery")) and any(
            k in q_low for k in ("vendor", "vendors", "supplier", "suppliers")
        ) and not any(k in q_low for k in ("bid", "switchgear", "crah", "chiller", "generator", "mat-")):
            ranking = evaluate_project_vendor_ranking(
                self.store,
                self.data_dir,
                as_of_date=as_of_date,
            )
            md_ans = format_vendor_ranking_markdown(ranking)
            if use_llm:
                md_ans, _ = enhance_answer_with_llm(
                    query=query,
                    intent="vendor_decision",
                    verified_data={"vendor_ranking": ranking},
                    fallback_answer=md_ans,
                    fallback_details=None,
                    llm_client=self.llm,
                    use_llm=True,
                    job_id=session_id,
                    conversation_context=getattr(resolved_ctx, "prompt_context_summary", None) if resolved_ctx else None,
                )
            cits_rk = [SourceCitation.model_validate(c) for c in (ranking.get("citations") or [])[:15]]
            return ChatQueryResponse(
                currency="INR",
                query_id=query_id,
                session_id=session_id,
                intent="vendor_decision",
                intent_confidence=cls_confidence,
                scope_note=f"Evaluated {ranking['total_associated_vendors']} project-associated vendors ({ranking['weights']['on_time_delivery_pct']}% on-time delivery, {ranking['weights']['communication_responsiveness_pct']}% communication).",
                answer_text=md_ans,
                vendors_table=ranking["ranked_vendors"],
                vendor_ranking=ranking,
                needs_human_review=False,
                pending_count=self.get_pending(session_id).count,
                citations=cits_rk,
                confidence=ConfidenceAssessment(
                    score=0.94,
                    rationale="Deterministic weighted vendor performance ranking across PO deliveries, delay events, and linked communications.",
                    missing_data=[],
                    requires_human_handoff=False,
                ),
                confidence_label=confidence_word(0.94),
                log_id=q_log_id,
            )

        vendors_by_id = self._load_vendor_contacts(session_id)
        conv_ctx_txt = getattr(resolved_ctx, "prompt_context_summary", None) if resolved_ctx is not None else None
        eff_target = target_entity or (
            (resolved_ctx.resolved_material_id or resolved_ctx.resolved_vendor_id)
            if resolved_ctx is not None
            else None
        )
        budget_cap = getattr(resolved_ctx, "budget_limit_inr", None) if resolved_ctx is not None else None
        deadline_cap = getattr(resolved_ctx, "target_delivery_date", None) if resolved_ctx is not None else None

        dec = build_vendor_decision(
            data_dir=self.data_dir,
            store=self.store,
            session_id=session_id,
            query=query,
            target_entity=eff_target,
            exec_data=exec_data,
            vendors_by_id=vendors_by_id,
            as_of_date=as_of_date,
        )

        # Intelligent multi-criteria procurement evaluation & 3-option mitigation reasoning
        probe_mid = eff_target if (eff_target and str(eff_target).upper().startswith("MAT-")) else None
        probe_vid = eff_target if (eff_target and str(eff_target).upper().startswith("VND-")) else None
        delay_info = investigate_delivery_delay(
            self.store,
            self.data_dir,
            material_id=probe_mid,
            vendor_id=probe_vid,
            query=query,
            session_id=session_id,
            as_of_date=as_of_date,
        )
        resolved_mid = delay_info["material"]["material_id"] if delay_info.get("found") else probe_mid
        vendor_comp = compare_compatible_vendors(
            self.store,
            self.data_dir,
            material_id=resolved_mid,
            vendor_id=probe_vid,
            query=query,
            budget_limit_inr=budget_cap,
            target_delivery_date=deadline_cap,
            session_id=session_id,
            as_of_date=as_of_date,
        )
        mitigations = build_mitigation_options(delay_info, vendor_comp) if delay_info.get("found") else []

        answer_text = dec["answer_text"]
        details_text = dec["details_text"]
        vendors_table = list(dec.get("vendors_table") or [])
        citations = list(dec.get("citations") or [])
        email_drafts = list(dec.get("email_drafts") or [])
        needs_rev = bool(dec.get("needs_human_review"))
        conf_obj = dec["confidence"]

        # When weighted evaluation yields explicit feasibility/constraint analysis (e.g. tomorrow deadline, budget gate, or alternative options),
        # surface transparent reasoning, mandatory gate failures, and Option A / B / C!
        if vendor_comp.get("found"):
            comp_cands = vendor_comp.get("candidates") or []
            if comp_cands and not vendors_table:
                vendors_table = comp_cands
            for vc in vendor_comp.get("citations") or []:
                try:
                    citations.append(SourceCitation.model_validate(vc))
                except Exception:
                    pass

            rec_v = vendor_comp.get("recommended_vendor")
            is_switchgear_pkg = not resolved_mid or resolved_mid == "MAT-013"
            bid_cmp_out = dec.get("bid_comparison") if is_switchgear_pkg else None
            mat_label = f"{vendor_comp.get('material_name')} (`{vendor_comp.get('material_id')}`)"
            mit_lines = [
                f"- **{m['title']}**: {m['summary']} *({m.get('expected_benefit', '')})* [Certainty: `{m.get('certainty', 'ESTIMATE')}`]"
                for m in mitigations
            ]

            if vendor_comp.get("no_feasible_vendor") or deadline_cap is not None or budget_cap is not None or not is_switchgear_pkg:
                if vendor_comp.get("no_feasible_vendor"):
                    gate_lines = [
                        f"- **{c['vendor_name']} (`{c['vendor_id']}`)**: {'; '.join(c.get('failed_constraints') or ['Did not satisfy mandatory gate'])}"
                        for c in comp_cands[:4]
                    ]
                    constraint_bits = []
                    if budget_cap:
                        constraint_bits.append(f"budget <= {format_inr(budget_cap)}")
                    if deadline_cap:
                        constraint_bits.append(f"delivery by {format_indian_date(deadline_cap)}")
                    c_desc = " & ".join(constraint_bits) or "all mandatory technical/delivery gates"
                    det_intel = (
                        f"### No Feasible Vendor Meets Constraints ({c_desc}) for {mat_label}\n\n"
                        f"**Problem & Business Impact:** {delay_info['downstream_impact'] if delay_info.get('found') else 'Supply schedule risk on active material.'}\n\n"
                        f"**Why Evaluated Vendors Were Rejected (Mandatory Constraints Failed):**\n"
                        + ("\n".join(gate_lines) if gate_lines else "- No compatible supplier satisfies the requested constraint window in verified records.")
                        + "\n\n**Actionable Mitigation Options (Without Inventing Unverified Suppliers):**\n"
                        + ("\n".join(mit_lines) if mit_lines else "- Escalate to current supplier for partial/expedited delivery or re-sequence site works.")
                        + "\n\n**Recommended Next Action:** Proceed with **Option A** (targeted supplier escalation / partial shipment request) combined with **Option C** (operational mitigation), or relax the delivery/budget constraint and issue a formal RFQ."
                    )
                    answer_text = det_intel
                    vendors_table = comp_cands
                    bid_cmp_out = None
                    conf_obj = ConfidenceAssessment(
                        score=0.92,
                        rationale=f"No supplier met {c_desc}; transparently rejected non-compliant candidates without fabricating estimates.",
                        missing_data=[f"No supplier quote guarantees {c_desc}."],
                        requires_human_handoff=True,
                    )
                    needs_rev = True
                elif rec_v is not None and not bid_cmp_out:
                    cost_str = format_inr(rec_v["estimated_landed_cost_inr"]) if rec_v.get("estimated_landed_cost_inr") else "Quote pending RFQ"
                    alt_rows = [
                        f"- **{c['vendor_name']} (`{c['vendor_id']}`)**: Score **{c['weighted_score']}/100** · "
                        f"{format_inr(c['estimated_landed_cost_inr']) if c.get('estimated_landed_cost_inr') else 'RFQ needed'} · "
                        f"Est. {format_indian_date(c['estimated_delivery_date'])} · On-time {int(c['on_time_rate']*100)}% · "
                        + ("Mandatory Gates: **PASS**" if c["mandatory_passed"] else f"Rejected ({'; '.join(c['failed_constraints'])})")
                        for c in comp_cands[:5]
                    ]
                    det_intel = (
                        f"### Procurement Recommendation for {mat_label}\n\n"
                        f"**Recommended Option:** **{rec_v['vendor_name']} (`{rec_v['vendor_id']}`)** — Weighted Score **{rec_v['weighted_score']}/100**, "
                        f"Est. Cost **{cost_str}** (`{rec_v.get('cost_certainty')}`), Delivery **{format_indian_date(rec_v['estimated_delivery_date'])}**, "
                        f"On-Time Rate **{int(rec_v['on_time_rate']*100)}%**.\n\n"
                        f"**Evaluated Candidates (Mandatory Gates vs Weighted Criteria: Cost 35%, Lead Time 25%, On-Time 20%, Quality/Spec 10%, Reliability 10%):**\n"
                        + "\n".join(alt_rows)
                        + ("\n\n**Mitigation & Execution Paths:**\n" + "\n".join(mit_lines) if mit_lines else "")
                    )
                    answer_text = det_intel
                    vendors_table = comp_cands
            elif mit_lines:
                answer_text = answer_text.rstrip() + "\n\n**Actionable Mitigation & Recovery Options:**\n" + "\n".join(mit_lines)
        else:
            bid_cmp_out = dec.get("bid_comparison")

        if use_llm and (dec.get("has_decision") or vendor_comp.get("found")) and not bid_cmp_out:
            verified_payload = {
                "recommended_summary": answer_text,
                "delay_context": delay_info if delay_info.get("found") else None,
                "vendor_comparison": {
                    "material": vendor_comp.get("material_name"),
                    "no_feasible_vendor": vendor_comp.get("no_feasible_vendor"),
                    "budget_limit_inr": vendor_comp.get("budget_limit_inr"),
                    "target_delivery_date": vendor_comp.get("target_delivery_date"),
                    "weights_used": vendor_comp.get("weights_used"),
                    "candidates": (vendor_comp.get("candidates") or [])[:6],
                    "recommended_vendor": vendor_comp.get("recommended_vendor"),
                },
                "mitigation_options": mitigations,
                "approval_drafts_staged": [
                    {"vendor_name": d.vendor_name, "to_email": d.to_email, "why": d.why, "status": d.status}
                    for d in email_drafts
                ],
            }
            answer_text, details_text = enhance_answer_with_llm(
                query=query,
                intent="vendor_decision",
                verified_data=verified_payload,
                fallback_answer=answer_text,
                fallback_details=details_text,
                llm_client=self.llm,
                use_llm=use_llm,
                job_id=session_id,
                conversation_context=conv_ctx_txt,
            )

        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            intent="vendor_decision",
            intent_confidence=cls_confidence,
            scope_note=(
                "Evaluated vendors by mandatory spec/budget/deadline gates & multi-criteria weighting — outreach draft(s) require your approval before sending."
            ),
            answer_text=answer_text,
            details_text=details_text,
            vendors_table=vendors_table,
            bid_comparison=bid_cmp_out,
            email_drafts=email_drafts,
            needs_human_review=needs_rev,
            pending_count=self.get_pending(session_id).count,
            citations=citations[:14],
            confidence=conf_obj,
            confidence_label=confidence_word(conf_obj.score),
            log_id=q_log_id,
        )
