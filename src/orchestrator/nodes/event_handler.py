"""Event handler node: processes simulated-day events, updates vendor memory, triggers replanning."""
from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage

from src.orchestrator.state import AgentState, OrchestratorDeps


def make_event_handler_node(deps: OrchestratorDeps):
    def event_handler(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        job = deps.store.get_job(job_id)
        assert job is not None
        sim_day = int(job["current_sim_day"])

        unprocessed = deps.store.get_events(job_id, status="RECEIVED")
        if not unprocessed:
            return {"pending_event_ids": [], "active_route": "router"}

        descriptions: list[str] = []
        should_replan = False

        for evt in unprocessed:
            etype = evt["event_type"]
            payload = evt.get("payload") or {}
            desc = evt["description"]
            descriptions.append(f"[Day {evt['simulated_day']} {etype}] {desc}")

            # Update optional long-term vendor_notes memory when vendors respond or slip
            if etype == "vendor_reply" and payload.get("vendor_id"):
                deps.store.upsert_vendor_note(
                    vendor_id=payload["vendor_id"],
                    vendor_name=payload.get("vendor_name", payload["vendor_id"]),
                    note=desc,
                    sim_day=sim_day,
                    avg_reply_days=payload.get("reply_days"),
                    reliability_score=0.85,
                )
            elif etype == "date_slip" and payload.get("email", {}).get("vendor_id"):
                eml = payload["email"]
                deps.store.upsert_vendor_note(
                    vendor_id=eml["vendor_id"],
                    vendor_name=eml.get("from", eml["vendor_id"]),
                    note=f"Reported {payload.get('slip_days', '?')}d slip on {payload.get('submittal_id', '')}",
                    sim_day=sim_day,
                    reliability_score=0.55,
                )

            if etype in (
                "vendor_reply",
                "vendor_quotation",
                "price_revision",
                "rfq_barrier_satisfied",
                "date_slip",
                "missing_doc",
                "tool_outage",
            ):
                should_replan = True

            deps.store.mark_event_processed(evt["event_id"], replan_triggered=should_replan)
            deps.logger.log(
                job_id=job_id,
                simulated_day=sim_day,
                actor="event_handler",
                action_type=f"event_{etype}",
                status="EXECUTED",
                request={"event_id": evt["event_id"], "description": desc},
                response={"replan_triggered": should_replan},
            )

        replan_reason = "Simulated-day events arrived: " + " ; ".join(descriptions)
        return {
            "pending_event_ids": [],
            "needs_replan": should_replan,
            "replan_reason": replan_reason if should_replan else None,
            "active_route": "planner" if should_replan else "router",
            "state_digest": deps.store.build_state_digest(job_id),
            "messages": [AIMessage(content=f"Processed {len(unprocessed)} event(s) on Day {sim_day}.")],
        }

    return event_handler
