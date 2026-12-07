"""Human-in-the-Loop Approval & Handoff Gate powered by LangGraph interrupt()."""
from __future__ import annotations

import uuid
from typing import Any

from langchain_core.messages import AIMessage
from langgraph.types import interrupt

from src.orchestrator.state import AgentState, OrchestratorDeps
from src.schemas.common import SourceCitation
from src.schemas.governance import ApprovalRequest


def make_approval_gate_node(deps: OrchestratorDeps):
    def approval_gate(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        step_id = state["active_step_id"] or "UNKNOWN"
        job = deps.store.get_job(job_id)
        assert job is not None
        plan_ver = int(job["plan_version"])
        sim_day = int(job["current_sim_day"])

        reason = state.get("pending_interrupt_reason") or "irreversible_action"
        payload = dict(state.get("pending_interrupt_payload") or {})

        # Reuse an existing PENDING approval for the same job+step+reason on restart/resume replay
        existing_pending = [
            a
            for a in deps.store.list_approvals(job_id, status="PENDING")
            if a.step_id == step_id and a.reason == reason
        ]
        if existing_pending:
            req = existing_pending[0]
        else:
            cits = [SourceCitation.model_validate(c) for c in payload.get("citations", [])]
            req = ApprovalRequest(
                approval_id=f"APR-{uuid.uuid4().hex[:8].upper()}",
                job_id=job_id,
                step_id=step_id,
                reason=reason,  # type: ignore[arg-type]
                summary=payload.get("summary", f"Approval required for step {step_id}"),
                proposed_action=payload.get("proposed_action", {}),
                idempotency_key=payload.get("idempotency_key"),
                confidence=float(payload.get("confidence", 0.5)),
                citations=cits,
                status="PENDING",
            )
            deps.store.create_approval(req)

            # Link conflict rows to this approval if specialist_conflict
            if reason == "specialist_conflict":
                for cid in state.get("active_conflict_ids") or []:
                    deps.store.update_disagreement(cid, status="ESCALATED_TO_HUMAN", approval_id=req.approval_id)

            deps.store.update_step(job_id, step_id, plan_ver, status="WAITING_HUMAN")
            deps.store.update_job_status(job_id, "WAITING_HUMAN")
            deps.logger.log(
                job_id=job_id,
                step_id=step_id,
                simulated_day=sim_day,
                actor="approval_gate",
                action_type=f"interrupt_{reason}",
                idempotency_key=None,
                status="STARTED",
                request={
                    "approval_id": req.approval_id,
                    "reason": reason,
                    "summary": req.summary,
                    "target_idempotency_key": req.idempotency_key,
                },
                approval_id=req.approval_id,
            )

        # Native LangGraph pause — persists checkpoint cleanly and yields to FastAPI/caller
        human_response = interrupt(
            {
                "approval_id": req.approval_id,
                "job_id": job_id,
                "step_id": step_id,
                "reason": req.reason,
                "summary": req.summary,
                "proposed_action": req.proposed_action,
                "idempotency_key": req.idempotency_key,
                "confidence": req.confidence,
                "citations": [c.model_dump() for c in req.citations],
            }
        )

        # Resumed via Command(resume=human_response)
        decision = str((human_response or {}).get("decision", "reject")).lower()
        note = str((human_response or {}).get("note", ""))
        override_payload = (human_response or {}).get("override_payload")

        mapped_status = (
            "APPROVED"
            if decision == "approve"
            else ("OVERRIDDEN" if decision == "override" else "REJECTED")
        )
        deps.store.decide_approval(
            req.approval_id,
            status=mapped_status,
            human_note=note,
            override_payload=override_payload,
        )
        deps.store.update_job_status(job_id, "RUNNING")

        deps.logger.log(
            job_id=job_id,
            step_id=step_id,
            simulated_day=sim_day,
            actor="human",
            action_type=f"decision_{reason}",
            idempotency_key=None,
            status="EXECUTED" if decision in ("approve", "override") else "REJECTED",
            request={
                "approval_id": req.approval_id,
                "decision": decision,
                "note": note,
                "target_idempotency_key": req.idempotency_key,
            },
            response={"override_payload": override_payload},
            approval_id=req.approval_id,
        )

        # Resolve conflict rows if this interrupt was for a specialist disagreement
        if reason == "specialist_conflict":
            for cid in state.get("active_conflict_ids") or []:
                deps.store.update_disagreement(
                    cid,
                    status="HUMAN_RESOLVED",
                    resolution_rationale=f"Human decision ({mapped_status}): {note or 'Resolved by operator.'}",
                    approval_id=req.approval_id,
                )

        # Determine next route cleanly
        if reason == "irreversible_action":
            if decision in ("approve", "override"):
                if override_payload:
                    step = deps.store.get_step(job_id, step_id, plan_ver)
                    merged = dict((step or {}).get("inputs") or {})
                    merged.update(override_payload)
                    deps.store.update_step(job_id, step_id, plan_ver, inputs=merged)
                return {
                    "pending_approval_id": req.approval_id,
                    "last_human_decision": {"approval_id": req.approval_id, "decision": decision, "note": note},
                    "active_route": "side_effect",
                    "state_digest": deps.store.build_state_digest(job_id),
                    "messages": [AIMessage(content=f"Human approved {step_id} ({req.approval_id}).")],
                }
            # Rejected irreversible action -> cancel step cleanly, continue remaining steps
            deps.store.update_step(
                job_id,
                step_id,
                plan_ver,
                status="CANCELLED",
                output_summary=f"Rejected by human ({req.approval_id}): {note}",
            )
            return {
                "pending_approval_id": None,
                "last_human_decision": {"approval_id": req.approval_id, "decision": decision, "note": note},
                "active_route": "router",
                "state_digest": deps.store.build_state_digest(job_id),
                "messages": [AIMessage(content=f"Human rejected {step_id} ({req.approval_id}): {note}")],
            }

        # For low_confidence or specialist_conflict interrupts:
        if decision in ("approve", "override"):
            deps.store.update_step(
                job_id,
                step_id,
                plan_ver,
                status="VERIFIED",
                output_summary=f"Human-reviewed ({mapped_status}): {note or 'Acknowledged to proceed.'}",
            )
            # If human provided an explicit override payload/direction on a conflict, replan if needed
            should_replan = bool(override_payload and override_payload.get("replan"))
            return {
                "pending_approval_id": None,
                "active_conflict_ids": [],
                "last_human_decision": {
                    "approval_id": req.approval_id,
                    "decision": decision,
                    "note": note,
                    "override_payload": override_payload,
                },
                "needs_replan": should_replan,
                "replan_reason": f"Human override on {req.approval_id}: {note}" if should_replan else None,
                "active_route": "planner" if should_replan else "router",
                "state_digest": deps.store.build_state_digest(job_id),
                "messages": [AIMessage(content=f"Human resolved {reason} ({req.approval_id}): {note}")],
            }

        # Human rejected proceeding on low-confidence/conflict -> cancel step and move to report/router
        deps.store.update_step(
            job_id,
            step_id,
            plan_ver,
            status="CANCELLED",
            output_summary=f"Halted/cancelled after human review ({req.approval_id}): {note}",
        )
        return {
            "pending_approval_id": None,
            "active_conflict_ids": [],
            "last_human_decision": {"approval_id": req.approval_id, "decision": decision, "note": note},
            "active_route": "router",
            "state_digest": deps.store.build_state_digest(job_id),
            "messages": [AIMessage(content=f"Human declined step {step_id} ({req.approval_id}): {note}")],
        }

    return approval_gate
