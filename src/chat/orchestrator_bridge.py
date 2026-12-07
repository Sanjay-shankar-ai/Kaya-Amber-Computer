"""Bridge routing substantive natural-language queries cleanly through the Unified 1.1+1.2+1.3 Orchestrator."""
from __future__ import annotations

import hashlib
import json
import re
from typing import Any, Optional

from src.chat.answer_enhancer import enhance_answer_with_llm
from src.chat.handlers import add_days as _add_days, stable_id as _stable_id
from src.chat.memory_manager import parse_delay_scope
from src.chat.procurement_intelligence import (
    build_consolidated_vendor_followups,
    build_mitigation_options,
    compare_compatible_vendors,
    compare_delayed_materials_alternatives,
    enrich_delayed_delivery_forecasts,
    evaluate_offer_delivery_feasibility,
    evaluate_referenced_offers_criteria,
    investigate_delivery_delay,
    select_and_rank_delayed_deliveries,
)
from src.chat.risk_intelligence import (
    aggregate_project_risk_assessment,
    format_project_risk_markdown,
    resolve_material_mitigation_query,
    resolve_risk_and_approval_followup,
)
from src.chat.vendor_ranking import (
    evaluate_project_vendor_ranking,
    format_vendor_ranking_markdown,
    resolve_vendor_ranking_followup,
)
from src.chat.vendor_simulator import recover_in_flight_work
from src.orchestrator.nodes.intake import extract_query_constraints
from src.schemas.chat import (
    ChatQueryRequest,
    ChatQueryResponse,
    DelayedMaterialRow,
    VendorEmailDraftApproval,
)
from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.schemas.governance import ApprovalRequest
from src.tools.vendor_mail import check_overdue_rfq_vendors, send_rfq_batch
from src.tools.workspace import (
    evaluate_vendor_quotations_and_bids,
    read_delayed_deliveries,
    read_project_overview,
    ws_read_json,
)
from src.utils.formatting import format_indian_date, format_inr


_AGENTIC_MARKERS = (
    "safety", "inspection", "missing document", "missing construction doc",
    "exceeding budget", "rfq", "request quote", "send quotation request",
    "get quote", "get a quotation", "quotation", "specification", "wait until all", "purchase order",
    "create a plan", "agentic", "resume work", "late quotation", "payment approval",
    "recovery", "idea", "ideas", "complete in time", "finish on time", "bid leveling",
    "critical risk", "critical risks", "missing approval", "budget overrun", "schedule dependenc",
    "which risk", "without increasing the budget", "mitigat",
    "meet the criteria", "project criteria", "delayed vendor", "delayed vendors",
    "cheaper alternative", "on time", "provide the materials",
)


def _has_agentic_marker(low: str) -> bool:
    return any(m in low for m in _AGENTIC_MARKERS) or (
        "submittal" in low and ("chase" in low or "7 day" in low or "seven day" in low)
    )


def should_use_unified_orchestrator(query: str, cls: Any, *, use_llm: bool = True) -> bool:
    """Route all non-trivial, open-ended, or multi-step jobs into Amber's unified 1.1+1.2+1.3 LangGraph."""
    low = (query or "").strip().lower()
    # Conversational chat and unrelated out-of-scope queries NEVER run construction LangGraph tools
    if getattr(cls, "intent", None) in (
        "conversational",
        "reminders",
        "out_of_scope",
        "generate_report",
        "document_memory_question",
        "floor_product_question",
        "vendor_info",
        "product_sourcing",
    ):
        return False
    # Obvious unrelated trivia stays in trustworthiness abstention guard
    if cls.intent == "out_of_scope" or any(
        bad in low
        for bad in ("president", "capital of", "weather", "recipe", "stock price", "cricket score", "football", "movie", "joke", "poem")
    ):
        return False

    # Preserve fast deterministic handlers during offline use_llm=False unit test runs unless explicitly agentic
    if not use_llm:
        return _has_agentic_marker(low)

    # Interactive live session (use_llm=True):
    # Direct factual cost/inventory slices use fast domain handlers;
    # multi-step agentic workflows, delay analysis, vendor decisions, RFQs, and open-ended tasks use LangGraph.
    if cls.intent in ("cost_budget", "materials_status") and not _has_agentic_marker(low):
        return False
    return True


def execute_unified_chat_job(
    service: Any,
    *,
    query_id: str,
    session_id: str,
    req: ChatQueryRequest,
    cls: Any,
    q_log_id: int,
    resolved_ctx: Optional[Any] = None,
) -> ChatQueryResponse:
    """Run user query through AmberOrchestrator (1.1->1.2->1.3) and return rich UI response."""
    q = req.query
    low = q.lower()
    constraints = extract_query_constraints(q)
    if resolved_ctx is not None:
        if constraints.get("budget_limit_inr") is None and getattr(resolved_ctx, "budget_limit_inr", None):
            constraints["budget_limit_inr"] = resolved_ctx.budget_limit_inr
        if constraints.get("deadline_date") is None and getattr(resolved_ctx, "target_delivery_date", None):
            constraints["deadline_date"] = resolved_ctx.target_delivery_date
    conv_ctx_txt = getattr(resolved_ctx, "prompt_context_summary", None) if resolved_ctx is not None else None
    job_sess = service._ensure_session_job(session_id)
    sim_day = int(job_sess["current_sim_day"])
    as_of_date = str(job_sess["as_of_date"])

    # A. Multi-Vendor RFQ initiation right into Vendor Mail + Barrier
    if any(tok in low for tok in ("send rfq", "rfq", "get quote", "get a quotation", "request quote", "send quotation request")) and not any(
        w in low for w in ("late", "resume", "waiting", "check the quotation")
    ):
        vendors_all = ws_read_json(service.data_dir, "vendors.json", []) or []
        matched_vids = [
            v["vendor_id"]
            for v in vendors_all
            if any(k in f"{v.get('vendor_name','')} {v.get('trade','')}".lower() for k in ("switchgear", "electrical", "power", "generator"))
        ][:3] or [v["vendor_id"] for v in vendors_all[:3]]
        rfq_res = send_rfq_batch(
            service.store,
            service.data_dir,
            job_id=session_id,
            session_id=session_id,
            package_or_item=constraints.get("package_id") or q[:100],
            vendor_ids=matched_vids,
            budget_limit_inr=constraints.get("budget_limit_inr"),
            deadline_date=constraints.get("deadline_date"),
            sim_day=sim_day,
            as_of_date=as_of_date,
        )
        barrier = rfq_res["barrier"]
        names = ", ".join(e["vendor_name"] for e in rfq_res["sent_emails"])
        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            conversation_id=req.conversation_id,
            intent="vendor_decision",
            intent_confidence=0.94,
            scope_note=f"1.3 Multi-Vendor RFQ Barrier `{barrier['rfq_batch_id']}` persisted in Supabase PostgreSQL",
            answer_text=(
                f"Initiated Multi-Vendor RFQ **`{barrier['rfq_batch_id']}`** in Vendor Mail for **{len(matched_vids)} vendor(s)** ({names}).\n\n"
                f"**Status:** `WAITING_ALL_QUOTES` (0/{len(matched_vids)} quotations received). "
                "Amber will wait until all invited vendors submit their quotations before running final evaluation and requesting PO/Payment approval."
            ),
            rfq_barrier=barrier,
            steps_taken=[
                "1.1 Planner: Parsed RFQ objective & target constraints",
                f"1.2 Comms Agent: Dispatched {len(matched_vids)} RFQ emails",
                f"1.3 Event Engine: Opened barrier {barrier['rfq_batch_id']} waiting for {len(matched_vids)} vendors",
            ],
            pending_count=service.get_pending(session_id).count,
            citations=[],
            confidence=ConfidenceAssessment(
                score=0.94,
                rationale="RFQ emails & multi-vendor waiting barrier persisted in Supabase PostgreSQL.",
                missing_data=[],
                requires_human_handoff=False,
            ),
            confidence_label="High confidence",
            log_id=q_log_id,
        )

    # B. Pre-check deterministic memory-backed follow-ups BEFORE running heavy LangGraph re-planning
    ranking_mem = getattr(getattr(resolved_ctx, "memory", None), "last_vendor_ranking", None) if resolved_ctx else None
    is_ranking_followup = bool(
        ranking_mem
        and re.search(
            r"\b(first\s+vendor|last\s+vendor|lowest[- ]?performing|lowest\s+ranked|worst\s+vendor|top\s+vendor|"
            r"why\s+is\s+(?:the\s+)?(?:first|last|top|lowest)|performing\s+poorly|prioritize|"
            r"caused\s+their|their\s+delivery\s+delays?|better\s+alternative|draft.{0,25}lowest)\b",
            low,
        )
    )
    wants_project_vendor_ranking = bool(
        not is_ranking_followup
        and any(k in low for k in ("rank", "ranking", "communication speed", "communication responsiveness", "associated with this project", "on-time delivery"))
        and any(k in low for k in ("vendor", "vendors", "supplier", "suppliers"))
        and not any(k in low for k in ("bid", "switchgear", "crah", "chiller", "generator", "mat-"))
    )
    risk_mem = getattr(getattr(resolved_ctx, "memory", None), "last_risk_assessment", None) if resolved_ctx else None
    has_mitigation_marker = bool(
        re.search(
            r"\b(mitigat(?:e|ion|ions|ing)|remediat(?:e|ion)|countermeasures?|action\s+plan|"
            r"how\s+(?:do\s+we|can\s+we|to)\s+(?:resolve|fix|mitigate|recover))\b",
            low,
        )
    )
    has_ordinal_risk_marker = bool(
        re.search(r"\b(?:first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+risk\b|\brisk\s*#?\s*[1-5]\b", low)
    )
    is_risk_followup = bool(
        not wants_project_vendor_ranking
        and not is_ranking_followup
        and (risk_mem or (resolved_ctx and getattr(resolved_ctx, "is_followup", False)))
        and not re.search(r"\b(identify|analyze|top\s+five|five\s+most|project\s+risks|critical\s+risks)\b", low)
        and (
            re.search(
                r"\b(missing\s+approvals?|which\s+risk|resolve\s+first|without\s+increasing|budget[- ]?neutral|another\s+way\s+to\s+resolve)\b",
                low,
            )
            or has_mitigation_marker
            or has_ordinal_risk_marker
        )
    )
    wants_project_risk_assessment = bool(
        not wants_project_vendor_ranking
        and not is_ranking_followup
        and not is_risk_followup
        and not has_ordinal_risk_marker
        and (
            re.search(r"\b(most\s+critical\s+risks?|five\s+most\s+critical|identify.{0,25}risks?|project\s+risks?|critical\s+project\s+risks?)\b", low)
            or (
                re.search(r"\brisks?\b", low)
                and re.search(r"\b(missing\s+approvals?|budget\s+overruns?|schedule\s+dependenc)\b", low)
            )
            or (
                not risk_mem
                and not getattr(cls, "target_entity", None)
                and re.search(r"\brisks?\b", low)
                and re.search(r"\bmitigat", low)
            )
            or (
                re.search(r"\bprocurement\s+delays?\b", low)
                and re.search(r"\b(missing\s+approvals?|budget\s+overruns?|schedule\s+dependenc)\b", low)
            )
        )
    )
    wants_standalone_mitigation = bool(
        not wants_project_risk_assessment
        and not is_risk_followup
        and not wants_project_vendor_ranking
        and not is_ranking_followup
        and has_mitigation_marker
        and not any(k in low for k in ("send rfq", "rfq", "quotation", "quote", "bid"))
    )

    is_offer_criteria_followup = bool(
        resolved_ctx is not None
        and (
            getattr(resolved_ctx, "resolved_offers_ordered", None)
            or getattr(getattr(resolved_ctx, "memory", None), "recommended_offers", None)
            or getattr(getattr(resolved_ctx, "memory", None), "last_sourcing_evaluation", None)
        )
        and re.search(
            r"\b(did\s+(?:these|those|the)\s+(?:two|2|three|3)?\s*(?:vendors?|suppliers?|options?|recommendations?)\s+(?:meet|pass|satisfy)|"
            r"(?:these|those|the)\s+(?:two|2)\s+(?:vendors?|suppliers?|options?).{0,20}\b(?:criteria|requirements?|eligible|qualify)|"
            r"(?:does|do)\s+(?:your|the|this|that)\s+recommended\s+(?:vendor|supplier|option)\s+(?:meet|satisfy|pass).{0,25}(?:criteria|requirements?)|"
            r"meet\s+(?:all\s+(?:our\s+|the\s+)?)?(?:project\s+)?(?:criteria|requirements?)|meets?\s+(?:project\s+)?(?:criteria|requirements?))\b",
            low,
        )
    )
    is_offer_delivery_followup = bool(
        not is_offer_criteria_followup
        and resolved_ctx is not None
        and (getattr(resolved_ctx, "resolved_po_preview", None) or getattr(resolved_ctx, "resolved_offer", None))
        and re.search(
            r"\b(will\s+(?:this|that|it|they|the\s+(?:vendor|supplier|offer|order|po))\s+(?:provide|deliver|arrive|ship)|"
            r"(?:provide|deliver)\s+(?:the\s+)?materials?\s+on\s+time|arrive\s+on\s+time|deliver\s+on\s+time|meet\s+(?:the\s+)?deadline)\b",
            low,
        )
    )
    wants_grouped_delayed_alternatives = bool(
        not getattr(cls, "target_entity", None)
        and re.search(r"\b(compare\s+(?:the\s+)?delayed|delayed\s+(?:vendors?|suppliers?))\b", low)
        and re.search(r"\b(alternative|alternatives|cheaper|compare|lower|switch)\b", low)
    )
    wants_project_ecosystem_comparison = bool(
        getattr(cls, "intent", None) == "vendor_decision"
        and not (
            wants_project_vendor_ranking
            or is_ranking_followup
            or is_risk_followup
            or wants_project_risk_assessment
            or wants_standalone_mitigation
            or is_offer_criteria_followup
            or is_offer_delivery_followup
            or wants_grouped_delayed_alternatives
        )
        and not any(
            k in low
            for k in (
                "send rfq", "rfq", "payment approval", "quotation of the products",
                "exact specifications", "resume work", "bid leveling", "safety",
                "inspection", "complete it in time", "finish on time", "idea", "ideas",
            )
        )
        and re.search(
            r"\b(alternative\s+(?:vendors?|suppliers?|options?)|find\s+(?:alternative|alternate|other|new)?\s*(?:vendors?|suppliers?)|"
            r"compare\s+(?:them|alternative|alternate|compatible|this\s+vendor|vendors?|suppliers?)|existing\s+(?:supplier|vendor)|current\s+(?:supplier|vendor))\b",
            low,
        )
    )

    if (
        is_offer_criteria_followup
        or is_offer_delivery_followup
        or (is_ranking_followup and ranking_mem)
        or (is_risk_followup and risk_mem)
        or wants_standalone_mitigation
        or wants_project_ecosystem_comparison
    ):
        early_ranking_res: Optional[dict[str, Any]] = None
        early_risk_res: Optional[dict[str, Any]] = None
        if is_offer_criteria_followup:
            rf = evaluate_referenced_offers_criteria(
                q,
                resolved_ctx,
                data_dir=service.data_dir,
                as_of_date=as_of_date,
            )
            if rf.get("handled"):
                early_risk_res = rf
        elif is_offer_delivery_followup:
            rf = evaluate_offer_delivery_feasibility(
                q,
                resolved_ctx,
                data_dir=service.data_dir,
                as_of_date=as_of_date,
            )
            if rf.get("handled"):
                early_risk_res = rf
        elif is_ranking_followup and ranking_mem:
            rf = resolve_vendor_ranking_followup(
                service,
                query=q,
                ranking=ranking_mem,
                session_id=session_id,
                as_of_date=as_of_date,
            )
            if rf.get("handled"):
                early_ranking_res = rf
        elif is_risk_followup and risk_mem:
            rf = resolve_risk_and_approval_followup(
                service,
                query=q,
                resolved_ctx=resolved_ctx,
                risk_mem=risk_mem,
                session_id=session_id,
                as_of_date=as_of_date,
            )
            if rf.get("handled"):
                early_risk_res = rf
        elif wants_standalone_mitigation:
            rf = resolve_material_mitigation_query(
                service,
                query=q,
                resolved_ctx=resolved_ctx,
                risk_mem=risk_mem,
                session_id=session_id,
                as_of_date=as_of_date,
            )
            if rf.get("handled"):
                early_risk_res = rf
        elif wants_project_ecosystem_comparison:
            raw_t = str(getattr(cls, "target_entity", None) or "").upper()
            probe_mid = (
                raw_t
                if raw_t.startswith(("MAT-", "ECO-MAT-"))
                else (
                    str(resolved_ctx.resolved_material_id).upper()
                    if (resolved_ctx is not None and resolved_ctx.resolved_material_id)
                    else None
                )
            )
            if not probe_mid and isinstance(risk_mem, dict) and risk_mem.get("prioritized_risks"):
                if re.search(r"\b(?:affected|delayed|referenced|this|that)\s+material\b|\bthis\s+risk\b", low):
                    r_eid = str((risk_mem["prioritized_risks"][0] or {}).get("entity_id") or "").upper()
                    if r_eid.startswith(("MAT-", "ECO-MAT-")):
                        probe_mid = r_eid
            probe_vid = (
                raw_t
                if raw_t.startswith(("VND-", "ECO-VND-"))
                else (
                    str(resolved_ctx.resolved_vendor_id).upper()
                    if (resolved_ctx is not None and resolved_ctx.resolved_vendor_id and not probe_mid)
                    else None
                )
            )
            # Prefer effective sourcing clock max(project baseline, live today) only if not passed deterministically
            di = investigate_delivery_delay(
                service.store,
                service.data_dir,
                material_id=probe_mid,
                vendor_id=probe_vid,
                query=q,
                session_id=session_id,
                as_of_date=as_of_date,
            )
            resolved_mid = (
                di["material"]["material_id"]
                if di.get("found")
                else probe_mid
            )
            if not resolved_mid and not probe_vid:
                early_risk_res = {
                    "handled": True,
                    "intent": "vendor_decision",
                    "needs_clarification": True,
                    "clarifying_question": "Which project material would you like me to evaluate alternative vendors for? Please specify the Material ID (e.g., `MAT-013`, `MAT-014`) or technical requirements.",
                    "answer_text": "Which specific project material or equipment would you like me to find alternative vendors for? Please specify the Material ID (e.g., `MAT-013`, `MAT-014`) or technical specs.",
                    "confidence_score": 0.65,
                    "vendors_table": [],
                    "citations": [],
                }
            else:
                vc = compare_compatible_vendors(
                    service.store,
                    service.data_dir,
                    material_id=resolved_mid,
                    vendor_id=probe_vid,
                    query=q,
                    budget_limit_inr=constraints.get("budget_limit_inr"),
                    target_delivery_date=constraints.get("deadline_date"),
                    session_id=session_id,
                    as_of_date=as_of_date,
                )
                if vc.get("found"):
                    sr_eval = vc.get("sourcing_result") or {}
                    req_d = sr_eval.get("requirement") or {}
                    feas = list(sr_eval.get("feasible_candidates") or [])
                    unv = list(sr_eval.get("unverified_candidates") or [])
                    excl = list(sr_eval.get("excluded_candidates") or [])
                    inc = vc.get("incumbent_vendor")
                    if inc is None:
                        inc = next((c for c in (vc.get("candidates") or []) if c.get("is_current_vendor")), None)
                    qty_v = vc.get("required_quantity") or req_d.get("quantity") or 1
                    unit_v = vc.get("unit") or req_d.get("unit") or "unit"
                    bud_v = vc.get("budget_limit_inr")
                    excl_tax = bool(vc.get("budget_excludes_tax", True))
                    dl_v = vc.get("target_delivery_date")
                    specs_s = ", ".join(f"{k}={v}" for k, v in (req_d.get("specs") or {}).items()) or "Project spec"
                    certs_s = ", ".join(req_d.get("required_certifications") or [])
                    bud_s = f"{format_inr(int(bud_v))} ({'excl. GST' if excl_tax else 'incl. GST'})" if bud_v else "Not capped"
                    dl_s = format_indian_date(dl_v) if dl_v else "Flexible"

                    sec_lines = [
                        f"### Alternative Vendor Evaluation — {vc.get('material_name')} (`{vc.get('material_id')}`)",
                        f"- **Requirements:** **{qty_v} {unit_v}(s)** · Equipment Type: `{req_d.get('equipment_type') or 'Material spec'}` · Specs: `{specs_s}`"
                        + (f" · Compliance: `{certs_s}`" if certs_s else "")
                        + f" · Budget: **{bud_s}** · Required Delivery: **{dl_s}**",
                    ]
                    if di.get("found") or inc:
                        di_v = (di.get("vendor") or {}) if di.get("found") else {}
                        inc_name = (inc or {}).get("vendor_name") or di_v.get("vendor_name") or "Existing Supplier"
                        inc_id = (inc or {}).get("vendor_id") or di_v.get("vendor_id") or "N/A"
                        inc_cost = (inc or {}).get("pre_tax_total_inr") or (inc or {}).get("estimated_landed_cost_inr")
                        inc_dl = (inc or {}).get("estimated_delivery_date") or (di.get("purchase_order") or {}).get("expected_delivery_likely")
                        inc_stat = (
                            "Misses required deadline (incumbent requiring mitigation)"
                            if inc and not inc.get("mandatory_passed")
                            else "Meets deadline & project criteria"
                        )
                        sec_lines.append(
                            f"- **Existing Supplier Status:** **{inc_name} (`{inc_id}`)** · Contracted Cost: {format_inr(int(inc_cost)) if inc_cost else 'Pending'} (excl. GST) · "
                            f"Expected Delivery: **{format_indian_date(inc_dl) if inc_dl else 'Unknown'}** · Status: **{inc_stat}**"
                        )
                    sec_lines.append(
                        f"- **Catalog Evaluation Summary:** Evaluated **{sr_eval.get('total_catalog_skus_evaluated', 0)} ecosystem SKU(s)** across "
                        f"**{sr_eval.get('vendors_evaluated_count', 0)} vendor(s)** "
                        f"(**{len(feas)} fully feasible**, **{len(unv)} pending verification**, **{len(excl)} excluded**)."
                    )
                    if feas:
                        sec_lines.append("\n**Fully Feasible Alternative Vendors (Verified Compliance, Budget & Delivery):**")
                        for idx_f, fc in enumerate(feas, start=1):
                            fc_c = fc.get("cost") or {}
                            fc_d = fc.get("delivery") or {}
                            fc_sp = fc.get("spec_match") or {}
                            tag = "Recommended Top Choice" if idx_f == 1 else f"Feasible Option #{idx_f}"
                            sec_lines.append(
                                f"- **{tag} — {fc['vendor_name']} (`{fc['vendor_id']}` / `{fc['sku_id']}`)**: "
                                f"Score **{fc['weighted_score']}/100** · {fc_sp.get('classification_label')} · "
                                f"Excl. GST: **{format_inr(int(fc_c.get('pre_tax_total_inr') or 0))}** · "
                                f"Incl. GST Landed: **{format_inr(int(fc_c.get('total_landed_cost_inr') or 0))}** · "
                                f"Est. Delivery: **{format_indian_date(fc_d.get('estimated_delivery_date'))}** (`{fc_d.get('delivery_confidence')}`) · "
                                f"On-time: {fc.get('on_time_delivery_pct')}%"
                            )
                    else:
                        sec_lines.append("\n**No Fully Feasible Alternative Vendor Satisfies All Mandatory Gates:**")
                    if unv:
                        sec_lines.append("\n**Pending Technical / Commercial Verification:**")
                        for uv in unv[:4]:
                            sec_lines.append(
                                f"- **{uv['vendor_name']} (`{uv['sku_id']}`)**: Missing mandatory evidence: `{', '.join(uv.get('unverified_mandatory_specs') or [])}`"
                            )
                    if excl:
                        sec_lines.append("\n**Excluded Vendors (Mandatory Gate Failures):**")
                        for ex in excl[:5]:
                            sec_lines.append(
                                f"- **{ex['vendor_name']} (`{ex['sku_id']}` — {ex.get('product_name', '')[:42]})**: {'; '.join(ex.get('failed_constraints') or [])}"
                            )
                    sec_lines.append("\n*Read-only comparison: no RFQ, purchase order, or vendor email was created or sent.*")

                    v_table = []
                    if inc:
                        v_table.append(inc)
                    for vc_row in vc.get("candidates") or []:
                        if vc_row.get("is_current_vendor"):
                            continue
                        if vc_row.get("source") == "eco_vendor_catalog":
                            v_table.append(vc_row)

                    early_risk_res = {
                        "handled": True,
                        "intent": "vendor_decision",
                        "answer_text": "\n".join(sec_lines),
                        "vendors_table": v_table[:10],
                        "sourcing_result": sr_eval or None,
                        "citations": vc.get("citations") or [],
                        "needs_human_review": not bool(feas),
                        "confidence_score": 0.94 if feas else 0.85,
                    }

        if early_ranking_res is not None or early_risk_res is not None:
            active_res = early_ranking_res or early_risk_res or {}
            early_cits = [SourceCitation.model_validate(c) for c in (active_res.get("citations") or [])[:25]]
            early_drafts = [
                VendorEmailDraftApproval.model_validate(d)
                for d in (active_res.get("email_drafts") or [])
            ]
            early_ans = re.sub(r"[•\u2022]\s*(?=\d)", "₹", str(active_res.get("answer_text") or ""))
            early_vendors = (
                (early_ranking_res or {}).get("vendors_table")
                or (early_risk_res or {}).get("vendors_table")
                or []
            )
            early_checks = [
                "Resolved contextual follow-up directly from persisted session memory & workspace records"
            ]
            early_scope = (
                (
                    "Follow-up draft prepared from vendor performance ranking — requires your approval before sending."
                    if early_drafts
                    else "Resolved follow-up from verified project vendor performance ranking."
                )
                if early_ranking_res is not None
                else "Resolved contextual follow-up across persisted risk, approval, and budget records."
            )
            service.logger.log(
                job_id=session_id,
                simulated_day=sim_day,
                actor="unified_orchestrator",
                action_type="developer_execution_trace",
                status="EXECUTED",
                request={"request_id": query_id, "intent": cls.intent, "resolved_objective": q[:220]},
                response={
                    "fast_path": "persisted_conversation_memory",
                    "evidence_count": len(early_cits),
                    "completeness_status": "COMPLETE",
                    "email_drafts": len(early_drafts),
                },
            )
            eff_int = str((early_ranking_res or {}).get("intent") or (early_risk_res or {}).get("intent") or cls.intent or "vendor_decision")
            from src.chat.stream_context import emit_stream_event

            emit_stream_event("delta", {"text": early_ans})
            eff_conf = float(active_res.get("confidence_score") or 0.92)
            from src.project.service import confidence_word

            return ChatQueryResponse(
                currency="INR",
                query_id=query_id,
                session_id=session_id,
                conversation_id=req.conversation_id,
                intent=eff_int,  # type: ignore[arg-type]
                intent_confidence=max(float(cls.confidence), 0.90),
                scope_note=early_scope,
                answer_text=early_ans,
                details_text="\n".join(f"- {c}" for c in early_checks),
                vendors_table=early_vendors,
                sourcing_result=active_res.get("sourcing_result"),
                email_drafts=early_drafts,
                needs_clarification=bool(active_res.get("needs_clarification")),
                clarifying_question=active_res.get("clarifying_question"),
                steps_taken=early_checks,
                pending_count=service.get_pending(session_id).count,
                citations=early_cits,
                confidence=ConfidenceAssessment(
                    score=eff_conf,
                    rationale="Resolved deterministically against verified conversation memory, BOM constraints, and Supabase eco_* catalog records.",
                    missing_data=[],
                    requires_human_handoff=bool(active_res.get("needs_human_review")),
                ),
                confidence_label=confidence_word(eff_conf),
                needs_human_review=bool(active_res.get("needs_human_review")),
                log_id=q_log_id,
            )

    # C. Run unified 1.1 -> 1.2 -> Validator -> Approval Gate -> 1.3 LangGraph execution
    from src.chat.stream_context import emit_stream_event

    emit_stream_event("progress", {"mode": "steps", "label": "Coordinating specialist checks across workspace & PostgreSQL..."})
    orch_objective = q
    if resolved_ctx is not None and getattr(resolved_ctx, "is_followup", False) and conv_ctx_txt:
        orch_objective = f"{q}\n\n[Active Conversation Memory: {conv_ctx_txt[:450]}]"
    snap = service.orchestrator.start_job(orch_objective)
    job_info = snap["job"]
    job_id = job_info["job_id"]
    steps = snap.get("latest_steps") or []
    report = snap.get("report")
    pending_aps = snap.get("pending_approvals") or []
    disagreements = snap.get("disagreements") or []
    cost_meter = snap.get("cost_meter") or {}
    cits_raw = list(snap.get("citations") or [])

    vendor_ranking_intel: Optional[dict[str, Any]] = None
    ranking_followup_res: Optional[dict[str, Any]] = None
    if is_ranking_followup and ranking_mem:
        ranking_followup_res = resolve_vendor_ranking_followup(
            service,
            query=q,
            ranking=ranking_mem,
            session_id=session_id,
            as_of_date=as_of_date,
        )
        if ranking_followup_res.get("handled"):
            verified_context_init = {"vendor_ranking_followup": ranking_followup_res}
        else:
            ranking_followup_res = None
    elif wants_project_vendor_ranking:
        vendor_ranking_intel = evaluate_project_vendor_ranking(
            service.store,
            service.data_dir,
            as_of_date=as_of_date,
        )

    project_risk_intel: Optional[dict[str, Any]] = None
    risk_followup_res: Optional[dict[str, Any]] = None
    if is_risk_followup:
        rf_res = resolve_risk_and_approval_followup(
            service,
            query=q,
            resolved_ctx=resolved_ctx,
            risk_mem=risk_mem,
            session_id=session_id,
            as_of_date=as_of_date,
        )
        if rf_res.get("handled"):
            risk_followup_res = rf_res
    elif wants_project_risk_assessment:
        project_risk_intel = aggregate_project_risk_assessment(
            service.store,
            service.data_dir,
            query=q,
            as_of_date=as_of_date,
            session_id=session_id,
            orchestrator_steps=steps,
            budget_limit_inr=constraints.get("budget_limit_inr"),
        )

    # Inspect step outputs & ensure high-signal UI payloads match user query accurately
    materials_table: list[DelayedMaterialRow] = []
    email_drafts: list[VendorEmailDraftApproval] = []
    cost_summary: Optional[dict[str, Any]] = None
    rfq_barrier: Optional[dict[str, Any]] = None
    verified_context: dict[str, Any] = {
        "user_query": q,
        "constraints": constraints,
    }
    if vendor_ranking_intel is not None:
        verified_context["vendor_ranking"] = vendor_ranking_intel
        for c in vendor_ranking_intel.get("citations") or []:
            cits_raw.append(c)
    if project_risk_intel is not None:
        verified_context["project_risk_assessment"] = project_risk_intel
        for c in project_risk_intel.get("citations") or []:
            cits_raw.append(c)
    if risk_followup_res is not None:
        verified_context["risk_followup"] = risk_followup_res
        for c in risk_followup_res.get("citations") or []:
            cits_raw.append(c)
    if ranking_followup_res is not None:
        verified_context["vendor_ranking_followup"] = ranking_followup_res
        for d in ranking_followup_res.get("email_drafts") or []:
            email_drafts.append(VendorEmailDraftApproval.model_validate(d))
        for c in ranking_followup_res.get("citations") or []:
            cits_raw.append(c)

    # Check if delayed deliveries / delay_gt_days / root-cause investigation applies
    delay_scope = (
        getattr(resolved_ctx, "delay_scope", None)
        if resolved_ctx is not None
        else None
    ) or parse_delay_scope(q)
    min_delay = delay_scope.min_delay_gt_days if delay_scope.min_delay_gt_days is not None else constraints.get("delay_gt_days")
    target_ent = getattr(cls, "target_entity", None)
    allow_single_ctx = delay_scope.scope_mode == "single"
    if allow_single_ctx and (not target_ent or target_ent == "OVERVIEW_AND_DELAY") and resolved_ctx is not None and target_ent != "OVERVIEW_AND_DELAY":
        if getattr(resolved_ctx, "is_followup", False):
            target_ent = resolved_ctx.resolved_material_id or resolved_ctx.resolved_vendor_id
    eff_target_ent = None if (target_ent == "OVERVIEW_AND_DELAY" or not allow_single_ctx) else target_ent

    is_multi_risk_or_ranking = bool(vendor_ranking_intel or ranking_followup_res or project_risk_intel or risk_followup_res)
    wants_delay_list = bool(
        not is_multi_risk_or_ranking
        and not wants_grouped_delayed_alternatives
        and (
            min_delay is not None
            or delay_scope.min_delay_ge_days is not None
            or delay_scope.top_n is not None
            or delay_scope.most_extreme_only
            or delay_scope.critical_path_only
            or getattr(cls, "intent", None) in ("delay_analysis", "vendor_followup_email")
            or any(k in low for k in ("delay", "late", "taking to delay", "taking too long", "behind", "idea", "complete it in time", "delayed supplier"))
        )
    )
    missing_contact_notes: list[dict[str, Any]] = []
    delay_sel_meta: dict[str, Any] = {}
    multi_delay_investigations: list[dict[str, Any]] = []
    if wants_delay_list:
        d_data = read_delayed_deliveries(service.store, service.data_dir, gt_days=None, as_of_date=as_of_date)
        raw_drows = enrich_delayed_delivery_forecasts(
            list(d_data["delayed_deliveries"]),
            service.data_dir,
            as_of_date=as_of_date,
        )
        drows, delay_sel_meta = select_and_rank_delayed_deliveries(
            raw_drows,
            delay_scope,
            min_delay_fallback=constraints.get("delay_gt_days"),
            explicit_target=eff_target_ent,
            resolved_ctx=resolved_ctx,
        )
        verified_context["delayed_deliveries"] = drows
        verified_context["delay_selection_meta"] = delay_sel_meta
        for c in d_data["citations"]:
            cits_raw.append(c)

        for drow in drows:
            mid = drow["material_id"]
            vid = drow["vendor_id"]
            vname = drow["vendor_name"]
            vemail = str(drow.get("vendor_email") or "")
            materials_table.append(
                DelayedMaterialRow(
                    material_id=mid,
                    material_name=drow["material_name"],
                    package_name=mid,
                    quantity_display="1 lot",
                    vendor_id=vid,
                    vendor_name=vname,
                    vendor_email=vemail,
                    po_number=drow["po_number"],
                    order_date=str(drow.get("po_order_date") or as_of_date),
                    required_on_site_date=str(drow.get("required_on_site_date") or as_of_date),
                    expected_delivery_range=str(drow.get("expected_delivery_range") or drow.get("expected_delivery_likely") or as_of_date),
                    float_days=drow["float_days"],
                    days_late=drow["days_late"],
                    status="DELAYED",
                    plain_status="Delayed",
                    status_flag="RISK",
                    is_delayed_or_at_risk=True,
                    reason=drow["reason"],
                    confidence=0.90,
                    confidence_label="High confidence",
                    needs_human_review=not bool(vemail),
                    cost_inr=int(drow.get("cost_inr") or 0),
                    drives_finish_date=bool(drow.get("is_critical_path")) or drow["impact_on_finish_days"] > 0,
                    impact_on_finish_days=drow["impact_on_finish_days"],
                    is_confirmed=True,
                    citations=[SourceCitation.model_validate(c) for c in d_data["citations"][:2]],
                )
            )
        # Stage consolidated per-vendor delivery follow-up drafts (never silent drop; consolidate multiple items per vendor)
        wants_email_drafts = (
            min_delay is not None
            or delay_scope.min_delay_ge_days is not None
            or getattr(cls, "intent", None) == "vendor_followup_email"
            or any(
                k in low
                for k in (
                    "follow up",
                    "follow-up",
                    "followup",
                    "mail",
                    "email",
                    "chase",
                    "delay delivery",
                    "draft",
                    "contact vendor",
                    "contact the vendor",
                    "contact the most",
                )
            )
        ) and "quotation" not in low and "quote" not in low
        if wants_email_drafts and drows:
            email_drafts, missing_contact_notes = build_consolidated_vendor_followups(
                drows,
                store=service.store,
                session_id=session_id,
                as_of_date=as_of_date,
                citations=d_data["citations"],
                min_delay=min_delay,
                key_prefix="unified_delay_followup",
                confidence_threshold=service.confidence_threshold,
                guard=getattr(service, "guard", None),
            )
            if missing_contact_notes:
                verified_context["missing_contact_vendors"] = missing_contact_notes

    # Deep root-cause delivery delay investigation: single target OR multi-item batch (never collapse plural requests to row [0])
    delay_intel: Optional[dict[str, Any]] = None
    if (not is_multi_risk_or_ranking) and (
        eff_target_ent or getattr(cls, "intent", None) in ("delay_analysis", "vendor_decision", "vendor_followup_email")
    ):
        is_multi_selected = (not allow_single_ctx) or len(materials_table) > 1
        if is_multi_selected and materials_table:
            for m_row in materials_table[:10]:
                di_m = investigate_delivery_delay(
                    service.store,
                    service.data_dir,
                    material_id=m_row.material_id,
                    vendor_id=m_row.vendor_id,
                    query=q,
                    session_id=session_id,
                    as_of_date=as_of_date,
                )
                if di_m.get("found"):
                    multi_delay_investigations.append(di_m)
                    for dc in di_m.get("citations") or []:
                        cits_raw.append(dc)
            if multi_delay_investigations:
                verified_context["delay_investigations"] = [
                    {
                        "material_id": di["material"]["material_id"],
                        "material_name": di["material"]["item"],
                        "vendor_id": di["vendor"]["vendor_id"],
                        "vendor_name": di["vendor"]["vendor_name"],
                        "vendor_email": di["vendor"].get("email") or "",
                        "days_late": di["schedule_impact"]["days_late"],
                        "impact_on_finish_days": di["schedule_impact"]["impact_on_finish_days"],
                        "root_cause_status": di["root_cause_status"],
                        "confirmed_causes": [c["summary"] for c in (di.get("confirmed_causes") or [])],
                        "probable_causes": [c["summary"] for c in (di.get("probable_causes") or [])],
                        "downstream_impact": di["downstream_impact"],
                    }
                    for di in multi_delay_investigations
                ]
        else:
            probe_mid = str(eff_target_ent).upper() if (eff_target_ent and str(eff_target_ent).upper().startswith("MAT-")) else None
            probe_vid = str(eff_target_ent).upper() if (eff_target_ent and str(eff_target_ent).upper().startswith("VND-")) else None
            if not probe_vid and eff_target_ent:
                te_l = str(eff_target_ent).lower()
                for vrec in (ws_read_json(service.data_dir, "vendors.json", []) or []):
                    if te_l in str(vrec.get("vendor_name") or "").lower():
                        probe_vid = str(vrec.get("vendor_id") or "").upper()
                        break
            if not probe_mid and not probe_vid and materials_table:
                probe_mid = materials_table[0].material_id
            if probe_mid or probe_vid or eff_target_ent:
                delay_intel = investigate_delivery_delay(
                    service.store,
                    service.data_dir,
                    material_id=probe_mid,
                    vendor_id=probe_vid,
                    query=q,
                    session_id=session_id,
                    as_of_date=as_of_date,
                )
                if delay_intel.get("found"):
                    verified_context["delay_investigation"] = delay_intel
                    di_mat = delay_intel["material"]
                    di_ven = delay_intel["vendor"]
                    di_po = delay_intel["purchase_order"]
                    di_sd = delay_intel["schedule_impact"]
                    exp_min_d = str(di_po.get("expected_delivery_earliest") or "")
                    exp_lik_d = str(di_po.get("expected_delivery_likely") or as_of_date)
                    exp_max_d = str(di_po.get("expected_delivery_latest") or "")
                    exp_rng_d = (
                        f"{exp_min_d} to {exp_max_d} (likely {exp_lik_d})"
                        if (exp_min_d and exp_max_d and exp_min_d != exp_max_d)
                        else exp_lik_d
                    )
                    if eff_target_ent and allow_single_ctx and not any(m.material_id == di_mat["material_id"] for m in materials_table):
                        di_row = DelayedMaterialRow(
                            material_id=di_mat["material_id"],
                            material_name=di_mat["item"],
                            package_name=di_mat["package_id"],
                            quantity_display=f"{di_mat['inventory']['qty_needed']} {di_mat['inventory']['unit']}",
                            vendor_id=di_ven["vendor_id"],
                            vendor_name=di_ven["vendor_name"],
                            vendor_email=str(di_ven.get("email") or ""),
                            po_number=di_po.get("po_number") or "Not issued",
                            order_date=di_po.get("order_date") or as_of_date,
                            required_on_site_date=str(di_mat.get("required_on_site_date") or as_of_date),
                            expected_delivery_range=exp_rng_d,
                            float_days=int(di_sd.get("total_float_days") or 0),
                            days_late=int(di_sd.get("days_late") or 0),
                            status=str(di_mat.get("raw_status") or "DELAYED"),
                            plain_status=str(di_mat.get("plain_status") or "Delayed"),
                            status_flag="RISK",
                            is_delayed_or_at_risk=True,
                            reason=(delay_intel["confirmed_causes"][0]["summary"] if delay_intel.get("confirmed_causes") else (delay_intel["probable_causes"][0]["summary"] if delay_intel.get("probable_causes") else "Root cause unknown — verification needed")),
                            confidence=0.90,
                            confidence_label="High confidence",
                            needs_human_review=not bool(di_ven.get("email")),
                            cost_inr=int(di_mat.get("total_cost_inr") or 0),
                            drives_finish_date=bool(di_sd.get("is_critical_path")),
                            impact_on_finish_days=int(di_sd.get("impact_on_finish_days") or 0),
                            is_confirmed=bool(delay_intel.get("confirmed_causes")),
                        )
                        # Single explicit entity target: replace list cleanly with the single resolved row
                        materials_table = [di_row]
                        verified_context["delayed_deliveries"] = [
                            {
                                "material_id": di_row.material_id,
                                "material_name": di_row.material_name,
                                "vendor_id": di_row.vendor_id,
                                "vendor_name": di_row.vendor_name,
                                "vendor_email": di_row.vendor_email,
                                "po_number": di_row.po_number,
                                "days_late": di_row.days_late,
                                "float_days": di_row.float_days,
                                "impact_on_finish_days": di_row.impact_on_finish_days,
                                "required_on_site_date": di_row.required_on_site_date,
                                "expected_delivery_range": di_row.expected_delivery_range,
                                "reason": di_row.reason,
                                "cost_inr": di_row.cost_inr,
                            }
                        ]
                    for dc in delay_intel.get("citations") or []:
                        cits_raw.append(dc)

    # Multi-criteria weighted vendor comparison & 3-option mitigation when comparing/deciding/finding alternatives
    grouped_delayed_intel: Optional[dict[str, Any]] = None
    vendor_comp_intel: Optional[dict[str, Any]] = None
    mitigation_intel: list[dict[str, Any]] = []
    if wants_grouped_delayed_alternatives and not is_multi_risk_or_ranking:
        grouped_delayed_intel = compare_delayed_materials_alternatives(
            service.store,
            service.data_dir,
            session_id=session_id,
            as_of_date=as_of_date,
        )
        if grouped_delayed_intel.get("found"):
            verified_context["grouped_delayed_alternatives"] = grouped_delayed_intel.get("groups") or []
            for gc in grouped_delayed_intel.get("citations") or []:
                cits_raw.append(gc)
    elif (not is_multi_risk_or_ranking) and (
        getattr(cls, "intent", None) == "vendor_decision"
        or has_mitigation_marker
        or any(
            k in low for k in ("another way", "other way", "alternative", "compare", "which one is better", "tomorrow", "within budget", "within our budget", "earlier")
        )
    ):
        comp_mid = (
            delay_intel["material"]["material_id"]
            if (delay_intel and delay_intel.get("found"))
            else (str(eff_target_ent).upper() if (eff_target_ent and str(eff_target_ent).upper().startswith("MAT-")) else None)
        )
        comp_vid = (
            str(eff_target_ent).upper()
            if (eff_target_ent and str(eff_target_ent).upper().startswith("VND-"))
            else None
        )
        vendor_comp_intel = compare_compatible_vendors(
            service.store,
            service.data_dir,
            material_id=comp_mid,
            vendor_id=comp_vid,
            query=q,
            budget_limit_inr=constraints.get("budget_limit_inr"),
            target_delivery_date=constraints.get("deadline_date"),
            session_id=session_id,
            as_of_date=as_of_date,
        )
        if vendor_comp_intel.get("found"):
            mitigation_intel = build_mitigation_options(delay_intel or {"found": False}, vendor_comp_intel)
            verified_context["vendor_comparison_matrix"] = {
                "material_id": vendor_comp_intel.get("material_id"),
                "material_name": vendor_comp_intel.get("material_name"),
                "no_feasible_vendor": vendor_comp_intel.get("no_feasible_vendor"),
                "budget_limit_inr": vendor_comp_intel.get("budget_limit_inr"),
                "target_delivery_date": vendor_comp_intel.get("target_delivery_date"),
                "weights_used": vendor_comp_intel.get("weights_used"),
                "candidates": (vendor_comp_intel.get("candidates") or [])[:6],
                "recommended_vendor": vendor_comp_intel.get("recommended_vendor"),
                "mitigation_options": mitigation_intel,
            }
            for vc in vendor_comp_intel.get("citations") or []:
                cits_raw.append(vc)

    # Check if overall status / budget / finish time / site delay causes / compound explain+delay apply
    if target_ent == "OVERVIEW_AND_DELAY" or (
        not eff_target_ent
        and any(
            k in low for k in ("current status", "status", "budget", "spent", "how long", "finish", "construction", "why", "idea", "in time", "on time", "explain")
        )
    ):
        ov = read_project_overview(service.store, service.data_dir, session_id=session_id)
        verified_context["project_overview"] = ov
        cost_summary = ov["budget_and_spend"]
        for c in ov["citations"]:
            cits_raw.append(c)

    # Check if schedule recovery / alternate vendor ideas apply ("any other idea to make it complete it in time")
    if any(k in low for k in ("idea", "complete it in time", "recover", "accelerate", "speed up", "alternate", "catch up")):
        alt_eval = evaluate_vendor_quotations_and_bids(
            service.store,
            service.data_dir,
            budget_limit_inr=constraints.get("budget_limit_inr"),
            target_date=constraints.get("deadline_date"),
            job_id=session_id,
        )
        verified_context["schedule_recovery_options"] = {
            "qualified_faster_vendors": (alt_eval.get("resolution") or {}).get("winner") or alt_eval.get("winner"),
            "all_evaluated_candidates": (alt_eval.get("vendor_quotations") or []) + (alt_eval.get("bids_ranked") or [])[:4],
            "critical_path_delays": [d for d in (verified_context.get("delayed_deliveries") or []) if d.get("impact_on_finish_days", 0) > 0],
            "recommended_actions": [
                "Re-source delayed critical-path long-lead items (switchgear/chiller/busduct) to compliant faster-lead vendors if contractual float is zero.",
                "Split shipments (partial early dispatch of anchor bolts & switchgear frames) while factory witness tests complete on active units.",
                "Parallelize non-dependent MEP rough-in work on built/in-progress floors to recover 7-14 days of float.",
                "Enforce daily expedition tracking with liquidated-damage penalty notice in Vendor Mail.",
            ],
        }
        for c in alt_eval.get("citations", []):
            cits_raw.append(c)

    # Check if quotation / specification / budget / delivery matching + Payment Approval Mail applies
    if any(k in low for k in ("quotation", "quote", "bid", "payment approval", "specification", "spec")) and "rfq" not in low:
        q_eval = evaluate_vendor_quotations_and_bids(
            service.store,
            service.data_dir,
            budget_limit_inr=constraints.get("budget_limit_inr"),
            target_date=constraints.get("deadline_date"),
            job_id=session_id,
        )
        verified_context["quotation_evaluation"] = q_eval
        for c in q_eval.get("citations", []):
            cits_raw.append(c)

        winner = (q_eval.get("resolution") or {}).get("winner") or q_eval.get("winner")
        barriers = q_eval.get("waiting_rfq_barriers") or []
        if barriers:
            rfq_barrier = barriers[0]
        if winner and not barriers:
            w_vid = str(winner.get("vendor_id"))
            w_vname = str(winner.get("vendor_name"))
            w_amt = int(winner.get("quoted_amount_inr") or winner.get("leveled_price_inr") or winner.get("base_price_inr") or 0)
            w_pkg = str(q_eval.get("package_id") or winner.get("package_or_item") or "480V Switchgear Package")
            po_num = f"PO-{w_vid}-{hashlib.sha256(w_pkg.encode('utf-8')).hexdigest()[:5].upper()}"
            idem = f"po_pay_chat:{session_id}:{w_pkg}:{w_vid}"
            aid = _stable_id("APR-PAY", idem)
            existing_ap = service.store.get_approval(aid)
            v_list = {v["vendor_id"]: v for v in (ws_read_json(service.data_dir, "vendors.json", []) or [])}
            w_email = str((v_list.get(w_vid) or {}).get("email") or f"sales@{w_vid.lower()}.in")
            subj = f"PURCHASE ORDER & PAYMENT APPROVAL [{po_num}]: {w_pkg} — {format_inr(w_amt)}"
            body = (
                f"Dear {w_vname} Team,\n\n"
                f"Your quotation for {w_pkg} at {format_inr(w_amt)} (excl. GST) meets technical specifications, "
                f"budget limits, and delivery timeline requirements.\n"
                f"Purchase Order {po_num} & Payment Authorization have been APPROVED — please confirm immediate dispatch.\n\n"
                f"Regards,\nAmber Computer — Project Alpha Procurement"
            )
            pay_draft = VendorEmailDraftApproval(
                approval_id=aid,
                material_id=w_pkg,
                material_name=f"PO & Payment Approval — {w_pkg}",
                quantity_display="1 lot",
                po_number=po_num,
                vendor_id=w_vid,
                vendor_name=w_vname,
                to_email=w_email,
                subject=subj,
                body=body,
                why=(q_eval.get("resolution") or {}).get("rationale") or q_eval.get("bid_leveling_rationale") or "Meets exact specifications, budget cap, and delivery target.",
                response_deadline=str(winner.get("proposed_delivery_date") or winner.get("quoted_delivery_date") or as_of_date),
                idempotency_key=idem,
                confidence=0.92,
                irreversible=True,
                needs_human_review=False,
                status="SENT" if (existing_ap and existing_ap.status in ("APPROVED", "OVERRIDDEN")) else ("REJECTED" if (existing_ap and existing_ap.status == "REJECTED") else "PENDING"),
                citations=[SourceCitation.model_validate(c) for c in q_eval.get("citations", [])[:2]],
            )
            if not existing_ap:
                service.store.create_approval(
                    ApprovalRequest(
                        approval_id=aid,
                        job_id=session_id,
                        step_id=po_num,
                        reason="irreversible_action",
                        idempotency_key=idem,
                        summary=f"Approve PO {po_num} & send Payment Approval Email to {w_vname} ({format_inr(w_amt)})",
                        proposed_action={
                            "type": "po_and_payment_approval",
                            "po_number": po_num,
                            "package_or_item": w_pkg,
                            "vendor_id": w_vid,
                            "vendor_name": w_vname,
                            "to_email": w_email,
                            "amount_inr": w_amt,
                            "rationale": pay_draft.why,
                            "draft": pay_draft.model_dump(),
                        },
                        citations=[SourceCitation.model_validate(c) for c in q_eval.get("citations", [])[:2]],
                        confidence=0.92,
                        status="PENDING",
                    )
                )
            email_drafts.append(pay_draft)

    # Check 1.3 continuous waiting / resume work / late vendor quote follow-up reminders
    if any(k in low for k in ("resume", "wait", "waiting", "late", "remind", "reminder", "continuous", "autonomous")):
        rec = recover_in_flight_work(
            data_dir=service.data_dir,
            store=service.store,
            action_logger=service.logger,
            session_id=session_id,
        )
        overdue_res = check_overdue_rfq_vendors(
            service.store,
            service.data_dir,
            job_id=session_id,
            force_flag_pending=True,
        )
        verified_context["resumed_and_waiting"] = {
            "recovery": rec,
            "rfq_waiting_barriers": overdue_res["waiting_barriers"],
            "overdue_followup_drafts": len(overdue_res["created_followup_drafts"]),
        }
        if overdue_res["waiting_barriers"] and rfq_barrier is None:
            barriers_all = service.store.list_rfq_barriers(job_id=session_id)
            if barriers_all:
                rfq_barrier = barriers_all[0]
        for fd in overdue_res["created_followup_drafts"]:
            email_drafts.append(VendorEmailDraftApproval.model_validate(fd))

    # Deduplicate citations cleanly
    dedup_cits: list[SourceCitation] = []
    seen_c: set[tuple[str, str]] = set()
    for c in cits_raw:
        try:
            obj = SourceCitation.model_validate(c) if isinstance(c, dict) else c
            key = (obj.document, obj.locator)
            if key not in seen_c:
                seen_c.add(key)
                dedup_cits.append(obj)
        except Exception:
            continue

    # Also include any pending orchestrator approvals cleanly
    for ap in pending_aps:
        pa = ap.get("proposed_action") or {}
        if ap.get("reason") == "irreversible_action" and pa.get("to_email"):
            if not any(d.approval_id == ap["approval_id"] for d in email_drafts):
                email_drafts.append(
                    VendorEmailDraftApproval(
                        approval_id=ap["approval_id"],
                        material_id=str(pa.get("entity_id") or ap["step_id"]),
                        material_name=str(pa.get("package_id") or ap["summary"][:60]),
                        quantity_display="—",
                        vendor_id=str(pa.get("vendor_id") or "VND"),
                        vendor_name=str(pa.get("vendor_name") or "Vendor"),
                        to_email=str(pa.get("to_email")),
                        subject=str(pa.get("subject") or ap["summary"]),
                        body=str(pa.get("body") or ap["summary"]),
                        why=ap["summary"],
                        response_deadline=_add_days(job_info["as_of_date"], 2),
                        idempotency_key=str(ap.get("idempotency_key") or ap["approval_id"]),
                        confidence=float(ap.get("confidence") or 0.85),
                        irreversible=True,
                        needs_human_review=False,
                        status="PENDING",
                        citations=dedup_cits[:3],
                    )
                )

    fallback_sections: list[str] = []
    if risk_followup_res is not None:
        fallback_sections.append(str(risk_followup_res.get("answer_text") or ""))
    elif project_risk_intel is not None:
        fallback_sections.append(format_project_risk_markdown(project_risk_intel))
    elif ranking_followup_res is not None:
        fallback_sections.append(str(ranking_followup_res.get("answer_text") or ""))
    elif vendor_ranking_intel is not None:
        fallback_sections.append(format_vendor_ranking_markdown(vendor_ranking_intel))

    if "project_overview" in verified_context and not is_multi_risk_or_ranking:
        ov = verified_context["project_overview"]
        b = ov["budget_and_spend"]
        bp = ov["building_progress"]
        tl = ov["timeline"]
        fallback_sections.append(
            f"**Construction & Financial Status ({ov['project_name']}):**\n"
            f"- **Building Progress:** {bp['overall_actual_pct']}% complete ({bp['floors_built']} built, {bp.get('floors_in_progress', 0)} in progress, {bp.get('floors_remaining', 0)} remaining of {bp['floors_total']})\n"
            f"- **Budget & Spend:** Approved {format_inr(b['total_budget_inr'])} | Spent to date {format_inr(b['spent_to_date_inr'])} | Committed POs {format_inr(b['committed_po_inr'])} | Remaining {format_inr(b['remaining_budget_inr'])}\n"
            f"- **Schedule & Finish Forecast:** Contract finish {format_indian_date(tl['contract_finish_date'])} -> Forecast finish {format_indian_date(tl['forecast_finish_likely'])} (+{tl['delay_days']} days delay; ~{tl['remaining_calendar_days_to_finish']} calendar days remaining to finish)"
        )

    if grouped_delayed_intel and grouped_delayed_intel.get("found"):
        fallback_sections.append(str(grouped_delayed_intel.get("answer_text") or ""))
    elif delay_intel and delay_intel.get("found") and eff_target_ent and not (has_mitigation_marker and mitigation_intel):
        md = delay_intel["material"]
        pd = delay_intel["purchase_order"]
        vd = delay_intel["vendor"]
        sd = delay_intel["schedule_impact"]
        rc_stat = delay_intel["root_cause_status"]
        c_causes = delay_intel.get("confirmed_causes") or []
        p_causes = delay_intel.get("probable_causes") or []
        g_list = delay_intel.get("missing_evidence_gaps") or []
        cause_lines = []
        if c_causes:
            cause_lines.append("- **Confirmed Root Cause(s):** " + "; ".join(c["summary"] for c in c_causes))
        if p_causes:
            cause_lines.append("- **Probable / Suspected Cause(s):** " + "; ".join(c["summary"] for c in p_causes))
        if rc_stat == "UNKNOWN" or not (c_causes or p_causes):
            cause_lines.append("- **Root Cause Status:** `UNKNOWN` — No confirmed delay reason is recorded in project logs or supplier emails.")
        if g_list:
            cause_lines.append("- **Missing Evidence:** " + "; ".join(g_list))
        fallback_sections.append(
            f"**Delivery Delay Investigation — {md['item']} (`{md['material_id']}`, {vd['vendor_name']}):**\n"
            f"- PO `{pd.get('po_number') or 'Pending'}` (`{pd.get('po_status')}`): Promised **{format_indian_date(pd.get('promised_delivery_date'))}**, "
            f"Expected **{format_indian_date(pd.get('expected_delivery_date'))}** (**{sd['days_late']} days late**, float `{sd['total_float_days']}d`).\n"
            + "\n".join(cause_lines)
            + f"\n- **Downstream Impact:** {delay_intel['downstream_impact']}\n- **Next Verification Action:** {delay_intel['recommended_verification_action']}"
        )

    if vendor_comp_intel and vendor_comp_intel.get("found"):
        rec_v = vendor_comp_intel.get("recommended_vendor")
        cands_v = vendor_comp_intel.get("candidates") or []
        mit_txt = "\n".join(
            f"- **{m['title']}**: {m['summary']} [{m.get('certainty', 'ESTIMATE')}]"
            for m in mitigation_intel
        )
        if vendor_comp_intel.get("no_feasible_vendor"):
            rej = "\n".join(
                f"- **{c['vendor_name']} (`{c['vendor_id']}`)**: {'; '.join(c.get('failed_constraints') or ['Constraint failed'])}"
                for c in cands_v[:4]
            )
            fallback_sections.append(
                f"**Constraint Check for {vendor_comp_intel['material_name']} (`{vendor_comp_intel['material_id']}`):** "
                f"No evaluated vendor satisfies all mandatory spec/budget/deadline constraints without fabricating unverified schedules.\n{rej}"
                + (f"\n\n**Actionable Mitigation Options:**\n{mit_txt}" if mit_txt else "")
            )
        elif rec_v is not None:
            rcost = format_inr(rec_v["estimated_landed_cost_inr"]) if rec_v.get("estimated_landed_cost_inr") else "RFQ needed"
            comp_rows = "\n".join(
                f"- **{c['vendor_name']} (`{c['vendor_id']}`)**: Score **{c['weighted_score']}/100** | "
                f"{format_inr(c['estimated_landed_cost_inr']) if c.get('estimated_landed_cost_inr') else 'RFQ needed'} | "
                f"Est. {format_indian_date(c['estimated_delivery_date'])} | On-Time {int(c['on_time_rate']*100)}% | "
                + ("PASS" if c["mandatory_passed"] else f"REJECTED ({'; '.join(c['failed_constraints'])})")
                for c in cands_v[:5]
            )
            fallback_sections.append(
                f"**Multi-Criteria Vendor Recommendation for {vendor_comp_intel['material_name']} (`{vendor_comp_intel['material_id']}`):** "
                f"**{rec_v['vendor_name']} (`{rec_v['vendor_id']}`)** leads (Score **{rec_v['weighted_score']}/100**, Est. Cost **{rcost}**, Delivery **{format_indian_date(rec_v['estimated_delivery_date'])}**).\n"
                f"{comp_rows}"
                + (f"\n\n**Actionable Options (A/B/C):**\n{mit_txt}" if mit_txt else "")
            )

    if "delayed_deliveries" in verified_context:
        dlist = verified_context["delayed_deliveries"]
        if dlist:
            metric_lbl = {
                "days_late": "number of days late",
                "critical_path_impact": "critical-path schedule impact",
                "financial_exposure": "financial exposure (INR)",
                "lowest_float": "lowest remaining float",
                "overall_risk": "overall project risk",
            }.get(delay_scope.ranking_metric, "number of days late")
            if min_delay is not None:
                thresh_lbl = f"delayed more than {min_delay} days"
            elif delay_scope.min_delay_ge_days is not None:
                thresh_lbl = f"delayed at least {delay_scope.min_delay_ge_days} days"
            elif delay_scope.critical_path_only:
                thresh_lbl = "responsible for critical-path delays"
            elif delay_scope.top_n is not None:
                thresh_lbl = f"top {delay_scope.top_n} (including boundary ties) ranked by {metric_lbl}"
            elif delay_scope.most_extreme_only:
                thresh_lbl = f"most delayed (ranked by {metric_lbl}, ties preserved)"
            else:
                thresh_lbl = f"selected in project schedule (ranked by {metric_lbl})"

            actionable_cnt = sum(1 for d in email_drafts if not d.missing_contact)
            missing_lines = ""
            if missing_contact_notes:
                missing_lines = "\n\n**Missing Verified Vendor Contact (Needs Human Review):**\n" + "\n".join(
                    f"- **{mc['vendor_name']} (`{mc['vendor_id']}`)**: {mc['message']}"
                    for mc in missing_contact_notes
                )
            draft_line = ""
            if email_drafts:
                draft_line = (
                    f"\n\nPrepared **{actionable_cnt} send-ready consolidated vendor follow-up draft(s)** awaiting your approval"
                    + (f" ({len(missing_contact_notes)} flagged for missing supplier email)." if missing_contact_notes else ".")
                )

            fallback_sections.append(
                f"Selected **{len(dlist)} delayed material item(s)** ({thresh_lbl}):\n"
                + "\n".join(
                    f"- **{d['material_name']} (`{d['material_id']}`)** — **{d['vendor_name']}** (`{d['vendor_id']}`, PO {d['po_number']}): "
                    f"**{d['days_late']} days late** (finish impact: +{d['impact_on_finish_days']}d, float {d['float_days']}d, "
                    f"required {format_indian_date(d.get('required_on_site_date'))}, expected {format_indian_date(d.get('expected_delivery_range'))}) — {d['reason']}"
                    for d in dlist
                )
                + missing_lines
                + draft_line
            )
        elif min_delay is not None:
            fallback_sections.append(f"No material deliveries are delayed more than **{min_delay} days**.")

    if "schedule_recovery_options" in verified_context:
        rec_opt = verified_context["schedule_recovery_options"]
        qw = rec_opt.get("qualified_faster_vendors") or {}
        w_line = (
            f"\n- **Alternate Qualified Vendor Option:** **{qw.get('vendor_name')}** at {format_inr(int(qw.get('quoted_amount_inr') or qw.get('base_price_inr') or 0))}"
            if qw.get("vendor_name")
            else ""
        )
        fallback_sections.append(
            "**Schedule Recovery Ideas to Complete On Time:**\n"
            + "\n".join(f"- {act}" for act in rec_opt.get("recommended_actions", []))
            + w_line
        )

    if "quotation_evaluation" in verified_context:
        qe = verified_context["quotation_evaluation"]
        res = qe.get("resolution") or {}
        w = res.get("winner") or qe.get("winner")
        if w:
            w_amt = int(w.get("quoted_amount_inr") or w.get("leveled_price_inr") or w.get("base_price_inr") or 0)
            fallback_sections.append(
                f"**Recommended Qualifying Vendor:** **{w.get('vendor_name')}** at **{format_inr(w_amt)}** "
                f"(Specs: Compliant | Budget & Delivery: Met; expected delivery {format_indian_date(str(w.get('proposed_delivery_date') or w.get('quoted_delivery_date') or as_of_date))}).\n"
                f"Rationale: {res.get('rationale') or qe.get('bid_leveling_rationale', '')}\n"
                + ("Prepared **PO & Payment Approval email draft** for your sign-off before sending." if email_drafts else "")
            )

    if "resumed_and_waiting" in verified_context:
        rw = verified_context["resumed_and_waiting"]
        wb = rw.get("rfq_waiting_barriers") or []
        fallback_sections.append(
            f"**1.3 Continuous Execution & Reminders:** {len(wb)} active multi-vendor RFQ barrier(s) waiting for all quotes; "
            f"{rw.get('overdue_followup_drafts', 0)} overdue vendor follow-up draft(s) staged for your human approval."
        )

    if not fallback_sections:
        clean_summaries = [
            str(s.get("output_summary") or "").strip()
            for s in steps
            if s.get("output_summary")
            and not str(s.get("output_summary") or "").startswith("{")
            and "WAITING_HUMAN" not in str(s.get("output_summary") or "")
        ]
        if report and report.get("executive_summary"):
            fallback_sections.append(str(report["executive_summary"]))
        elif clean_summaries:
            fallback_sections.append("\n\n".join(clean_summaries))
        else:
            fallback_sections.append("Completed analysis across verified project records.")
    synth_step = next(
        (s for s in reversed(steps) if s.get("step_kind") == "synthesis" and s.get("status") == "VERIFIED" and s.get("output_summary")),
        None,
    )
    fallback_ans = "\n\n".join(s for s in fallback_sections if s)
    exec_sum = str((report or {}).get("executive_summary") or "").strip()
    is_raw_tool_dump = any(
        tok in exec_sum
        for tok in (
            "{'",
            '{"',
            "read_project_overview:",
            "read_delayed_deliveries:",
            "evaluate_vendor_quotations_and_bids:",
            "investigate_delivery_delay:",
            "compare_vendors",
            "document-intelligence-agent:",
            "Synthesized verified findings",
            "WAITING_HUMAN",
            "VERIFIED",
        )
    )
    skip_stale_exec_sum = bool(wants_delay_list and delay_scope.scope_mode in ("global_filtered", "plural_context", "all_delayed"))
    if (not is_multi_risk_or_ranking) and (not skip_stale_exec_sum) and synth_step and exec_sum and not is_raw_tool_dump and exec_sum not in fallback_ans:
        fallback_ans = f"{exec_sum}\n\n{fallback_ans}"
    # Avoid burning a duplicate 3rd LLM call when synthesis or deterministic risk/ranking/grouped formatting already succeeded
    structured_prose_ready = bool(
        (is_multi_risk_or_ranking and fallback_ans.strip())
        or (grouped_delayed_intel and grouped_delayed_intel.get("found") and fallback_ans.strip())
        or (synth_step and exec_sum and not is_raw_tool_dump and not vendor_comp_intel and not skip_stale_exec_sum)
    )
    need_enhancer_llm = bool(req.use_llm and not structured_prose_ready)
    user_facing_checks = [
        str(s.get("title") or "").strip()
        for s in steps
        if s.get("title") and s.get("step_kind") != "side_effect" and s.get("status") in ("VERIFIED", "EXECUTED")
    ]
    if vendor_ranking_intel is not None:
        user_facing_checks = [
            f"Identified {vendor_ranking_intel['total_associated_vendors']} project-associated vendors",
            "Aggregated purchase order delivery dates and active delay events",
            "Evaluated communication response speed, clarity, and unanswered gaps",
            f"Ranked suppliers using {vendor_ranking_intel['weights']['on_time_delivery_pct']}% delivery / {vendor_ranking_intel['weights']['communication_responsiveness_pct']}% communication weighting",
        ]
    elif project_risk_intel is not None:
        user_facing_checks = [
            f"Coordinated {len(project_risk_intel['specialists_contributed'])} specialist engines across procurement delays, approvals, budget, and schedule",
            f"Prioritized top {len(project_risk_intel['prioritized_risks'])} critical risks with deduplicated activity float",
        ]
    elif risk_followup_res is not None:
        user_facing_checks = ["Resolved follow-up from persisted cross-agent risk and approval state"]
    elif ranking_followup_res is not None:
        user_facing_checks = ["Resolved follow-up using persisted project vendor performance ranking"]

    answer_text, details_text = enhance_answer_with_llm(
        query=q,
        intent=cls.intent,
        verified_data=verified_context,
        fallback_answer=fallback_ans,
        fallback_details="\n".join(f"- {chk}" for chk in user_facing_checks) if user_facing_checks else None,
        llm_client=service.llm,
        use_llm=need_enhancer_llm,
        job_id=job_id,
        conversation_context=conv_ctx_txt,
    )
    if disagreements and "disagree" not in answer_text.lower() and "conflict" not in answer_text.lower():
        answer_text += "\n\n**Conflict Detection & Resolution:**\n" + "\n".join(
            f"- **{d['entity_id']}**: {d['specialist_a']} vs {d['specialist_b']} ({d['status']})" for d in disagreements
        )
    answer_text = re.sub(r"[•\u2022]\s*(?=\d)", "₹", answer_text)
    emit_stream_event(
        "partial",
        {
            "answer_text": answer_text,
            "risk_assessment": project_risk_intel,
            "vendor_ranking": vendor_ranking_intel,
            "cost_summary": cost_summary,
        },
    )

    raw_conf = report.get("overall_confidence") if report else None
    if project_risk_intel is not None:
        conf_score = float(project_risk_intel.get("evidence_confidence", 0.91))
        gaps = list(project_risk_intel.get("missing_evidence_notes") or [])
        cov_cnt = sum(1 for v in (project_risk_intel.get("domains_covered") or {}).values() if v)
        conf_rationale = (
            f"Derived from {cov_cnt}/4 verified risk domains ({len(project_risk_intel.get('specialists_contributed') or [])} specialists)"
            + (f" with {len(gaps)} disclosed data limitation(s)." if gaps else " with full financial and schedule reconciliation.")
        )
    elif isinstance(raw_conf, dict):
        conf_score = float(raw_conf.get("score", 0.88))
        conf_rationale = str(raw_conf.get("rationale") or "")
    elif raw_conf is not None:
        conf_score = float(raw_conf)
        conf_rationale = ""
    else:
        conf_score = 0.92 if (vendor_ranking_intel or ranking_followup_res) else 0.88
        conf_rationale = ""

    clean_scope_note: Optional[str] = None
    if project_risk_intel is not None:
        clean_scope_note = (
            f"Synthesized across {len(project_risk_intel['specialists_contributed'])} specialist engines "
            f"({project_risk_intel['total_risks_identified']} correlated project-level risks from "
            f"{project_risk_intel.get('raw_findings_count', project_risk_intel['total_risks_identified'])} verified findings)."
        )
    elif risk_followup_res is not None:
        clean_scope_note = "Resolved contextual follow-up across persisted risk, approval, and budget records."
    elif vendor_ranking_intel is not None:
        clean_scope_note = (
            f"Evaluated {vendor_ranking_intel['total_associated_vendors']} project-associated vendors "
            f"({vendor_ranking_intel['weights']['on_time_delivery_pct']}% on-time delivery, "
            f"{vendor_ranking_intel['weights']['communication_responsiveness_pct']}% communication)."
        )
    elif ranking_followup_res is not None:
        clean_scope_note = (
            "Follow-up draft prepared from vendor performance ranking — requires your approval before sending."
            if email_drafts
            else "Resolved follow-up from verified project vendor performance ranking."
        )
    elif email_drafts:
        clean_scope_note = f"Prepared {len(email_drafts)} approval-gated vendor action draft(s) — requires your sign-off before sending."

    out_vendors_table = (
        (ranking_followup_res.get("vendors_table") or [])
        if ranking_followup_res is not None
        else (
            vendor_ranking_intel["ranked_vendors"]
            if vendor_ranking_intel is not None
            else (
                (grouped_delayed_intel.get("vendors_table") or [])
                if (grouped_delayed_intel and grouped_delayed_intel.get("found"))
                else ((vendor_comp_intel.get("candidates") or []) if (vendor_comp_intel and vendor_comp_intel.get("found")) else [])
            )
        )
    )
    eff_intent = (
        str(ranking_followup_res.get("intent"))
        if (ranking_followup_res and ranking_followup_res.get("intent"))
        else (cls.intent if cls.intent != "out_of_scope" else "general_project_question")
    )
    # Log structured developer execution trace strictly to backend developer logs (Section 28)
    service.logger.log(
        job_id=job_id,
        simulated_day=sim_day,
        actor="unified_orchestrator",
        action_type="developer_execution_trace",
        status="EXECUTED",
        request={"request_id": query_id, "intent": cls.intent, "resolved_objective": q[:220]},
        response={
            "plan_steps": [{"step_id": s["step_id"], "kind": s["step_kind"], "target": s["target_name"], "status": s["status"]} for s in steps],
            "specialists_contributed": (project_risk_intel or {}).get("specialists_contributed") or [s["target_name"] for s in steps if s.get("step_kind") == "specialist" and s.get("status") in ("VERIFIED", "EXECUTED")],
            "evidence_count": len(dedup_cits),
            "completeness_status": "COMPLETE" if not pending_aps else "AWAITING_ACTION_APPROVAL",
            "job_status": job_info.get("status"),
            "response_field_mapping": {"has_vendor_ranking": bool(vendor_ranking_intel), "has_risk_assessment": bool(project_risk_intel), "email_drafts": len(email_drafts)},
            "domains_covered": (project_risk_intel or {}).get("domains_covered"),
            "missing_evidence_notes": (project_risk_intel or {}).get("missing_evidence_notes"),
            "financial_summary": (project_risk_intel or {}).get("financial_summary"),
            "schedule_summary": (project_risk_intel or {}).get("schedule_summary"),
            "exposure_breakdown": (project_risk_intel or {}).get("exposure_breakdown"),
            "raw_vs_correlated_risks": (
                {
                    "raw": project_risk_intel.get("raw_findings_count"),
                    "correlated_unique": project_risk_intel.get("total_risks_identified"),
                }
                if project_risk_intel is not None
                else None
            ),
        },
    )

    return ChatQueryResponse(
        currency="INR",
        query_id=query_id,
        session_id=session_id,
        conversation_id=req.conversation_id,
        intent=eff_intent,  # type: ignore[arg-type]
        intent_confidence=max(float(cls.confidence), 0.88),
        scope_note=clean_scope_note,
        answer_text=answer_text,
        details_text=details_text,
        materials_table=materials_table,
        vendors_table=out_vendors_table,
        vendor_ranking=vendor_ranking_intel,
        risk_assessment=project_risk_intel,
        cost_summary=cost_summary,
        email_drafts=email_drafts,
        steps_taken=user_facing_checks,
        orchestrator_job_id=job_id,
        execution_trail=steps,
        cost_meter=cost_meter,
        rfq_barrier=rfq_barrier,
        pending_count=service.get_pending(session_id).count,
        citations=dedup_cits[:25],
        confidence=ConfidenceAssessment(
            score=conf_score,
            rationale=conf_rationale or "Synthesized verified findings from project procurement, schedule, and communication records.",
            missing_data=list((project_risk_intel or {}).get("missing_evidence_notes") or []),
            requires_human_handoff=bool((ranking_followup_res or {}).get("needs_human_review") or pending_aps),
        ),
        confidence_label="High confidence" if conf_score >= 0.75 else "Moderate confidence",
        needs_human_review=bool((ranking_followup_res or {}).get("needs_human_review") or pending_aps),
        log_id=q_log_id,
    )
