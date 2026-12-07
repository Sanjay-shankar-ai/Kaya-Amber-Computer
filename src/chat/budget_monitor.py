"""Persistent Vendor Budget Tracker & Budget-Increase Return Reminder Engine.

Tracks:
  1. Proposed/target budgets sent to vendors (via uploaded document, outgoing email, or chat).
  2. Vendor replies/documents reporting that the budget or price will be increased.
Persists every alert in SQLite (`vendor_budget_alerts`) so whenever the user is unavailable
or away and returns later (across reloads, new tabs, or restarts), Amber proactively reminds
them until acknowledged.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Optional

from src.chat.document_memory import _extract_price_inr
from src.storage.db import StateStore
from src.utils.formatting import format_inr

_PRICE_SPAN_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*[\d,]+(?:\.\d+)?\s*(?:cr(?:ore)?s?|lakh?s?|lac|k|thousand)?|"
    r"\b[\d,]+(?:\.\d+)?\s*(?:cr(?:ore)?s?|lakh?s?|lac)\b",
    re.IGNORECASE,
)

_SENT_BUDGET_RE = re.compile(
    r"(?:sent|proposed|allocated|target|approved|our|initial)\s+(?:budget|quote|cap|price|offer)\b|"
    r"\bbudget\s+(?:sent|shared|proposed|fixed|set)\b",
    re.IGNORECASE,
)

_INCREASE_RE = re.compile(
    r"\b(increase|increased|increasing|will\s+increase|hike|revised\s+(?:up|budget|price|quote)|"
    r"escalation|cost\s+overrun|additional\s+cost|extra\s+cost|raised|higher\s+budget|exceed|"
    r"revise\s+budget|upward\s+revision)\b",
    re.IGNORECASE,
)


def _find_all_prices_with_context(text: str) -> list[tuple[int, str]]:
    """Return list of (inr_int, surrounding_clause_lower) in order of appearance."""
    out: list[tuple[int, str]] = []
    for m in _PRICE_SPAN_RE.finditer(text):
        val = _extract_price_inr(m.group(0))
        if val is None or val < 1000:
            continue
        start = max(0, m.start() - 65)
        end = min(len(text), m.end() + 45)
        ctx = text[start:end].lower()
        out.append((val, ctx))
    return out


def _infer_vendor_from_text(
    text: str,
    known_vendors: list[dict[str, Any]],
    mem_contacts: list[dict[str, Any]],
    prior_alerts: list[dict[str, Any]],
) -> tuple[Optional[str], Optional[str]]:
    low = text.lower()
    for kv in known_vendors:
        vname = str(kv.get("vendor_name") or "")
        vid = str(kv.get("vendor_id") or "")
        if vname and vname.lower() in low:
            return vname, vid or None
        if vid and vid.lower() in low:
            return vname, vid
    for mc in mem_contacts:
        vname = str(mc.get("vendor_name") or "")
        if vname and vname.lower() in low:
            return vname, mc.get("vendor_id") or mc.get("contact_id")
    m = re.search(
        r"(?:vendor|supplier|company|from|to)\s*[:\-]?\s*([A-Z][A-Za-z0-9&\s.-]{2,48}?)(?:\s+(?:says|replied|increased|will|quoted|for|on|\||,|\n|$))",
        text,
    )
    if m:
        cand = m.group(1).strip(" .,-:|")
        if cand and cand.lower() not in ("the", "a", "our", "budget", "project"):
            return cand, None
    # Fall back to the most recent vendor whose budget was tracked
    if prior_alerts:
        return str(prior_alerts[0]["vendor_name"]), prior_alerts[0].get("vendor_id")
    if mem_contacts:
        return str(mem_contacts[0]["vendor_name"]), mem_contacts[0].get("vendor_id")
    return None, None


def detect_and_record_budget_event(
    *,
    store: StateStore,
    session_id: str,
    text: str,
    known_vendors: list[dict[str, Any]],
    source_channel: str,
    source_ref: str,
    explicit_vendor_name: Optional[str] = None,
    explicit_vendor_id: Optional[str] = None,
    explicit_product: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """Inspect uploaded text, outgoing email, or message for sent budgets or vendor budget increases."""
    if not text or not text.strip():
        return None
    low = text.lower()
    if source_channel == "chat" and (
        "?" in low
        or re.match(
            r"^\s*(?:compare|find|list|show|which|what|who|when|did|do\s+i|is\s+there|any)\b",
            low,
        )
    ):
        return None
    has_budget_kw = any(k in low for k in ("budget", "quote", "price", "cost", "amount", "cap"))
    has_increase_kw = bool(_INCREASE_RE.search(text))
    has_sent_kw = bool(_SENT_BUDGET_RE.search(text))
    if not (has_budget_kw and (has_increase_kw or has_sent_kw)):
        return None

    mem_contacts = store.list_vendor_contacts_memory(session_id)
    prior_alerts = store.list_vendor_budget_alerts(session_id)
    vname, vid = explicit_vendor_name, explicit_vendor_id
    if not vname:
        vname, vid = _infer_vendor_from_text(text, known_vendors, mem_contacts, prior_alerts)
    if not vname:
        vname = "Vendor"

    prices = _find_all_prices_with_context(text)
    if not prices and not has_increase_kw:
        return None

    sent_inr: Optional[int] = None
    revised_inr: Optional[int] = None
    explicit_inc_inr: Optional[int] = None

    for val, ctx in prices:
        if re.search(r"\b(by|increase\s+of|additional|extra|\+)\b", ctx) and "to " not in ctx:
            explicit_inc_inr = val
        elif re.search(r"\b(revised|new|increased\s+to|updated|will\s+be|now|to\s+(?:₹|rs|inr))\b", ctx) or (
            has_increase_kw and sent_inr is not None and val > sent_inr
        ):
            revised_inr = val
        elif re.search(r"\b(sent|initial|original|proposed|target|old|previous|approved)\b", ctx):
            sent_inr = val
        elif has_sent_kw and not has_increase_kw and sent_inr is None:
            sent_inr = val
        elif has_increase_kw and revised_inr is None:
            revised_inr = val

    # If two prices appear with increase wording and neither got tagged explicitly, smaller->sent, larger->revised
    if has_increase_kw and len(prices) >= 2 and sent_inr is None and revised_inr is not None:
        first_val = prices[0][0]
        if first_val < revised_inr:
            sent_inr = first_val

    # Reuse previously memorized sent_budget if vendor only reported the new revised price / delta
    existing_for_vendor = next(
        (a for a in prior_alerts if a["vendor_name"].lower() == vname.lower()),
        None,
    )
    if sent_inr is None and existing_for_vendor and existing_for_vendor.get("sent_budget_inr") is not None:
        sent_inr = int(existing_for_vendor["sent_budget_inr"])

    if revised_inr is None and explicit_inc_inr is not None and sent_inr is not None:
        revised_inr = int(sent_inr) + int(explicit_inc_inr)

    # Extract brief reason & product scope if mentioned
    prod_m = re.search(
        r"(?:product|item|material|equipment|package|scope|for)\s*[:\-]?\s*([A-Za-z0-9\s/-]{3,55}?)(?:\s*(?:will|has|is|due|because|\||,|\n|$))",
        text,
        re.IGNORECASE,
    )
    product_scope = explicit_product or (
        prod_m.group(1).strip() if prod_m and len(prod_m.group(1).strip()) > 3 else "Project Alpha Procurement"
    )
    reason_m = re.search(r"(?:due to|because of|reason\s*[:\-]|citing)\s+([^\n.]{5,140})", text, re.IGNORECASE)
    reason_txt = reason_m.group(1).strip() if reason_m else (
        f"Vendor notified of budget increase via {source_channel} ({source_ref})"
        if has_increase_kw
        else f"Proposed budget sent via {source_channel} ({source_ref})"
    )

    alert_id = f"BGA-{hashlib.sha256(f'{session_id}|{vname.lower()}'.encode()).hexdigest()[:8].upper()}"
    return store.upsert_vendor_budget_alert(
        alert_id=alert_id,
        session_id=session_id,
        vendor_name=vname,
        vendor_id=vid,
        product_or_scope=product_scope,
        sent_budget_inr=sent_inr,
        revised_budget_inr=revised_inr,
        increase_inr=explicit_inc_inr,
        reason=reason_txt,
        source_channel=source_channel,
        source_ref=source_ref,
        status="PENDING_REMINDER" if (has_increase_kw or revised_inr is not None) else "SENT_BUDGET",
    )


def format_budget_reminder_summary(alert: dict[str, Any]) -> str:
    vname = alert.get("vendor_name") or "Vendor"
    scope = alert.get("product_or_scope") or "Equipment"
    sent = alert.get("sent_budget_inr")
    rev = alert.get("revised_budget_inr")
    inc = alert.get("increase_inr")
    pct = alert.get("increase_pct")

    parts: list[str] = [f"**{vname}** ({scope})"]
    if sent and rev:
        parts.append(f"sent budget {format_inr(sent)} -> revised to {format_inr(rev)}")
    elif rev:
        parts.append(f"revised budget to {format_inr(rev)}")
    elif sent:
        parts.append(f"sent budget {format_inr(sent)}")

    if inc and inc > 0:
        pct_str = f" (+{pct}%)" if pct is not None else ""
        parts.append(f"increase +{format_inr(inc)}{pct_str}")
    if alert.get("reason"):
        parts.append(str(alert["reason"]))
    return " · ".join(parts)
