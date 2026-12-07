"""Router / Conductor node: selects next ready DAG step, hydrates upstream inputs, enforces idempotency pre-check."""
from __future__ import annotations

from typing import Any

from src.orchestrator.nodes.planner import assign_canonical_idempotency_key
from src.orchestrator.state import AgentState, OrchestratorDeps
from src.schemas.planning import PlanStep
from src.tools.workspace import read_bids_index, read_submittal_log, read_vendors

SUCCESS_STATUSES = {"VERIFIED", "EXECUTED"}
FAILED_STATUSES = {"FAILED", "CANCELLED"}
VALID_STEP_KINDS = {"read_tool", "specialist", "side_effect", "synthesis"}


def _is_dependency_satisfied(dep_step: Optional[dict[str, Any]]) -> bool:
    """Only VERIFIED/EXECUTED steps (or SKIPPED_DUPLICATE with usable original output) satisfy dependencies."""
    if not dep_step:
        return False
    st = str(dep_step.get("status") or "").upper()
    if st in SUCCESS_STATUSES:
        return True
    if st == "SKIPPED_DUPLICATE":
        return bool(dep_step.get("output") or dep_step.get("output_summary"))
    return False


def _resolve_package_from_context(
    inp: dict[str, Any],
    all_steps: list[dict[str, Any]],
    deps: OrchestratorDeps,
) -> Optional[str]:
    """Resolve package_id from verified upstream findings or workspace BOM — never hardcode a guess."""
    explicit = inp.get("package_id") or inp.get("package_or_item")
    if explicit and str(explicit).strip():
        return str(explicit).strip()
    for prev in reversed(all_steps):
        out = prev.get("output")
        if isinstance(out, dict):
            if out.get("package_id"):
                return str(out["package_id"])
            res_w = (out.get("resolution") or {}).get("winner") or out.get("winner") or {}
            if isinstance(res_w, dict) and res_w.get("package_or_item"):
                return str(res_w["package_or_item"])
    return None


def _hydrate_side_effect_inputs(
    step: dict[str, Any],
    all_steps: list[dict[str, Any]],
    deps: OrchestratorDeps,
    as_of_date: str,
) -> dict[str, Any]:
    """Hydrate missing email/order parameters from verified upstream specialist outputs or ground-truth files."""
    inp = dict(step.get("inputs") or {})
    target = step["target_name"]

    if target == "send_email":
        # Check if an upstream vendor-comms-drafter step already produced a verified draft for this entity
        entity_id = str(inp.get("entity_id") or inp.get("submittal_id") or inp.get("bid_id") or "").upper()
        for prev in reversed(all_steps):
            out = prev.get("output")
            if isinstance(out, dict) and out.get("specialist_id") == "vendor-comms-drafter":
                if not entity_id or str(out.get("entity_id", "")).upper() == entity_id:
                    inp.setdefault("entity_id", out.get("entity_id"))
                    inp.setdefault("vendor_id", out.get("vendor_id"))
                    inp.setdefault("vendor_name", out.get("vendor_name"))
                    inp.setdefault("to_email", out.get("to_email"))
                    inp.setdefault("subject", out.get("subject"))
                    inp.setdefault("body", out.get("body"))
                    break

        # Fill vendor contact directly from ground-truth submittal_log / vendors.json if still partial
        entity_id = str(inp.get("entity_id") or inp.get("submittal_id") or "").upper()
        if entity_id.startswith("SUB-") and (not inp.get("to_email") or not inp.get("vendor_id")):
            subs = read_submittal_log(deps.data_dir, as_of_date=as_of_date)["submittals"]
            sub = next((s for s in subs if s["submittal_id"].upper() == entity_id), None)
            if sub:
                inp.setdefault("vendor_id", sub["vendor_id"])
                inp.setdefault("vendor_name", sub["vendor_name"])
                inp.setdefault("to_email", sub["vendor_email"])
                inp.setdefault("subject", f"ACTION REQUIRED: {entity_id} — {sub['title']} (Overdue)")
                inp.setdefault(
                    "body",
                    f"Following up on submittal {entity_id} ({sub['title']}, Model {sub['model_number']}), "
                    f"due {sub['due_date']} ({sub['days_overdue']}d overdue as of {as_of_date}). "
                    f"Please transmit the complete submittal immediately.",
                )
        elif inp.get("vendor_id") and not inp.get("to_email"):
            vendors = read_vendors(deps.data_dir)["vendors"]
            v = next((x for x in vendors if x["vendor_id"].upper() == str(inp["vendor_id"]).upper()), None)
            if v:
                inp["vendor_name"] = v["vendor_name"]
                inp["to_email"] = v["email"]

    elif target in ("place_order", "approve_payment_and_po"):
        # Hydrate approved vendor/model/price strictly from verified upstream outputs (never hardcode PKG-SWG-480V)
        pkg_id = _resolve_package_from_context(inp, all_steps, deps)
        if pkg_id:
            inp["package_id"] = pkg_id
            inp.setdefault("package_or_item", pkg_id)
        if not inp.get("vendor_id"):
            for prev in reversed(all_steps):
                out = prev.get("output")
                if not isinstance(out, dict):
                    continue
                if out.get("specialist_id") == "bid-leveling-specialist" and out.get("recommended_vendor_id"):
                    inp["vendor_id"] = out["recommended_vendor_id"]
                    inp["vendor_name"] = out.get("recommended_vendor_name")
                    for b in out.get("leveled_bids", []):
                        if b.get("vendor_id") == inp["vendor_id"]:
                            inp.setdefault("amount_inr", b.get("leveled_price_inr") or b.get("base_price_inr"))
                            inp.setdefault("target_delivery_date", out.get("target_date"))
                    break
                if out.get("source") in ("vendor_mail_quotations", "bid_documents"):
                    w = (out.get("resolution") or {}).get("winner") or out.get("winner")
                    if w:
                        inp["vendor_id"] = w.get("vendor_id")
                        inp["vendor_name"] = w.get("vendor_name")
                        inp.setdefault("amount_inr", w.get("quoted_amount_inr") or w.get("leveled_price_inr") or w.get("base_price_inr"))
                        inp.setdefault("target_delivery_date", w.get("proposed_delivery_date") or w.get("quoted_delivery_date"))
                        break
        if inp.get("vendor_id") and (not inp.get("model_number") or not inp.get("vendor_name")):
            idx = read_bids_index(deps.data_dir)
            bid = next((b for b in idx.get("bids", []) if b["vendor_id"] == inp["vendor_id"] and (not pkg_id or b.get("package_id") == pkg_id)), None)
            if bid:
                inp.setdefault("vendor_name", bid["vendor_name"])
                inp.setdefault("model_number", bid["model_number"])
                if not pkg_id and bid.get("package_id"):
                    inp["package_id"] = bid["package_id"]
                    inp.setdefault("package_or_item", bid["package_id"])
        inp.setdefault("terms_notes", "Issued following Conductor verification and human approval.")

    return inp


def make_router_node(deps: OrchestratorDeps):
    def router(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        job = deps.store.get_job(job_id)
        assert job is not None
        plan_version = int(job["plan_version"])
        sim_day = int(job["current_sim_day"])
        as_of_date = job["as_of_date"]

        # Check if new unprocessed events arrived mid-run
        if deps.store.get_events(job_id, status="RECEIVED"):
            return {"active_route": "event_handler", "active_step_id": None}

        steps = deps.store.get_latest_steps(job_id)
        step_by_id = {s["step_id"]: s for s in steps}

        # Collect ALL runnable steps in topological order whose dependencies are satisfied
        runnable_steps: list[dict[str, Any]] = []
        for s in steps:
            if s["status"] in ("PENDING", "READY"):
                dep_steps = [step_by_id.get(d) for d in s["depends_on"]]
                if any((ds is None) or (str(ds.get("status") or "").upper() in FAILED_STATUSES) for ds in dep_steps):
                    deps.store.update_step(job_id, s["step_id"], plan_version, status="CANCELLED")
                    s["status"] = "CANCELLED"
                    continue
                if all(_is_dependency_satisfied(ds) for ds in dep_steps):
                    runnable_steps.append(s)

        if runnable_steps:
            # Batch independent read_tool / specialist steps (excluding synthesis & side_effect) for concurrent execution
            first = runnable_steps[0]
            if first["step_kind"] not in VALID_STEP_KINDS:
                sid = first["step_id"]
                kind = first["step_kind"]
                deps.store.update_step(
                    job_id,
                    sid,
                    plan_version,
                    status="FAILED",
                    output_summary=f"Unsupported step_kind '{kind}' rejected by router.",
                )
                return {
                    "active_step_id": sid,
                    "active_batch_step_ids": [],
                    "needs_replan": True,
                    "replan_reason": f"Unsupported step_kind '{kind}' on {sid}",
                    "active_route": "planner",
                }

            parallel_eligible = [
                r
                for r in runnable_steps
                if r["step_kind"] in ("read_tool", "specialist") and r["target_name"] != "synthesize"
            ]
            # Verify specialist manifests exist for any specialist in parallel batch
            valid_parallel: list[dict[str, Any]] = []
            for r in parallel_eligible:
                if r["step_kind"] == "specialist" and deps.registry.get(r["target_name"]) is None:
                    if not valid_parallel:
                        deps.store.update_step(
                            job_id,
                            r["step_id"],
                            plan_version,
                            status="FAILED",
                            output_summary=f"Specialist manifest '{r['target_name']}' not found.",
                        )
                        return {
                            "active_step_id": r["step_id"],
                            "active_batch_step_ids": [],
                            "needs_replan": True,
                            "replan_reason": f"Missing specialist manifest '{r['target_name']}'",
                            "active_route": "planner",
                        }
                    break
                valid_parallel.append(r)

            if len(valid_parallel) >= 2 and first["step_kind"] in ("read_tool", "specialist") and first["target_name"] != "synthesize":
                batch_ids = [r["step_id"] for r in valid_parallel[:4]]
                with deps.store.transaction() as conn:
                    conn.executemany(
                        "UPDATE task_steps SET status = 'RUNNING' WHERE job_id = ? AND step_id = ? AND plan_version = ?",
                        [(job_id, bid, plan_version) for bid in batch_ids],
                    )
                from src.chat.stream_context import emit_stream_event

                emit_stream_event(
                    "progress",
                    {
                        "mode": "steps",
                        "label": "Running " + ", ".join(r["target_name"] for r in valid_parallel[:4]) + " in parallel...",
                    },
                )
                return {
                    "active_step_id": None,
                    "active_batch_step_ids": batch_ids,
                    "active_route": "parallel_batch",
                }

            for s in [first]:
                sid = s["step_id"]
                kind = s["step_kind"]

                if kind == "side_effect":
                    hydrated = _hydrate_side_effect_inputs(s, steps, deps, as_of_date)
                    # Validate required action parameters before requesting human execution approval
                    missing_params: list[str] = []
                    if s["target_name"] == "send_email":
                        if not hydrated.get("vendor_id"):
                            missing_params.append("vendor_id")
                        if not hydrated.get("to_email"):
                            missing_params.append("to_email")
                    elif s["target_name"] in ("place_order", "approve_payment_and_po"):
                        if not hydrated.get("vendor_id"):
                            missing_params.append("vendor_id")
                        if not (hydrated.get("package_id") or hydrated.get("package_or_item")):
                            missing_params.append("package_id")
                    if missing_params:
                        cits = deps.store.get_citations(job_id)[-6:]
                        return {
                            "active_step_id": sid,
                            "active_route": "approval_gate",
                            "pending_interrupt_reason": "low_confidence",
                            "pending_interrupt_payload": {
                                "step_id": sid,
                                "summary": f"Clarification needed before '{s['target_name']}': missing verified {', '.join(missing_params)}.",
                                "proposed_action": {
                                    "type": "clarification_before_side_effect",
                                    "action_type": s["target_name"],
                                    "missing_parameters": missing_params,
                                    "partial_inputs": hydrated,
                                },
                                "confidence": 0.45,
                                "citations": [c.model_dump() for c in cits],
                            },
                            "state_digest": deps.store.build_state_digest(job_id),
                        }
                    # Recompute deterministic idempotency key after hydration
                    tmp_step = PlanStep(
                        step_id=sid,
                        title=s["title"],
                        description=s["description"],
                        step_kind="side_effect",
                        target_name=s["target_name"],
                        inputs=hydrated,
                    )
                    idem_key = assign_canonical_idempotency_key(job_id, tmp_step)
                    deps.store.update_step(
                        job_id, sid, plan_version, inputs=hydrated, idempotency_key=idem_key
                    )

                    # CODE-ENFORCED IDEMPOTENCY PRE-CHECK before asking human or executing!
                    existing = deps.idempotency.get_executed_receipt(idem_key) if idem_key else None
                    if existing is not None:
                        deps.logger.log(
                            job_id=job_id,
                            step_id=sid,
                            simulated_day=sim_day,
                            actor="router",
                            action_type=s["target_name"],
                            idempotency_key=idem_key,
                            status="SKIPPED_DUPLICATE",
                            request=hydrated,
                            response={
                                "skipped_reason": "Already executed earlier under same idempotency_key",
                                "original_log_id": existing["log_id"],
                                "original_response": existing["response"],
                            },
                        )
                        deps.store.update_step(
                            job_id,
                            sid,
                            plan_version,
                            status="SKIPPED_DUPLICATE",
                            output=existing["response"],
                            output_summary=f"Skipped duplicate {s['target_name']} (already executed, key={idem_key}).",
                        )
                        return {
                            "active_step_id": sid,
                            "active_route": "router",
                        }

                    # Irreversible action -> MUST pass through Human Approval Gate
                    cits = deps.store.get_citations(job_id)[-6:]
                    return {
                        "active_step_id": sid,
                        "active_route": "approval_gate",
                        "pending_interrupt_reason": "irreversible_action",
                        "pending_interrupt_payload": {
                            "step_id": sid,
                            "action_type": s["target_name"],
                            "idempotency_key": idem_key,
                            "summary": f"Approve irreversible action '{s['target_name']}': {s['title']}",
                            "proposed_action": hydrated,
                            "confidence": 0.90,
                            "citations": [c.model_dump() for c in cits],
                        },
                        "state_digest": deps.store.build_state_digest(job_id),
                    }

                if kind == "specialist":
                    manifest = deps.registry.get(s["target_name"])
                    if manifest is None:
                        deps.store.update_step(
                            job_id,
                            sid,
                            plan_version,
                            status="FAILED",
                            output_summary=f"Specialist manifest '{s['target_name']}' not found.",
                        )
                        return {
                            "active_step_id": sid,
                            "needs_replan": True,
                            "replan_reason": f"Missing specialist manifest '{s['target_name']}'",
                            "active_route": "planner",
                        }
                    deps.store.update_step(job_id, sid, plan_version, status="RUNNING")
                    return {
                        "active_step_id": sid,
                        "active_route": "specialist",
                    }

                if kind == "synthesis" or s["target_name"] == "synthesize":
                    deps.store.update_step(job_id, sid, plan_version, status="RUNNING")
                    return {
                        "active_step_id": sid,
                        "active_route": "synthesis",
                    }

                deps.store.update_step(job_id, sid, plan_version, status="RUNNING")
                return {
                    "active_step_id": sid,
                    "active_route": "read_tool",
                }

        # Do NOT blindly terminate to report if mandatory failures occurred and replan budget remains
        has_failed_or_cancelled = any(s["status"] in FAILED_STATUSES for s in steps)
        if has_failed_or_cancelled and plan_version < 3 and not state.get("replan_reason"):
            failed_names = [f"{s['step_id']}({s['target_name']})" for s in steps if s["status"] in FAILED_STATUSES]
            return {
                "active_step_id": None,
                "needs_replan": True,
                "replan_reason": f"Blocked/failed step(s) require bounded recovery: {', '.join(failed_names[:4])}",
                "active_route": "planner",
            }

        # Compile final report cleanly once DAG completes or bounded replan ceiling is reached
        return {
            "active_step_id": None,
            "active_route": "report",
        }

    return router
