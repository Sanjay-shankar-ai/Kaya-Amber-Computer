"""Multi-Criteria Vendor Evaluation & Meaningful Purchasing Options engine.

Mandatory Constraints ALWAYS gate eligibility before weighted ranking:
  - Functional equipment & spec compatibility (INCOMPATIBLE -> excluded; UNVERIFIED mandatory -> pending_verification)
  - Unit-of-measure compatibility & exact quantity scaling
  - MOQ & supply capacity (or feasible partial delivery when allowed)
  - Mandatory budget cap (`max_budget_inr` using explicit excl. GST or incl. GST tax basis)
  - Required delivery deadline (`required_delivery_date`, considering expedite when budget permits)
  - Valid / non-expired quotation or active catalog price
Produces distinct Option 1 (Best Overall), Option 2 (Most Economical Feasible), Option 3 (Fastest/Lowest-Risk)
strictly from fully verified feasible candidates, never allowing price/speed/reliability to override technical gates.
"""
from __future__ import annotations

import uuid
from typing import Any, Optional

from src.sourcing.cost_and_delivery import (
    evaluate_delivery_and_stock,
    evaluate_landed_cost,
    resolve_unit_conversion,
)
from src.sourcing.requirement_parser import PurchaseRequirement, infer_equipment_type
from src.sourcing.spec_matcher import match_sku_specifications
from src.utils.formatting import format_indian_date, format_inr

DEFAULT_SOURCING_WEIGHTS: dict[str, float] = {
    "delivery_reliability": 0.25,
    "total_cost": 0.25,
    "product_quality": 0.20,
    "delivery_speed": 0.20,
    "warranty_and_support": 0.10,
}


def enrich_requirement_from_catalog(
    req: PurchaseRequirement,
    mat_by_id: dict[str, dict[str, Any]],
) -> PurchaseRequirement:
    """Backfill missing fields from authoritative eco_materials metadata (never overwrites explicit client values)."""
    req_eff = req.model_copy(deep=True)
    mid = (req_eff.material_id or "").strip().upper()
    m_rec = mat_by_id.get(mid) if mid else None
    if m_rec:
        if not req_eff.category and m_rec.get("category"):
            req_eff.category = str(m_rec["category"])
        if not req_eff.equipment_sub_category and m_rec.get("sub_category"):
            req_eff.equipment_sub_category = str(m_rec["sub_category"])
        if not req_eff.equipment_type:
            req_eff.equipment_type = infer_equipment_type(
                m_rec.get("sub_category") or m_rec.get("material_name"),
                category=m_rec.get("category"),
                sub_category=m_rec.get("sub_category"),
            )
        if not req_eff.product_name or req_eff.product_name == req_eff.category or req_eff.product_name.upper() == mid:
            if m_rec.get("material_name"):
                req_eff.product_name = str(m_rec["material_name"])
        merged_specs = dict(m_rec.get("specifications") or {})
        merged_specs.update(req_eff.specs or {})
        req_eff.specs = merged_specs
        if not req_eff.required_certifications and m_rec.get("certifications_required"):
            req_eff.required_certifications = list(m_rec["certifications_required"])
        if req_eff.quantity is None and not req_eff.explicit_quantity_unrecognized and m_rec.get("required_quantity"):
            req_eff.quantity = int(float(m_rec["required_quantity"]))
        if (not req_eff.unit or req_eff.unit == "unit") and m_rec.get("unit") and req.quantity is None:
            req_eff.unit = str(m_rec["unit"])
        if not req_eff.required_delivery_date and m_rec.get("required_delivery_date"):
            req_eff.required_delivery_date = str(m_rec["required_delivery_date"])
    elif not req_eff.equipment_type:
        req_eff.equipment_type = infer_equipment_type(
            req_eff.equipment_sub_category or req_eff.product_name,
            category=req_eff.category,
            sub_category=req_eff.equipment_sub_category,
        )
    return req_eff


def _compared_cost_value(cand: dict[str, Any]) -> int:
    cost = cand.get("cost") or {}
    return int(cost.get("budget_compared_cost_inr") or cost.get("total_landed_cost_inr") or 0)


def evaluate_sourcing_request(
    eco_store: Any,
    req: PurchaseRequirement,
    *,
    weights: Optional[dict[str, float]] = None,
    rfq_id: Optional[str] = None,
    as_of_date: str = "2026-08-10",
) -> dict[str, Any]:
    """Evaluate catalog SKUs + live quotes against requirements and synthesize purchasing options."""
    eco_store.ensure_seeded()
    mats = eco_store.list_materials()
    mat_by_id = {str(m["material_id"]).upper(): m for m in mats if m.get("material_id")}
    req_eff = enrich_requirement_from_catalog(req, mat_by_id)

    eff_weights = dict(DEFAULT_SOURCING_WEIGHTS)
    if req_eff.urgency in ("HIGH", "URGENT"):
        eff_weights.update({"delivery_speed": 0.35, "delivery_reliability": 0.25, "total_cost": 0.15, "product_quality": 0.15, "warranty_and_support": 0.10})
    if weights:
        eff_weights.update(weights)

    insufficient_ctx = bool(
        req_eff.explicit_quantity_unrecognized
        or (not req_eff.category and not req_eff.material_id and not req_eff.specs and not req_eff.equipment_type)
    )
    if insufficient_ctx:
        return {
            "sourcing_result_id": f"SRC-{uuid.uuid4().hex[:8].upper()}",
            "as_of_date": as_of_date,
            "requirement": req_eff.model_dump(),
            "outcome_status": "INSUFFICIENT_CONTEXT",
            "clarification_required": True,
            "total_catalog_skus_evaluated": 0,
            "vendors_evaluated_count": 0,
            "feasible_count": 0,
            "unverified_count": 0,
            "excluded_count": 0,
            "no_feasible_vendor": True,
            "weights_used": eff_weights,
            "options": [],
            "recommended": None,
            "feasible_candidates": [],
            "unverified_candidates": [],
            "excluded_candidates": [],
            "remediation_suggestions": [
                req_eff.clarifying_question or "Specify the target material ID, functional equipment type, quantity with unit of measurement, technical specs, budget, and delivery date."
            ],
        }

    qty = max(1, int(req_eff.quantity or 1))

    # Fetch candidate SKUs matching category/material
    skus: list[dict[str, Any]] = []
    if req_eff.category or req_eff.material_id:
        skus = eco_store.list_catalog(
            category=req_eff.category,
            material_id=req_eff.material_id,
        )
        if not skus and req_eff.material_id and req_eff.category:
            skus = eco_store.list_catalog(category=req_eff.category)
        if not skus and req_eff.product_name:
            skus = eco_store.list_catalog(query=req_eff.product_name)
    elif req_eff.product_name and len(req_eff.specs or {}) > 0:
        skus = eco_store.list_catalog(query=req_eff.product_name)

    # Also gather active RFQ quotations if rfq_id exists
    quotes_by_sku: dict[str, dict[str, Any]] = {}
    if rfq_id:
        conn = eco_store.store._connect()
        try:
            qrows = conn.execute("SELECT * FROM eco_quotations WHERE rfq_id = ? ORDER BY created_at DESC", (rfq_id,)).fetchall()
            for qr in qrows:
                qd = dict(qr)
                if qd["sku_id"] not in quotes_by_sku:
                    quotes_by_sku[qd["sku_id"]] = qd
        finally:
            conn.close()

    # Check approved substitutes for targeted material_id
    substitute_mids: set[str] = set()
    if req_eff.material_id:
        target_m = mat_by_id.get(req_eff.material_id.upper())
        if target_m:
            substitute_mids = set(target_m.get("approved_substitutes") or [])
            if req_eff.allow_alternatives and substitute_mids:
                existing_sids = {s["sku_id"] for s in skus}
                for smid in substitute_mids:
                    for sub_sku in eco_store.list_catalog(material_id=smid):
                        if sub_sku["sku_id"] not in existing_sids:
                            skus.append(sub_sku)
                            existing_sids.add(sub_sku["sku_id"])

    evaluated: list[dict[str, Any]] = []
    for raw_sku in skus:
        mat_meta = mat_by_id.get(str(raw_sku.get("material_id") or "").upper()) or {}
        sku = {
            **raw_sku,
            "sub_category": raw_sku.get("sub_category") or mat_meta.get("sub_category"),
            "material_unit": raw_sku.get("material_unit") or mat_meta.get("unit") or "unit",
        }
        is_sub = sku["material_id"] in substitute_mids
        spec_res = match_sku_specifications(req_eff, sku, is_substitute_material=is_sub)
        aq = quotes_by_sku.get(sku["sku_id"])

        eff_qty, _, _ = resolve_unit_conversion(qty, req_eff.unit, sku.get("material_unit"))
        cost_std = evaluate_landed_cost(
            sku,
            eff_qty,
            max_budget_inr=req_eff.max_budget_inr,
            budget_excludes_tax=req_eff.budget_excludes_tax,
            include_expedite=False,
            active_quote=aq,
            as_of_date=as_of_date,
        )
        del_std = evaluate_delivery_and_stock(
            sku,
            qty,
            required_delivery_date=req_eff.required_delivery_date,
            allow_partial=req_eff.allow_partial_delivery,
            use_expedite=False,
            active_quote=aq,
            as_of_date=as_of_date,
            requested_unit=req_eff.unit,
            catalog_unit=sku.get("material_unit"),
        )

        # Auto-check expedited delivery path if standard delivery misses deadline
        used_expedite = False
        cost_eff, del_eff = cost_std, del_std
        if (
            req_eff.required_delivery_date
            and del_std["meets_deadline"] is False
            and del_std["meets_deadline_with_expedite"]
        ):
            cost_exp = evaluate_landed_cost(
                sku,
                eff_qty,
                max_budget_inr=req_eff.max_budget_inr,
                budget_excludes_tax=req_eff.budget_excludes_tax,
                include_expedite=True,
                active_quote=aq,
                as_of_date=as_of_date,
            )
            del_exp = evaluate_delivery_and_stock(
                sku,
                qty,
                required_delivery_date=req_eff.required_delivery_date,
                allow_partial=req_eff.allow_partial_delivery,
                use_expedite=True,
                active_quote=aq,
                as_of_date=as_of_date,
                requested_unit=req_eff.unit,
                catalog_unit=sku.get("material_unit"),
            )
            used_expedite = True
            cost_eff, del_eff = cost_exp, del_exp

        failed_gates: list[str] = []
        if spec_res.classification == "INCOMPATIBLE":
            failed_gates.extend(spec_res.failed_mandatory_specs)
        if spec_res.classification == "ALTERNATIVE_PRODUCT" and not req_eff.allow_alternatives:
            failed_gates.append("Alternative product rejected because client disabled alternatives")
        if not del_eff.get("unit_compatible", True) and del_eff.get("unit_note"):
            failed_gates.append(str(del_eff["unit_note"]))
        if cost_eff["quotation_expired"]:
            failed_gates.append(f"Quotation/pricing expired on {format_indian_date(cost_eff['quotation_valid_until'])}")
        if req_eff.strict_budget and cost_eff["within_budget"] is False:
            basis_lbl = "excl. GST" if req_eff.budget_excludes_tax else "incl. GST"
            comp_cost = _compared_cost_value({"cost": cost_eff})
            failed_gates.append(
                f"Over budget ({basis_lbl}) by {format_inr(abs(cost_eff['budget_delta_inr'] or 0))} "
                f"(cost {format_inr(comp_cost)} > {format_inr(req_eff.max_budget_inr)})"
            )
        if not del_eff["moq_met"]:
            failed_gates.append(f"Order qty {eff_qty} below vendor MOQ {del_eff['moq']}")
        if not del_eff["capacity_met"]:
            failed_gates.append(f"Order qty {eff_qty} exceeds max supply capacity ({del_eff['max_supply_capacity']})")
        if req_eff.required_delivery_date and req_eff.deadline_mandatory and del_eff["meets_deadline"] is False:
            failed_gates.append(
                f"Estimated delivery {format_indian_date(del_eff['estimated_delivery_date'])} misses deadline {format_indian_date(req_eff.required_delivery_date)}"
            )
        if del_eff.get("past_delivery_date_rejected"):
            failed_gates.append(
                f"Promised delivery date {format_indian_date(del_eff['estimated_delivery_date'])} is already in the past ({format_indian_date(as_of_date)})"
            )
        if not del_eff["full_stock_available"] and not req_eff.allow_partial_delivery and req_eff.urgency == "URGENT":
            failed_gates.append(
                f"Insufficient immediate stock ({del_eff['net_free_stock']} free < {eff_qty} needed) and partial delivery disabled"
            )
        if req_eff.min_warranty_months and int(sku.get("warranty_months") or 0) < req_eff.min_warranty_months:
            failed_gates.append(f"Warranty {sku.get('warranty_months')}m < required {req_eff.min_warranty_months}m")

        hard_passed = len(failed_gates) == 0
        has_unv = bool(spec_res.has_unverified_mandatory)
        fully_feasible = hard_passed and not has_unv
        eval_bucket = "FEASIBLE" if fully_feasible else ("PENDING_VERIFICATION" if hard_passed else "EXCLUDED")

        evaluated.append({
            "sku_id": sku["sku_id"],
            "vendor_id": sku["vendor_id"],
            "vendor_name": sku.get("vendor_name") or sku["vendor_id"],
            "material_id": sku["material_id"],
            "sub_category": sku.get("sub_category"),
            "product_name": sku["product_name"],
            "model_number": sku["model_number"],
            "category": sku["category"],
            "spec_match": spec_res.model_dump(),
            "cost": cost_eff,
            "delivery": del_eff,
            "used_expedite": used_expedite,
            "warranty_months": int(sku.get("warranty_months") or 12),
            "payment_terms": sku.get("payment_terms") or "Net 30",
            "on_time_delivery_pct": float(sku.get("on_time_delivery_pct") or 80.0),
            "quality_acceptance_pct": float(sku.get("quality_acceptance_pct") or 90.0),
            "after_sales_score": float(sku.get("after_sales_score") or 80.0),
            "risk_classification": sku.get("risk_classification") or "MEDIUM",
            "evaluation_bucket": eval_bucket,
            "mandatory_passed": fully_feasible,
            "pending_verification": eval_bucket == "PENDING_VERIFICATION",
            "failed_constraints": failed_gates,
            "unverified_mandatory_specs": list(spec_res.unverified_specs),
            "weighted_score": 0.0,
        })

    # Normalize & compute weighted score strictly across verified feasible candidates (or pending / evaluated fallback)
    feasible = [e for e in evaluated if e["evaluation_bucket"] == "FEASIBLE"]
    unverified_only = [e for e in evaluated if e["evaluation_bucket"] == "PENDING_VERIFICATION"]
    rejected = [e for e in evaluated if e["evaluation_bucket"] == "EXCLUDED"]

    score_pool = feasible if feasible else (unverified_only if unverified_only else evaluated)
    costs = [_compared_cost_value(e) for e in score_pool]
    leads = [
        int(e["delivery"]["expedited_lead_time_days"] or e["delivery"]["standard_lead_time_days"])
        if e["used_expedite"]
        else int(e["delivery"]["standard_lead_time_days"])
        for e in score_pool
    ]
    min_c, max_c = (min(costs), max(costs)) if costs else (1, 1)
    min_l, max_l = (min(leads), max(leads)) if leads else (1, 1)

    for e in evaluated:
        c_val = _compared_cost_value(e)
        c_norm = 1.0 if max_c == min_c else max(0.0, min(1.0, 1.0 - (c_val - min_c) / max(1, max_c - min_c)))
        l_val = int(e["delivery"]["expedited_lead_time_days"] or e["delivery"]["standard_lead_time_days"]) if e["used_expedite"] else int(e["delivery"]["standard_lead_time_days"])
        l_norm = 1.0 if max_l == min_l else max(0.0, min(1.0, 1.0 - (l_val - min_l) / max(1, max_l - min_l)))
        rel_norm = float(e["on_time_delivery_pct"]) / 100.0
        qual_norm = (float(e["quality_acceptance_pct"]) * 0.6 + float(e["spec_match"]["spec_score_pct"]) * 0.4) / 100.0
        war_norm = min(1.0, (e["warranty_months"] / 48.0) * 0.6 + (e["after_sales_score"] / 100.0) * 0.4)
        ws = (
            eff_weights["delivery_reliability"] * rel_norm
            + eff_weights["total_cost"] * c_norm
            + eff_weights["product_quality"] * qual_norm
            + eff_weights["delivery_speed"] * l_norm
            + eff_weights["warranty_and_support"] * war_norm
        )
        e["weighted_score"] = round(ws * 100.0, 1)

    feasible_sorted = sorted(
        feasible,
        key=lambda x: (
            0 if x["spec_match"]["classification"] == "EXACT_MATCH" else (1 if x["spec_match"]["classification"] == "COMPATIBLE_MATCH" else 2),
            -x["weighted_score"],
            _compared_cost_value(x),
        ),
    )
    unverified_sorted = sorted(
        unverified_only,
        key=lambda x: (len(x["unverified_mandatory_specs"]), -x["weighted_score"], _compared_cost_value(x)),
    )
    rejected_sorted = sorted(
        rejected,
        key=lambda x: (len(x["failed_constraints"]), -x["weighted_score"]),
    )

    if feasible_sorted:
        max_feas_cost = max(_compared_cost_value(x) for x in feasible_sorted)
        for x in feasible_sorted:
            x["cost"]["savings_vs_highest_inr"] = max_feas_cost - _compared_cost_value(x)

    # Identify winners strictly from verified FEASIBLE candidates
    options: list[dict[str, Any]] = []
    if feasible_sorted:
        best_overall = feasible_sorted[0]
        cheapest = min(feasible_sorted, key=lambda x: (_compared_cost_value(x), -x["weighted_score"]))
        fastest = min(feasible_sorted, key=lambda x: (x["delivery"]["estimated_delivery_date"], -x["on_time_delivery_pct"]))
        most_reliable = max(feasible_sorted, key=lambda x: (x["on_time_delivery_pct"], x["quality_acceptance_pct"], x["weighted_score"]))
        best_alt = next((x for x in feasible_sorted if x["spec_match"]["classification"] == "ALTERNATIVE_PRODUCT"), None)

        winners_ordered: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for cand in (best_overall, cheapest, fastest, most_reliable, best_alt):
            if cand and cand["sku_id"] not in seen_ids:
                seen_ids.add(cand["sku_id"])
                winners_ordered.append(cand)
            if len(winners_ordered) >= 3:
                break

        for cand in winners_ordered:
            roles: list[str] = []
            reasons: list[str] = []
            sid = cand["sku_id"]
            basis_tag = "excl. GST" if req_eff.budget_excludes_tax else "incl. GST"
            cmp_inr = _compared_cost_value(cand)
            if sid == best_overall["sku_id"]:
                roles.append("Best Overall Choice")
                reasons.append(f"Highest balanced score ({cand['weighted_score']}/100)")
            if sid == cheapest["sku_id"]:
                roles.append("Most Economical Feasible Choice")
                sav = cand["cost"].get("savings_vs_highest_inr") or 0
                reasons.append(
                    f"Lowest compliant cost at {format_inr(cmp_inr)} ({basis_tag}; {format_inr(cand['cost']['total_landed_cost_inr'])} incl. GST)"
                    + (f" — saves {format_inr(sav)} vs highest feasible option" if sav > 0 else "")
                )
            if sid == fastest["sku_id"] and sid != best_overall["sku_id"]:
                roles.append("Fastest Feasible Delivery")
                reasons.append(f"Earliest estimated delivery by {format_indian_date(cand['delivery']['estimated_delivery_date'])}")
            elif sid == fastest["sku_id"] and sid == most_reliable["sku_id"]:
                roles.append("Fastest Delivery & Highest Reliability")
                reasons.append(f"Fastest arrival ({format_indian_date(cand['delivery']['estimated_delivery_date'])}) + top {cand['on_time_delivery_pct']}% on-time history")
            if sid == most_reliable["sku_id"] and "Highest Reliability" not in " ".join(roles) and "Fastest Delivery & Highest Reliability" not in roles:
                if sid != best_overall["sku_id"]:
                    roles.append("Highest Delivery Reliability")
                    reasons.append(f"Strongest {cand['on_time_delivery_pct']}% on-time delivery & {cand['quality_acceptance_pct']}% QC acceptance")
            if best_alt and sid == best_alt["sku_id"] and "Best Overall Choice" not in roles:
                roles.append("Best Compatible Alternative")
                reasons.append("Compatible alternate specification meeting project intent")

            if not roles:
                roles.append("Qualified Feasible Option")
                reasons.append(f"Meets all mandatory constraints ({format_inr(cmp_inr)} {basis_tag})")

            if "Best Overall Choice" in roles and "Most Economical Feasible Choice" in roles:
                title = "Best Overall & Most Economical Choice"
                opt_type = "BEST_OVERALL"
            elif roles == ["Fastest Feasible Delivery"] and sid == most_reliable["sku_id"]:
                title = "Fastest Delivery & Highest Reliability"
                opt_type = "FASTEST_LOWEST_RISK"
            else:
                title = " & ".join(roles[:2])
                opt_type = "MOST_ECONOMICAL" if "Most Economical Feasible Choice" in roles else ("FASTEST_DELIVERY" if "Fastest Feasible Delivery" in roles else ("HIGHEST_RELIABILITY" if "Highest Delivery Reliability" in roles else "BEST_OVERALL"))

            options.append({
                "option_type": opt_type,
                "won_categories": roles,
                "title": title,
                "rationale": f"{'; '.join(reasons)} · {cand['spec_match']['classification_label']} ({cand['on_time_delivery_pct']}% on-time).",
                "candidate": cand,
            })

    if not evaluated:
        outcome_status = "NO_CATALOG_MATCH"
    elif feasible_sorted:
        outcome_status = "FEASIBLE_FOUND"
    elif unverified_sorted:
        outcome_status = "UNVERIFIED_ONLY"
    else:
        outcome_status = "ALL_EXCLUDED"

    remediation_suggestions: list[str] = []
    if not feasible_sorted:
        if outcome_status == "NO_CATALOG_MATCH":
            remediation_suggestions.append(
                f"Zero catalog SKUs matched '{req_eff.product_name or req_eff.category}'. Verify product category/material ID or onboard supplier catalog records before sourcing."
            )
        elif unverified_sorted:
            remediation_suggestions.append(
                f"{len(unverified_sorted)} candidate(s) have unverified mandatory specifications ({', '.join(unverified_sorted[0]['unverified_mandatory_specs'][:3])}); obtain supplier datasheet confirmation before recommending."
            )
        if rejected_sorted:
            has_budget_fail = any(c["cost"]["within_budget"] is False for c in rejected_sorted)
            has_deadline_fail = any(c["delivery"]["meets_deadline"] is False for c in rejected_sorted)
            has_stock_partial = any(c["delivery"]["partial_delivery_feasible"] for c in rejected_sorted)
            if has_budget_fail:
                cheapest_spec_ok = min(
                    (c for c in rejected_sorted if c["spec_match"]["classification"] != "INCOMPATIBLE"),
                    key=_compared_cost_value,
                    default=None,
                )
                if cheapest_spec_ok:
                    gap = abs(cheapest_spec_ok["cost"]["budget_delta_inr"] or 0)
                    remediation_suggestions.append(
                        f"Request negotiated discount or budget increase of **{format_inr(gap)}** for **{cheapest_spec_ok['vendor_name']}**."
                    )
            if has_deadline_fail:
                remediation_suggestions.append("Request expedited freight quotation, split immediate stock + backorder tranche, or extend the target delivery deadline.")
            if has_stock_partial:
                remediation_suggestions.append("Authorize partial shipment of immediately available free stock while factory replenishes the balance.")
            remediation_suggestions.append("Issue a live multi-vendor RFQ to solicit binding pricing and technical compliance sheets.")

    return {
        "sourcing_result_id": f"SRC-{uuid.uuid4().hex[:8].upper()}",
        "as_of_date": as_of_date,
        "requirement": req_eff.model_dump(),
        "outcome_status": outcome_status,
        "clarification_required": False,
        "total_catalog_skus_evaluated": len(evaluated),
        "vendors_evaluated_count": len({e["vendor_id"] for e in evaluated}),
        "feasible_count": len(feasible_sorted),
        "unverified_count": len(unverified_sorted),
        "excluded_count": len(rejected_sorted),
        "no_feasible_vendor": len(feasible_sorted) == 0,
        "weights_used": eff_weights,
        "options": options,
        "recommended": feasible_sorted[0] if feasible_sorted else None,
        "feasible_candidates": feasible_sorted,
        "unverified_candidates": unverified_sorted,
        "excluded_candidates": rejected_sorted,
        "remediation_suggestions": remediation_suggestions,
    }


def format_sourcing_markdown(eval_res: dict[str, Any]) -> str:
    """Format clear procurement sourcing evaluation across feasible, pending-verification, and excluded groups."""
    req = eval_res["requirement"]
    qty = req.get("quantity")
    qty_txt = f"{qty} {req.get('unit') or 'unit'}(s)" if qty else "Unspecified quantity"
    excl_gst = bool(req.get("budget_excludes_tax"))
    bud_txt = (
        f"{format_inr(req['max_budget_inr'])} ({'excl. GST' if excl_gst else 'incl. GST'})"
        if req.get("max_budget_inr")
        else "Not capped"
    )
    dl_txt = format_indian_date(req["required_delivery_date"]) if req.get("required_delivery_date") else "Flexible"
    specs_bits = [f"{k}={v}" for k, v in (req.get("specs") or {}).items()]
    certs_txt = ", ".join(req.get("required_certifications") or [])
    outcome = eval_res.get("outcome_status") or ("FEASIBLE_FOUND" if eval_res.get("options") else "ALL_EXCLUDED")

    lines = [
        f"### Procurement Sourcing Analysis: {req.get('product_name') or req.get('category') or 'Requested Material'}",
        f"- **Requirements:** {qty_txt} · Equipment Type: `{req.get('equipment_type') or 'Unspecified'}` · Specs: `{', '.join(specs_bits) or 'None parsed'}`"
        + (f" · Compliance: `{certs_txt}`" if certs_txt else "")
        + f" · Budget Cap: **{bud_txt}** · Target Delivery: **{dl_txt}**",
        f"- **Evaluated:** {eval_res['total_catalog_skus_evaluated']} SKU(s) across {eval_res['vendors_evaluated_count']} vendor(s) "
        f"(**{eval_res['feasible_count']} fully feasible**, **{eval_res.get('unverified_count', 0)} pending verification**, **{len(eval_res.get('excluded_candidates') or [])} excluded**).",
    ]

    if outcome == "INSUFFICIENT_CONTEXT":
        lines.append("\n**Insufficient Material / Quantity Context — Clarification Required:**")
        for rem in eval_res.get("remediation_suggestions") or []:
            lines.append(f"- {rem}")
        return "\n".join(lines)

    if outcome == "NO_CATALOG_MATCH":
        lines.append("\n**No Matching Catalog Records Retrieved (`0` SKUs evaluated):**")
        for rem in eval_res.get("remediation_suggestions") or []:
            lines.append(f"- {rem}")
        return "\n".join(lines)

    if eval_res["options"]:
        lines.append("\n**Fully Feasible Vendors (Verified Compliance & Commercial Fit):**")
        for opt in eval_res["options"]:
            c = opt["candidate"]
            c_cost = c["cost"]
            rem_b = (
                f" · Remaining Budget: **{format_inr(c_cost['remaining_budget_inr'])}**"
                if c_cost.get("remaining_budget_inr") is not None
                else ""
            )
            lines.append(
                f"- **{opt['title']} — {c['vendor_name']} (`{c['sku_id']}`)**: "
                f"Score **{c['weighted_score']}/100** · {c['spec_match']['classification_label']} · "
                f"Excl. GST: **{format_inr(c_cost['pre_tax_total_inr'])}** · Incl. GST Landed: **{format_inr(c_cost['total_landed_cost_inr'])}**{rem_b} · "
                f"Delivery: **{format_indian_date(c['delivery']['estimated_delivery_date'])}** (`{c['delivery']['delivery_confidence']}`) · "
                f"On-time: {c['on_time_delivery_pct']}%\n"
                f"  *Why:* {opt['rationale']}"
            )
    elif eval_res.get("unverified_candidates"):
        lines.append("\n**No Fully Verified Feasible Vendor — Technical/Commercial Confirmation Pending:**")
        for rem in eval_res.get("remediation_suggestions") or []:
            lines.append(f"- {rem}")
    else:
        lines.append("\n**All Retrieved Candidates Failed Mandatory Constraints:**")
        for rem in eval_res.get("remediation_suggestions") or []:
            lines.append(f"- {rem}")

    if eval_res.get("unverified_candidates"):
        lines.append("\n**Pending Technical / Commercial Verification (Not Yet Feasible):**")
        for uv in eval_res["unverified_candidates"][:5]:
            lines.append(
                f"- **{uv['vendor_name']} (`{uv['sku_id']}`)**: Unverified mandatory criteria: `{', '.join(uv.get('unverified_mandatory_specs') or ['Specs unverified'])}` · "
                f"Excl. GST: {format_inr(uv['cost']['pre_tax_total_inr'])} / Incl. GST: {format_inr(uv['cost']['total_landed_cost_inr'])}"
            )

    if eval_res["excluded_candidates"]:
        lines.append("\n**Excluded Vendors (Mandatory Gate Failures):**")
        for ex in eval_res["excluded_candidates"][:6]:
            lines.append(f"- **{ex['vendor_name']} (`{ex['sku_id']}` — {ex.get('product_name', '')[:45]})**: {'; '.join(ex['failed_constraints'])}")

    if eval_res["options"]:
        lines.append("\n**Suggested Next Action:** Compare the verified options above or explicitly ask to draft a confidential-budget-safe RFQ or PO preview.")
    return "\n".join(lines)
