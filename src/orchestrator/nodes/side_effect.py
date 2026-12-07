"""Side-effect executor node: enforces code-level idempotency lock before any irreversible write."""
from __future__ import annotations

from typing import Any

from langchain_core.messages import AIMessage

from src.orchestrator.nodes.planner import assign_canonical_idempotency_key
from src.orchestrator.state import AgentState, OrchestratorDeps
from src.schemas.planning import PlanStep
from src.tools.side_effects import place_purchase_order, send_vendor_email, update_submittal_log


def make_side_effect_node(deps: OrchestratorDeps):
    def side_effect_executor(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        step_id = state["active_step_id"]
        assert step_id is not None
        job = deps.store.get_job(job_id)
        assert job is not None
        plan_ver = int(job["plan_version"])
        sim_day = int(job["current_sim_day"])

        step = deps.store.get_step(job_id, step_id, plan_ver)
        assert step is not None
        action_type = step["target_name"]
        inputs = dict(step.get("inputs") or {})
        approval_id = state.get("pending_approval_id")

        idem_key = step.get("idempotency_key")
        if not idem_key:
            tmp = PlanStep(
                step_id=step_id,
                title=step["title"],
                description=step["description"],
                step_kind="side_effect",
                target_name=action_type,
                inputs=inputs,
            )
            idem_key = assign_canonical_idempotency_key(job_id, tmp)
            assert idem_key is not None

        def _do_effect() -> dict[str, Any]:
            if action_type == "send_email":
                return send_vendor_email(
                    deps.data_dir,
                    to_email=str(inputs["to_email"]),
                    vendor_id=str(inputs["vendor_id"]),
                    vendor_name=str(inputs.get("vendor_name", "")),
                    subject=str(inputs.get("subject", f"Follow-up: {inputs.get('entity_id', '')}")),
                    body=str(inputs.get("body", "")),
                    related_entity=str(inputs.get("entity_id") or inputs.get("submittal_id") or ""),
                    simulated_day=sim_day,
                    idempotency_key=idem_key,
                )
            if action_type == "update_submittal_log":
                return update_submittal_log(
                    deps.data_dir,
                    submittal_id=str(inputs.get("submittal_id") or inputs.get("entity_id")),
                    new_status=str(inputs.get("new_status", "SUBMITTED")),
                    submitted_date=inputs.get("submitted_date"),
                    note=str(inputs.get("note", f"Updated on Sim Day {sim_day}")),
                )
            if action_type == "place_order":
                return place_purchase_order(
                    deps.data_dir,
                    package_id=str(inputs["package_id"]),
                    vendor_id=str(inputs["vendor_id"]),
                    vendor_name=str(inputs.get("vendor_name", "")),
                    model_number=str(inputs["model_number"]),
                    amount_inr=int(inputs.get("amount_inr") or inputs.get("amount_usd") or 0),
                    target_delivery_date=str(inputs["target_delivery_date"]),
                    terms_notes=str(inputs.get("terms_notes", "")),
                    simulated_day=sim_day,
                    idempotency_key=idem_key,
                )
            if action_type == "approve_payment_and_po":
                from src.tools.vendor_mail import issue_po_and_payment_approval_email

                return issue_po_and_payment_approval_email(
                    deps.store,
                    deps.data_dir,
                    job_id=job_id,
                    vendor_id=str(inputs["vendor_id"]),
                    amount_inr=int(inputs.get("amount_inr") or 0),
                    package_or_item=str(inputs.get("package_or_item") or inputs.get("package_id") or "Procurement Package"),
                    po_number=inputs.get("po_number"),
                    rfq_batch_id=inputs.get("rfq_batch_id"),
                    approval_id=approval_id,
                    note=str(inputs.get("note") or ""),
                    sim_day=sim_day,
                    as_of_date=str(job["as_of_date"]),
                )
            raise ValueError(f"Unsupported side-effect action: {action_type}")

        try:
            was_executed, receipt = deps.idempotency.execute_once(
                job_id=job_id,
                step_id=step_id,
                simulated_day=sim_day,
                actor=f"tool:{action_type}",
                action_type=action_type,
                idempotency_key=idem_key,
                request=inputs,
                approval_id=approval_id,
                effect_fn=_do_effect,
            )
        except Exception as exc:
            deps.logger.log(
                job_id=job_id,
                step_id=step_id,
                simulated_day=sim_day,
                actor=f"tool:{action_type}",
                action_type=action_type,
                idempotency_key=idem_key,
                status="FAILED",
                request=inputs,
                response={"error": str(exc)},
                approval_id=approval_id,
            )
            deps.store.update_step(
                job_id,
                step_id,
                plan_ver,
                status="FAILED",
                output_summary=f"Side effect '{action_type}' failed: {exc}",
            )
            return {
                "pending_approval_id": None,
                "needs_replan": True,
                "replan_reason": f"Side-effect '{action_type}' failed: {exc}",
                "active_route": "planner",
                "state_digest": deps.store.build_state_digest(job_id),
            }

        new_status = "EXECUTED" if was_executed else "SKIPPED_DUPLICATE"
        summary = (
            f"Executed {action_type} (key={idem_key}): {receipt}"
            if was_executed
            else f"Skipped duplicate {action_type} (key={idem_key}); original receipt reused."
        )
        deps.store.update_step(
            job_id,
            step_id,
            plan_ver,
            status=new_status,
            output=receipt,
            output_summary=summary[:260],
            confidence=0.98,
        )
        return {
            "pending_approval_id": None,
            "active_route": "router",
            "state_digest": deps.store.build_state_digest(job_id),
            "messages": [AIMessage(content=summary[:260])],
        }

    return side_effect_executor
