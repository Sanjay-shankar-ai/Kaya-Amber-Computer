"""Context-Aware Procurement & Supply Chain Intelligence Engine for Amber Computer.

Provides deterministic, evidence-backed:
  1. Multi-source Delivery Delay Investigation (promised vs forecast dates, PO status,
     inbox comms, submittals, vendor reliability, inventory, critical-path impact,
     explicitly separating CONFIRMED vs PROBABLE vs UNKNOWN root causes).
  2. Multi-Criteria Vendor Comparison separating Mandatory Constraints (spec compliance,
     budget ceiling, urgency/delivery deadline, quantity/stock) from Weighted Preferences
     (landed cost, delivery speed, historical on-time performance, quality/scope, risk).
  3. Proactive 3-Option Alternatives & Operational Mitigations (Option A: Supplier Follow-Up
     & Escalation; Option B: Alternative Vendor; Option C: Operational Mitigations).
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import SourceCitation
from src.sourcing.decision_engine import evaluate_sourcing_request
from src.sourcing.requirement_parser import infer_equipment_type, parse_purchase_requirement
from src.specialists.bid_leveling_server import level_bids_for_package, level_uploaded_bids
from src.storage.db import StateStore
from src.storage.ecosystem_store import EcosystemStore
from src.storage.pg_workspace import ws_exists, ws_list_rel, ws_read_json, ws_read_text
from src.tools.workspace import read_delayed_deliveries
from src.utils.formatting import format_indian_date, format_inr

DEFAULT_VENDOR_WEIGHTS: dict[str, float] = {
    "cost_competitiveness": 0.35,
    "delivery_speed": 0.25,
    "historical_on_time": 0.20,
    "quality_and_spec": 0.10,
    "supplier_reliability": 0.10,
}


def _parse_iso(val: Optional[str]) -> Optional[date]:
    if not val or not str(val).strip():
        return None
    try:
        return date.fromisoformat(str(val).strip()[:10])
    except ValueError:
        return None


def _days_between(start_iso: Optional[str], end_iso: Optional[str]) -> Optional[int]:
    d1, d2 = _parse_iso(start_iso), _parse_iso(end_iso)
    if d1 and d2:
        return (d2 - d1).days
    return None


def _read_submittal_rows(data_dir: Path | str) -> list[dict[str, Any]]:
    if not ws_exists(data_dir, "submittal_log.csv"):
        return []
    text = ws_read_text(data_dir, "submittal_log.csv")
    return list(csv.DictReader(io.StringIO(text)))


def _resolve_material_record(
    data_dir: Path | str,
    *,
    material_id: Optional[str] = None,
    vendor_id: Optional[str] = None,
    po_number: Optional[str] = None,
    query: str = "",
) -> tuple[Optional[dict[str, Any]], list[dict[str, Any]]]:
    bom = ws_read_json(data_dir, "materials_bom.json", []) or []
    low = (query or "").lower()

    if material_id:
        mid = material_id.strip().upper()
        for m in bom:
            if str(m.get("material_id") or "").upper() == mid:
                return dict(m), bom

    if po_number:
        po_up = po_number.strip().upper()
        for m in bom:
            if str(m.get("po_number") or "").upper() == po_up:
                return dict(m), bom

    if vendor_id:
        vid_up = vendor_id.strip().upper()
        matches = [dict(m) for m in bom if str(m.get("vendor_id") or "").upper() == vid_up]
        if matches:
            # Prioritize delayed/non-delivered items for that vendor
            matches.sort(key=lambda x: (x.get("status") == "DELIVERED", x.get("float_days", 999)))
            return matches[0], bom

    if low:
        best = None
        best_hits = 0
        for m in bom:
            toks = [w for w in str(m.get("item") or "").lower().replace("(", " ").replace(")", " ").split() if len(w) >= 4]
            hits = sum(1 for w in toks if w in low)
            if hits > best_hits:
                best_hits = hits
                best = dict(m)
        if best is not None:
            return best, bom

    return None, bom


def investigate_delivery_delay(
    store: StateStore,
    data_dir: Path | str,
    *,
    material_id: Optional[str] = None,
    vendor_id: Optional[str] = None,
    po_number: Optional[str] = None,
    query: str = "",
    session_id: str = "CHAT-ALPHA-MAIN",
    as_of_date: str = "2026-08-10",
) -> dict[str, Any]:
    """Perform multi-source root-cause & dependency investigation on a material/vendor/PO delay."""
    mat, bom = _resolve_material_record(
        data_dir,
        material_id=material_id,
        vendor_id=vendor_id,
        po_number=po_number,
        query=query,
    )
    if mat is None:
        return {
            "found": False,
            "reason": "No matching material, vendor, or purchase order found in Project Alpha records.",
            "citations": [],
        }

    mid = str(mat["material_id"]).upper()
    vid = str(mat.get("vendor_id") or "").upper()
    po_num = str(mat.get("po_number") or "").strip()
    pkg_id = str(mat.get("package_id") or "").strip()
    act_id = str(mat.get("activity_id") or "").strip()

    vendors_raw = ws_read_json(data_dir, "vendors.json", []) or []
    vendors = [v for v in (vendors_raw if isinstance(vendors_raw, list) else []) if isinstance(v, dict)]
    vendor = next((dict(v) for v in vendors if str(v.get("vendor_id") or "").upper() == vid), {})
    pos_raw = ws_read_json(data_dir, "purchase_orders.json", []) or []
    pos = [p for p in (pos_raw if isinstance(pos_raw, list) else []) if isinstance(p, dict)]
    po = next((dict(p) for p in pos if str(p.get("po_number") or "") == po_num or str(p.get("material_id") or "").upper() == mid), {})
    delays_raw = ws_read_json(data_dir, "delay_events.json", []) or []
    delays = [d for d in (delays_raw if isinstance(delays_raw, list) else []) if isinstance(d, dict)]
    matched_delays = [
        dict(d)
        for d in delays
        if str(d.get("material_id") or "").upper() == mid
        or (vid and str(d.get("vendor_id") or "").upper() == vid and not d.get("material_id"))
    ]
    schedule_raw = ws_read_json(data_dir, "schedule.json", {}) or {}
    schedule_list = schedule_raw.get("activities", []) if isinstance(schedule_raw, dict) else schedule_raw
    schedule = [s for s in (schedule_list if isinstance(schedule_list, list) else []) if isinstance(s, dict)]
    sched = next((dict(s) for s in schedule if str(s.get("activity_id") or "") == act_id or str(s.get("package_id") or "") == pkg_id), {})
    submittals = [
        r for r in _read_submittal_rows(data_dir)
        if r.get("submittal_id") == mat.get("submittal_id")
        or (pkg_id and r.get("package_id") == pkg_id and r.get("vendor_id", "").upper() == vid)
    ]

    inbox_msgs: list[dict[str, Any]] = []
    for rel in ws_list_rel(data_dir, "emails/inbox", ".json"):
        em = ws_read_json(data_dir, rel, {}) or {}
        rel_ents = [str(e).upper() for e in (em.get("related_entities") or [])]
        if (
            str(em.get("vendor_id") or "").upper() == vid
            or mid in rel_ents
            or (pkg_id and pkg_id.upper() in rel_ents)
            or (po_num and po_num.upper() in str(em.get("body") or "").upper())
        ):
            inbox_msgs.append({"rel_path": rel, **em})

    pending_aps = [
        a.model_dump()
        for a in store.list_approvals(session_id, status="PENDING")
        if str((a.proposed_action or {}).get("material_id") or "").upper() == mid
        or str((a.proposed_action or {}).get("vendor_id") or "").upper() == vid
    ]

    promised_date = str(po.get("expected_delivery_latest") or mat.get("required_on_site_date") or "")
    expected_earliest = str(po.get("expected_delivery_earliest") or (matched_delays[0].get("forecast_earliest") if matched_delays else "") or mat.get("required_on_site_date") or "")
    expected_likely = str((matched_delays[0].get("forecast_likely") if matched_delays else "") or po.get("expected_delivery_likely") or mat.get("required_on_site_date") or "")
    expected_latest = str((matched_delays[0].get("forecast_latest") if matched_delays else "") or po.get("expected_delivery_latest") or mat.get("required_on_site_date") or "")
    days_delayed = int(matched_delays[0].get("days_late", 0)) if matched_delays else max(
        0,
        _days_between(mat.get("required_on_site_date"), expected_likely) or 0,
    )

    confirmed_causes: list[dict[str, Any]] = []
    probable_causes: list[dict[str, Any]] = []
    missing_gaps: list[str] = []
    citations: list[SourceCitation] = [
        SourceCitation(
            source_type="json",
            document="materials_bom.json",
            locator=f"material_id={mid}",
            excerpt=f"{mat.get('item')} ({mid}): status={mat.get('plain_status')}, qty_needed={mat.get('qty_needed')}, on_site={mat.get('qty_on_site')}, float={mat.get('float_days')}d",
            verified=True,
        )
    ]

    if po:
        citations.append(
            SourceCitation(
                source_type="json",
                document="purchase_orders.json",
                locator=f"po_number={po.get('po_number')}",
                excerpt=f"{po.get('po_number')} status={po.get('status')}, value={format_inr(po.get('value_inr'))}, likely={format_indian_date(po.get('expected_delivery_likely'))}",
                verified=True,
            )
        )

    for d in matched_delays:
        entry = {
            "category": d.get("root_cause_category"),
            "detail": d.get("root_cause_detail"),
            "summary": f"{d.get('root_cause_category') or 'Delay'}: {d.get('root_cause_detail') or ''}",
            "certainty": d.get("cause_certainty"),
            "source_document": d.get("source_document"),
            "days_late": d.get("days_late"),
        }
        if str(d.get("cause_certainty") or "").upper() == "KNOWN":
            confirmed_causes.append(entry)
        else:
            probable_causes.append(entry)
        if d.get("source_document"):
            citations.append(
                SourceCitation(
                    source_type="json",
                    document=str(d["source_document"]),
                    locator=str(d.get("source_locator") or f"delay_id={d.get('delay_id')}"),
                    excerpt=str(d.get("source_excerpt") or d.get("root_cause_detail") or "")[:200],
                    verified=(str(d.get("cause_certainty") or "").upper() == "KNOWN"),
                )
            )

    for sub in submittals:
        if str(sub.get("status") or "").upper() in ("OVERDUE", "NOT_SUBMITTED", "UNDER_REVIEW"):
            det = f"{sub.get('submittal_id')} ({sub.get('title')}) status={sub.get('status')} (due {format_indian_date(sub.get('due_date'))}). {sub.get('notes', '')}"
            probable_causes.append(
                {
                    "category": "Engineering Submittal Status",
                    "detail": det,
                    "summary": f"Engineering Submittal Status: {det}",
                    "certainty": "KNOWN" if sub.get("status") == "OVERDUE" else "PROBABLE",
                    "source_document": "submittal_log.csv",
                }
            )
            citations.append(
                SourceCitation(
                    source_type="csv",
                    document="submittal_log.csv",
                    locator=f"submittal_id={sub.get('submittal_id')}",
                    excerpt=f"{sub.get('submittal_id')} {sub.get('status')}: {sub.get('notes', '')}",
                    verified=True,
                )
            )

    if str(mat.get("status") or "").upper() == "YET_TO_BUY" and not confirmed_causes:
        det_ytb = f"{mid} still has qty_to_buy={mat.get('qty_to_buy')} {mat.get('unit', 'units')} unbought against required site date {format_indian_date(mat.get('required_on_site_date'))} (lead time {mat.get('lead_time_min_days')}-{mat.get('lead_time_max_days')}d)."
        confirmed_causes.append(
            {
                "category": "Purchase Order Not Yet Placed",
                "detail": det_ytb,
                "summary": f"Purchase Order Not Yet Placed: {det_ytb}",
                "certainty": "KNOWN",
                "source_document": "materials_bom.json",
            }
        )

    for em in inbox_msgs:
        citations.append(
            SourceCitation(
                source_type="email",
                document=str(em.get("rel_path") or f"emails/inbox/{em.get('email_id')}.json"),
                locator=f"email_id={em.get('email_id')}",
                excerpt=f"{em.get('subject')}: {str(em.get('body') or '')[:160]}",
                verified=True,
            )
        )

    # Historical vendor signal & missing contact checks
    on_time_rate = vendor.get("on_time_delivery_rate")
    reply_profile = vendor.get("reply_profile") or {}
    if isinstance(on_time_rate, (int, float)) and on_time_rate < 0.85:
        det_ot = f"{vendor.get('vendor_name', vid)} has a historical {on_time_rate*100:.0f}% on-time delivery rate and avg lead time {vendor.get('avg_lead_time_days', 'unknown')} days. {reply_profile.get('reliability_notes', '')}"
        probable_causes.append(
            {
                "category": "Historical Supplier Performance Risk",
                "detail": det_ot,
                "summary": f"Historical Supplier Performance Risk: {det_ot}",
                "certainty": "PROBABLE",
                "source_document": "vendors.json",
            }
        )

    if not vendor.get("email"):
        missing_gaps.append(f"No verified supplier email address recorded for {vendor.get('vendor_name') or vid} ({vid}).")
    if not inbox_msgs:
        missing_gaps.append("No recent supplier email communication in inbox explaining shipment/factory status.")
    if not po:
        missing_gaps.append("No executed Purchase Order found in purchase_orders.json yet.")

    if confirmed_causes:
        root_cause_status = "CONFIRMED"
    elif probable_causes:
        root_cause_status = "PROBABLE"
    else:
        root_cause_status = "UNKNOWN"
        missing_gaps.append(
            "No confirmed delay reason, factory/logistics notice, or inspection failure is recorded in delay_events.json or supplier inbox."
        )

    is_critical = bool(sched.get("is_critical_path")) or int(mat.get("float_days") or 0) <= 2 or (
        matched_delays and bool(matched_delays[0].get("is_critical_path"))
    )
    impact_days = int(matched_delays[0].get("impact_on_finish_days", 0)) if matched_delays else max(
        0, days_delayed - int(mat.get("float_days") or 0)
    )

    floor_desc = ", ".join(mat.get("floor_ids") or ["site-wide systems"])
    act_name = sched.get("name") or pkg_id or act_id or "downstream installation"
    downstream_impact = (
        f"Critical-path impact of +{impact_days} day(s) on project completion via {act_name} ({floor_desc})."
        if (is_critical and impact_days > 0)
        else (
            f"Affects {act_name} ({floor_desc}); currently cushioned by {sched.get('total_float_days', mat.get('float_days', 0))}d of float."
            if int(sched.get("total_float_days", mat.get("float_days", 0)) or 0) > 0
            else f"Direct dependency for {act_name} ({floor_desc})."
        )
    )

    return {
        "found": True,
        "material": {
            "material_id": mid,
            "item": mat.get("item"),
            "name": mat.get("item"),
            "package_id": pkg_id,
            "activity_id": act_id,
            "floor_ids": mat.get("floor_ids") or [],
            "plain_status": mat.get("plain_status"),
            "raw_status": mat.get("status"),
            "required_on_site_date": mat.get("required_on_site_date"),
            "lead_time_days_range": f"{mat.get('lead_time_min_days')}-{mat.get('lead_time_max_days')}",
            "float_days": mat.get("float_days", 0),
            "inventory": {
                "qty_needed": mat.get("qty_needed", 0),
                "qty_installed": mat.get("qty_installed", 0),
                "qty_on_site": mat.get("qty_on_site", 0),
                "qty_in_transit": mat.get("qty_in_transit", 0),
                "qty_ordered": mat.get("qty_ordered", 0),
                "qty_to_buy": mat.get("qty_to_buy", 0),
                "unit": mat.get("unit", "unit"),
            },
            "unit_cost_inr": mat.get("unit_cost_inr", 0),
            "total_cost_inr": mat.get("total_cost_inr", 0),
        },
        "vendor": {
            "vendor_id": vid,
            "vendor_name": vendor.get("vendor_name") or mat.get("vendor_name") or vid,
            "email": vendor.get("email") or "",
            "on_time_delivery_rate": on_time_rate,
            "avg_lead_time_days": vendor.get("avg_lead_time_days"),
            "expedite_available": bool(reply_profile.get("expedite_available")),
            "expedite_days_saved": int(reply_profile.get("expedite_days_saved") or 0),
            "expedite_cost_inr": int(reply_profile.get("expedite_cost_inr") or 0),
            "reliability_notes": reply_profile.get("reliability_notes") or "",
            "prior_purchase_history": vendor.get("prior_purchase_history") or [],
        },
        "purchase_order": {
            "po_number": po.get("po_number") or po_num or None,
            "status": po.get("status") or ("NOT_ISSUED" if not po else "OPEN"),
            "po_status": po.get("status") or ("NOT_ISSUED" if not po else "OPEN"),
            "order_date": po.get("order_date"),
            "promised_delivery_date": promised_date,
            "expected_delivery_date": expected_likely,
            "expected_delivery_earliest": expected_earliest,
            "expected_delivery_likely": expected_likely,
            "expected_delivery_latest": expected_latest,
            "value_inr": po.get("value_inr"),
            "paid_inr": po.get("paid_inr"),
            "outstanding_inr": po.get("outstanding_inr"),
        },
        "schedule_impact": {
            "days_late": days_delayed,
            "days_delayed": days_delayed,
            "is_critical_path": is_critical,
            "impact_on_finish_days": impact_days,
            "activity_name": sched.get("name"),
            "total_float_days": sched.get("total_float_days", mat.get("float_days", 0)),
        },
        "root_cause_status": root_cause_status,
        "confirmed_causes": confirmed_causes,
        "confirmed_root_causes": confirmed_causes,
        "probable_causes": probable_causes,
        "downstream_impact": downstream_impact,
        "supplier_communications": [
            {
                "email_id": em.get("email_id"),
                "date": em.get("date"),
                "subject": em.get("subject"),
                "excerpt": str(em.get("body") or "")[:240],
            }
            for em in inbox_msgs
        ],
        "pending_approvals_count": len(pending_aps),
        "missing_evidence_gaps": missing_gaps,
        "missing_information": missing_gaps,
        "recommended_verification_action": (
            f"Send structured follow-up email to {vendor.get('vendor_name') or vid} referencing "
            f"{po.get('po_number') or mid} to obtain a binding factory & shipping update."
            if missing_gaps or root_cause_status != "CONFIRMED"
            else f"Monitor {po.get('po_number') or mid} recovery milestone and evaluate alternate or expedite options."
        ),
        "citations": [c.model_dump() for c in citations],
    }


def compare_compatible_vendors(
    store: StateStore,
    data_dir: Path | str,
    *,
    material_id: Optional[str] = None,
    vendor_id: Optional[str] = None,
    query: str = "",
    budget_limit_inr: Optional[int] = None,
    target_delivery_date: Optional[str] = None,
    required_quantity: Optional[int] = None,
    weights: Optional[dict[str, float]] = None,
    session_id: str = "CHAT-ALPHA-MAIN",
    as_of_date: str = "2026-08-10",
) -> dict[str, Any]:
    """Compare all compatible vendors across Project Alpha records and Supabase eco_vendor_catalog."""
    mat, _ = _resolve_material_record(data_dir, material_id=material_id, vendor_id=vendor_id, query=query)
    if mat is None:
        return {"found": False, "reason": "Material not found for vendor comparison.", "candidates": []}

    mid = str(mat["material_id"]).upper()
    pkg_id = str(mat.get("package_id") or "")
    cur_vid = str(mat.get("vendor_id") or "").upper()
    req_qty = int(required_quantity or mat.get("qty_needed") or 1)
    eff_target_date = target_delivery_date or str(mat.get("required_on_site_date") or "")
    eff_weights = dict(DEFAULT_VENDOR_WEIGHTS)
    if weights:
        eff_weights.update(weights)

    vendors_all = ws_read_json(data_dir, "vendors.json", []) or []
    inc_po = next(
        (
            po
            for po in (ws_read_json(data_dir, "purchase_orders.json", []) or [])
            if str(po.get("material_id") or "").upper() == mid
        ),
        None,
    )
    inc_delay = next(
        (
            d
            for d in (ws_read_json(data_dir, "delay_events.json", []) or [])
            if isinstance(d, dict)
            and (
                str(d.get("material_id") or "").upper() == mid
                or (cur_vid and str(d.get("vendor_id") or "").upper() == cur_vid and not d.get("material_id"))
            )
        ),
        None,
    )
    inc_po_expected = str(
        (inc_delay or {}).get("forecast_likely")
        or (inc_po or {}).get("expected_delivery_likely")
        or mat.get("expected_delivery_likely")
        or ""
    )
    uploaded_contacts = store.list_vendor_contacts_memory(session_id)
    citations: list[SourceCitation] = []
    candidates: list[dict[str, Any]] = []

    # Determine authoritative Project Alpha package budget (excl. GST by default on project packages/BOM)
    bid_rep = level_bids_for_package("PKG-SWG-480V", data_dir=data_dir) if pkg_id == "PKG-SWG-480V" else None
    if budget_limit_inr is not None:
        eff_budget = int(budget_limit_inr)
    elif bid_rep is not None and bid_rep.budget_limit_inr:
        eff_budget = int(bid_rep.budget_limit_inr)
    else:
        eff_budget = int(mat.get("total_cost_inr") or 0)

    q_low = (query or "").lower()
    budget_excl_gst = False if re.search(r"\b(?:incl(?:uding|\.)?|with)\s*gst\b", q_low) else True

    # 1. Unified Supabase Ecosystem Catalog Evaluation (reusing evaluate_sourcing_request)
    eco_eval: Optional[dict[str, Any]] = None
    eco_m: Optional[dict[str, Any]] = None
    try:
        eco = EcosystemStore(store, data_dir)
        eco.ensure_seeded()
        eco_m = next(
            (m for m in eco.list_materials() if str(m.get("material_id") or "").upper() == mid),
            None,
        )
        parsed_q = parse_purchase_requirement(query, as_of_date=as_of_date) if query else parse_purchase_requirement(str(mat.get("item") or ""), as_of_date=as_of_date)
        parsed_q.material_id = mid
        if required_quantity is not None:
            parsed_q.quantity = int(required_quantity)
        elif parsed_q.quantity is None:
            parsed_q.quantity = req_qty
        if not parsed_q.unit or parsed_q.unit == "unit":
            parsed_q.unit = str(mat.get("unit") or (eco_m or {}).get("unit") or "unit")
        if eco_m:
            parsed_q.product_name = str(eco_m.get("material_name") or mat.get("item") or mid)
            parsed_q.category = eco_m.get("category")
            parsed_q.equipment_sub_category = eco_m.get("sub_category")
            parsed_q.equipment_type = infer_equipment_type(
                eco_m.get("sub_category") or eco_m.get("material_name"),
                category=eco_m.get("category"),
                sub_category=eco_m.get("sub_category"),
            )
            merged_specs = dict(eco_m.get("specifications") or {})
            merged_specs.update(parsed_q.specs or {})
            parsed_q.specs = merged_specs
            if eco_m.get("certifications_required"):
                parsed_q.required_certifications = list(
                    dict.fromkeys(list(eco_m["certifications_required"]) + list(parsed_q.required_certifications or []))
                )
        else:
            parsed_item = parse_purchase_requirement(str(mat.get("item") or ""), as_of_date=as_of_date)
            parsed_q.product_name = str(mat.get("item") or parsed_item.product_name or mid)
            parsed_q.category = parsed_q.category or parsed_item.category
            parsed_q.equipment_type = parsed_q.equipment_type or parsed_item.equipment_type
            parsed_q.specs = {**(parsed_item.specs or {}), **(parsed_q.specs or {})}
        if eff_budget:
            parsed_q.max_budget_inr = eff_budget
        parsed_q.budget_excludes_tax = budget_excl_gst
        if eff_target_date:
            parsed_q.required_delivery_date = eff_target_date
        parsed_q.explicit_quantity_unrecognized = False
        eco_eval = evaluate_sourcing_request(eco, parsed_q, as_of_date=as_of_date)
        req_qty = int(eco_eval["requirement"].get("quantity") or req_qty)
    except Exception:
        eco_eval = None

    eco_skus_evaluated = (eco_eval or {}).get("total_catalog_skus_evaluated", 0)
    if eco_eval and eco_skus_evaluated > 0:
        for bucket_key, is_feas_flag in (
            ("feasible_candidates", True),
            ("unverified_candidates", False),
            ("excluded_candidates", False),
        ):
            for s in eco_eval.get(bucket_key) or []:
                s_cost = s.get("cost") or {}
                s_del = s.get("delivery") or {}
                s_spec = s.get("spec_match") or {}
                fails = list(s.get("failed_constraints") or [])
                if bucket_key == "unverified_candidates" and s.get("unverified_mandatory_specs"):
                    fails = [f"Pending mandatory verification: {', '.join(s['unverified_mandatory_specs'])}"]
                eff_lead = int(
                    (s_del.get("expedited_lead_time_days") if s.get("used_expedite") else s_del.get("standard_lead_time_days"))
                    or s_del.get("standard_lead_time_days")
                    or 30
                )
                candidates.append(
                    {
                        "vendor_id": s["vendor_id"],
                        "vendor_name": s["vendor_name"],
                        "sku_id": s["sku_id"],
                        "material_id": s["material_id"],
                        "product_name": s["product_name"],
                        "model_number": s["model_number"],
                        "source": "eco_vendor_catalog",
                        "is_current_vendor": False,
                        "spec_compliant": is_feas_flag,
                        "spec_classification": s_spec.get("classification"),
                        "spec_notes": s_spec.get("explanation_summary") or s_spec.get("classification_label"),
                        "unverified_specs": list(s_spec.get("unverified_specs") or []),
                        "base_cost_inr": s_cost.get("pre_tax_total_inr"),
                        "pre_tax_total_inr": s_cost.get("pre_tax_total_inr"),
                        "exclusions_add_inr": 0,
                        "estimated_landed_cost_inr": s_cost.get("pre_tax_total_inr") if budget_excl_gst else s_cost.get("total_landed_cost_inr"),
                        "total_landed_cost_inr": s_cost.get("total_landed_cost_inr"),
                        "budget_excludes_tax": budget_excl_gst,
                        "cost_certainty": s_cost.get("price_certainty") or "ESTIMATED_CATALOG",
                        "estimated_delivery_date": s_del.get("estimated_delivery_date"),
                        "delivery_date_source": s_del.get("delivery_date_source"),
                        "supplier_confirmed": bool(s_del.get("supplier_confirmed")),
                        "meets_deadline": s_del.get("meets_deadline"),
                        "lead_time_days": eff_lead,
                        "on_time_rate": round(float(s.get("on_time_delivery_pct") or 80.0) / 100.0, 3),
                        "on_time_delivery_pct": float(s.get("on_time_delivery_pct") or 80.0),
                        "quality_and_scope_pct": float(s_spec.get("spec_score_pct") or 0.0),
                        "stock_availability": f"{s_del.get('net_free_stock', 0)} free in stock" if s_del.get("full_stock_available") else "Built to order / partial stock",
                        "moq_met": bool(s_del.get("moq_met", True)),
                        "expedite_available": bool(s_del.get("expedited_available")),
                        "expedite_cost_inr": int(s_cost.get("expedited_surcharge_inr") or 0),
                        "expedite_days_saved": max(0, eff_lead - int(s_del.get("expedited_lead_time_days") or eff_lead)),
                        "email": "",
                        "risk_notes": s.get("risk_classification") or "MEDIUM",
                        "evaluation_bucket": s.get("evaluation_bucket"),
                        "mandatory_passed": bool(s.get("mandatory_passed")),
                        "failed_constraints": fails,
                        "eco_weighted_score": float(s.get("weighted_score") or 0.0),
                    }
                )
                citations.append(
                    SourceCitation(
                        source_type="postgres",
                        document="eco_vendor_catalog",
                        locator=f"sku_id={s['sku_id']}",
                        excerpt=(
                            f"{s['vendor_name']} ({s['sku_id']}): Excl. GST {format_inr(s_cost.get('pre_tax_total_inr') or 0)}, "
                            f"Incl. GST {format_inr(s_cost.get('total_landed_cost_inr') or 0)}, "
                            f"{s_spec.get('classification_label')}, Est. {s_del.get('estimated_delivery_date')}"
                        ),
                        verified=True,
                    )
                )

    # 2. Evaluate Project Alpha Baseline Bids (PKG-SWG-480V) & Current Incumbent Supplier
    v_lookup = {str(v.get("vendor_id") or "").upper(): v for v in vendors_all}
    if bid_rep is not None:
        for b in bid_rep.leveled_bids:
            vmeta = v_lookup.get(b.vendor_id.upper(), {})
            rp = vmeta.get("reply_profile") or {}
            is_incumbent = b.vendor_id.upper() == cur_vid
            del_days = _days_between(as_of_date, b.quoted_delivery_date)
            if del_days is None:
                del_days = int(vmeta.get("avg_lead_time_days") or 210)
            est_date = b.quoted_delivery_date or (
                (date.fromisoformat(as_of_date[:10]) + timedelta(days=del_days)).isoformat()
            )
            # For current supplier on PO, incorporate authoritative schedule forecast if delayed
            if is_incumbent and inc_po_expected:
                est_date = inc_po_expected
                del_days = _days_between(as_of_date, est_date) or del_days

            failed_gates: list[str] = []
            spec_ok = not bool(b.spec_flags)
            if not spec_ok:
                failed_gates.append("Failed mandatory technical specification compliance: " + "; ".join(b.spec_flags))
            if b.missing_fields:
                failed_gates.append("Incomplete quote fields: " + ", ".join(b.missing_fields))
            if b.leveled_price_inr is None:
                failed_gates.append("Missing complete pricing")
            elif eff_budget and b.leveled_price_inr > eff_budget:
                failed_gates.append(f"Exceeds budget ceiling ({format_inr(b.leveled_price_inr)} > {format_inr(eff_budget)})")
            dl_ok = True
            if eff_target_date and _parse_iso(est_date) and _parse_iso(eff_target_date):
                if _parse_iso(est_date) > _parse_iso(eff_target_date):  # type: ignore[operator]
                    dl_ok = False
                    failed_gates.append(
                        f"{'Incumbent supplier delayed — misses' if is_incumbent else 'Misses'} target delivery deadline ({format_indian_date(est_date)} > {format_indian_date(eff_target_date)})"
                    )
            if not vmeta.get("email"):
                failed_gates.append("Missing verified vendor contact email")

            inc_tax = int(round((b.leveled_price_inr or 0) * 1.18)) if b.leveled_price_inr is not None else None
            candidates.append(
                {
                    "vendor_id": b.vendor_id,
                    "vendor_name": b.vendor_name,
                    "sku_id": None,
                    "material_id": mid,
                    "product_name": mat.get("item"),
                    "model_number": b.model_number,
                    "source": "bid_leveled",
                    "is_current_vendor": is_incumbent,
                    "role": "original" if is_incumbent else "bid",
                    "spec_compliant": spec_ok,
                    "spec_notes": "; ".join(b.spec_flags) or "Compliant with SPEC-26-24-13",
                    "base_cost_inr": b.base_price_inr,
                    "pre_tax_total_inr": b.leveled_price_inr,
                    "exclusions_add_inr": b.total_exclusions_inr,
                    "estimated_landed_cost_inr": b.leveled_price_inr,
                    "total_landed_cost_inr": inc_tax,
                    "budget_excludes_tax": True,
                    "cost_certainty": "SUPPLIER_QUOTED" if b.total_exclusions_inr == 0 else "LEVELED_ESTIMATE",
                    "estimated_delivery_date": est_date,
                    "delivery_date_source": "Current PO forecast (delayed)" if (is_incumbent and not dl_ok) else "Vendor bid schedule",
                    "supplier_confirmed": bool(b.total_exclusions_inr == 0 and b.quoted_delivery_date),
                    "meets_deadline": dl_ok,
                    "lead_time_days": del_days,
                    "on_time_rate": float(vmeta.get("on_time_delivery_rate") or 0.78),
                    "quality_and_scope_pct": float(b.scope_completeness_pct or 100.0),
                    "stock_availability": "Built to order (no instant warehouse stock)" if del_days > 14 else "Quick dispatch",
                    "moq_met": True,
                    "expedite_available": bool(rp.get("expedite_available")),
                    "expedite_cost_inr": int(rp.get("expedite_cost_inr") or 0),
                    "expedite_days_saved": int(rp.get("expedite_days_saved") or 0),
                    "email": vmeta.get("email") or "",
                    "risk_notes": rp.get("reliability_notes") or "",
                    "evaluation_bucket": "FEASIBLE" if len(failed_gates) == 0 else "EXCLUDED",
                    "mandatory_passed": len(failed_gates) == 0,
                    "failed_constraints": failed_gates,
                }
            )
            citations.extend(b.citations[:2])
    else:
        # Include current incumbent supplier record AND (only when no eco SKUs found) compatible vendors.json entries
        cur_v = v_lookup.get(cur_vid, {})
        if cur_v or cur_vid:
            rp = cur_v.get("reply_profile") or {}
            est_dt = inc_po_expected
            lead_days = _days_between(as_of_date, est_dt) if est_dt else int(cur_v.get("avg_lead_time_days") or mat.get("lead_time_likely_days") or 60)
            if not est_dt:
                est_dt = (date.fromisoformat(as_of_date[:10]) + timedelta(days=lead_days)).isoformat()
            base_cost = int(mat.get("total_cost_inr") or 0) or None
            failed_gates = []
            dl_ok = True
            if eff_target_date and _parse_iso(est_dt) and _parse_iso(eff_target_date):
                if _parse_iso(est_dt) > _parse_iso(eff_target_date):  # type: ignore[operator]
                    dl_ok = False
                    failed_gates.append(
                        f"Incumbent supplier delayed — misses target deadline ({format_indian_date(est_dt)} > {format_indian_date(eff_target_date)})"
                    )
            if eff_budget and base_cost is not None and base_cost > eff_budget:
                failed_gates.append(f"Exceeds budget ceiling ({format_inr(base_cost)} > {format_inr(eff_budget)})")
            if cur_v and not cur_v.get("email"):
                failed_gates.append("Verified email contact missing")
            candidates.append(
                {
                    "vendor_id": cur_vid,
                    "vendor_name": cur_v.get("vendor_name") or mat.get("vendor_name") or cur_vid,
                    "sku_id": None,
                    "material_id": mid,
                    "product_name": mat.get("item"),
                    "model_number": ", ".join((cur_v.get("approved_models") or [])[:2]) or "Contracted Spec",
                    "source": "incumbent_po",
                    "is_current_vendor": True,
                    "role": "original",
                    "spec_compliant": True,
                    "spec_notes": "Contracted Project Alpha specification",
                    "base_cost_inr": base_cost,
                    "pre_tax_total_inr": base_cost,
                    "exclusions_add_inr": 0,
                    "estimated_landed_cost_inr": base_cost,
                    "total_landed_cost_inr": int(round(base_cost * 1.18)) if base_cost else None,
                    "budget_excludes_tax": True,
                    "cost_certainty": "PO_COMMITTED" if base_cost else "QUOTE_REQUIRED",
                    "estimated_delivery_date": est_dt,
                    "delivery_date_source": "Current PO forecast (delayed)" if not dl_ok else "Contracted PO schedule",
                    "supplier_confirmed": True,
                    "meets_deadline": dl_ok,
                    "lead_time_days": lead_days,
                    "on_time_rate": float(cur_v.get("on_time_delivery_rate") or 0.80),
                    "quality_and_scope_pct": 100.0,
                    "stock_availability": mat.get("plain_status"),
                    "moq_met": True,
                    "expedite_available": bool(rp.get("expedite_available")),
                    "expedite_cost_inr": int(rp.get("expedite_cost_inr") or 0),
                    "expedite_days_saved": int(rp.get("expedite_days_saved") or 0),
                    "email": cur_v.get("email") or "",
                    "risk_notes": rp.get("reliability_notes") or "",
                    "evaluation_bucket": "FEASIBLE" if len(failed_gates) == 0 else "EXCLUDED",
                    "mandatory_passed": len(failed_gates) == 0,
                    "failed_constraints": failed_gates,
                }
            )
            citations.append(
                SourceCitation(
                    source_type="json",
                    document="materials_bom.json",
                    locator=f"material_id={mid}",
                    excerpt=f"Incumbent {mat.get('vendor_name')} ({cur_vid}): cost={format_inr(base_cost or 0)}, est_delivery={est_dt}",
                    verified=True,
                )
            )

        if eco_skus_evaluated == 0:
            cur_trade = str(cur_v.get("trade") or "").lower()
            cur_cat = str(cur_v.get("category") or "").lower()
            item_words = {w for w in str(mat.get("item") or "").lower().split() if len(w) >= 4}
            for v in vendors_all:
                vid_i = str(v.get("vendor_id") or "").upper()
                if vid_i == cur_vid:
                    continue
                v_trade = f"{v.get('trade','')} {v.get('category','')}".lower()
                overlap = len(item_words & set(v_trade.split()))
                if not ((cur_trade and cur_trade in v_trade) or (cur_cat and cur_cat in v_trade) or overlap >= 1):
                    continue
                rp = v.get("reply_profile") or {}
                lead_days = int(v.get("avg_lead_time_days") or mat.get("lead_time_likely_days") or 60)
                est_dt = (date.fromisoformat(as_of_date[:10]) + timedelta(days=lead_days)).isoformat()
                approved_models = v.get("approved_models") or []
                failed_gates = ["Missing verified unit pricing & catalog quotation (RFQ required)"]
                if not approved_models:
                    failed_gates.append("Spec qualification unverified (no pre-approved model on record)")
                if eff_target_date and _parse_iso(est_dt) and _parse_iso(eff_target_date):
                    if _parse_iso(est_dt) > _parse_iso(eff_target_date):  # type: ignore[operator]
                        failed_gates.append(f"Cannot meet target deadline ({format_indian_date(est_dt)} > {format_indian_date(eff_target_date)}; avg {lead_days}d lead)")
                if not v.get("email"):
                    failed_gates.append("Verified email contact missing")
                candidates.append(
                    {
                        "vendor_id": vid_i,
                        "vendor_name": v.get("vendor_name"),
                        "model_number": ", ".join(approved_models[:2]) if approved_models else "Unlisted",
                        "is_current_vendor": False,
                        "spec_compliant": bool(approved_models),
                        "spec_notes": f"Pre-qualified models: {', '.join(approved_models)}" if approved_models else "Requires engineering submittal check",
                        "base_cost_inr": None,
                        "exclusions_add_inr": 0,
                        "estimated_landed_cost_inr": None,
                        "cost_certainty": "QUOTE_REQUIRED",
                        "estimated_delivery_date": est_dt,
                        "delivery_date_source": "Vendor profile average lead time estimate",
                        "supplier_confirmed": False,
                        "lead_time_days": lead_days,
                        "on_time_rate": float(v.get("on_time_delivery_rate") or 0.80),
                        "quality_and_scope_pct": 85.0,
                        "stock_availability": "Requires supplier stock confirmation",
                        "moq_met": True,
                        "expedite_available": bool(rp.get("expedite_available")),
                        "expedite_cost_inr": int(rp.get("expedite_cost_inr") or 0),
                        "expedite_days_saved": int(rp.get("expedite_days_saved") or 0),
                        "email": v.get("email") or "",
                        "risk_notes": rp.get("reliability_notes") or "",
                        "evaluation_bucket": "PENDING_VERIFICATION",
                        "mandatory_passed": False,
                        "failed_constraints": failed_gates,
                    }
                )
                citations.append(
                    SourceCitation(
                        source_type="vendor_registry",
                        document="vendors.json",
                        locator=f"vendor_id={vid_i}",
                        excerpt=f"{v.get('vendor_name')} ({v.get('trade')}): on-time={int((v.get('on_time_delivery_rate') or 0.8)*100)}%, avg_lead={lead_days}d",
                        verified=True,
                    )
                )

    # Incorporate user-uploaded vendor offers matching the material/trade
    uploaded_rows = None
    if uploaded_contacts:
        try:
            docs_by_id = {
                str(d.get("doc_id") or ""): d
                for d in (store.list_uploaded_documents(session_id) or [])
                if d.get("doc_id")
            }
            uploaded_rows = level_uploaded_bids(
                docs_by_id=docs_by_id,
                uploaded_rows=uploaded_contacts,
                as_of_date=as_of_date,
                budget_limit_inr=eff_budget or None,
                target_date=eff_target_date or None,
            ).model_dump()
        except Exception:
            uploaded_rows = None
    for uc in uploaded_contacts:
        offered = f"{uc.get('offered_product') or ''} {uc.get('role_or_trade') or ''}".lower()
        mat_words = [w for w in str(mat.get("item") or "").lower().split() if len(w) >= 4]
        if not any(w in offered for w in mat_words) and pkg_id.lower() not in offered:
            continue
        q_inr = int(uc["quoted_price_inr"]) if isinstance(uc.get("quoted_price_inr"), (int, float)) else None
        lt = int(uc["lead_time_days"]) if isinstance(uc.get("lead_time_days"), (int, float)) else None
        est_dt = (date.fromisoformat(as_of_date[:10]) + timedelta(days=lt)).isoformat() if lt is not None else "Unknown"
        failed_gates = ["Technical specification sheet not yet verified against project spec"]
        if eff_budget and q_inr is not None and q_inr > eff_budget:
            failed_gates.append(f"Exceeds budget ceiling ({format_inr(q_inr)} > {format_inr(eff_budget)})")
        if eff_target_date and lt is not None and _parse_iso(est_dt) and _parse_iso(eff_target_date):
            if _parse_iso(est_dt) > _parse_iso(eff_target_date):  # type: ignore[operator]
                failed_gates.append(f"Delivery ({format_indian_date(est_dt)}) misses target {format_indian_date(eff_target_date)}")
        candidates.append(
            {
                "vendor_id": uc.get("vendor_id") or uc.get("contact_id"),
                "vendor_name": uc.get("vendor_name"),
                "model_number": uc.get("offered_product") or "Uploaded offer",
                "is_current_vendor": False,
                "spec_compliant": False,
                "spec_notes": f"From uploaded document {uc.get('source_doc_name')} — requires spec verification",
                "base_cost_inr": q_inr,
                "exclusions_add_inr": 0,
                "estimated_landed_cost_inr": q_inr,
                "cost_certainty": "UPLOADED_QUOTE" if q_inr is not None else "QUOTE_REQUIRED",
                "estimated_delivery_date": est_dt,
                "delivery_date_source": "Uploaded quote estimate",
                "supplier_confirmed": False,
                "lead_time_days": lt,
                "on_time_rate": 0.75,
                "quality_and_scope_pct": 70.0,
                "stock_availability": "From uploaded quote; stock unconfirmed",
                "moq_met": True,
                "expedite_available": False,
                "expedite_cost_inr": 0,
                "expedite_days_saved": 0,
                "email": uc.get("email") or "",
                "risk_notes": uc.get("notes") or "",
                "evaluation_bucket": "PENDING_VERIFICATION",
                "mandatory_passed": False,
                "failed_constraints": failed_gates,
            }
        )

    # Weighted multi-criteria scoring across verified feasible candidates (or all if none)
    feasible_pool = [c for c in candidates if c["mandatory_passed"]]
    norm_pool = feasible_pool if feasible_pool else candidates
    costs = [c["estimated_landed_cost_inr"] for c in norm_pool if isinstance(c.get("estimated_landed_cost_inr"), int) and c["estimated_landed_cost_inr"] > 0]
    min_c, max_c = (min(costs), max(costs)) if costs else (1, 1)
    leads = [c["lead_time_days"] for c in norm_pool if isinstance(c.get("lead_time_days"), int)]
    min_l, max_l = (min(leads), max(leads)) if leads else (1, 1)

    for c in candidates:
        if c.get("eco_weighted_score") is not None:
            c["weighted_score"] = float(c["eco_weighted_score"])
            continue
        cost_val = c.get("estimated_landed_cost_inr")
        if isinstance(cost_val, int) and cost_val > 0:
            c_score = 1.0 if max_c == min_c else max(0.0, min(1.0, 1.0 - (cost_val - min_c) / max(1, max_c - min_c)))
        else:
            c_score = 0.4
        lt_val = c.get("lead_time_days")
        l_score = (1.0 if max_l == min_l else max(0.0, min(1.0, 1.0 - (lt_val - min_l) / max(1, max_l - min_l)))) if isinstance(lt_val, int) else 0.3
        ot_score = float(c.get("on_time_rate") or 0.75)
        q_score = (float(c.get("quality_and_scope_pct") or 70.0) / 100.0) if c.get("spec_compliant") else 0.2
        r_score = 0.9 if (c.get("email") or c.get("source") == "eco_vendor_catalog") else 0.3

        weighted = (
            eff_weights["cost_competitiveness"] * c_score
            + eff_weights["delivery_speed"] * l_score
            + eff_weights["historical_on_time"] * ot_score
            + eff_weights["quality_and_spec"] * q_score
            + eff_weights["supplier_reliability"] * r_score
        )
        c["weighted_score"] = round(weighted * 100.0, 1)

    candidates.sort(key=lambda c: (not c["mandatory_passed"], -c["weighted_score"], c.get("lead_time_days") or 9999))
    feasible = [c for c in candidates if c["mandatory_passed"]]
    feasible_alternatives = [c for c in feasible if not c.get("is_current_vendor")]
    recommended = feasible_alternatives[0] if feasible_alternatives else (feasible[0] if feasible else None)
    incumbent = next((c for c in candidates if c.get("is_current_vendor")), None)

    return {
        "found": True,
        "material_id": mid,
        "material_name": mat.get("item"),
        "package_id": pkg_id,
        "required_quantity": req_qty,
        "unit": str((eco_eval or {}).get("requirement", {}).get("unit") or mat.get("unit") or "unit"),
        "budget_limit_inr": eff_budget or None,
        "budget_excludes_tax": budget_excl_gst,
        "target_delivery_date": eff_target_date or None,
        "weights_used": eff_weights,
        "incumbent_vendor": incumbent,
        "candidates": candidates,
        "feasible_count": len(feasible),
        "no_feasible_vendor": len(feasible) == 0,
        "recommended_vendor": recommended,
        "sourcing_result": eco_eval,
        "uploaded_bid_summary": uploaded_rows.get("recommendation_rationale") if isinstance(uploaded_rows, dict) else None,
        "citations": [c.model_dump() for c in citations[:20]],
    }


def build_mitigation_options(
    delay_info: dict[str, Any],
    vendor_comp: dict[str, Any],
) -> list[dict[str, Any]]:
    """Build realistic Option A (Supplier Escalation), Option B (Alternate Vendor), and Option C (Operational Mitigation)."""
    options: list[dict[str, Any]] = []
    if not delay_info.get("found"):
        return options

    mat = delay_info["material"]
    inv = mat["inventory"]
    vendor = delay_info["vendor"]
    po = delay_info["purchase_order"]
    sched = delay_info["schedule_impact"]

    # Option A: Supplier Follow-Up, Expedite & Partial Delivery Escalation
    exp_note = (
        f"Vendor profile indicates expedite option saves ~{vendor['expedite_days_saved']} days for ~{format_inr(vendor['expedite_cost_inr'])} (unconfirmed until vendor replies)."
        if vendor.get("expedite_available") and vendor.get("expedite_days_saved")
        else "Ask supplier whether expedited manufacturing or partial dispatch of critical units is possible and at what added cost."
    )
    options.append(
        {
            "option_id": "OPTION_A",
            "title": f"Option A: Supplier Escalation & Partial/Expedited Delivery ({vendor['vendor_name']})",
            "feasible": bool(vendor.get("email")),
            "summary": (
                f"Issue targeted follow-up referencing {po.get('po_number') or mat['material_id']} demanding a binding factory completion date, "
                f"air/dedicated freight expedite, or split partial shipment of critical {inv['unit']}s."
            ),
            "expected_benefit": f"Preserves engineering continuity on {mat['package_id']} without re-submittal delays; {exp_note}",
            "estimated_cost_inr": vendor.get("expedite_cost_inr") or None,
            "limitations": (
                f"Missing supplier email ({vendor['vendor_id']}) — requires human phone/contact confirmation first."
                if not vendor.get("email")
                else f"Relies on {vendor['vendor_name']} ({int((vendor.get('on_time_delivery_rate') or 0.8)*100)}% historical on-time rate); requires written vendor confirmation."
            ),
            "certainty": "REQUIRES_SUPPLIER_CONFIRMATION",
        }
    )

    # Option B: Alternate Qualified Vendor
    feasible_alts = [
        c for c in (vendor_comp.get("candidates") or [])
        if c["mandatory_passed"] and not c["is_current_vendor"]
    ]
    if feasible_alts:
        top_alt = feasible_alts[0]
        cost_txt = format_inr(top_alt["estimated_landed_cost_inr"]) if top_alt.get("estimated_landed_cost_inr") else "RFQ needed"
        options.append(
            {
                "option_id": "OPTION_B",
                "title": f"Option B: Switch / Dual-Source with Alternate Compliant Vendor ({top_alt['vendor_name']})",
                "feasible": True,
                "vendor_id": top_alt["vendor_id"],
                "vendor_name": top_alt["vendor_name"],
                "summary": (
                    f"{top_alt['vendor_name']} ({top_alt['vendor_id']}, model {top_alt['model_number']}) passes spec compliance and delivery constraints "
                    f"(est. {format_indian_date(top_alt['estimated_delivery_date'])}, score {top_alt['weighted_score']}/100, leveled/quoted {cost_txt})."
                ),
                "expected_benefit": f"Meets technical spec and avoids {vendor['vendor_name']} backlog; historical on-time rate {int(top_alt['on_time_rate']*100)}%.",
                "estimated_cost_inr": top_alt.get("estimated_landed_cost_inr"),
                "limitations": "Switching existing PO may require formal cancellation terms and fresh shop-drawing approval (unless pre-qualified).",
                "certainty": top_alt.get("cost_certainty") or "CALCULATED_ESTIMATE",
            }
        )
    else:
        failed_reasons = "; ".join(
            f"{c['vendor_name']}: {', '.join(c['failed_constraints'])}"
            for c in (vendor_comp.get("candidates") or [])[:3]
            if c.get("failed_constraints")
        )
        options.append(
            {
                "option_id": "OPTION_B",
                "title": "Option B: Alternate Vendor (No Alternative Currently Satisfies All Mandatory Constraints)",
                "feasible": False,
                "summary": (
                    "No compatible alternate vendor satisfies all mandatory spec, budget, and delivery deadline constraints based on current records. "
                    + (f"Constraint failures: {failed_reasons}" if failed_reasons else "")
                ),
                "expected_benefit": "N/A without relaxing deadline or approving an RFQ.",
                "estimated_cost_inr": None,
                "limitations": "Amber will NOT invent an unverified supplier or delivery guarantee.",
                "certainty": "CONFIRMED_CONSTRAINT_BLOCK",
            }
        )

    # Option C: Operational Mitigation (internal stock, PO split, schedule float shift)
    op_actions: list[str] = []
    if int(inv.get("qty_on_site") or 0) > 0:
        op_actions.append(
            f"Re-allocate {inv['qty_on_site']} {inv['unit']}(s) already available on site first to keep critical-path work active ({', '.join(mat.get('floor_ids') or ['site'])})."
        )
    if int(inv.get("qty_needed") or 0) > 1 and int(inv.get("qty_to_buy") or 0) > 0:
        op_actions.append(
            f"Split procurement of the remaining {inv['qty_to_buy']} {inv['unit']}(s): place an urgent partial tranche for Floor/Phase 1 priority while bulk follows."
        )
    if int(sched.get("total_float_days") or 0) > 0 and not sched.get("is_critical_path"):
        op_actions.append(
            f"Re-sequence installation using {sched['total_float_days']} days of activity float on {mat.get('activity_id') or 'schedule'} before overall completion is impacted."
        )
    else:
        op_actions.append(
            "Protect downstream energization/commissioning sequence by pre-installing structural supports, conduits, and upstream rough-in ahead of equipment landing."
        )
    options.append(
        {
            "option_id": "OPTION_C",
            "title": "Option C: Operational & Schedule Mitigation (Split Order / Site Re-allocation / Work Sequencing)",
            "feasible": True,
            "summary": " ".join(op_actions),
            "expected_benefit": "Limits project schedule cascade while procurement escalations or RFQs run in parallel (calculated estimate).",
            "estimated_cost_inr": None,
            "limitations": "Cannot eliminate equipment lead time completely if zero on-site stock exists for critical-path long-lead items.",
            "certainty": "CALCULATED_ESTIMATE",
        }
    )

    return options


def compare_delayed_materials_alternatives(
    store: StateStore,
    data_dir: Path | str,
    *,
    session_id: str = "CHAT-ALPHA-MAIN",
    as_of_date: str = "2026-08-10",
    max_materials: int = 4,
) -> dict[str, Any]:
    """Evaluate compatible cheaper/alternate vendors grouped strictly per delayed material requirement."""
    delayed_data = read_delayed_deliveries(store, data_dir, as_of_date=as_of_date)
    d_rows = list(delayed_data.get("delayed_deliveries") or [])
    if not d_rows:
        return {"found": False, "groups": [], "vendors_table": [], "citations": []}

    # Prioritize critical-path & highest-delay materials first; deduplicate by material_id
    d_rows.sort(key=lambda r: (-int(r.get("impact_on_finish_days") or 0), -int(r.get("days_late") or 0)))
    bom_by_id = {str(m.get("material_id") or "").upper(): m for m in (ws_read_json(data_dir, "materials_bom.json", []) or [])}

    groups: list[dict[str, Any]] = []
    vendors_table: list[dict[str, Any]] = []
    cits: list[dict[str, Any]] = list(delayed_data.get("citations") or [])[:4]
    seen_mids: set[str] = set()

    for dr in d_rows:
        mid = str(dr.get("material_id") or "").upper()
        if not mid or mid in seen_mids:
            continue
        seen_mids.add(mid)
        if len(groups) >= max_materials:
            break

        mat_rec = bom_by_id.get(mid) or {}
        baseline_cost = int(dr.get("cost_inr") or mat_rec.get("total_cost_inr") or 0)
        req_date = str(dr.get("required_on_site_date") or mat_rec.get("required_on_site_date") or as_of_date)

        comp = compare_compatible_vendors(
            store,
            data_dir,
            material_id=mid,
            session_id=session_id,
            as_of_date=as_of_date,
        )
        cands = [c for c in (comp.get("candidates") or []) if not c.get("is_current_vendor")]
        # Annotate valid baseline comparison & role separation cleanly
        alt_rows: list[dict[str, Any]] = []
        for c in cands[:3]:
            est_cost = c.get("estimated_landed_cost_inr")
            savings = (baseline_cost - int(est_cost)) if (baseline_cost and est_cost is not None) else None
            alt_entry = {
                **c,
                "material_id": mid,
                "product_name": str(comp.get("material_name") or dr.get("material_name") or mid),
                "required_on_site_date": req_date,
                "baseline_cost_inr": baseline_cost,
                "savings_vs_baseline_inr": savings,
                "role": "recommended",
                "original_vendor_id": str(dr.get("vendor_id") or "").upper(),
                "original_vendor_name": str(dr.get("vendor_name") or ""),
            }
            alt_rows.append(alt_entry)
            vendors_table.append(alt_entry)

        # Tag original delayed vendor explicitly so memory never conflates it with recommended replacements
        vendors_table.append(
            {
                "vendor_id": str(dr.get("vendor_id") or "").upper(),
                "vendor_name": str(dr.get("vendor_name") or ""),
                "material_id": mid,
                "product_name": str(dr.get("material_name") or mid),
                "is_current_vendor": True,
                "role": "original",
                "days_late": int(dr.get("days_late") or 0),
                "estimated_landed_cost_inr": baseline_cost,
                "required_on_site_date": req_date,
                "mandatory_passed": False,
                "failed_constraints": [f"Currently delayed {dr.get('days_late', 0)}d ({dr.get('reason', 'delay recorded')})"],
            }
        )
        groups.append(
            {
                "material_id": mid,
                "material_name": str(comp.get("material_name") or dr.get("material_name") or mid),
                "package_id": str(mat_rec.get("package_id") or ""),
                "required_on_site_date": req_date,
                "baseline_cost_inr": baseline_cost,
                "original_vendor_id": str(dr.get("vendor_id") or "").upper(),
                "original_vendor_name": str(dr.get("vendor_name") or ""),
                "days_late": int(dr.get("days_late") or 0),
                "delay_reason": str(dr.get("reason") or ""),
                "alternatives": alt_rows,
                "no_feasible_vendor": bool(comp.get("no_feasible_vendor")),
            }
        )
        cits.extend((comp.get("citations") or [])[:2])

    # Put recommended alternatives ahead of original delayed vendors in displayed recommendation order
    rec_first = [v for v in vendors_table if v.get("role") == "recommended"]
    orig_rest = [v for v in vendors_table if v.get("role") == "original"]
    ordered_table = rec_first + orig_rest

    md_sections: list[str] = [
        f"Evaluated compatible vendor alternatives grouped strictly by delayed material across **{len(groups)} delayed item(s)** "
        "(unrelated product categories are never compared together):"
    ]
    for idx_g, g in enumerate(groups, start=1):
        b_txt = format_inr(g["baseline_cost_inr"]) if g["baseline_cost_inr"] else "Baseline quote pending"
        header = (
            f"**{idx_g}. {g['material_name']} (`{g['material_id']}`)** — Required on site **{format_indian_date(g['required_on_site_date'])}** · Committed Baseline **{b_txt}**\n"
            f"- **Original Delayed Vendor:** {g['original_vendor_name']} (`{g['original_vendor_id']}`) — **{g['days_late']}d late** ({g['delay_reason']})"
        )
        alt_lines: list[str] = []
        for a in g["alternatives"]:
            cost_lbl = format_inr(int(a["estimated_landed_cost_inr"])) if a.get("estimated_landed_cost_inr") is not None else "RFQ quote needed"
            sav_lbl = ""
            if a.get("savings_vs_baseline_inr") is not None:
                sv = int(a["savings_vs_baseline_inr"])
                sav_lbl = f" (saves **{format_inr(sv)}**)" if sv > 0 else (f" (+{format_inr(abs(sv))} vs baseline)" if sv < 0 else " (cost neutral)")
            gate_lbl = "**PASS — Feasible**" if a.get("mandatory_passed") else f"**Blocked** ({'; '.join(a.get('failed_constraints') or ['Constraint failed'])})"
            alt_lines.append(
                f"  - **Alternative: {a['vendor_name']} (`{a['vendor_id']}`)** · {cost_lbl}{sav_lbl} · Est. {format_indian_date(a.get('estimated_delivery_date'))} · {gate_lbl}"
            )
        if not alt_lines:
            alt_lines.append("  - **Alternative:** No pre-qualified compatible replacement vendor is on record without a new engineering submittal & RFQ.")
        md_sections.append(header + "\n" + "\n".join(alt_lines))

    return {
        "found": True,
        "groups": groups,
        "vendors_table": ordered_table,
        "citations": cits[:15],
        "answer_text": "\n\n".join(md_sections),
    }


def evaluate_referenced_offers_criteria(
    query: str,
    resolved_ctx: Any,
    *,
    data_dir: Path | str,
    as_of_date: str = "2026-08-10",
) -> dict[str, Any]:
    """Evaluate displayed recommended vendor offers against applicable mandatory project criteria."""
    q_low = (query or "").lower()
    offers = list(getattr(resolved_ctx, "resolved_offers_ordered", None) or [])
    mem = getattr(resolved_ctx, "memory", None)
    if not offers and mem is not None:
        offers = list(getattr(mem, "recommended_offers", None) or [])
    if not offers and mem is not None and isinstance(getattr(mem, "last_sourcing_evaluation", None), dict):
        for idx_o, opt in enumerate(mem.last_sourcing_evaluation.get("options") or [], start=1):
            c = opt.get("candidate") if isinstance(opt, dict) else None
            if isinstance(c, dict):
                offers.append(
                    {
                        "rank": idx_o,
                        "vendor_id": c.get("vendor_id"),
                        "vendor_name": c.get("vendor_name"),
                        "material_id": c.get("material_id"),
                        "sku_id": c.get("sku_id"),
                        "product_name": c.get("product_name"),
                        "pre_tax_total_inr": (c.get("cost") or {}).get("pre_tax_total_inr"),
                        "total_landed_cost_inr": (c.get("cost") or {}).get("total_landed_cost_inr"),
                        "budget_excludes_tax": (c.get("cost") or {}).get("budget_excludes_tax"),
                        "estimated_delivery_date": (c.get("delivery") or {}).get("estimated_delivery_date"),
                        "delivery_date_source": (c.get("delivery") or {}).get("delivery_date_source"),
                        "supplier_confirmed": (c.get("delivery") or {}).get("supplier_confirmed"),
                        "spec_classification_label": (c.get("spec_match") or {}).get("classification_label"),
                        "unverified_specs": (c.get("spec_match") or {}).get("unverified_specs") or [],
                        "mandatory_passed": c.get("mandatory_passed"),
                        "on_time_delivery_pct": c.get("on_time_delivery_pct"),
                        "failed_constraints": c.get("failed_constraints") or [],
                    }
                )
    if not offers:
        return {"handled": False}

    target_offers = (
        offers[:1]
        if re.search(r"\b(your\s+recommended\s+vendor|recommended\s+vendor|that\s+vendor)\b", q_low) and not re.search(r"\b(two|2|these|those|both|all)\b", q_low)
        else (offers[:2] if re.search(r"\b(two|2|these|those|both)\b", q_low) else offers[:3])
    )
    active_sr = (getattr(mem, "active_sourcing_req", None) if mem else None) or {}
    budget_cap = (
        getattr(resolved_ctx, "budget_limit_inr", None)
        or (getattr(mem, "budget_limit_inr", None) if mem else None)
        or active_sr.get("max_budget_inr")
    )
    deadline_cap = (
        getattr(resolved_ctx, "target_delivery_date", None)
        or (getattr(mem, "delivery_deadline", None) if mem else None)
        or active_sr.get("required_delivery_date")
    )
    bom_by_id = {str(m.get("material_id") or "").upper(): m for m in (ws_read_json(data_dir, "materials_bom.json", []) or [])}

    blocks: list[str] = []
    names_hdr: list[str] = []
    for idx, off in enumerate(target_offers, start=1):
        vname = str(off.get("vendor_name") or off.get("vendor_id") or "Vendor")
        vid = str(off.get("vendor_id") or "")
        mid = str(off.get("material_id") or active_sr.get("material_id") or "").upper()
        pname = str(off.get("product_name") or (bom_by_id.get(mid) or {}).get("item") or mid or "Material")
        mat_rec = bom_by_id.get(mid) or {}
        eff_dl = deadline_cap or str(mat_rec.get("required_on_site_date") or "")
        eff_bud = budget_cap or (int(mat_rec["total_cost_inr"]) if mat_rec.get("total_cost_inr") else None)
        excl_gst = bool(
            off.get("budget_excludes_tax")
            if off.get("budget_excludes_tax") is not None
            else (active_sr.get("budget_excludes_tax") if active_sr else bool(mat_rec))
        )
        fails = [str(f) for f in (off.get("failed_constraints") or [])]
        unv_specs = [str(u) for u in (off.get("unverified_specs") or [])]

        spec_lbl = str(off.get("spec_classification_label") or "")
        if any("spec" in f.lower() or "equipment" in f.lower() or "bus " in f.lower() or "kaic" in f.lower() or "submittal" in f.lower() or "unverified" in f.lower() for f in fails):
            spec_st = "**Fail / Unverified** (" + "; ".join(fails[:2]) + ")"
        elif unv_specs:
            spec_st = "**Unverified** (" + ", ".join(unv_specs) + ")"
        elif spec_lbl:
            spec_st = f"**Pass** ({spec_lbl})"
        else:
            spec_st = "**Unverified** (engineering spec confirmation required)"

        pre_tax_val = off.get("pre_tax_total_inr") or off.get("base_cost_inr")
        incl_tax_val = off.get("total_landed_cost_inr") or off.get("estimated_landed_cost_inr")
        comp_cost = pre_tax_val if (excl_gst and pre_tax_val is not None) else (incl_tax_val or pre_tax_val)
        basis_txt = "excl. GST" if excl_gst else "incl. GST"
        cost_detail = (
            f"Excl. GST {format_inr(int(pre_tax_val))}, Incl. GST {format_inr(int(incl_tax_val))}"
            if (pre_tax_val is not None and incl_tax_val is not None and pre_tax_val != incl_tax_val)
            else (format_inr(int(comp_cost)) if comp_cost is not None else "Pending")
        )
        if eff_bud is None:
            bud_st = f"**Not applicable** ({cost_detail}; no budget cap set)"
        elif comp_cost is None:
            bud_st = "**Unverified** (formal RFQ quotation required)"
        elif int(comp_cost) <= int(eff_bud):
            bud_st = f"**Pass** ({format_inr(int(comp_cost))} {basis_txt} <= {format_inr(int(eff_bud))}; {cost_detail})"
        else:
            bud_st = f"**Fail** ({format_inr(int(comp_cost))} {basis_txt} > {format_inr(int(eff_bud))}; {cost_detail})"

        est_dt = str(off.get("estimated_delivery_date") or "")
        del_src = "Supplier-confirmed commitment" if off.get("supplier_confirmed") else (off.get("delivery_date_source") or "Estimated from catalog stock & lead time — supplier confirmation required")
        if not eff_dl:
            dl_st = "**Not applicable** (no deadline set)"
        elif not est_dt:
            dl_st = "**Unverified** (delivery schedule not confirmed)"
        elif est_dt[:10] <= eff_dl[:10]:
            dl_st = f"**Pass** ({format_indian_date(est_dt)} <= {format_indian_date(eff_dl)}; *{del_src}*)"
        else:
            dl_st = f"**Fail** ({format_indian_date(est_dt)} misses {format_indian_date(eff_dl)}; *{del_src}*)"

        contact_fail = [f for f in fails if "email" in f.lower() or "contact" in f.lower() or "certification" in f.lower()]
        sup_st = f"**Fail** ({'; '.join(contact_fail)})" if contact_fail else f"**Pass** (Active vendor record; {off.get('on_time_delivery_pct') or 'N/A'}% on-time history)"

        if off.get("mandatory_passed") is True and "**Pass**" in spec_st and "**Pass**" in bud_st and "**Pass**" in dl_st:
            verdict = "**PASS — Meets All Project Requirements, Budget & On-Time Delivery**"
        elif "**Fail**" in bud_st or "**Fail**" in dl_st or off.get("mandatory_passed") is False:
            verdict = "**FAIL / BLOCKED**"
        else:
            verdict = "**PARTIAL / PENDING VERIFICATION**"

        qty_show = active_sr.get("quantity") or mat_rec.get("qty_needed")
        unit_show = active_sr.get("unit") or mat_rec.get("unit") or "unit"
        qty_note = f"{qty_show} {unit_show}(s)" if qty_show else "Requested quantity"

        names_hdr.append(f"{vname} (`{vid}`)")
        blocks.append(
            f"**{idx}. {vname} (`{vid}`" + (f" / `{off.get('sku_id')}`" if off.get("sku_id") else "") + f")** — *{pname}* (`{mid or 'N/A'}`, {qty_note}) -> {verdict}\n"
            f"  - Technical Specifications & Functional Compatibility: {spec_st}\n"
            f"  - Quantity & Supply Capacity: {'**Pass**' if not any('moq' in f.lower() or 'capacity' in f.lower() or 'stock' in f.lower() or 'unit' in f.lower() for f in fails) else '**Fail**'}\n"
            f"  - Maximum Budget ({basis_txt}): {bud_st}\n"
            f"  - Required Delivery Deadline: {dl_st}\n"
            f"  - Certifications & Approved Supplier Status: {sup_st}"
        )

    ans = (
        f"### Project Requirements, Budget & On-Time Delivery Check ({', '.join(names_hdr)})\n"
        f"Evaluated the **{len(target_offers)} persisted recommended option(s)** against your retained requirements:\n\n"
        + "\n\n".join(blocks)
    )
    return {
        "handled": True,
        "intent": "vendor_decision",
        "answer_text": ans,
        "vendors_table": target_offers,
        "citations": (getattr(mem, "last_citations", None) or [])[:6] if mem else [],
    }


def evaluate_offer_delivery_feasibility(
    query: str,
    resolved_ctx: Any,
    *,
    data_dir: Path | str,
    as_of_date: str = "2026-08-10",
) -> dict[str, Any]:
    """Evaluate whether a referenced vendor offer or PO preview delivers materials on time."""
    po_prv = getattr(resolved_ctx, "resolved_po_preview", None)
    off = getattr(resolved_ctx, "resolved_offer", None)
    target = po_prv or off
    if not target:
        return {"handled": False}

    mem = getattr(resolved_ctx, "memory", None)
    bom_by_id = {str(m.get("material_id") or "").upper(): m for m in (ws_read_json(data_dir, "materials_bom.json", []) or [])}
    mid = str(target.get("material_id") or (getattr(resolved_ctx, "resolved_material_id", None) or "")).upper()
    mat_rec = bom_by_id.get(mid) or {}

    vname = str(target.get("vendor_name") or target.get("vendor_id") or "Selected Vendor")
    vid = str(target.get("vendor_id") or "")
    pname = str(target.get("product_name") or mat_rec.get("item") or mid or "Material")
    offered_dt = str(target.get("promised_delivery_date") or target.get("estimated_delivery_date") or "")
    req_dt = (
        getattr(resolved_ctx, "target_delivery_date", None)
        or (getattr(mem, "delivery_deadline", None) if mem else None)
        or str(mat_rec.get("required_on_site_date") or "")
    )
    src = str(target.get("delivery_date_source") or "Estimated from vendor lead time & stock")
    is_confirmed = "confirmed" in src.lower() or "active quotation" in src.lower()
    cert_lbl = "Supplier-confirmed commitment" if is_confirmed else "Estimated arrival (not yet a binding vendor commitment)"

    if req_dt and offered_dt:
        try:
            delta_days = (date.fromisoformat(req_dt[:10]) - date.fromisoformat(offered_dt[:10])).days
        except ValueError:
            delta_days = None
        if delta_days is not None and delta_days >= 0:
            verdict = f"**Yes — projected on time ({delta_days}d ahead of deadline)**"
        elif delta_days is not None:
            verdict = f"**At Risk / Late by {abs(delta_days)} day(s)**"
        else:
            verdict = "**Schedule comparison requires valid dates**"
    else:
        verdict = "**Cannot verify on-time compliance — offered or required delivery date missing**"

    float_days = mat_rec.get("float_days")
    float_note = f" (Activity float: `{float_days}d`)" if float_days is not None else ""
    next_act = (
        "Confirmed schedule satisfies the deadline — ready to finalize once commercial approvals are reviewed."
        if (is_confirmed and req_dt and offered_dt and offered_dt[:10] <= req_dt[:10])
        else f"Request written delivery confirmation from {vname} (`{vid}`) via Vendor Mail before issuing/releasing the Purchase Order."
    )
    ans = (
        f"### On-Time Delivery Feasibility — {vname} (`{vid}`)\n"
        f"- **Referenced Material / Offer:** {pname} (`{mid or target.get('sku_id') or 'N/A'}`)\n"
        f"- **Offered Delivery Date:** **{format_indian_date(offered_dt) or 'Unavailable'}** *({cert_lbl})*\n"
        f"- **Required On-Site Date:** **{format_indian_date(req_dt) if req_dt else 'Not specified'}**{float_note}\n"
        f"- **Verdict:** {verdict}\n"
        f"- **Recommended Next Action:** {next_act}"
    )
    return {
        "handled": True,
        "intent": "vendor_decision",
        "answer_text": ans,
        "po_preview": po_prv,
        "citations": (getattr(mem, "last_citations", None) or [])[:4] if mem else [],
    }


def _add_iso_days(iso_str: Optional[str], days: int) -> Optional[str]:
    dt = _parse_iso(iso_str)
    if not dt:
        return None
    return (dt + timedelta(days=days)).isoformat()


def enrich_delayed_delivery_forecasts(
    drows: list[dict[str, Any]],
    data_dir: Path | str,
    *,
    as_of_date: str = "2026-08-10",
) -> list[dict[str, Any]]:
    """Enrich delayed delivery dicts with verified forecast earliest/likely/latest ranges so expected != promised."""
    delays_raw = ws_read_json(data_dir, "delay_events.json", []) or []
    pos_raw = ws_read_json(data_dir, "purchase_orders.json", []) or []
    mats_raw = ws_read_json(data_dir, "materials_bom.json", []) or []
    delay_by_mat = {
        str(d.get("material_id") or "").upper(): d
        for d in (delays_raw if isinstance(delays_raw, list) else [])
        if isinstance(d, dict) and d.get("material_id")
    }
    po_by_num = {
        str(p.get("po_number") or "").upper(): p
        for p in (pos_raw if isinstance(pos_raw, list) else [])
        if isinstance(p, dict) and p.get("po_number")
    }
    po_by_mat = {
        str(p.get("material_id") or "").upper(): p
        for p in (pos_raw if isinstance(pos_raw, list) else [])
        if isinstance(p, dict) and p.get("material_id")
    }
    mat_by_id = {
        str(m.get("material_id") or "").upper(): m
        for m in (mats_raw if isinstance(mats_raw, list) else [])
        if isinstance(m, dict) and m.get("material_id")
    }

    enriched: list[dict[str, Any]] = []
    for row in drows:
        r = dict(row)
        mid = str(r.get("material_id") or "").upper()
        po_num = str(r.get("po_number") or "").upper()
        dly = delay_by_mat.get(mid) or {}
        po = po_by_num.get(po_num) or po_by_mat.get(mid) or {}
        mrec = mat_by_id.get(mid) or {}

        req_iso = str(r.get("required_on_site_date") or mrec.get("required_on_site_date") or as_of_date)[:10]
        days_late = int(r.get("days_late") or 0)
        if "cost_inr" not in r or not r.get("cost_inr"):
            r["cost_inr"] = int(mrec.get("total_cost_inr") or 0)
        if "po_order_date" not in r:
            r["po_order_date"] = str(po.get("order_date") or as_of_date)

        exp_min = str(dly.get("forecast_earliest") or po.get("expected_delivery_earliest") or "")[:10]
        exp_likely = str(dly.get("forecast_likely") or po.get("expected_delivery_likely") or "")[:10]
        exp_max = str(dly.get("forecast_latest") or po.get("expected_delivery_latest") or "")[:10]

        # When days_late > 0, never emit a forecast earlier than or equal to required_on_site_date
        if days_late > 0:
            req_dt = _parse_iso(req_iso)
            likely_dt = _parse_iso(exp_likely)
            if not likely_dt or (req_dt and likely_dt <= req_dt):
                exp_likely = _add_iso_days(req_iso, days_late) or req_iso
                exp_min = _add_iso_days(exp_likely, -4) or exp_likely
                exp_max = _add_iso_days(exp_likely, 10) or exp_likely
            else:
                if not exp_min or (_parse_iso(exp_min) and _parse_iso(exp_min) > likely_dt):
                    exp_min = _add_iso_days(exp_likely, -4) or exp_likely
                if not exp_max or (_parse_iso(exp_max) and _parse_iso(exp_max) < likely_dt):
                    exp_max = _add_iso_days(exp_likely, 10) or exp_likely

        if exp_min and exp_max and exp_likely and exp_min != exp_max:
            exp_range_str = f"{exp_min} to {exp_max} (likely {exp_likely})"
        elif exp_likely:
            exp_range_str = exp_likely
        else:
            exp_range_str = req_iso

        r["required_on_site_date"] = req_iso
        r["expected_delivery_likely"] = exp_likely or req_iso
        r["expected_delivery_range"] = exp_range_str
        enriched.append(r)
    return enriched


def select_and_rank_delayed_deliveries(
    drows: list[dict[str, Any]],
    scope: Any,
    *,
    min_delay_fallback: Optional[int] = None,
    explicit_target: Optional[str] = None,
    resolved_ctx: Optional[Any] = None,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Select and rank delayed items dynamically by scope, ranking criterion, threshold, and boundary ties."""
    rows = [dict(r) for r in drows if r.get("is_delayed_or_at_risk", True)]
    if not rows:
        return [], {"total_delayed_count": 0, "selected_count": 0, "ranking_metric": "days_late", "scope_mode": "all_delayed"}

    scope_mode = getattr(scope, "scope_mode", "all_delayed") if scope is not None else "all_delayed"
    ranking_metric = getattr(scope, "ranking_metric", "days_late") if scope is not None else "days_late"
    most_extreme_only = bool(getattr(scope, "most_extreme_only", False)) if scope is not None else False
    top_n = getattr(scope, "top_n", None) if scope is not None else None
    gt_days = getattr(scope, "min_delay_gt_days", None) if scope is not None else None
    ge_days = getattr(scope, "min_delay_ge_days", None) if scope is not None else None
    if gt_days is None and min_delay_fallback is not None:
        gt_days = int(min_delay_fallback)
    critical_path_only = bool(getattr(scope, "critical_path_only", False)) if scope is not None else False
    target_unit = getattr(scope, "target_unit", "materials") if scope is not None else "materials"
    is_plural_target = bool(getattr(scope, "is_plural_target", False)) if scope is not None else False

    filtered = list(rows)
    if scope_mode == "single":
        explicit_mids = [str(x).upper() for x in (getattr(resolved_ctx, "resolved_material_ids", None) or [])]
        explicit_vids = [str(x).upper() for x in (getattr(resolved_ctx, "resolved_vendor_ids", None) or [])]
        te_low = str(explicit_target or "").strip().lower()
        if explicit_target and not (explicit_mids or explicit_vids):
            narrowed = [
                r for r in filtered
                if te_low in str(r.get("material_id", "")).lower()
                or te_low in str(r.get("vendor_id", "")).lower()
                or te_low in str(r.get("vendor_name", "")).lower()
                or te_low in str(r.get("material_name", "")).lower()
                or te_low in str(r.get("po_number", "")).lower()
            ]
            if narrowed:
                filtered = narrowed
        elif explicit_mids or explicit_vids:
            narrowed = [
                r for r in filtered
                if str(r.get("material_id", "")).upper() in explicit_mids
                or (not explicit_mids and str(r.get("vendor_id", "")).upper() in explicit_vids)
            ]
            if not narrowed and explicit_target:
                narrowed = [
                    r for r in filtered
                    if te_low in str(r.get("material_id", "")).lower()
                    or te_low in str(r.get("vendor_id", "")).lower()
                    or te_low in str(r.get("vendor_name", "")).lower()
                    or te_low in str(r.get("material_name", "")).lower()
                ]
            if narrowed:
                filtered = narrowed
    elif scope_mode == "plural_context" and resolved_ctx is not None:
        ctx_mids = [str(x).upper() for x in (getattr(resolved_ctx, "resolved_material_ids", None) or [])]
        ctx_vids = [str(x).upper() for x in (getattr(resolved_ctx, "resolved_vendor_ids", None) or [])]
        if ctx_mids:
            narrowed = [r for r in filtered if str(r.get("material_id", "")).upper() in ctx_mids]
            if narrowed:
                filtered = narrowed
        elif ctx_vids:
            narrowed = [r for r in filtered if str(r.get("vendor_id", "")).upper() in ctx_vids]
            if narrowed:
                filtered = narrowed

    if gt_days is not None:
        filtered = [r for r in filtered if int(r.get("days_late") or 0) > int(gt_days)]
    if ge_days is not None:
        filtered = [r for r in filtered if int(r.get("days_late") or 0) >= int(ge_days)]
    if critical_path_only:
        cp_rows = [r for r in filtered if bool(r.get("is_critical_path")) or int(r.get("float_days") or 999) <= 0]
        if not cp_rows:
            cp_rows = [r for r in filtered if int(r.get("impact_on_finish_days") or 0) > 0]
        filtered = cp_rows

    def _sort_key(r: dict[str, Any]) -> tuple[Any, ...]:
        dl = int(r.get("days_late") or 0)
        imp = int(r.get("impact_on_finish_days") or 0)
        flt = int(r.get("float_days") or 0)
        cost = int(r.get("cost_inr") or 0)
        cp = bool(r.get("is_critical_path")) or flt <= 0
        mid = str(r.get("material_id") or "")
        if ranking_metric == "critical_path_impact":
            return (not cp, -imp, -dl, flt, -cost, mid)
        if ranking_metric == "financial_exposure":
            return (-cost, -dl, -imp, flt, mid)
        if ranking_metric == "lowest_float":
            return (flt, -dl, -imp, -cost, mid)
        if ranking_metric == "overall_risk":
            return (not cp, -(imp * 2 + dl), -cost, flt, mid)
        return (-dl, -imp, -cost, flt, mid)

    def _metric_score(r: dict[str, Any]) -> Any:
        dl = int(r.get("days_late") or 0)
        imp = int(r.get("impact_on_finish_days") or 0)
        flt = int(r.get("float_days") or 0)
        cost = int(r.get("cost_inr") or 0)
        if ranking_metric == "critical_path_impact":
            return (bool(r.get("is_critical_path")) or flt <= 0, imp)
        if ranking_metric == "financial_exposure":
            return cost
        if ranking_metric == "lowest_float":
            return -flt
        if ranking_metric == "overall_risk":
            return (bool(r.get("is_critical_path")) or flt <= 0, imp, dl)
        return dl

    ranked = sorted(filtered, key=_sort_key)
    selected = list(ranked)
    if ranked and top_n is not None and top_n > 0:
        if target_unit == "vendors":
            vendor_groups: list[tuple[str, Any, list[dict[str, Any]]]] = []
            seen_v: dict[str, int] = {}
            for r in ranked:
                vid = str(r.get("vendor_id") or "UNKNOWN")
                if vid not in seen_v:
                    seen_v[vid] = len(vendor_groups)
                    vendor_groups.append((vid, _metric_score(r), [r]))
                else:
                    vendor_groups[seen_v[vid]][2].append(r)
            cutoff_idx = min(len(vendor_groups), int(top_n)) - 1
            cutoff_score = vendor_groups[cutoff_idx][1]
            selected = []
            for idx_v, (_vid, vscore, vitems) in enumerate(vendor_groups):
                if idx_v < int(top_n) or vscore == cutoff_score:
                    selected.extend(vitems)
        else:
            cutoff_score = _metric_score(ranked[min(len(ranked), int(top_n)) - 1])
            selected = [
                r for idx_r, r in enumerate(ranked)
                if idx_r < int(top_n) or _metric_score(r) == cutoff_score
            ]
    elif ranked and most_extreme_only:
        top_score = _metric_score(ranked[0])
        selected = [r for r in ranked if _metric_score(r) == top_score]
        if len(selected) == 1 and is_plural_target and len(ranked) > 1:
            second_score = _metric_score(ranked[1])
            selected = [r for r in ranked if _metric_score(r) in (top_score, second_score)]

    meta = {
        "total_delayed_count": len(rows),
        "filtered_count": len(ranked),
        "selected_count": len(selected),
        "scope_mode": scope_mode,
        "ranking_metric": ranking_metric,
        "top_n": top_n,
        "most_extreme_only": most_extreme_only,
        "min_delay_gt_days": gt_days,
        "min_delay_ge_days": ge_days,
        "critical_path_only": critical_path_only,
        "target_unit": target_unit,
    }
    return selected, meta


def build_consolidated_vendor_followups(
    selected_rows: list[dict[str, Any]],
    *,
    store: StateStore,
    session_id: str,
    as_of_date: str,
    citations: list[Any],
    min_delay: Optional[int] = None,
    key_prefix: str = "unified_delay_followup",
    confidence_threshold: float = 0.75,
    guard: Optional[Any] = None,
) -> tuple[list[Any], list[dict[str, Any]]]:
    """Group selected delayed materials by supplier into 1 consolidated email draft per vendor."""
    from src.chat.handlers import add_days as _h_add_days, stable_id as _h_stable_id
    from src.schemas.chat import VendorEmailDraftApproval
    from src.schemas.governance import ApprovalRequest

    groups: list[tuple[str, list[dict[str, Any]]]] = []
    idx_by_vid: dict[str, int] = {}
    for row in selected_rows:
        vid = str(row.get("vendor_id") or "UNKNOWN").upper()
        if vid not in idx_by_vid:
            idx_by_vid[vid] = len(groups)
            groups.append((vid, [row]))
        else:
            groups[idx_by_vid[vid]][1].append(row)

    cit_objs = [
        c if isinstance(c, SourceCitation) else SourceCitation.model_validate(c)
        for c in citations[:6]
    ]
    deadline = _h_add_days(as_of_date, 2)
    drafts: list[VendorEmailDraftApproval] = []
    missing_contacts: list[dict[str, Any]] = []

    for vid, vrows in groups:
        vname = str(vrows[0].get("vendor_name") or "Supplier")
        vemail = str(vrows[0].get("vendor_email") or "").strip()
        mids = [str(r.get("material_id") or "").upper() for r in vrows]
        po_nums = sorted({str(r.get("po_number") or "Not issued") for r in vrows if r.get("po_number") and r.get("po_number") != "Not issued"})
        po_display = ", ".join(po_nums) if po_nums else "Not issued"
        max_late = max(int(r.get("days_late") or 0) for r in vrows)
        max_impact = max(int(r.get("impact_on_finish_days") or 0) for r in vrows)
        min_conf = min(float(r.get("confidence") or 0.90) for r in vrows)

        mat_id_field = mids[0] if len(mids) == 1 else ", ".join(mids)
        mat_name_field = (
            str(vrows[0].get("material_name") or mids[0])
            if len(vrows) == 1
            else f"{len(vrows)} delayed materials ({', '.join(mids)})"
        )
        qty_display = (
            str(vrows[0].get("quantity_display") or "1 lot")
            if len(vrows) == 1
            else f"{len(vrows)} delayed line items"
        )

        if len(vrows) == 1:
            r0 = vrows[0]
            subj = f"URGENT FOLLOW-UP: {r0['material_name']} ({mids[0]}) — {r0['days_late']} Days Delayed"
            item_lines = (
                f"Our project tracking indicates {r0['material_name']} ({mids[0]}, PO {r0.get('po_number') or 'Not issued'}) "
                f"is delayed by {r0['days_late']} days against required site date "
                f"{format_indian_date(r0.get('required_on_site_date'))} "
                f"(current expected delivery: {format_indian_date(r0.get('expected_delivery_range'))}).\n"
                f"Reported reason: {r0.get('reason') or 'Pending vendor confirmation'}"
            )
        else:
            subj = f"URGENT CONSOLIDATED FOLLOW-UP: {len(vrows)} Delayed Materials ({', '.join(mids)}) — up to {max_late} Days Delayed"
            bullets = "\n".join(
                f"- {r['material_name']} ({r['material_id']}, PO {r.get('po_number') or 'Not issued'}): "
                f"{r['days_late']} days late vs required {format_indian_date(r.get('required_on_site_date'))} "
                f"(expected: {format_indian_date(r.get('expected_delivery_range'))}) — {r.get('reason') or 'Status update needed'}"
                for r in vrows
            )
            item_lines = (
                f"Our Project Alpha tracking shows {len(vrows)} delayed materials assigned to {vname}:\n"
                f"{bullets}"
            )

        body = (
            f"Dear {vname} Team,\n\n"
            f"{item_lines}\n\n"
            f"Please reply in Vendor Mail by {format_indian_date(deadline)} with a binding earliest/likely/latest recovery date"
            + (" for each listed item" if len(vrows) > 1 else "")
            + " and any expedite options (cost in INR excl. GST).\n\n"
            "Regards,\nAmber Computer — Project Alpha Procurement"
        )
        why_txt = (
            f"Delayed up to {max_late} days across {len(vrows)} material(s) ({', '.join(mids)}); "
            f"max finish impact: +{max_impact}d."
        )
        idem = f"{key_prefix}|{session_id}|{vid}|{'+'.join(sorted(mids))}|{min_delay or 0}"
        aid = _h_stable_id("APR", idem)
        existing_ap = store.get_approval(aid)

        if not vemail:
            human_prompt = (
                f"No verified supplier email is on file for {vname} ({vid}) covering {', '.join(mids)} "
                f"({max_late} days late). Add a verified supplier contact or follow up offline."
            )
            missing_contacts.append(
                {
                    "vendor_id": vid,
                    "vendor_name": vname,
                    "material_ids": mids,
                    "days_late": max_late,
                    "message": human_prompt,
                }
            )
            drafts.append(
                VendorEmailDraftApproval(
                    approval_id=aid,
                    material_id=mat_id_field,
                    material_name=mat_name_field,
                    quantity_display=qty_display,
                    po_number=po_display,
                    vendor_id=vid,
                    vendor_name=vname,
                    to_email=None,
                    subject=subj,
                    body=body,
                    why=why_txt,
                    response_deadline=deadline,
                    idempotency_key=idem,
                    confidence=min_conf,
                    irreversible=True,
                    needs_human_review=True,
                    missing_contact=True,
                    human_review_prompt=human_prompt,
                    status="NEEDS_HUMAN_REVIEW",
                    citations=cit_objs[:2],
                )
            )
            continue

        low_conf = min_conf < confidence_threshold
        status_val: str = "PENDING"
        sent_log_id: Optional[int] = None
        sent_msg_id: Optional[str] = None
        if existing_ap:
            if existing_ap.status in ("APPROVED", "OVERRIDDEN"):
                status_val = "SENT"
                if guard is not None:
                    receipt = guard.get_executed_receipt(idem)
                    if receipt:
                        sent_log_id = receipt.get("log_id")
                        sent_msg_id = (receipt.get("response") or {}).get("email_id")
            elif existing_ap.status == "REJECTED":
                status_val = "REJECTED"

        draft = VendorEmailDraftApproval(
            approval_id=aid,
            material_id=mat_id_field,
            material_name=mat_name_field,
            quantity_display=qty_display,
            po_number=po_display,
            vendor_id=vid,
            vendor_name=vname,
            to_email=vemail,
            subject=subj,
            body=body,
            why=why_txt,
            response_deadline=deadline,
            idempotency_key=idem,
            confidence=min_conf,
            irreversible=True,
            needs_human_review=low_conf,
            missing_contact=False,
            human_review_prompt=(
                f"Confidence ({int(min_conf * 100)}%) is below {int(confidence_threshold * 100)}% — review before sending."
                if low_conf
                else None
            ),
            status=status_val,  # type: ignore[arg-type]
            sent_log_id=sent_log_id,
            sent_message_id=sent_msg_id,
            citations=cit_objs[:2],
        )
        if not existing_ap:
            store.create_approval(
                ApprovalRequest(
                    approval_id=aid,
                    job_id=session_id,
                    step_id=mids[0],
                    reason="low_confidence" if low_conf else "irreversible_action",
                    idempotency_key=idem,
                    summary=f"Send follow-up email to {vname} ({vid}) for {mat_name_field} (up to {max_late}d late)",
                    proposed_action={
                        "action_type": "send_email",
                        "material_id": mat_id_field,
                        "material_name": mat_name_field,
                        "po_number": po_display,
                        "vendor_id": vid,
                        "vendor_name": vname,
                        "to_email": vemail,
                        "draft": draft.model_dump(),
                    },
                    citations=cit_objs[:2],
                    confidence=min_conf,
                    status="PENDING",
                )
            )
        drafts.append(draft)

    return drafts, missing_contacts
