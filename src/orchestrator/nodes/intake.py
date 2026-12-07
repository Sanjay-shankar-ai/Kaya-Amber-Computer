"""Intake & sync node: reloads PostgreSQL job truth, extracts strict constraints, checks events, trims chat history."""
from __future__ import annotations

import re
from datetime import datetime
from typing import Any, Optional

from langchain_core.messages import AIMessage, RemoveMessage

from src.orchestrator.state import AgentState, OrchestratorDeps


def extract_query_constraints(objective: str) -> dict[str, Any]:
    """Deterministically extract numeric thresholds, budget caps, and deadlines from plain-English jobs."""
    text = objective or ""
    low = text.lower()
    constraints: dict[str, Any] = {}

    # Delay threshold: e.g. 'more than 7 days', '> 7 days', '7 days above', '7+ days'
    m_gt = re.search(
        r"(?:more\s+than|greater\s+than|over|above|exceeding|>)\s*(\d+)\s*(?:day|days|d\b)"
        r"|(\d+)\s*\+?\s*(?:day|days)\s*(?:above|late|overdue|delay|delayed)",
        low,
    )
    if m_gt:
        val = m_gt.group(1) or m_gt.group(2)
        if val:
            constraints["delay_gt_days"] = int(val)

    # Budget ceiling: '₹50 lakh', '50 lakhs', '50L', '₹1,22,00,000'
    m_lakh = re.search(r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(?:lakh|lakhs|lac|lacs|l\b)", low)
    m_cr = re.search(r"(?:₹|rs\.?|inr)?\s*(\d+(?:\.\d+)?)\s*(?:crore|crores|cr\b)", low)
    m_num = re.search(r"(?:within|budget\s*(?:of)?|under|cap\s*(?:of)?|<=?)\s*(?:₹|rs\.?|inr)\s*([\d,]+)", low)
    if m_cr:
        constraints["budget_limit_inr"] = int(float(m_cr.group(1)) * 10_000_000)
    elif m_lakh:
        constraints["budget_limit_inr"] = int(float(m_lakh.group(1)) * 100_000)
    elif m_num:
        digits = m_num.group(1).replace(",", "")
        if digits.isdigit():
            constraints["budget_limit_inr"] = int(digits)

    # Deadline YYYY-MM-DD or 'March 15, 2027'
    m_iso = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", text)
    if m_iso:
        constraints["deadline_date"] = m_iso.group(1)
    else:
        m_mon = re.search(
            r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{1,2}),?\s+(20\d{2})\b",
            low,
        )
        if m_mon:
            try:
                dt = datetime.strptime(f"{m_mon.group(1)} {m_mon.group(2)} {m_mon.group(3)}", "%B %d %Y").date()
                constraints["deadline_date"] = dt.isoformat()
            except ValueError:
                pass

    # Delivery window in days
    m_del = re.search(r"(?:within|under|delivery\s*(?:in|within)?)\s*(\d+)\s*(?:day|days)\b", low)
    if m_del and "delay_gt_days" not in constraints:
        constraints["max_delivery_days"] = int(m_del.group(1))

    # Package hint (only when explicitly mentioned in objective)
    if "switchgear" in low or "pkg-swg-480v" in low or "480 v" in low or "480v" in low:
        constraints["package_id"] = "PKG-SWG-480V"

    # Required multi-domain analytical objectives
    req_objs: list[str] = []
    if any(k in low for k in ("procurement", "delay", "delayed", "late", "overdue", "delivery")):
        req_objs.append("procurement_delays")
    if any(k in low for k in ("approval", "approvals", "submittal", "sign-off", "pending approval", "pe stamp")):
        req_objs.append("missing_approvals")
    if any(k in low for k in ("budget", "overrun", "cost", "spend", "price", "financial")):
        req_objs.append("budget_overruns")
    if any(k in low for k in ("dependenc", "schedule", "critical path", "float", "timeline")):
        req_objs.append("schedule_dependencies")
    if any(k in low for k in ("risk", "risks", "critical risk")):
        req_objs.append("risk_prioritization")
    if any(k in low for k in ("mitigat", "recommend", "resolve", "action", "alternative")):
        req_objs.append("mitigation_recommendations")
    if any(k in low for k in ("rank", "ranking", "vendor performance", "communication speed")):
        req_objs.append("vendor_ranking")
    if req_objs:
        constraints["required_objectives"] = req_objs

    return constraints


def make_intake_node(deps: OrchestratorDeps):
    def intake_and_sync(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        job = deps.store.get_job(job_id)
        if not job:
            raise ValueError(f"Job {job_id} does not exist in PostgreSQL state store.")

        unprocessed_events = deps.store.get_events(job_id, status="RECEIVED")
        pending_event_ids = [e["event_id"] for e in unprocessed_events]
        digest = deps.store.build_state_digest(job_id)
        constraints = extract_query_constraints(job["objective"])

        # Bound conversation memory to max_chat_messages; PostgreSQL holds full truth
        updates: dict[str, Any] = {
            "objective": job["objective"],
            "current_sim_day": int(job["current_sim_day"]),
            "as_of_date": job["as_of_date"],
            "plan_version": int(job["plan_version"]),
            "query_constraints": constraints,
            "required_objectives": list(constraints.get("required_objectives") or []),
            "state_digest": digest,
            "pending_event_ids": pending_event_ids,
        }

        msgs = list(state.get("messages") or [])
        max_msgs = deps.settings.max_chat_messages
        if len(msgs) > max_msgs:
            to_drop = msgs[:-max_msgs]
            removals = [RemoveMessage(id=m.id) for m in to_drop if getattr(m, "id", None)]
            summary_msg = AIMessage(
                content=(
                    f"[Memory Trimmed at Sim Day {job['current_sim_day']}] "
                    f"Dropped {len(removals)} older turns; authoritative state loaded from PostgreSQL."
                )
            )
            updates["messages"] = removals + [summary_msg]

        if pending_event_ids:
            updates["active_route"] = "event_handler"
        elif int(job["plan_version"]) == 0 or state.get("needs_replan"):
            updates["active_route"] = "planner"
        else:
            updates["active_route"] = "router"

        return updates

    return intake_and_sync
