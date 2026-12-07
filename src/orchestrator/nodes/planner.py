"""Planner node: dynamically decomposes any plain-English job into a SQLite-persisted DAG."""
from __future__ import annotations

import json
import time
from typing import Any

from langchain_core.messages import AIMessage

from src.llm.client import StructuredOutputEscalationError
from src.orchestrator.state import AgentState, OrchestratorDeps
from src.schemas.planning import PlannerOutput, PlanStep, TaskGraph
from src.storage.idempotency import make_idempotency_key
from src.tools.workspace import list_workspace_files

READ_TOOLS_CATALOG = """
Read-Only Tools (step_kind="read_tool"):
- list_workspace_files(args={})
- read_vendors(args={})
- read_submittal_log(args={"as_of_date": str, "overdue_gt_days": opt int, "status_filter": opt str, "package_id": opt str})
- read_schedule(args={"package_id": opt str, "critical_only": opt bool, "activity_id": opt str})
- read_inbox(args={"related_entity": opt str, "vendor_id": opt str})
- read_pdf(args={"rel_path": str, "page": opt int})
- read_excel(args={"rel_path": str, "sheet_name": opt str, "filter_column": opt str, "filter_value": opt str})
- query_project_postgres(args={"table_name": "materials_bom|vendors|purchase_orders|schedule_activities|delay_events|submittal_log|bid_documents|project_emails|project_floors|vendor_quotations|rfq_barriers|payment_approvals|uploaded_documents|vendor_budget_alerts", "where_filters": opt dict, "min_filters": opt dict, "max_filters": opt dict, "text_search": opt str, "limit": opt int})
- search_workspace_rag(args={"query": str, "limit": opt int})
- read_project_overview(args={})
- read_delayed_deliveries(args={"gt_days": opt int, "as_of_date": str})
- evaluate_vendor_quotations_and_bids(args={"budget_limit_inr": opt int, "target_date": opt str, "job_id": opt str})
- check_overdue_rfq_vendors(args={"job_id": opt str, "rfq_batch_id": opt str})
- investigate_delivery_delay(args={"material_id": opt str, "vendor_id": opt str, "po_number": opt str, "query": opt str})
- compare_vendors_and_mitigations(args={"material_id": opt str, "vendor_id": opt str, "budget_limit_inr": opt int, "target_delivery_date": opt str, "required_quantity": opt int})
- search_vendor_catalog(args={"category": opt str, "material_id": opt str, "vendor_id": opt str, "query": opt str})
- evaluate_product_sourcing(args={"query": str, "rfq_id": opt str})
- rank_project_vendors(args={"delivery_weight": 0.60, "communication_weight": 0.40, "project_id": opt str})
- read_bids_index(args={"package_id": opt str})

Irreversible Side-Effects (step_kind="side_effect", human approval gated):
- send_email(args={"entity_id": str, "vendor_id": str, "purpose": str, "to_email": opt str, "subject": opt str, "body": opt str})
- update_submittal_log(args={"submittal_id": str, "new_status": str, "submitted_date": str, "note": str})
- place_order(args={"package_id": str, "vendor_id": str, "model_number": str, "amount_inr": int, "target_delivery_date": str, "terms_notes": str})
- approve_payment_and_po(args={"vendor_id": str, "amount_inr": int, "package_or_item": str, "po_number": opt str, "rfq_batch_id": opt str})

Synthesis (step_kind="synthesis", target_name="synthesize"):
- synthesize(args={"focus": str})
""".strip()

PLANNER_SYSTEM_PROMPT = """You are the 1.1 Dynamic Planner ("The Brain") inside Amber Computer, a general-purpose construction & procurement AI employee for Project Alpha.

Given any plain-English job, extracted QUERY_CONSTRAINTS, live workspace inventory, available 6 MCP specialists, and PostgreSQL state digest, produce a dynamic TaskGraph DAG.

CRITICAL RULES:
1. NEVER invent files, vendors, model numbers, emails, or submittal IDs. Only reference paths/entities present in the workspace inventory, PostgreSQL, or prior verified outputs.
2. Adaptively decide SINGLE-AGENT/DIRECT vs 1.2 MULTI-AGENT execution:
   - Simple factual lookups, document checks, or single-domain questions -> use targeted read_tool(s) (`query_project_postgres`, `search_workspace_rag`, `read_excel`, `read_pdf`) or 1 specialist + `synthesize`.
   - Complex multi-constraint jobs -> invoke ONLY the relevant specialists from the 6 MCP specialists:
     * `bid-leveling-specialist` (`level_package_bids`) — commercial bid leveling & budget cap checks
     * `spec-compliance-checker` (`check_spec_compliance`) — technical spec vs submittal/bid compliance
     * `schedule-risk-scorer` (`score_submittal_schedule_risk` / `score_package_delivery_risk`) — critical-path & milestone deadline risk
     * `risk-assessment-agent` (`assess_project_risks`) — cascade delay exposure, price hikes, budget overrun risk
     * `document-intelligence-agent` (`inspect_project_documents`) — missing docs, safety inspections, PDF/Excel/pgvector RAG
     * `vendor-comms-drafter` (`draft_vendor_followup`) — grounded follow-up/clarification drafts before `send_email`
3. STRICT QUERY SCOPING: If QUERY_CONSTRAINTS specifies `delay_gt_days` (e.g. `7`), `budget_limit_inr`, or `deadline_date`, pass those exact constraints into tool/specialist inputs and ONLY chase/highlight items matching the user's filter!
4. Before sending chase emails or issuing POs, read the inbox/log first and use `step_kind="side_effect"` (`send_email`, `update_submittal_log`, `place_order`) for anything irreversible so the Human Approval Gate intercepts it.
5. Keep plans concise (2 to 9 steps). Ensure `depends_on` references valid earlier `step_id` values with no cycles.
6. When REPLANNING (`plan_version > 0`): NEVER re-add side-effect actions whose idempotency keys are under ALREADY EXECUTED SIDE-EFFECTS.
7. Every step MUST set `step_id` ("S1", "S2", ...), `step_kind`, `target_name`, and for `specialist` steps, `tool_name`.
"""


def assign_canonical_idempotency_key(job_id: str, step: PlanStep) -> Optional[str]:
    """Deterministically derive an idempotency key from canonical action semantics (restart- & replan-safe)."""
    if step.step_kind != "side_effect":
        return None
    action = step.target_name.strip().lower()
    inp = step.inputs or {}
    if action == "send_email":
        target = {
            "entity_id": inp.get("entity_id") or inp.get("submittal_id") or inp.get("bid_id") or step.step_id,
            "vendor_id": inp.get("vendor_id", ""),
        }
        scope = str(inp.get("purpose") or "chase_round_1")
        return make_idempotency_key("send_email", job_id, target, scope=scope)
    if action == "update_submittal_log":
        target = {
            "submittal_id": inp.get("submittal_id") or inp.get("entity_id") or step.step_id,
            "new_status": inp.get("new_status", "SUBMITTED"),
        }
        return make_idempotency_key("update_submittal_log", job_id, target, scope="status_update")
    if action == "place_order":
        target = {
            "package_id": inp.get("package_id") or "PKG-UNKNOWN",
            "vendor_id": inp.get("vendor_id") or "",
        }
        return make_idempotency_key("place_order", job_id, target, scope="po_issue")
    return make_idempotency_key(action, job_id, inp, scope=step.title)


def _validate_and_normalize_steps(
    job_id: str,
    steps: list[PlanStep],
    deps: OrchestratorDeps,
    as_of_date: str,
) -> list[PlanStep]:
    valid_read_tools = {
        "list_workspace_files",
        "read_vendors",
        "read_submittal_log",
        "read_schedule",
        "read_inbox",
        "read_pdf",
        "read_excel",
        "query_project_postgres",
        "search_workspace_rag",
        "read_bids_index",
        "read_project_overview",
        "read_delayed_deliveries",
        "evaluate_vendor_quotations_and_bids",
        "check_overdue_rfq_vendors",
        "investigate_delivery_delay",
        "compare_vendors_and_mitigations",
        "search_vendor_catalog",
        "evaluate_product_sourcing",
        "rank_project_vendors",
    }
    valid_side_effects = {"send_email", "update_submittal_log", "place_order", "approve_payment_and_po"}

    seen_ids: set[str] = set()
    normalized: list[PlanStep] = []

    for idx, s in enumerate(steps, start=1):
        sid = s.step_id.strip() or f"S{idx}"
        if sid in seen_ids:
            sid = f"{sid}_{idx}"
        seen_ids.add(sid)
        s.step_id = sid

        # Repair minor kind/target mismatches gracefully
        if s.step_kind == "specialist":
            manifest = deps.registry.get(s.target_name)
            if manifest is None:
                manifest = deps.registry.find_by_tool(s.target_name)
                if manifest is not None:
                    s.tool_name = s.target_name
                    s.target_name = manifest.specialist_id
            if manifest is not None and not s.tool_name:
                s.tool_name = manifest.mcp_tools[0].name
            elif manifest is None:
                # Fallback if planner misclassified a read tool as specialist
                if s.target_name in valid_read_tools:
                    s.step_kind = "read_tool"
                else:
                    s.step_kind = "synthesis"
                    s.target_name = "synthesize"
        elif s.step_kind == "read_tool" and s.target_name not in valid_read_tools:
            manifest = deps.registry.get(s.target_name) or deps.registry.find_by_tool(s.target_name)
            if manifest:
                s.step_kind = "specialist"
                s.tool_name = s.target_name if s.target_name != manifest.specialist_id else manifest.mcp_tools[0].name
                s.target_name = manifest.specialist_id
            elif s.target_name in valid_side_effects:
                s.step_kind = "side_effect"
            else:
                s.step_kind = "synthesis"
                s.target_name = "synthesize"
        elif s.step_kind == "side_effect" and s.target_name not in valid_side_effects:
            if "email" in s.target_name.lower():
                s.target_name = "send_email"
            elif "order" in s.target_name.lower() or "po" in s.target_name.lower():
                s.target_name = "place_order"
            elif "submittal" in s.target_name.lower() or "log" in s.target_name.lower():
                s.target_name = "update_submittal_log"

        # Inject default as_of_date where helpful
        if s.target_name in ("read_submittal_log", "schedule-risk-scorer", "vendor-comms-drafter"):
            if s.tool_name in (None, "score_submittal_schedule_risk", "draft_vendor_followup"):
                s.inputs.setdefault("as_of_date", as_of_date)

        # Assign deterministic idempotency key for side effects
        if s.step_kind == "side_effect":
            s.idempotency_key = assign_canonical_idempotency_key(job_id, s)

        normalized.append(s)

    # Strip invalid/cyclic dependencies (only allow dependencies on earlier step IDs)
    valid_so_far: set[str] = set()
    for s in normalized:
        s.depends_on = [d for d in s.depends_on if d in valid_so_far]
        valid_so_far.add(s.step_id)

    return normalized


def make_planner_node(deps: OrchestratorDeps):
    def planner(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        job = deps.store.get_job(job_id)
        assert job is not None
        as_of_date = job["as_of_date"]
        sim_day = int(job["current_sim_day"])
        prev_plan_version = int(job["plan_version"])
        replan_reason = state.get("replan_reason")

        inventory = list_workspace_files(deps.data_dir)
        compact_inv = {
            k: (v[:10] + [f"...+{len(v) - 10} more"] if isinstance(v, list) and len(v) > 10 else v)
            for k, v in inventory.items()
        }
        specialist_catalog = deps.registry.render_manifest_catalog()
        digest = state.get("state_digest") if (prev_plan_version == 0 and state.get("state_digest")) else deps.store.build_state_digest(job_id)

        constraints = state.get("query_constraints") or {}
        user_prompt = (
            f"DAY: {sim_day} ({as_of_date}) | REPLAN: {replan_reason or 'Initial'}\n"
            f"CONSTRAINTS: {json.dumps(constraints, separators=(',', ':'))}\n\n"
            f"STATE:\n{digest}\n\n"
            f"WORKSPACE:{json.dumps(compact_inv, separators=(',', ':'))}\n\n"
            f"{READ_TOOLS_CATALOG}\n\n"
            f"SPECIALISTS:\n{specialist_catalog}\n\n"
            f"Build the minimal accurate TaskGraph DAG."
        )

        t0 = time.perf_counter()
        try:
            plan_out = deps.llm.call_structured(
                schema=PlannerOutput,
                system_prompt=PLANNER_SYSTEM_PROMPT,
                user_prompt=user_prompt,
                tier="strong",
                job_id=job_id,
                node_name="planner",
            )
        except StructuredOutputEscalationError as exc:
            lat_ms = int((time.perf_counter() - t0) * 1000)
            deps.logger.log(
                job_id=job_id,
                simulated_day=sim_day,
                actor="planner",
                action_type="plan_validation_escalated",
                status="FAILED",
                request={"objective": job["objective"], "schema": exc.schema_name},
                response={"error": exc.error_detail},
                latency_ms=lat_ms,
            )
            return {
                "active_step_id": "PLAN",
                "active_route": "approval_gate",
                "pending_interrupt_reason": "low_confidence",
                "pending_interrupt_payload": {
                    "step_id": "PLAN",
                    "summary": f"Planner structured output validation failed after retry ({exc.schema_name}) — human guidance required",
                    "proposed_action": {
                        "type": "human_review_validation_failure",
                        "schema": exc.schema_name,
                        "validation_error": exc.error_detail,
                        "raw_excerpt": exc.raw_output[:600],
                    },
                    "confidence": 0.20,
                    "citations": [],
                },
                "state_digest": deps.store.build_state_digest(job_id),
            }
        except Exception as exc:
            # Graceful outage fallback when upstream Gemini suffers a temporary 503/429 spike across all models
            obj_low = str(job.get("objective") or "").lower()
            fallback_steps: list[PlanStep] = []
            if any(k in obj_low for k in ("quotation", "quote", "bid", "spec", "budget", "payment")) and "rfq" not in obj_low:
                fallback_steps.append(
                    PlanStep(
                        step_id="S1",
                        title="Evaluate vendor quotations and bids",
                        description="Evaluate vendor bids against specs, budget ceiling, and delivery timeline",
                        step_kind="read_tool",
                        target_name="evaluate_vendor_quotations_and_bids",
                        inputs={},
                    )
                )
            elif any(k in obj_low for k in ("risk", "risks", "critical")) and any(
                k in obj_low for k in ("approval", "budget", "dependenc", "procurement", "project alpha", "mitigat")
            ):
                fallback_steps.append(
                    PlanStep(
                        step_id="S1",
                        title="Read project overview, budget and timeline",
                        description="Fetch live completion, budget overrun variance, and schedule forecast",
                        step_kind="read_tool",
                        target_name="read_project_overview",
                        inputs={},
                    )
                )
                fallback_steps.append(
                    PlanStep(
                        step_id="S2",
                        title="Assess multi-domain construction risks",
                        description="Evaluate delays, missing approvals, cost overruns, and critical-path dependencies",
                        step_kind="specialist",
                        target_name="risk-assessment-agent",
                        tool_name="assess_project_risks",
                        inputs={"scope_query": str(job.get("objective") or "project risks")},
                        depends_on=["S1"],
                    )
                )
                fallback_steps.append(
                    PlanStep(
                        step_id="S3",
                        title="Inspect missing submittal approvals and docs",
                        description="Check unapproved/missing technical submittals and documentation gaps",
                        step_kind="specialist",
                        target_name="document-intelligence-agent",
                        tool_name="inspect_project_documents",
                        inputs={"query": "missing approvals submittals safety", "category": "missing_docs"},
                        depends_on=["S1"],
                    )
                )
                fallback_steps.append(
                    PlanStep(
                        step_id="S4",
                        title="Score critical-path submittal schedule risks",
                        description="Evaluate critical-path float erosion and schedule dependencies",
                        step_kind="specialist",
                        target_name="schedule-risk-scorer",
                        tool_name="score_submittal_schedule_risk",
                        inputs={"as_of_date": as_of_date, "overdue_gt_days": 0},
                        depends_on=["S1"],
                    )
                )
            elif any(k in obj_low for k in ("delay", "late", "idea", "in time")):
                fallback_steps.append(
                    PlanStep(
                        step_id="S1",
                        title="Read project overview and schedule",
                        description="Inspect construction completion, budget, and finish forecast",
                        step_kind="read_tool",
                        target_name="read_project_overview",
                        inputs={},
                    )
                )
                fallback_steps.append(
                    PlanStep(
                        step_id="S2",
                        title="Read delayed material deliveries",
                        description="Inspect delayed vendor deliveries against threshold",
                        step_kind="read_tool",
                        target_name="read_delayed_deliveries",
                        inputs={"gt_days": constraints.get("delay_gt_days")} if constraints.get("delay_gt_days") is not None else {},
                    )
                )
            elif any(k in obj_low for k in ("resume", "wait", "overdue", "reminder")):
                fallback_steps.append(
                    PlanStep(
                        step_id="S1",
                        title="Check overdue RFQ vendors",
                        description="Check active RFQ waiting barriers and pending follow-ups",
                        step_kind="read_tool",
                        target_name="check_overdue_rfq_vendors",
                        inputs={"force": True},
                    )
                )
            else:
                fallback_steps.append(
                    PlanStep(
                        step_id="S1",
                        title="Read live project overview",
                        description="Fetch project status, progress, budget, and timeline",
                        step_kind="read_tool",
                        target_name="read_project_overview",
                        inputs={},
                    )
                )
            fallback_steps.append(
                PlanStep(
                    step_id="S_SYN",
                    title="Synthesize verified findings",
                    description="Combine verified tool findings into grounded summary",
                    step_kind="synthesis",
                    target_name="synthesize",
                    depends_on=[s.step_id for s in fallback_steps],
                )
            )
            plan_out = PlannerOutput(
                goal_summary=f"Execute objective safely via grounded tools (upstream LLM outage fallback: {str(exc)[:100]})",
                reasoning="Constructed deterministic fallback plan during transient upstream Gemini unavailability.",
                steps=fallback_steps,
            )
            deps.logger.log(
                job_id=job_id,
                simulated_day=sim_day,
                actor="planner",
                action_type="plan_outage_fallback",
                status="EXECUTED",
                request={"objective": job["objective"]},
                response={"reason": str(exc)[:200], "steps": len(fallback_steps)},
            )
        lat_ms = int((time.perf_counter() - t0) * 1000)

        steps = _validate_and_normalize_steps(job_id, plan_out.steps, deps, as_of_date)

        # Strip unrequested side effects when objective is read-only analytics
        obj_low_chk = str(job.get("objective") or "").lower()
        explicit_action_requested = any(
            k in obj_low_chk
            for k in ("send ", "email ", "chase ", "follow up", "follow-up", "order ", "place_order", "approve ", "update ", "cancel ", "rfq")
        )
        if not explicit_action_requested and not replan_reason:
            steps = [s for s in steps if s.step_kind != "side_effect"] or steps

        # Ensure multi-step plans end with a synthesis step when >= 2 domains/steps exist without one
        req_objs = list(constraints.get("required_objectives") or [])
        if len(steps) >= 2 and len(req_objs) >= 2 and not any(s.step_kind == "synthesis" for s in steps):
            steps.append(
                PlanStep(
                    step_id=f"S{len(steps) + 1}",
                    title="Synthesize cross-domain findings",
                    description="Combine verified multi-specialist findings and validate objective completeness",
                    step_kind="synthesis",
                    target_name="synthesize",
                    depends_on=[s.step_id for s in steps if s.step_kind in ("read_tool", "specialist")],
                )
            )

        # Mark already-executed side effects SKIPPED_DUPLICATE and log explicitly to audit trail
        for s in steps:
            if s.step_kind == "side_effect" and s.idempotency_key:
                existing = deps.idempotency.get_executed_receipt(s.idempotency_key)
                if existing is not None:
                    s.status = "SKIPPED_DUPLICATE"
                    s.output_summary = (
                        f"Already executed in earlier plan/day (key={s.idempotency_key}); "
                        "skipped by code-enforced idempotency check."
                    )
                    deps.logger.log(
                        job_id=job_id,
                        step_id=s.step_id,
                        simulated_day=sim_day,
                        actor="planner",
                        action_type=s.target_name,
                        idempotency_key=s.idempotency_key,
                        status="SKIPPED_DUPLICATE",
                        request=s.inputs,
                        response={
                            "skipped_reason": "Already executed earlier under same idempotency_key",
                            "original_log_id": existing["log_id"],
                        },
                    )

        graph_obj = TaskGraph(
            plan_version=prev_plan_version + 1,
            goal_summary=plan_out.goal_summary,
            replan_reason=replan_reason,
            steps=steps,
        )
        new_ver = deps.store.save_task_graph(job_id, graph_obj)

        deps.logger.log(
            job_id=job_id,
            simulated_day=sim_day,
            actor="planner",
            action_type="replan" if prev_plan_version > 0 else "plan",
            status="EXECUTED",
            request={"objective": job["objective"], "replan_reason": replan_reason},
            response={
                "plan_version": new_ver,
                "step_count": len(steps),
                "steps": [f"{s.step_id}:{s.step_kind}:{s.target_name}" for s in steps],
            },
            latency_ms=lat_ms,
        )

        return {
            "plan_version": new_ver,
            "needs_replan": False,
            "replan_reason": None,
            "state_digest": deps.store.build_state_digest(job_id),
            "active_route": "router",
            "messages": [
                AIMessage(
                    content=f"Planner created plan v{new_ver} with {len(steps)} steps ({replan_reason or 'initial'})."
                )
            ],
        }

    return planner
