"""Deterministic Multi-Specialist Conflict Resolver for Procurement & Vendor Quotations (1.2).

When multiple specialists return competing opinions on vendors:
  - Procurement/Bid ranks by lowest price
  - Spec Compliance evaluates technical conformance
  - Schedule/Delivery checks deadline & float compliance
Amber validates hard constraints across all candidates:
  - Rejects vendors failing technical compliance even if cheapest
  - Rejects vendors exceeding budget cap
  - Rejects vendors breaching hard delivery deadlines
  - Recommends the qualifying vendor with explicit citations & rationale, OR
    escalates cleanly if zero vendors satisfy every constraint simultaneously.
"""
from __future__ import annotations

from datetime import date
from typing import Any, Optional

from src.utils.formatting import format_inr


def resolve_vendor_quotes_conflict(
    quotes: list[dict[str, Any]],
    *,
    budget_limit_inr: Optional[int] = None,
    deadline_date: Optional[str] = None,
    max_delivery_days: Optional[int] = None,
) -> dict[str, Any]:
    """Evaluate active vendor quotations against technical, commercial, and schedule rules."""
    evaluations: list[dict[str, Any]] = []
    qualifying: list[dict[str, Any]] = []

    dl_date: Optional[date] = None
    if deadline_date:
        try:
            dl_date = date.fromisoformat(str(deadline_date)[:10])
        except ValueError:
            dl_date = None

    for q in quotes:
        vid = str(q.get("vendor_id") or "")
        vname = str(q.get("vendor_name") or vid)
        amt = int(q.get("quoted_amount_inr") or 0)
        ddays = q.get("delivery_days")
        pdate_str = q.get("proposed_delivery_date")
        spec_ok = q.get("spec_compliant", True)
        if spec_ok is None:
            spec_ok = True

        reject_reasons: list[str] = []
        if not bool(spec_ok):
            reject_reasons.append(
                f"Failed technical compliance ({q.get('specs_summary') or 'specification mismatch'})"
            )
        if budget_limit_inr is not None and amt > int(budget_limit_inr):
            reject_reasons.append(
                f"Exceeds budget cap of {format_inr(budget_limit_inr)} (quoted {format_inr(amt)})"
            )
        if max_delivery_days is not None and ddays is not None and int(ddays) > int(max_delivery_days):
            reject_reasons.append(
                f"Delivery lead time {ddays}d exceeds {max_delivery_days}d window"
            )
        if dl_date is not None and pdate_str:
            try:
                pdate = date.fromisoformat(str(pdate_str)[:10])
                if pdate > dl_date:
                    reject_reasons.append(f"Delivery date {pdate_str} misses {deadline_date} deadline")
            except ValueError:
                pass

        ev = {
            "quote_id": q.get("quote_id"),
            "vendor_id": vid,
            "vendor_name": vname,
            "quoted_amount_inr": amt,
            "delivery_days": ddays,
            "proposed_delivery_date": pdate_str,
            "spec_compliant": bool(spec_ok),
            "within_budget": (budget_limit_inr is None or amt <= int(budget_limit_inr)),
            "meets_deadline": len([r for r in reject_reasons if "Delivery" in r or "deadline" in r]) == 0,
            "qualified": len(reject_reasons) == 0,
            "rejection_reasons": reject_reasons,
            "price_change_pct": float(q.get("price_change_pct") or 0.0),
            "email_id": q.get("email_id"),
        }
        evaluations.append(ev)
        if ev["qualified"]:
            qualifying.append(ev)

    # Commercial #1 (lowest price overall) to highlight any commercial vs compliance/schedule conflict
    lowest_overall = min(evaluations, key=lambda x: x["quoted_amount_inr"]) if evaluations else None
    qualifying.sort(key=lambda x: (x["quoted_amount_inr"], x["delivery_days"] or 9999))
    winner = qualifying[0] if qualifying else None

    conflict_detected = bool(
        (lowest_overall and not lowest_overall["qualified"])
        or any(not e["qualified"] for e in evaluations)
    )
    parts: list[str] = []
    if winner:
        parts.append(
            f"{winner['vendor_name']} ({winner['vendor_id']}) is recommended at {format_inr(winner['quoted_amount_inr'])} "
            f"because it meets all technical specifications"
            + (f", stays within the {format_inr(budget_limit_inr)} budget" if budget_limit_inr else "")
            + (f", and delivers in {winner['delivery_days']} days" if winner.get("delivery_days") is not None else "")
            + "."
        )
    else:
        parts.append(
            "No submitted quotation satisfies every technical, budget, and delivery constraint simultaneously — human decision required."
        )

    for ev in evaluations:
        if winner and ev["vendor_id"] == winner["vendor_id"]:
            continue
        if ev["rejection_reasons"]:
            parts.append(f"{ev['vendor_name']} ({format_inr(ev['quoted_amount_inr'])}): {'; '.join(ev['rejection_reasons'])}.")

    return {
        "winner": winner,
        "lowest_commercial": lowest_overall,
        "conflict_detected": conflict_detected,
        "requires_human_override": winner is None,
        "evaluations": evaluations,
        "rationale": " ".join(parts),
    }
