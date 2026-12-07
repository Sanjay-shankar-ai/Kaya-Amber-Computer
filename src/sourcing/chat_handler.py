"""Intelligent Product Sourcing chat handler bridging conversation memory,
ordinal vendor resolution, multi-criteria evaluation, structured card output,
confidential-budget-safe RFQ staging, and PO approval preview."""
from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any, Optional
from zoneinfo import ZoneInfo

from src.chat.answer_enhancer import enhance_answer_with_llm
from src.chat.handlers import add_days as _add_days, stable_id as _stable_id
from src.project.service import confidence_word
from src.schemas.chat import ChatQueryResponse, VendorEmailDraftApproval
from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.schemas.governance import ApprovalRequest
from src.sourcing.decision_engine import evaluate_sourcing_request, format_sourcing_markdown
from src.sourcing.requirement_parser import PurchaseRequirement, parse_purchase_requirement
from src.storage.ecosystem_store import EcosystemStore
from src.utils.formatting import format_indian_date, format_inr


def _effective_sourcing_date(as_of_date: str) -> str:
    """Use current calendar date (>= workspace anchor) so live delivery estimates are never in the past."""
    try:
        base_dt = date.fromisoformat(as_of_date[:10])
    except ValueError:
        base_dt = date(2026, 8, 10)
    live_ist = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    return max(base_dt, live_ist).isoformat()


def _resolve_target_candidate(
    query: str,
    options: list[dict[str, Any]],
    last_eval: Optional[dict[str, Any]],
    mem: Any,
) -> Optional[dict[str, Any]]:
    low = (query or "").lower()
    if not options:
        return None
    if re.search(r"\b(second|2nd|option\s*2)\b", low) and len(options) >= 2:
        return options[1]["candidate"]
    if re.search(r"\b(third|3rd|option\s*3)\b", low) and len(options) >= 3:
        return options[2]["candidate"]
    if re.search(r"\b(first|1st|option\s*1|recommended|top)\b", low):
        return options[0]["candidate"]
    m_vid = re.search(r"\b(ECO-VND-\d{3})\b", query, re.IGNORECASE)
    if m_vid:
        hit = next((o["candidate"] for o in options if o["candidate"]["vendor_id"].upper() == m_vid.group(1).upper()), None)
        if hit:
            return hit
    sel_vid = (last_eval or {}).get("selected_vendor_id")
    if sel_vid:
        hit = next((o["candidate"] for o in options if o["candidate"]["vendor_id"].upper() == str(sel_vid).upper()), None)
        if hit:
            return hit
    return options[0]["candidate"]


def build_rfq_approval_draft(
    service: Any,
    *,
    session_id: str,
    conversation_id: Optional[str],
    user_id: str,
    cand: dict[str, Any],
    req_obj: PurchaseRequirement,
    as_of_date: str,
) -> tuple[VendorEmailDraftApproval, dict[str, Any]]:
    """Prepare confidential-budget-safe RFQ email preview + ApprovalRequest & eco_rfqs record."""
    eco_store = EcosystemStore(service.store, service.data_dir)
    v_all = {v["vendor_id"]: v for v in eco_store.list_vendors()}
    v_info = v_all.get(cand["vendor_id"], {})
    to_email = str(v_info.get("email") or f"quotes@{cand['vendor_id'].lower()}.example.in")
    qty = req_obj.quantity or 1
    specs_line = ", ".join(f"{k}: {v}" for k, v in (req_obj.specs or {}).items()) or "As per standard industrial specification"
    dl_line = format_indian_date(req_obj.required_delivery_date) if req_obj.required_delivery_date else "Earliest possible"

    # Prevent duplicate RFQs for identical (conversation, vendor, sku, qty, deadline)
    idem = f"sourcing_rfq|{conversation_id or session_id}|{cand['vendor_id']}|{cand['sku_id']}|{qty}|{req_obj.required_delivery_date or 'flex'}"
    ap_id = _stable_id("APR", idem)
    subj = f"RFQ & Delivery Confirmation: {qty} {req_obj.unit}(s) {cand['product_name']} ({cand['sku_id']})"
    # IMPORTANT: NEVER leak confidential client internal budget caps or competitor quotes in vendor-facing RFQs!
    body = (
        f"Dear {cand['vendor_name']} Sales Team,\n\n"
        f"Please submit a formal binding quotation referencing SKU {cand['sku_id']} ({cand['model_number']}):\n"
        f"- Product: {cand['product_name']} ({cand['material_id']})\n"
        f"- Required Quantity: {qty} {req_obj.unit}(s)\n"
        f"- Technical Specifications: {specs_line}\n"
        f"- Required Delivery Date: {dl_line}\n\n"
        f"Please confirm live available stock, firm unit pricing & volume discounts, GST & freight charges, warranty terms, and guaranteed delivery date.\n\n"
        f"Regards,\nAmber Procurement Team"
    )
    why = f"RFQ preview for {cand['vendor_name']} ({cand['sku_id']}) covering {qty} {req_obj.unit}(s) with specs & delivery date (client internal budget omitted)."
    draft = VendorEmailDraftApproval(
        approval_id=ap_id,
        material_id=cand["material_id"],
        material_name=cand["product_name"],
        quantity_display=f"{qty} {req_obj.unit}(s)",
        po_number="RFQ Pending Quote",
        vendor_id=cand["vendor_id"],
        vendor_name=cand["vendor_name"],
        to_email=to_email,
        subject=subj,
        body=body,
        why=why,
        response_deadline=_add_days(as_of_date, 2),
        idempotency_key=idem,
        confidence=0.95,
        irreversible=True,
        needs_human_review=False,
        status="PENDING",
        citations=[],
    )
    rfq_rec = eco_store.create_sourcing_rfq(
        material_id=cand["material_id"],
        user_id=user_id,
        quantity=qty,
        budget_limit_inr=req_obj.max_budget_inr,
        deadline_date=req_obj.required_delivery_date,
        vendor_ids=[cand["vendor_id"]],
        requirements=req_obj.model_dump(),
    )
    if not service.store.get_approval(ap_id):
        service.store.create_approval(
            ApprovalRequest(
                approval_id=ap_id,
                job_id=session_id,
                step_id=cand["material_id"],
                reason="irreversible_action",
                idempotency_key=idem,
                summary=f"Send RFQ email to {cand['vendor_name']} ({cand['sku_id']}) for {qty} {req_obj.unit}(s)",
                proposed_action={
                    "action_type": "send_email",
                    "rfq_id": rfq_rec["rfq_id"],
                    "material_id": cand["material_id"],
                    "material_name": cand["product_name"],
                    "vendor_id": cand["vendor_id"],
                    "vendor_name": cand["vendor_name"],
                    "to_email": to_email,
                    "why": why,
                    "draft": draft.model_dump(),
                },
                citations=[],
                confidence=0.95,
                status="PENDING",
            )
        )
    return draft, rfq_rec


def execute_product_sourcing_turn(
    service: Any,
    *,
    query_id: str,
    session_id: str,
    conversation_id: Optional[str],
    user_id: str,
    query: str,
    cls_confidence: float,
    as_of_date: str,
    use_llm: bool,
    q_log_id: Optional[int],
    resolved_ctx: Optional[Any] = None,
) -> ChatQueryResponse:
    """Unified in-chat client purchasing intelligence: NL requirement extraction, MCP catalog search,
    mandatory constraint & ranking evaluation, ordinal vendor follow-ups, RFQ staging & PO preview."""
    mem = getattr(resolved_ctx, "memory", None)
    prior_req = mem.active_sourcing_req if mem is not None else None
    last_eval = mem.last_sourcing_evaluation if mem is not None else None
    conv_ctx_txt = getattr(resolved_ctx, "prompt_context_summary", None) if resolved_ctx is not None else None
    eff_date = _effective_sourcing_date(as_of_date)

    low = (query or "").lower()
    is_criteria_followup = bool(
        re.search(
            r"\b(did\s+(?:these|those|the)\s+(?:two|2|three|3)?\s*(?:vendors?|suppliers?|options?|recommendations?)\s+(?:meet|pass|satisfy)|"
            r"(?:these|those|the)\s+(?:two|2)\s+(?:vendors?|suppliers?|options?).{0,20}\b(?:criteria|requirements?|eligible|qualify)|"
            r"meet\s+(?:the\s+)?(?:project\s+)?criteria|meets?\s+(?:project\s+)?criteria)\b",
            low,
        )
    )
    is_delivery_followup = bool(
        re.search(
            r"\b(will\s+(?:this|that|it|they|the\s+(?:vendor|supplier|offer|order|po))\s+(?:provide|deliver|arrive|ship)|"
            r"(?:provide|deliver)\s+(?:the\s+)?materials?\s+on\s+time|arrive\s+on\s+time|deliver\s+on\s+time|meet\s+(?:the\s+)?deadline)\b",
            low,
        )
    )
    is_cheaper_followup = bool(
        re.search(r"\b(cheaper|get\s+it\s+cheaper|lower\s+cost|less\s+expensive|better\s+price)\b", low)
    )
    is_pure_followup_inspect = bool(
        last_eval
        and last_eval.get("options")
        and (
            is_criteria_followup
            or is_delivery_followup
            or re.search(r"\b(second\s+vendor|2nd\s+vendor|option\s*[123]|first\s+vendor|1st\s+vendor|why\s+did\s+you\s+recommend|draft|email|rfq)\b", low)
        )
        and not re.search(r"\b(increase|within\s+(?:₹|\d+\s*(?:days?|lakh))|before\s+\w+|motor|pump|steel|alternative|cheaper|better\s+price)\b", low)
    )

    if prior_req is None and not re.search(r"\b(motor|pump|steel|plate|rebar|igbt|plc|relay|helmet|harness|ppe|switchgear|eco-mat-)\b", low):
        # Resolve context when user says "Find another vendor for this delayed material"
        if mem and mem.active_material_ids:
            prior_req = {"product_name": mem.active_material_ids[0], "quantity": mem.required_quantity or 10, "max_budget_inr": mem.budget_limit_inr}

    req_obj = parse_purchase_requirement(query, existing=prior_req, as_of_date=eff_date)
    if mem is not None:
        mem.active_sourcing_req = req_obj.model_dump()
        if req_obj.max_budget_inr:
            mem.budget_limit_inr = req_obj.max_budget_inr
        if req_obj.required_delivery_date:
            mem.delivery_deadline = req_obj.required_delivery_date
        if req_obj.quantity:
            mem.required_quantity = req_obj.quantity
            mem.required_unit = req_obj.unit

    # 1. Ask ONLY essential missing specs before recommending vendors (retaining quantity/budget/deadline in memory)
    if req_obj.clarifying_question and not re.search(r"\b(draft|email|mail|rfq|compare|which one|first|second|why|criteria|on time|cheaper)\b", low):
        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            conversation_id=conversation_id,
            intent="product_sourcing",
            intent_confidence=cls_confidence,
            scope_note="Captured partial purchasing requirements in conversation memory; requesting essential specifications.",
            answer_text=req_obj.clarifying_question,
            needs_clarification=True,
            clarifying_question=req_obj.clarifying_question,
            pending_count=service.get_pending(session_id).count,
            citations=[],
            confidence=ConfidenceAssessment(
                score=0.88,
                rationale="Requested essential technical attributes before running vendor compatibility ranking.",
                missing_data=list(req_obj.missing_essential_fields),
                requires_human_handoff=False,
            ),
            confidence_label=confidence_word(0.88),
            log_id=q_log_id,
        )

    eco_store = EcosystemStore(service.store, service.data_dir)
    po_prv_ctx = (
        getattr(resolved_ctx, "resolved_po_preview", None)
        or (getattr(mem, "last_po_preview", None) if mem is not None else None)
    )

    if is_delivery_followup and (po_prv_ctx or (last_eval and last_eval.get("options"))):
        eval_res = last_eval if isinstance(last_eval, dict) else {"options": [], "requirement": req_obj.model_dump()}
        options = eval_res.get("options") or []
        target_cand = None
        if po_prv_ctx and not re.search(r"\b(first|1st|second|2nd|third|3rd|option\s*[123]|ECO-VND-\d+)\b", low):
            target_cand = next(
                (o["candidate"] for o in options if o["candidate"].get("sku_id") == po_prv_ctx.get("sku_id")),
                None,
            )
        if target_cand is None and options:
            target_cand = _resolve_target_candidate(query, options, eval_res, mem)

        # Build direct evidence-backed delivery feasibility assessment against required delivery date
        if po_prv_ctx and (target_cand is None or po_prv_ctx.get("sku_id") == (target_cand or {}).get("sku_id")):
            v_id = po_prv_ctx.get("vendor_id")
            v_name = po_prv_ctx.get("vendor_name")
            s_id = po_prv_ctx.get("sku_id")
            p_name = po_prv_ctx.get("product_name")
            qty_chk = int(po_prv_ctx.get("quantity") or req_obj.quantity or 1)
            unit_chk = po_prv_ctx.get("unit") or req_obj.unit or "unit"
            offered_dt = str(po_prv_ctx.get("promised_delivery_date") or "")
            dt_src = str(po_prv_ctx.get("delivery_date_source") or "Estimated delivery date")
            free_stk = int(po_prv_ctx.get("net_free_stock") or 0)
            req_dt_str = req_obj.required_delivery_date or (mem.delivery_deadline if mem else None)
            landed_inr = po_prv_ctx.get("total_landed_cost_inr")
        else:
            c = target_cand
            v_id = c["vendor_id"]
            v_name = c["vendor_name"]
            s_id = c["sku_id"]
            p_name = c["product_name"]
            qty_chk = int(req_obj.quantity or 1)
            unit_chk = req_obj.unit or "unit"
            offered_dt = str((c.get("delivery") or {}).get("estimated_delivery_date") or "")
            dt_src = str((c.get("delivery") or {}).get("delivery_date_source") or "Estimated delivery date")
            free_stk = int((c.get("delivery") or {}).get("net_free_stock") or 0)
            req_dt_str = req_obj.required_delivery_date or (mem.delivery_deadline if mem else None)
            landed_inr = (c.get("cost") or {}).get("total_landed_cost_inr")

        is_confirmed_commit = "confirmed" in dt_src.lower() or "active quotation" in dt_src.lower()
        commit_status = "Supplier-confirmed commitment" if is_confirmed_commit else "Catalog/lead-time estimate (not yet a binding vendor commitment)"
        stock_note = f"{free_stk} free in stock vs {qty_chk} {unit_chk}(s) needed ({'sufficient immediate stock' if free_stk >= qty_chk else 'partial/production lead required'})"

        if req_dt_str and offered_dt:
            try:
                delta_days = (date.fromisoformat(req_dt_str[:10]) - date.fromisoformat(offered_dt[:10])).days
            except ValueError:
                delta_days = None
            if delta_days is not None and delta_days >= 0:
                verdict = f"**Yes — projected on time ({delta_days} day(s) ahead of deadline)**"
                gap_txt = f"{delta_days} day(s) buffer before required {format_indian_date(req_dt_str)}"
            elif delta_days is not None:
                verdict = f"**At Risk / Late by {abs(delta_days)} day(s)**"
                gap_txt = f"{abs(delta_days)} day(s) after required {format_indian_date(req_dt_str)}"
            else:
                verdict = "**Schedule comparison pending valid ISO dates**"
                gap_txt = f"Offered {format_indian_date(offered_dt)} vs Required {format_indian_date(req_dt_str)}"
        else:
            verdict = "**Cannot verify on-time compliance yet — no required site delivery date recorded**"
            gap_txt = f"Offered arrival is **{format_indian_date(offered_dt) or 'Unavailable'}**; please confirm your required delivery deadline."

        next_step = (
            "Safe to proceed with **Confirm & Issue PO** once commercial terms are reviewed."
            if (is_confirmed_commit and req_dt_str and offered_dt and offered_dt <= req_dt_str)
            else "Send a binding **RFQ / Delivery Confirmation** in Vendor Mail before finalizing the PO so the supplier commits in writing to the arrival date."
        )
        ans_delivery = (
            f"### Delivery Feasibility Check — {v_name} (`{s_id}`)\n"
            f"- **Material & Quantity:** {p_name} (`{po_prv_ctx.get('material_id') if po_prv_ctx else (target_cand or {}).get('material_id')}`), **{qty_chk} {unit_chk}(s)**"
            + (f" · Total Landed Cost **{format_inr(int(landed_inr))}**" if landed_inr else "")
            + f"\n- **Offered Arrival:** **{format_indian_date(offered_dt)}** *({commit_status})*\n"
            + f"- **Required Delivery Date:** **{format_indian_date(req_dt_str) if req_dt_str else 'Not specified in current requirements'}**\n"
            + f"- **Schedule Margin & Stock:** {gap_txt} · Stock: {stock_note}\n"
            + f"- **Verdict:** {verdict}\n"
            + f"- **Next Action:** {next_step}"
        )
        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            conversation_id=conversation_id,
            intent="product_sourcing",
            intent_confidence=0.96,
            scope_note=f"Evaluated delivery feasibility for {v_name} ({s_id}) against active requirements & stock.",
            answer_text=ans_delivery,
            po_preview=po_prv_ctx,
            needs_human_review=not is_confirmed_commit,
            pending_count=service.get_pending(session_id).count,
            citations=[
                SourceCitation(
                    source_type="postgres",
                    document="eco_vendor_catalog",
                    locator=f"sku_id={s_id}",
                    excerpt=f"{v_name} ({s_id}): arrival={offered_dt}, source={commit_status}, stock={free_stk}",
                    verified=True,
                )
            ],
            confidence=ConfidenceAssessment(
                score=0.93 if is_confirmed_commit else 0.85,
                rationale="Evaluated offered delivery date, certainty level, and net stock against requirement deadline.",
                missing_data=([] if (is_confirmed_commit and req_dt_str) else ["Written vendor delivery confirmation and/or required target deadline."]),
                requires_human_handoff=not is_confirmed_commit,
            ),
            confidence_label=confidence_word(0.93 if is_confirmed_commit else 0.85),
            log_id=q_log_id,
        )

    if is_criteria_followup and isinstance(last_eval, dict) and last_eval.get("options"):
        options = list(last_eval.get("options") or [])
        eval_subset = options[:2] if re.search(r"\b(two|2|these|those|both)\b", low) else options[:3]
        lines_eval: list[str] = []
        v_names_eval: list[str] = []
        for idx_c, opt in enumerate(eval_subset, start=1):
            c = opt["candidate"]
            v_names_eval.append(f"{c['vendor_name']} (`{c['sku_id']}`)")
            sm = c.get("spec_match") or {}
            cost = c.get("cost") or {}
            dlv = c.get("delivery") or {}
            unv = sm.get("unverified_specs") or []
            failed_spec = sm.get("failed_mandatory_specs") or []
            spec_stat = (
                f"**Fail** ({'; '.join(failed_spec)})"
                if sm.get("classification") == "INCOMPATIBLE"
                else (f"**Unverified** (Needs confirmation: {', '.join(unv)})" if unv else f"**Pass** ({sm.get('classification_label', 'Compatible')})")
            )
            qty_stat = (
                f"**Pass** (MOQ {dlv.get('moq', 1)} met; net free stock {dlv.get('net_free_stock', 0)})"
                if (dlv.get("moq_met", True) and dlv.get("capacity_met", True))
                else "**Fail** (MOQ/capacity constraint)"
            )
            bud_stat = (
                "**Not applicable** (no budget cap set)"
                if req_obj.max_budget_inr is None
                else ("**Pass** (within budget)" if cost.get("within_budget") else f"**Fail** (exceeds {format_inr(req_obj.max_budget_inr)})")
            )
            dl_stat = (
                "**Not applicable** (no delivery deadline set)"
                if not req_obj.required_delivery_date
                else ("**Pass** (meets deadline)" if dlv.get("meets_deadline") else f"**Fail** (after {format_indian_date(req_obj.required_delivery_date)})")
            )
            cert_stat = (
                "**Not applicable** (none mandated)"
                if not req_obj.required_certifications
                else ("**Pass**" if sm.get("classification") != "INCOMPATIBLE" else "**Fail / Unverified**")
            )
            overall = "**PASS — Eligible**" if c.get("mandatory_passed") and not unv else ("**PASS WITH VERIFICATION NEEDED**" if c.get("mandatory_passed") else "**FAIL**")
            lines_eval.append(
                f"**{idx_c}. {c['vendor_name']} (`{c['vendor_id']}` · `{c['sku_id']}` — {c['product_name']})** → {overall}\n"
                f"  - Technical Specs & Compatibility: {spec_stat}\n"
                f"  - Quantity / MOQ / Stock: {qty_stat}\n"
                f"  - Maximum Budget: {bud_stat} (Landed {format_inr(int(cost.get('total_landed_cost_inr') or 0))})\n"
                f"  - Delivery Deadline: {dl_stat} (Est. {format_indian_date(dlv.get('estimated_delivery_date'))})\n"
                f"  - Certifications: {cert_stat} · Approved Catalog Supplier: **Pass** ({c.get('on_time_delivery_pct', 0)}% historical on-time — history alone does not confirm spec/deadline)"
            )
        eval_ans = (
            f"### Eligibility Evaluation of Recommended Vendors ({', '.join(v_names_eval)})\n"
            f"Evaluated the **{len(eval_subset)} displayed recommendation(s)** (rather than excluded/delayed vendors) against applicable mandatory criteria:\n\n"
            + "\n\n".join(lines_eval)
        )
        if mem is not None:
            mem.last_eligibility_evaluation = {"evaluated_vendors": v_names_eval, "count": len(eval_subset)}
        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            conversation_id=conversation_id,
            intent="product_sourcing",
            intent_confidence=0.96,
            scope_note="Evaluated displayed recommended vendor offers against mandatory project criteria.",
            answer_text=eval_ans,
            vendors_table=[
                {
                    "vendor_id": o["candidate"]["vendor_id"],
                    "vendor_name": o["candidate"]["vendor_name"],
                    "sku_id": o["candidate"]["sku_id"],
                    "material_id": o["candidate"]["material_id"],
                    "product_name": o["candidate"]["product_name"],
                    "mandatory_passed": o["candidate"]["mandatory_passed"],
                    "spec_classification": o["candidate"]["spec_match"]["classification_label"],
                    "total_landed_cost_inr": o["candidate"]["cost"]["total_landed_cost_inr"],
                    "estimated_delivery_date": o["candidate"]["delivery"]["estimated_delivery_date"],
                }
                for o in eval_subset
            ],
            sourcing_result=last_eval if isinstance(last_eval, dict) else None,
            pending_count=service.get_pending(session_id).count,
            citations=[
                SourceCitation(
                    source_type="postgres",
                    document="eco_vendor_catalog",
                    locator=f"sku_id={o['candidate']['sku_id']}",
                    excerpt=f"{o['candidate']['vendor_name']}: {o['candidate']['spec_match']['classification_label']}",
                    verified=True,
                )
                for o in eval_subset
            ],
            confidence=ConfidenceAssessment(
                score=0.94,
                rationale="Criteria checked deterministically against displayed recommended offers, specifications, stock, and budget.",
                missing_data=[],
                requires_human_handoff=False,
            ),
            confidence_label=confidence_word(0.94),
            log_id=q_log_id,
        )

    if is_pure_followup_inspect and isinstance(last_eval, dict):
        eval_res = last_eval
        target_cand = _resolve_target_candidate(query, eval_res["options"], last_eval, mem)
    else:
        eval_res = evaluate_sourcing_request(eco_store, req_obj, as_of_date=eff_date)
        target_cand = _resolve_target_candidate(query, eval_res.get("options") or [], last_eval, mem)

    rec = target_cand or eval_res.get("recommended")
    options = eval_res.get("options") or []
    sourcing_id = eval_res.get("sourcing_result_id") or f"SRC-{query_id[:8]}"

    if mem is not None:
        mem.last_sourcing_evaluation = {
            "sourcing_result_id": sourcing_id,
            "recommended": eval_res.get("recommended"),
            "options": options,
            "excluded_candidates": (eval_res.get("excluded_candidates") or [])[:5],
            "remediation_suggestions": eval_res.get("remediation_suggestions") or [],
            "feasible_count": eval_res.get("feasible_count", 0),
            "no_feasible_vendor": eval_res.get("no_feasible_vendor", False),
            "evaluated_vendor_ids": [o["candidate"]["vendor_id"] for o in options],
            "evaluated_sku_ids": [o["candidate"]["sku_id"] for o in options],
            "recommendation_order": [o["candidate"]["vendor_id"] for o in options],
            "selected_vendor_id": rec["vendor_id"] if rec else None,
            "total_catalog_skus_evaluated": eval_res.get("total_catalog_skus_evaluated", 0),
            "vendors_evaluated_count": eval_res.get("vendors_evaluated_count", 0),
            "as_of_date": eff_date,
        }
        for vid in [o["candidate"]["vendor_id"] for o in options]:
            if vid not in mem.active_vendor_ids:
                mem.active_vendor_ids.append(vid)

    eco_store.save_sourcing_request(
        req_id=f"SREQ-{query_id}",
        conversation_id=conversation_id,
        user_id=user_id,
        raw_query=query,
        requirements=req_obj.model_dump(),
        recommended_vendor_id=(rec["vendor_id"] if rec else None),
        recommended_sku_id=(rec["sku_id"] if rec else None),
        summary={"sourcing_result_id": sourcing_id, "feasible_count": eval_res.get("feasible_count", 0), "options_count": len(options)},
        status="EVALUATED",
    )

    structured_payload = {
        "sourcing_result_id": sourcing_id,
        "conversation_id": conversation_id,
        "as_of_date": eff_date,
        "requirement": req_obj.model_dump(),
        "total_catalog_skus_evaluated": eval_res.get("total_catalog_skus_evaluated", 0),
        "vendors_evaluated_count": eval_res.get("vendors_evaluated_count", 0),
        "feasible_count": eval_res.get("feasible_count", 0),
        "no_feasible_vendor": eval_res.get("no_feasible_vendor", False),
        "options": options,
        "recommended": eval_res.get("recommended"),
        "selected_vendor_id": rec["vendor_id"] if rec else None,
        "excluded_candidates": (eval_res.get("excluded_candidates") or [])[:5],
        "remediation_suggestions": eval_res.get("remediation_suggestions") or [],
    }

    vendors_table = [
        {
            "vendor_id": c["vendor_id"],
            "vendor_name": c["vendor_name"],
            "sku_id": c["sku_id"],
            "material_id": c["material_id"],
            "product_name": c["product_name"],
            "spec_classification": c["spec_match"]["classification_label"],
            "weighted_score": c["weighted_score"],
            "unit_price_inr": c["cost"]["unit_price_inr"],
            "total_landed_cost_inr": c["cost"]["total_landed_cost_inr"],
            "remaining_budget_inr": c["cost"].get("remaining_budget_inr"),
            "estimated_delivery_date": c["delivery"]["estimated_delivery_date"],
            "delivery_date_source": c["delivery"].get("delivery_date_source"),
            "on_time_delivery_pct": c["on_time_delivery_pct"],
            "warranty_months": c["warranty_months"],
            "mandatory_passed": c["mandatory_passed"],
            "failed_constraints": c["failed_constraints"],
        }
        for c in (eval_res.get("feasible_candidates") or [o["candidate"] for o in options])[:5] + (eval_res.get("excluded_candidates") or [])[:3]
    ]

    # Concise natural-language explanation (no giant table wall of text since interactive Vendor Cards render right below!)
    qty = req_obj.quantity or 1
    bud_txt = format_inr(req_obj.max_budget_inr) if req_obj.max_budget_inr else "No cap"
    dl_txt = format_indian_date(req_obj.required_delivery_date) if req_obj.required_delivery_date else "Flexible"
    if re.search(r"\b(second|2nd|option\s*2)\b", low) and (len(options) >= 2 or rec or eval_res.get("excluded_candidates")):
        if len(options) >= 2:
            opt_obj = options[1]
            c2 = opt_obj["candidate"]
            fallback_ans = (
                f"Focusing on **Option 2 — {c2['vendor_name']} (`{c2['sku_id']}`)** ({opt_obj['title']}):\n"
                f"- **Why shortlisted:** {opt_obj['rationale']}\n"
                f"- **Commercials & Schedule:** Total landed cost **{format_inr(c2['cost']['total_landed_cost_inr'])}** ({c2['cost']['price_certainty']}), "
                f"arriving **{format_indian_date(c2['delivery']['estimated_delivery_date'])}** ({c2['delivery'].get('delivery_date_source', 'Estimated')}), "
                f"**{c2['spec_match']['classification_label']}**.\n\n"
                f"Use **Send RFQ** or **Approve PO** on the card below to proceed directly in chat."
            )
        else:
            excl_list = list(eval_res.get("excluded_candidates") or [])[:2]
            excl_note = "\n".join(
                f"- **{e['vendor_name']} (`{e['sku_id']}`)**: Excluded — {'; '.join(e.get('failed_constraints') or ['Constraint failed'])}"
                for e in excl_list
            )
            fallback_ans = (
                f"Only **1 feasible option** currently satisfies all mandatory requirements (**{rec['vendor_name']} (`{rec['sku_id']})** at **{format_inr(rec['cost']['total_landed_cost_inr'])}**, arriving **{format_indian_date(rec['delivery']['estimated_delivery_date'])}**)."
                + (f"\n\n**Next evaluated vendor(s) did not pass mandatory gates:**\n{excl_note}" if excl_list else "")
            )
    elif rec and options:
        top_opt = options[0]
        top_c = top_opt["candidate"]
        rem_txt = f" leaving **{format_inr(top_c['cost']['remaining_budget_inr'])}** remaining budget" if top_c["cost"].get("remaining_budget_inr") is not None else ""
        ex_cnt = len(eval_res.get("excluded_candidates") or [])
        cheaper_c = min((o["candidate"] for o in options), key=lambda x: x["cost"]["total_landed_cost_inr"], default=top_c)
        if is_cheaper_followup and cheaper_c is not None:
            specs_kept = ", ".join(f"{k}={v}" for k, v in (req_obj.specs or {}).items()) or (req_obj.category or "original specs")
            fallback_ans = (
                f"Preserved all unchanged constraints (**{qty} {req_obj.unit}(s)**, specs `{specs_kept}`, deadline **{dl_txt}**, budget **{bud_txt}**).\n\n"
                f"**Lowest-Cost Compliant Option: {cheaper_c['vendor_name']} (`{cheaper_c['sku_id']}`)** at **{format_inr(cheaper_c['cost']['total_landed_cost_inr'])}** "
                f"(delivering by **{format_indian_date(cheaper_c['delivery']['estimated_delivery_date'])}**, {cheaper_c['spec_match']['classification_label']}, {cheaper_c['on_time_delivery_pct']}% on-time). "
                + (
                    f"Compared with **{top_c['vendor_name']}** ({format_inr(top_c['cost']['total_landed_cost_inr'])}), this saves **{format_inr(top_c['cost']['total_landed_cost_inr'] - cheaper_c['cost']['total_landed_cost_inr'])}**."
                    if cheaper_c["sku_id"] != top_c["sku_id"]
                    else "This is already the lowest-cost compliant offer satisfying all specs and the required delivery deadline."
                )
            )
        else:
            fallback_ans = (
                f"Evaluated **{eval_res.get('total_catalog_skus_evaluated', 0)} catalog SKUs** across **{eval_res.get('vendors_evaluated_count', 0)} vendors** "
                f"for **{qty} {req_obj.unit}(s) of {req_obj.product_name or req_obj.category}** (Budget: **{bud_txt}**, Target: **{dl_txt}**). "
                f"**{eval_res.get('feasible_count', len(options))} option(s)** met all mandatory gates ({ex_cnt} excluded due to specs, expired quotes, lead time, or budget).\n\n"
                f"**Recommended ({top_opt['title']}): {top_c['vendor_name']} (`{top_c['sku_id']}`)** at **{format_inr(top_c['cost']['total_landed_cost_inr'])}**{rem_txt}, "
                f"delivering by **{format_indian_date(top_c['delivery']['estimated_delivery_date'])}** ({top_c['on_time_delivery_pct']}% on-time history, {top_c['spec_match']['classification_label']}). "
                f"Review the recommendation cards below to compare trade-offs, dispatch an RFQ, or stage a Purchase Order."
            )
    else:
        fallback_ans = format_sourcing_markdown({**eval_res, "requirement": req_obj.model_dump()})

    # Stage confidential-budget-safe RFQ draft in chat when requested
    email_drafts: list[VendorEmailDraftApproval] = []
    if re.search(r"\b(draft|write|prepare|send)\b.{0,25}\b(email|mail|rfq|quotation|quote)\b", low) and rec:
        draft, rfq_rec = build_rfq_approval_draft(
            service,
            session_id=session_id,
            conversation_id=conversation_id,
            user_id=user_id,
            cand=rec,
            req_obj=req_obj,
            as_of_date=eff_date,
        )
        email_drafts.append(draft)
        if mem is not None and rfq_rec["rfq_id"] not in (mem.last_sourcing_evaluation.get("pending_rfq_ids") or []):
            mem.last_sourcing_evaluation.setdefault("pending_rfq_ids", []).append(rfq_rec["rfq_id"])
        fallback_ans = (
            f"Prepared a confidential-budget-safe **RFQ draft (`{rfq_rec['rfq_id']}`)** to **{rec['vendor_name']}** (`{draft.to_email}`) "
            f"for **{qty} {req_obj.unit}(s)** (`{rec['sku_id']}`, target delivery **{dl_txt}**). "
            f"Review the email preview below and click **Approve & Send** or reply **\"Send it.\"**.\n\n" + fallback_ans
        )

    answer_text, details_text = enhance_answer_with_llm(
        query=query,
        intent="vendor_decision",
        verified_data={
            "sourcing_result": structured_payload,
            "email_draft_staged": bool(email_drafts),
        },
        fallback_answer=fallback_ans,
        fallback_details=json.dumps({"sourcing_result_id": sourcing_id, "evaluated": eval_res.get("total_catalog_skus_evaluated", 0)}),
        llm_client=service.llm,
        use_llm=use_llm,
        job_id=session_id,
        conversation_context=conv_ctx_txt,
    )

    cites = [
        SourceCitation(
            source_type="postgres",
            document="eco_vendor_catalog",
            locator=f"sku_id={o['candidate']['sku_id']}",
            excerpt=f"{o['candidate']['vendor_name']}: {format_inr(o['candidate']['cost']['total_landed_cost_inr'])}, {o['candidate']['spec_match']['classification_label']}, {o['candidate']['delivery']['estimated_delivery_date']}",
            verified=True,
        )
        for o in options[:3]
    ]

    return ChatQueryResponse(
        currency="INR",
        query_id=query_id,
        session_id=session_id,
        conversation_id=conversation_id,
        intent="product_sourcing",
        intent_confidence=cls_confidence,
        scope_note="Unified in-chat intelligent sourcing evaluation against Supabase eco_* vendor catalogs.",
        answer_text=answer_text,
        details_text=details_text,
        vendors_table=vendors_table,
        sourcing_result=structured_payload,
        email_drafts=email_drafts,
        needs_human_review=bool(eval_res.get("no_feasible_vendor")),
        pending_count=service.get_pending(session_id).count,
        citations=cites,
        confidence=ConfidenceAssessment(
            score=0.94 if not eval_res.get("no_feasible_vendor") else 0.88,
            rationale="Evaluated specs, landed costs, stock/capacity, and deadlines against Supabase eco_* records.",
            missing_data=(["No vendor satisfies all mandatory constraints simultaneously."] if eval_res.get("no_feasible_vendor") else []),
            requires_human_handoff=bool(eval_res.get("no_feasible_vendor")),
        ),
        confidence_label=confidence_word(0.94 if not eval_res.get("no_feasible_vendor") else 0.88),
        log_id=q_log_id,
    )
