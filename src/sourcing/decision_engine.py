"""Multi-Criteria Vendor Evaluation & 3 Meaningful Purchasing Options engine.

Mandatory Constraints ALWAYS gate eligibility before weighted ranking:
  - Spec compatibility (INCOMPATIBLE rejected)
  - MOQ & supply capacity (or feasible partial delivery when allowed)
  - Mandatory budget cap (`max_budget_inr`)
  - Required delivery deadline (`required_delivery_date`, considering expedite when budget permits)
  - Valid / non-expired quotation or active catalog price
Produces distinct Option 1 (Best Overall), Option 2 (Most Economical), Option 3 (Fastest/Lowest-Risk),
never inventing duplicate options or unverified vendors.
"""
from __future__ import annotations

import json
import uuid
from typing import Any, Optional

from src.sourcing.cost_and_delivery import evaluate_delivery_and_stock, evaluate_landed_cost
from src.sourcing.requirement_parser import PurchaseRequirement
from src.sourcing.spec_matcher import match_sku_specifications
from src.utils.formatting import format_indian_date, format_inr

DEFAULT_SOURCING_WEIGHTS: dict[str, float] = {
    "delivery_reliability": 0.25,
    "total_cost": 0.25,
    "product_quality": 0.20,
    "delivery_speed": 0.20,
    "warranty_and_support": 0.10,
}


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
    qty = max(1, int(req.quantity or 1))
    eff_weights = dict(DEFAULT_SOURCING_WEIGHTS)
    if req.urgency in ("HIGH", "URGENT"):
        eff_weights.update({"delivery_speed": 0.35, "delivery_reliability": 0.25, "total_cost": 0.15, "product_quality": 0.15, "warranty_and_support": 0.10})
    if weights:
        eff_weights.update(weights)

    # Fetch candidate SKUs matching category/material (never evaluate unrelated cross-category catalog items together)
    if req.category or req.material_id:
        skus = eco_store.list_catalog(
            category=req.category,
            material_id=req.material_id,
        )
        if not skus and req.product_name:
            skus = eco_store.list_catalog(query=req.product_name)
    elif req.product_name and len(req.specs or {}) > 0:
        skus = eco_store.list_catalog(query=req.product_name)
    else:
        skus = []

    # Also gather active RFQ quotations if rfq_id or material quotes exist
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
    if req.material_id:
        mats = eco_store.list_materials()
        target_m = next((m for m in mats if m["material_id"] == req.material_id), None)
        if target_m:
            substitute_mids = set(target_m.get("approved_substitutes") or [])
            if req.allow_alternatives and substitute_mids:
                for smid in substitute_mids:
                    skus.extend(eco_store.list_catalog(material_id=smid))

    evaluated: list[dict[str, Any]] = []
    for sku in skus:
        is_sub = sku["material_id"] in substitute_mids
        spec_res = match_sku_specifications(req, sku, is_substitute_material=is_sub)
        aq = quotes_by_sku.get(sku["sku_id"])

        cost_std = evaluate_landed_cost(
            sku, qty, max_budget_inr=req.max_budget_inr, include_expedite=False, active_quote=aq, as_of_date=as_of_date,
        )
        del_std = evaluate_delivery_and_stock(
            sku, qty, required_delivery_date=req.required_delivery_date, allow_partial=req.allow_partial_delivery, use_expedite=False, active_quote=aq, as_of_date=as_of_date,
        )

        # Auto-check expedited delivery path if standard delivery misses deadline
        used_expedite = False
        cost_eff, del_eff = cost_std, del_std
        if (
            req.required_delivery_date
            and del_std["meets_deadline"] is False
            and del_std["meets_deadline_with_expedite"]
        ):
            cost_exp = evaluate_landed_cost(
                sku, qty, max_budget_inr=req.max_budget_inr, include_expedite=True, active_quote=aq, as_of_date=as_of_date,
            )
            del_exp = evaluate_delivery_and_stock(
                sku, qty, required_delivery_date=req.required_delivery_date, allow_partial=req.allow_partial_delivery, use_expedite=True, active_quote=aq, as_of_date=as_of_date,
            )
            used_expedite = True
            cost_eff, del_eff = cost_exp, del_exp

        failed_gates: list[str] = []
        if spec_res.classification == "INCOMPATIBLE":
            failed_gates.extend(spec_res.failed_mandatory_specs)
        if spec_res.classification == "ALTERNATIVE_PRODUCT" and not req.allow_alternatives:
            failed_gates.append("Alternative product rejected because client disabled alternatives")
        if cost_eff["quotation_expired"]:
            failed_gates.append(f"Quotation/pricing expired on {format_indian_date(cost_eff['quotation_valid_until'])}")
        if req.strict_budget and cost_eff["within_budget"] is False:
            failed_gates.append(
                f"Over budget by {format_inr(abs(cost_eff['budget_delta_inr'] or 0))} (landed {format_inr(cost_eff['total_landed_cost_inr'])} > {format_inr(req.max_budget_inr)})"
            )
        if not del_eff["moq_met"]:
            failed_gates.append(f"Order qty {qty} below vendor MOQ {del_eff['moq']}")
        if not del_eff["capacity_met"]:
            failed_gates.append(f"Order qty {qty} exceeds max supply capacity ({del_eff['max_supply_capacity']})")
        if req.required_delivery_date and del_eff["meets_deadline"] is False:
            failed_gates.append(
                f"Estimated delivery {format_indian_date(del_eff['estimated_delivery_date'])} misses deadline {format_indian_date(req.required_delivery_date)}"
            )
        if del_eff.get("past_delivery_date_rejected"):
            failed_gates.append(
                f"Promised delivery date {format_indian_date(del_eff['estimated_delivery_date'])} is already in the past ({format_indian_date(as_of_date)})"
            )
        if not del_eff["full_stock_available"] and not req.allow_partial_delivery and req.urgency == "URGENT":
            failed_gates.append(
                f"Insufficient immediate stock ({del_eff['net_free_stock']} free < {qty} needed) and partial delivery disabled"
            )
        if req.min_warranty_months and int(sku.get("warranty_months") or 0) < req.min_warranty_months:
            failed_gates.append(f"Warranty {sku.get('warranty_months')}m < required {req.min_warranty_months}m")

        evaluated.append({
            "sku_id": sku["sku_id"],
            "vendor_id": sku["vendor_id"],
            "vendor_name": sku.get("vendor_name") or sku["vendor_id"],
            "material_id": sku["material_id"],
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
            "mandatory_passed": len(failed_gates) == 0,
            "failed_constraints": failed_gates,
            "weighted_score": 0.0,
        })

    # Normalize & compute weighted score strictly across evaluated candidates
    feasible = [e for e in evaluated if e["mandatory_passed"]]
    score_pool = feasible if feasible else evaluated
    costs = [e["cost"]["total_landed_cost_inr"] for e in score_pool]
    leads = [
        int(e["delivery"]["expedited_lead_time_days"] or e["delivery"]["standard_lead_time_days"])
        if e["used_expedite"]
        else int(e["delivery"]["standard_lead_time_days"])
        for e in score_pool
    ]
    min_c, max_c = (min(costs), max(costs)) if costs else (1, 1)
    min_l, max_l = (min(leads), max(leads)) if leads else (1, 1)

    for e in evaluated:
        c_val = e["cost"]["total_landed_cost_inr"]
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

    # Sort: Feasible Exact/Compatible first -> Highest Weighted Score -> Lowest Landed Cost
    feasible_sorted = sorted(
        feasible,
        key=lambda x: (
            0 if x["spec_match"]["classification"] == "EXACT_MATCH" else (1 if x["spec_match"]["classification"] == "COMPATIBLE_MATCH" else 2),
            -x["weighted_score"],
            x["cost"]["total_landed_cost_inr"],
        ),
    )
    rejected_sorted = sorted(
        [e for e in evaluated if not e["mandatory_passed"]],
        key=lambda x: (len(x["failed_constraints"]), -x["weighted_score"]),
    )

    if feasible_sorted:
        max_feas_cost = max(x["cost"]["total_landed_cost_inr"] for x in feasible_sorted)
        for x in feasible_sorted:
            x["cost"]["savings_vs_highest_inr"] = max_feas_cost - x["cost"]["total_landed_cost_inr"]

    # Identify true global winners across ALL feasible options & consolidate labels per SKU/vendor cleanly
    options: list[dict[str, Any]] = []
    if feasible_sorted:
        best_overall = feasible_sorted[0]
        cheapest = min(feasible_sorted, key=lambda x: (x["cost"]["total_landed_cost_inr"], -x["weighted_score"]))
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
            if sid == best_overall["sku_id"]:
                roles.append("Best Overall Choice")
                reasons.append(f"Highest balanced score ({cand['weighted_score']}/100)")
            if sid == cheapest["sku_id"]:
                roles.append("Most Economical Feasible Choice")
                sav = cand["cost"].get("savings_vs_highest_inr") or 0
                reasons.append(
                    f"Lowest compliant landed cost at {format_inr(cand['cost']['total_landed_cost_inr'])}"
                    + (f" (saves {format_inr(sav)} vs highest feasible option)" if sav > 0 else "")
                )
            if sid == fastest["sku_id"] and sid != best_overall["sku_id"]:
                roles.append("Fastest Feasible Delivery")
                reasons.append(f"Earliest delivery by {format_indian_date(cand['delivery']['estimated_delivery_date'])}")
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
                reasons.append(f"Meets all mandatory constraints ({format_inr(cand['cost']['total_landed_cost_inr'])})")

            # Consolidate cleanly when one vendor wins multiple categories!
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

    remediation_suggestions: list[str] = []
    if not feasible_sorted and rejected_sorted:
        has_budget_fail = any(c["cost"]["within_budget"] is False for c in rejected_sorted)
        has_deadline_fail = any(c["delivery"]["meets_deadline"] is False for c in rejected_sorted)
        has_stock_partial = any(c["delivery"]["partial_delivery_feasible"] for c in rejected_sorted)
        if has_budget_fail:
            cheapest_spec_ok = min(
                (c for c in rejected_sorted if c["spec_match"]["classification"] != "INCOMPATIBLE"),
                key=lambda x: x["cost"]["total_landed_cost_inr"],
                default=None,
            )
            if cheapest_spec_ok:
                gap = abs(cheapest_spec_ok["cost"]["budget_delta_inr"] or 0)
                remediation_suggestions.append(
                    f"Request negotiated discount or budget increase of **{format_inr(gap)}** for **{cheapest_spec_ok['vendor_name']}** (landed {format_inr(cheapest_spec_ok['cost']['total_landed_cost_inr'])})."
                )
        if has_deadline_fail:
            remediation_suggestions.append("Request expedited air/dedicated freight quotation, split into immediate partial stock + backorder tranche, or extend the target delivery deadline.")
        if has_stock_partial:
            remediation_suggestions.append("Authorize partial shipment of immediately available free stock while factory replenishes the balance.")
        remediation_suggestions.append("Issue a live multi-vendor RFQ to solicit binding bulk pricing or approve compatible substitute specifications.")

    return {
        "sourcing_result_id": f"SRC-{uuid.uuid4().hex[:8].upper()}",
        "as_of_date": as_of_date,
        "requirement": req.model_dump(),
        "total_catalog_skus_evaluated": len(evaluated),
        "vendors_evaluated_count": len({e["vendor_id"] for e in evaluated}),
        "feasible_count": len(feasible_sorted),
        "no_feasible_vendor": len(feasible_sorted) == 0,
        "weights_used": eff_weights,
        "options": options,
        "recommended": feasible_sorted[0] if feasible_sorted else None,
        "feasible_candidates": feasible_sorted,
        "excluded_candidates": rejected_sorted,
        "remediation_suggestions": remediation_suggestions,
    }


def format_sourcing_markdown(eval_res: dict[str, Any]) -> str:
    """Format intelligent procurement manager analysis clearly from verified evaluation results."""
    req = eval_res["requirement"]
    qty = req.get("quantity") or 1
    unit = req.get("unit") or "unit"
    bud_txt = format_inr(req["max_budget_inr"]) if req.get("max_budget_inr") else "Not capped"
    dl_txt = format_indian_date(req["required_delivery_date"]) if req.get("required_delivery_date") else "Flexible"
    specs_bits = [f"{k}={v}" for k, v in (req.get("specs") or {}).items()]

    lines = [
        f"### Procurement Sourcing Analysis: {req.get('product_name') or req.get('category') or 'Requested Material'}",
        f"- **Requirements:** {qty} {unit}(s) · Specs: `{', '.join(specs_bits) or 'Standard'}` · Budget Cap: **{bud_txt}** · Target Delivery: **{dl_txt}**",
        f"- **Evaluated:** {eval_res['total_catalog_skus_evaluated']} SKU(s) across {eval_res['vendors_evaluated_count']} vendor(s) (**{eval_res['feasible_count']} feasible**, {len(eval_res['excluded_candidates'])} excluded).",
    ]

    if eval_res["options"]:
        lines.append("\n**Recommended Purchasing Options:**")
        for opt in eval_res["options"]:
            c = opt["candidate"]
            unv = c["spec_match"].get("unverified_specs") or []
            unv_note = f" · *Unverified specs: {', '.join(unv)}*" if unv else ""
            part_note = (
                f" · *Partial stock: {c['delivery']['immediate_partial_qty']} immediate / {c['delivery']['remaining_backorder_qty']} backorder*"
                if c["delivery"]["partial_delivery_feasible"]
                else ""
            )
            rem_b = (
                f" · Remaining Budget: **{format_inr(c['cost']['remaining_budget_inr'])}**"
                if c["cost"].get("remaining_budget_inr") is not None
                else ""
            )
            lines.append(
                f"- **{opt['title']} — {c['vendor_name']} (`{c['sku_id']}`)**: "
                f"Score **{c['weighted_score']}/100** · {c['spec_match']['classification_label']} · "
                f"Landed Cost: **{format_inr(c['cost']['total_landed_cost_inr'])}** (`{c['cost']['price_certainty']}`){rem_b} · "
                f"Delivery: **{format_indian_date(c['delivery']['estimated_delivery_date'])}** (`{c['delivery']['delivery_date_source']}`) · "
                f"On-time: {c['on_time_delivery_pct']}% · Warranty: {c['warranty_months']}m{unv_note}{part_note}\n"
                f"  *Why:* {opt['rationale']}"
            )
    else:
        lines.append("\n**No Vendor Satisfies All Mandatory Constraints:**")
        for rem in eval_res["remediation_suggestions"]:
            lines.append(f"- {rem}")

    if eval_res["excluded_candidates"]:
        lines.append("\n**Excluded Vendors (Mandatory Gate Failures):**")
        for ex in eval_res["excluded_candidates"][:5]:
            lines.append(f"- **{ex['vendor_name']} (`{ex['sku_id']}`)**: {'; '.join(ex['failed_constraints'])}")

    lines.append("\n**Suggested Next Action:** Review the options above — ask me to **compare specific vendors**, **adjust budget/deadline**, **draft a formal RFQ**, or **stage a Purchase Order** for your approval.")
    return "\n".join(lines)
