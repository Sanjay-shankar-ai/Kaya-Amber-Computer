"""Total Landed Cost, Budget Matching, Stock/Capacity Verification & Delivery Date Estimation engine."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Optional

_DISCRETE_UOMS = {
    "unit", "set", "section", "panel", "assembly", "run", "cabinet",
    "lineup", "zone", "skid", "breaker", "transformer", "pc", "piece", "no",
}


def resolve_unit_conversion(
    quantity: int,
    requested_unit: Optional[str],
    catalog_unit: Optional[str],
) -> tuple[int, bool, Optional[str]]:
    """Verify unit compatibility between client UOM and catalog UOM, converting metric units safely."""
    rq = max(1, int(quantity))
    u_req = (requested_unit or "unit").strip().lower().rstrip("s")
    u_cat = (catalog_unit or "unit").strip().lower().rstrip("s")
    if u_req == "tonne":
        u_req = "tonne"
    if u_cat == "tonne":
        u_cat = "tonne"
    if u_req == u_cat:
        return rq, True, None
    if u_req in _DISCRETE_UOMS and u_cat in _DISCRETE_UOMS:
        return rq, True, None
    # Exact metric mass conversions
    if u_req == "tonne" and u_cat == "kg":
        return rq * 1000, True, f"Converted {rq} tonne(s) -> {rq * 1000} kg"
    if u_req == "kg" and u_cat == "tonne":
        if rq % 1000 == 0:
            return max(1, rq // 1000), True, f"Converted {rq} kg -> {rq // 1000} tonne(s)"
        return rq, False, f"Unit mismatch ({requested_unit} vs catalog pricing unit {catalog_unit})"
    # Exact length conversions
    if u_req == "cm" and u_cat == "m":
        return max(1, int(round(rq / 100.0))), (rq % 100 == 0), f"Length unit comparison ({requested_unit} vs {catalog_unit})"
    if u_req == "m" and u_cat == "cm":
        return rq * 100, True, f"Converted {rq} m -> {rq * 100} cm"
    return rq, False, f"Unit mismatch: requested '{requested_unit}' vs catalog '{catalog_unit}'"


def _parse_dt(val: Optional[str], fallback: date) -> date:
    if not val:
        return fallback
    try:
        return date.fromisoformat(str(val)[:10])
    except ValueError:
        return fallback


def compute_discount_pct(quantity: int, tiers: list[dict[str, Any]]) -> float:
    best = 0.0
    for t in tiers or []:
        try:
            mq = int(t.get("min_qty") or 0)
            dp = float(t.get("discount_pct") or 0.0)
            if quantity >= mq and dp > best:
                best = dp
        except (TypeError, ValueError):
            continue
    return best


def evaluate_landed_cost(
    sku: dict[str, Any],
    quantity: int,
    *,
    max_budget_inr: Optional[int] = None,
    budget_excludes_tax: bool = False,
    include_expedite: bool = False,
    active_quote: Optional[dict[str, Any]] = None,
    as_of_date: str = "2026-08-10",
) -> dict[str, Any]:
    """Calculate total landed cost including discounts, tax, freight, installation, and expedite fees."""
    asof_dt = _parse_dt(as_of_date, date(2026, 8, 10))
    if active_quote and str(active_quote.get("status") or "").upper() != "REJECTED":
        unit_price = int(active_quote["unit_price_inr"])
        disc_pct = float(active_quote.get("discount_pct") or 0.0)
        tax_pct = float(active_quote.get("tax_rate_pct") or sku.get("tax_rate_pct") or 18.0)
        freight = int(active_quote.get("transportation_charge_inr") or 0)
        install = int(active_quote.get("installation_charge_inr") or 0)
        valid_until = str(active_quote.get("valid_until") or sku.get("quotation_valid_until") or "")
        is_expired = bool(valid_until and _parse_dt(valid_until, asof_dt) < asof_dt)
        price_certainty = "EXPIRED_QUOTATION" if is_expired else "CONFIRMED_QUOTATION"
    else:
        unit_price = int(sku.get("unit_price_inr") or 0)
        disc_pct = compute_discount_pct(quantity, sku.get("discount_tiers") or [])
        tax_pct = float(sku.get("tax_rate_pct") or 18.0)
        freight = int(sku.get("transportation_charge_inr") or 0)
        install = int(sku.get("installation_charge_inr") or 0)
        valid_until = str(sku.get("quotation_valid_until") or "")
        is_expired = bool(valid_until and _parse_dt(valid_until, asof_dt) < asof_dt)
        price_certainty = "EXPIRED_QUOTATION" if is_expired else "ESTIMATED_CATALOG"

    gross_subtotal = int(quantity) * unit_price
    discounted_subtotal = int(round(gross_subtotal * (1.0 - disc_pct / 100.0)))
    tax_inr = int(round(discounted_subtotal * (tax_pct / 100.0)))
    exp_fee = int(sku.get("expedited_surcharge_inr") or 0) if (include_expedite and sku.get("expedited_available")) else 0
    pre_tax_total = discounted_subtotal + freight + install + exp_fee
    total_landed = pre_tax_total + tax_inr

    within_budget: Optional[bool] = None
    remaining_budget: Optional[int] = None
    budget_util_pct: Optional[float] = None
    budget_delta: Optional[int] = None
    compared_cost = pre_tax_total if budget_excludes_tax else total_landed
    budget_basis = "EXCLUDING_GST" if budget_excludes_tax else "INCLUDING_GST"
    if max_budget_inr is not None and max_budget_inr > 0:
        within_budget = compared_cost <= int(max_budget_inr)
        remaining_budget = int(max_budget_inr) - compared_cost
        budget_util_pct = round((compared_cost / int(max_budget_inr)) * 100.0, 1)
        budget_delta = compared_cost - int(max_budget_inr)

    return {
        "quantity": int(quantity),
        "unit_price_inr": unit_price,
        "gross_subtotal_inr": gross_subtotal,
        "discount_pct": disc_pct,
        "discounted_subtotal_inr": discounted_subtotal,
        "tax_rate_pct": tax_pct,
        "tax_inr": tax_inr,
        "transportation_charge_inr": freight,
        "installation_charge_inr": install,
        "expedited_surcharge_inr": exp_fee,
        "pre_tax_total_inr": pre_tax_total,
        "total_landed_cost_inr": total_landed,
        "budget_excludes_tax": budget_excludes_tax,
        "budget_basis": budget_basis,
        "budget_compared_cost_inr": compared_cost,
        "within_budget": within_budget,
        "remaining_budget_inr": remaining_budget,
        "budget_utilization_pct": budget_util_pct,
        "budget_delta_inr": budget_delta,
        "price_certainty": price_certainty,
        "quotation_valid_until": valid_until,
        "quotation_expired": is_expired,
    }


def evaluate_delivery_and_stock(
    sku: dict[str, Any],
    quantity: int,
    *,
    required_delivery_date: Optional[str] = None,
    allow_partial: bool = True,
    use_expedite: bool = False,
    active_quote: Optional[dict[str, Any]] = None,
    as_of_date: str = "2026-08-10",
    requested_unit: Optional[str] = None,
    catalog_unit: Optional[str] = None,
) -> dict[str, Any]:
    """Evaluate stock sufficiency, MOQ, max capacity, unit compatibility, and delivery estimates."""
    asof_dt = _parse_dt(as_of_date, date(2026, 8, 10))
    eff_qty, unit_ok, unit_note = resolve_unit_conversion(quantity, requested_unit, catalog_unit)
    avail = int(sku.get("available_stock") or 0)
    reserved = int(sku.get("reserved_stock") or 0)
    net_stock = max(0, avail - reserved)
    moq = max(1, int(sku.get("moq") or 1))
    max_cap = max(avail, int(sku.get("max_supply_capacity") or avail))

    moq_ok = eff_qty >= moq
    cap_ok = eff_qty <= max_cap
    full_stock_ok = net_stock >= eff_qty
    partial_allowed = bool(sku.get("partial_delivery_allowed", 1))
    partial_feasible = bool(allow_partial and partial_allowed and net_stock > 0 and net_stock < eff_qty and cap_ok)

    # Lead time: if stock covers quantity -> transit/order processing; else add production lead time
    base_lead = int((active_quote or {}).get("lead_time_days") or sku.get("lead_time_days") or 14)
    if full_stock_ok:
        eff_lead = max(3, min(base_lead, 7))
    else:
        eff_lead = base_lead + 7

    std_date_dt = asof_dt + timedelta(days=eff_lead)
    exp_avail = bool(sku.get("expedited_available"))
    exp_lead = int(sku.get("expedited_lead_time_days") or max(2, eff_lead - 4))
    exp_date_dt = (asof_dt + timedelta(days=exp_lead)) if exp_avail else None
    exp_date = exp_date_dt.isoformat() if exp_date_dt else None

    # Only treat delivery as supplier-confirmed when backed by an actual supplier quotation record
    past_quote_date = False
    is_supplier_confirmed = False
    delivery_source = "Estimated delivery date (calculated from catalog stock & lead time — supplier confirmation required)"
    if active_quote and active_quote.get("promised_delivery_date") and str(active_quote.get("status") or "").upper() != "REJECTED":
        q_dt = _parse_dt(str(active_quote["promised_delivery_date"]), std_date_dt)
        if q_dt < asof_dt:
            past_quote_date = True
            delivery_source = "Expired/past promised delivery date (requires supplier reconfirmation)"
            chosen_date_dt = q_dt
        else:
            is_supplier_confirmed = True
            chosen_date_dt = q_dt
            delivery_source = "Supplier-confirmed commitment (active quotation)"
        chosen_date = chosen_date_dt.isoformat()
    else:
        raw_est = sku.get("estimated_delivery_date")
        if raw_est and not full_stock_ok:
            raw_dt = _parse_dt(str(raw_est), std_date_dt)
            chosen_date_dt = std_date_dt if (use_expedite and exp_avail) else max(raw_dt, std_date_dt)
        else:
            chosen_date_dt = exp_date_dt if (use_expedite and exp_avail and exp_date_dt) else std_date_dt
        if use_expedite and exp_avail and exp_date_dt:
            chosen_date_dt = exp_date_dt
        chosen_date = chosen_date_dt.isoformat()

    meets_deadline: Optional[bool] = None
    meets_with_expedite = False
    if required_delivery_date:
        req_dt = _parse_dt(required_delivery_date, asof_dt + timedelta(days=30))
        meets_deadline = (not past_quote_date) and (date.fromisoformat(chosen_date) <= req_dt)
        if not meets_deadline and exp_avail and exp_date:
            meets_with_expedite = date.fromisoformat(exp_date) <= req_dt

    return {
        "effective_quantity": eff_qty,
        "unit_compatible": unit_ok,
        "unit_note": unit_note,
        "available_stock": avail,
        "reserved_stock": reserved,
        "net_free_stock": net_stock,
        "moq": moq,
        "moq_met": moq_ok,
        "max_supply_capacity": max_cap,
        "capacity_met": cap_ok,
        "full_stock_available": full_stock_ok,
        "partial_delivery_feasible": partial_feasible,
        "immediate_partial_qty": net_stock if partial_feasible else (eff_qty if full_stock_ok else 0),
        "remaining_backorder_qty": max(0, eff_qty - net_stock) if partial_feasible else 0,
        "standard_lead_time_days": eff_lead,
        "estimated_delivery_date": chosen_date,
        "supplier_confirmed": is_supplier_confirmed,
        "delivery_date_source": delivery_source,
        "past_delivery_date_rejected": past_quote_date,
        "expedited_available": exp_avail,
        "expedited_lead_time_days": exp_lead if exp_avail else None,
        "expedited_delivery_date": exp_date,
        "meets_deadline": meets_deadline,
        "meets_deadline_with_expedite": meets_with_expedite,
        "delivery_confidence": (
            "PAST_COMMITMENT_INVALID"
            if past_quote_date
            else ("CONFIRMED_COMMITMENT" if is_supplier_confirmed else "ESTIMATED_SCHEDULE")
        ),
    }
