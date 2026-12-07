"""Executor nodes: read-only workspace tools, grounded synthesis, and MCP specialist caller with bounded retries."""
from __future__ import annotations

import json
import time
from typing import Any

from pydantic import BaseModel, Field

from src.llm.client import StructuredOutputEscalationError
from src.orchestrator.state import AgentState, OrchestratorDeps
from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.tools.fault_injector import TransientToolError
from src.tools.workspace import (
    evaluate_vendor_quotations_and_bids,
    list_workspace_files,
    query_project_postgres,
    read_bids_index,
    read_delayed_deliveries,
    read_excel,
    read_inbox,
    read_pdf,
    read_project_overview,
    read_schedule,
    read_submittal_log,
    read_vendors,
    search_workspace_rag,
)


class SynthesisOutput(BaseModel):
    summary: str
    key_findings: list[str] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    missing_data: list[str] = Field(default_factory=list)
    citations: list[SourceCitation] = Field(default_factory=list)
    confidence: ConfidenceAssessment


def _run_read_tool(
    target: str,
    inputs: dict[str, Any],
    deps: OrchestratorDeps,
    as_of_date: str,
    job_id: str = "pdf-read",
) -> dict[str, Any]:
    if target == "list_workspace_files":
        return list_workspace_files(deps.data_dir)
    if target == "read_vendors":
        return read_vendors(deps.data_dir)
    if target == "read_submittal_log":
        return read_submittal_log(
            deps.data_dir,
            as_of_date=inputs.get("as_of_date", as_of_date),
            status_filter=inputs.get("status_filter"),
            overdue_gt_days=inputs.get("overdue_gt_days"),
            package_id=inputs.get("package_id"),
            spec_section_prefix=inputs.get("spec_section_prefix"),
        )
    if target == "read_schedule":
        return read_schedule(
            deps.data_dir,
            package_id=inputs.get("package_id"),
            critical_only=bool(inputs.get("critical_only", False)),
            activity_id=inputs.get("activity_id"),
        )
    if target == "read_inbox":
        return read_inbox(
            deps.data_dir,
            related_entity=inputs.get("related_entity"),
            vendor_id=inputs.get("vendor_id"),
            email_id=inputs.get("email_id"),
        )
    if target == "read_pdf":
        rel = inputs.get("rel_path") or inputs.get("document") or inputs.get("path")
        if not rel:
            raise ValueError("read_pdf requires 'rel_path' argument.")
        return read_pdf(
            deps.data_dir,
            rel,
            page=inputs.get("page"),
            llm_client=deps.llm,
            job_id=job_id,
        )
    if target == "read_excel":
        rel = inputs.get("rel_path") or inputs.get("document") or inputs.get("path")
        if not rel:
            raise ValueError("read_excel requires 'rel_path' argument.")
        return read_excel(
            deps.data_dir,
            rel,
            sheet_name=inputs.get("sheet_name"),
            filter_column=inputs.get("filter_column"),
            filter_value=inputs.get("filter_value"),
            limit=int(inputs.get("limit", 100)),
        )
    if target == "query_project_postgres":
        tbl = inputs.get("table_name") or "materials_bom"
        return query_project_postgres(
            deps.store,
            deps.data_dir,
            table_name=str(tbl),
            where_filters=inputs.get("where_filters"),
            min_filters=inputs.get("min_filters"),
            max_filters=inputs.get("max_filters"),
            text_search=inputs.get("text_search"),
            limit=int(inputs.get("limit", 50)),
        )
    if target == "search_workspace_rag":
        return search_workspace_rag(
            deps.store,
            deps.data_dir,
            query=str(inputs.get("query") or ""),
            limit=int(inputs.get("limit", 6)),
            source_table=inputs.get("source_table"),
        )
    if target == "read_bids_index":
        return read_bids_index(deps.data_dir, package_id=inputs.get("package_id"))
    if target == "read_project_overview":
        return read_project_overview(deps.store, deps.data_dir, session_id=str(inputs.get("session_id") or "CHAT-ALPHA-MAIN"))
    if target == "read_delayed_deliveries":
        return read_delayed_deliveries(
            deps.store,
            deps.data_dir,
            gt_days=inputs.get("gt_days"),
            as_of_date=str(inputs.get("as_of_date") or as_of_date),
        )
    if target == "evaluate_vendor_quotations_and_bids":
        return evaluate_vendor_quotations_and_bids(
            deps.store,
            deps.data_dir,
            budget_limit_inr=inputs.get("budget_limit_inr"),
            target_date=inputs.get("target_date"),
            job_id=inputs.get("job_id"),
        )
    if target == "check_overdue_rfq_vendors":
        from src.tools.vendor_mail import check_overdue_rfq_vendors

        return check_overdue_rfq_vendors(
            deps.store,
            deps.data_dir,
            job_id=inputs.get("job_id"),
            rfq_batch_id=inputs.get("rfq_batch_id"),
            force_flag_pending=bool(inputs.get("force", True)),
        )
    if target == "investigate_delivery_delay":
        from src.chat.procurement_intelligence import investigate_delivery_delay

        return investigate_delivery_delay(
            deps.store,
            deps.data_dir,
            material_id=inputs.get("material_id"),
            vendor_id=inputs.get("vendor_id"),
            po_number=inputs.get("po_number"),
            query=str(inputs.get("query") or ""),
            session_id=str(inputs.get("session_id") or "CHAT-ALPHA-MAIN"),
            as_of_date=as_of_date,
        )
    if target == "compare_vendors_and_mitigations":
        from src.chat.procurement_intelligence import (
            build_mitigation_options,
            compare_compatible_vendors,
            investigate_delivery_delay,
        )

        d_info = investigate_delivery_delay(
            deps.store,
            deps.data_dir,
            material_id=inputs.get("material_id"),
            vendor_id=inputs.get("vendor_id"),
            query=str(inputs.get("query") or ""),
            session_id=str(inputs.get("session_id") or "CHAT-ALPHA-MAIN"),
            as_of_date=as_of_date,
        )
        comp = compare_compatible_vendors(
            deps.store,
            deps.data_dir,
            material_id=inputs.get("material_id"),
            vendor_id=inputs.get("vendor_id"),
            query=str(inputs.get("query") or ""),
            budget_limit_inr=inputs.get("budget_limit_inr"),
            target_delivery_date=inputs.get("target_delivery_date"),
            required_quantity=inputs.get("required_quantity"),
            session_id=str(inputs.get("session_id") or "CHAT-ALPHA-MAIN"),
            as_of_date=as_of_date,
        )
        opts = build_mitigation_options(d_info, comp) if d_info.get("found") else []
        return {"comparison": comp, "mitigation_options": opts}
    if target == "search_vendor_catalog":
        from src.storage.ecosystem_store import EcosystemStore

        eco = EcosystemStore(deps.store, deps.data_dir)
        items = eco.list_catalog(
            category=inputs.get("category"),
            material_id=inputs.get("material_id"),
            vendor_id=inputs.get("vendor_id"),
            query=inputs.get("query"),
        )
        return {"count": len(items), "catalog": items[:30]}
    if target == "evaluate_product_sourcing":
        from src.sourcing.decision_engine import evaluate_sourcing_request
        from src.sourcing.requirement_parser import parse_purchase_requirement
        from src.storage.ecosystem_store import EcosystemStore

        eco = EcosystemStore(deps.store, deps.data_dir)
        req_obj = parse_purchase_requirement(str(inputs.get("query") or ""), as_of_date=as_of_date)
        return evaluate_sourcing_request(eco, req_obj, rfq_id=inputs.get("rfq_id"), as_of_date=as_of_date)
    if target == "rank_project_vendors":
        from src.chat.vendor_ranking import evaluate_project_vendor_ranking

        return evaluate_project_vendor_ranking(
            deps.store,
            deps.data_dir,
            project_id=inputs.get("project_id"),
            delivery_weight=float(inputs.get("delivery_weight", 0.60)),
            communication_weight=float(inputs.get("communication_weight", 0.40)),
            as_of_date=str(inputs.get("as_of_date") or as_of_date),
        )
    raise ValueError(f"Unknown read_tool: {target}")


def make_tool_executor_node(deps: OrchestratorDeps):
    def tool_executor(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        step_id = state["active_step_id"]
        assert step_id is not None
        job = deps.store.get_job(job_id)
        assert job is not None
        plan_ver = int(job["plan_version"])
        sim_day = int(job["current_sim_day"])
        as_of_date = job["as_of_date"]

        step = deps.store.get_step(job_id, step_id, plan_ver)
        assert step is not None
        target = step["target_name"]
        inputs = dict(step.get("inputs") or {})
        max_retries = int(step.get("max_retries", deps.settings.max_step_retries))

        # Grounded synthesis step (strong LLM combining verified SQLite facts)
        if step["step_kind"] == "synthesis" or target == "synthesize":
            # Grounded synthesis step (combines ALL verified upstream specialist/tool findings & checks objective completeness)
            t0 = time.perf_counter()
            prior_steps = deps.store.get_latest_steps(job_id)
            prior_facts = []
            covered_objectives: list[str] = []
            for s in prior_steps:
                if s["status"] not in ("VERIFIED", "EXECUTED") or not s.get("output"):
                    continue
                out_s = s["output"] if isinstance(s["output"], dict) else {}
                compact_findings: Any = None
                if isinstance(out_s, dict):
                    if out_s.get("findings"):
                        compact_findings = out_s["findings"][:12]
                    elif out_s.get("ranked_risks"):
                        compact_findings = out_s["ranked_risks"][:8]
                    elif out_s.get("delayed_deliveries"):
                        compact_findings = out_s["delayed_deliveries"][:8]
                    elif out_s.get("ranked_vendors"):
                        compact_findings = out_s["ranked_vendors"][:6]
                    if out_s.get("budget_and_spend") or out_s.get("building_progress"):
                        budget_block = {
                            "budget_and_spend": out_s.get("budget_and_spend"),
                            "timeline": out_s.get("timeline"),
                        }
                        compact_findings = (
                            {"findings": compact_findings, **budget_block}
                            if compact_findings
                            else budget_block
                        )
                prior_facts.append(
                    {
                        "step_id": s["step_id"],
                        "step_kind": s["step_kind"],
                        "actor": s["target_name"],
                        "status": s["status"],
                        "summary": s["output_summary"],
                        "compact_findings": compact_findings or out_s,
                    }
                )
                # Verify substantive payload evidence rather than marking covered on tool name alone
                findings_list = out_s.get("findings") if isinstance(out_s.get("findings"), list) else []
                finding_cats = {
                    str(f.get("category") or f.get("finding_type") or f.get("risk_category") or "").upper()
                    for f in findings_list
                    if isinstance(f, dict)
                }
                ranked_list = out_s.get("ranked_risks") if isinstance(out_s.get("ranked_risks"), list) else []
                delayed_list = out_s.get("delayed_deliveries") if isinstance(out_s.get("delayed_deliveries"), list) else []
                if delayed_list or bool(finding_cats & {"SUPPLY_DELAY", "DELAY", "PROCUREMENT_DELAY"}) or any(
                    isinstance(r, dict) and str(r.get("category") or "").upper() in {"SUPPLY_DELAY", "PROCUREMENT_DELAY"}
                    for r in ranked_list
                ):
                    covered_objectives.append("procurement_delays")
                if (
                    bool(finding_cats & {"APPROVAL_BLOCKER", "MISSING_APPROVAL", "COMPLIANCE_GAP"})
                    or out_s.get("missing_approvals")
                    or out_s.get("missing_documents")
                    or any(isinstance(f, dict) and str(f.get("submittal_id") or "").startswith("SUB-") for f in findings_list)
                    or any(
                        isinstance(r, dict) and str(r.get("category") or "").upper() == "APPROVAL_BLOCKER"
                        for r in ranked_list
                    )
                ):
                    covered_objectives.append("missing_approvals")
                budget_blk = out_s.get("budget_and_spend")
                if (
                    (isinstance(budget_blk, dict) and any(budget_blk.get(k) is not None for k in ("total_budget_inr", "budget_inr", "committed_inr", "package_breakdown", "variance_inr")))
                    or bool(finding_cats & {"COST_OVERRUN", "BUDGET_OVERRUN", "FINANCIAL_EXPOSURE"})
                    or out_s.get("overruns")
                    or out_s.get("packages_over_budget")
                    or any(
                        isinstance(r, dict) and str(r.get("category") or "").upper() in {"COST_OVERRUN", "BUDGET_OVERRUN", "FINANCIAL_EXPOSURE"}
                        for r in ranked_list
                    )
                ):
                    covered_objectives.append("budget_overruns")
                timeline_blk = out_s.get("timeline")
                if (
                    (isinstance(timeline_blk, dict) and any(timeline_blk.get(k) for k in ("contract_finish_date", "forecast_finish_date", "critical_path_activities", "schedule_variance_days")))
                    or out_s.get("critical_path_activities")
                    or any(isinstance(d, dict) and (d.get("activity_id") or d.get("critical_path") is not None or d.get("delay_days")) for d in delayed_list)
                ):
                    covered_objectives.append("schedule_dependencies")
                if ranked_list or len(findings_list) >= 2:
                    covered_objectives.append("risk_prioritization")
                if out_s.get("ranked_vendors") or out_s.get("compatible_vendors") or any(
                    isinstance(f, dict) and (f.get("recommended_action") or f.get("mitigation_options"))
                    for f in (findings_list + ranked_list)
                ):
                    covered_objectives.append("mitigation_recommendations")
            req_objs = list(state.get("required_objectives") or [])
            missing_objs = [ro for ro in req_objs if ro not in set(covered_objectives)]
            cits = [c.model_dump() for c in deps.store.get_citations(job_id)]
            conflicts = [c.model_dump() for c in deps.store.get_disagreements(job_id)]
            try:
                synth = deps.llm.call_structured(
                    schema=SynthesisOutput,
                    system_prompt=(
                        "You synthesize verified construction procurement findings from MULTIPLE specialists and tools into a coherent executive analysis. "
                        "STRICT RULES: Combine findings across procurement, approvals, budget, and schedule dependencies without dropping earlier specialist outputs. "
                        "Never fabricate vendors, models, numbers, dates, or citations. "
                        "Copy exact verified citations from VERIFIED_CITATIONS only. Flag any missing data honestly."
                    ),
                    user_prompt=(
                        f"OBJECTIVE: {job['objective']}\n"
                        f"FOCUS: {inputs.get('focus', step['description'])}\n"
                        f"COMPLETENESS: covered={sorted(set(covered_objectives))}, missing={missing_objs}\n\n"
                        f"FINDINGS:\n{json.dumps(prior_facts, separators=(',', ':'), default=str)[:5500]}\n\n"
                        f"CONFLICTS:{json.dumps(conflicts, separators=(',', ':'), default=str)[:1000]}\n\n"
                        f"VERIFIED_CITATIONS:{json.dumps([{k: (v[:120] if k == 'excerpt' and isinstance(v, str) else v) for k, v in c.items()} for c in cits[:12]], separators=(',', ':'), default=str)}"
                    ),
                    tier="cheap",
                    job_id=job_id,
                    node_name="synthesis",
                    step_id=step_id,
                )
            except (StructuredOutputEscalationError, Exception) as exc:
                verified_lines = [
                    f"{pf['actor']}: {pf['summary']}"
                    for pf in prior_facts
                    if pf.get("summary")
                ]
                synth = SynthesisOutput(
                    summary="; ".join(verified_lines) if verified_lines else f"Completed {len(prior_facts)} verified step(s).",
                    key_findings=verified_lines or [f"Verified {len(prior_facts)} step output(s) in PostgreSQL."],
                    confidence=ConfidenceAssessment(
                        score=0.84 if not missing_objs else 0.76,
                        rationale=f"Deterministic multi-agent aggregation from {len(prior_facts)} verified step output(s) (LLM fallback: {str(exc)[:100]}).",
                        missing_data=[f"Uncovered objective domain: {m}" for m in missing_objs],
                        requires_human_handoff=False,
                    ),
                    citations=[SourceCitation.model_validate(c) for c in cits[:12]],
                )
            lat_ms = int((time.perf_counter() - t0) * 1000)
            if missing_objs and isinstance(synth.confidence, ConfidenceAssessment):
                existing_md = list(synth.confidence.missing_data or [])
                for mo in missing_objs:
                    tag = f"Incomplete objective evidence: {mo}"
                    if tag not in existing_md:
                        existing_md.append(tag)
                synth.confidence.missing_data = existing_md
                cov_ratio = len(set(covered_objectives) & set(req_objs)) / max(1, len(req_objs))
                synth.confidence.score = round(min(float(synth.confidence.score), 0.72 + 0.16 * cov_ratio), 2)
            out_dict = synth.model_dump()
            deps.logger.log(
                job_id=job_id,
                step_id=step_id,
                simulated_day=sim_day,
                actor="tool:synthesize",
                action_type="synthesis",
                status="EXECUTED",
                request=inputs,
                response={"summary": synth.summary, "confidence": synth.confidence.score, "covered_objectives": sorted(set(covered_objectives))},
                latency_ms=lat_ms,
            )
            return {
                "last_raw_output": out_dict,
                "completed_objectives": sorted(set(covered_objectives)),
                "aggregated_evidence": {"prior_actors": [pf["actor"] for pf in prior_facts], "missing_objectives": missing_objs},
                "error_message": None,
            }

        # Deterministic workspace read tool with bounded transient retry
        last_err: Exception | None = None
        for attempt in range(max_retries + 1):
            t0 = time.perf_counter()
            try:
                out = _run_read_tool(target, inputs, deps, as_of_date, job_id=job_id)
                lat_ms = int((time.perf_counter() - t0) * 1000)
                deps.logger.log(
                    job_id=job_id,
                    step_id=step_id,
                    simulated_day=sim_day,
                    actor=f"tool:{target}",
                    action_type="read_tool",
                    status="EXECUTED",
                    request=inputs,
                    response={"keys": list(out.keys()), "attempt": attempt + 1},
                    latency_ms=lat_ms,
                )
                return {"last_raw_output": out, "error_message": None}
            except TransientToolError as exc:
                last_err = exc
                lat_ms = int((time.perf_counter() - t0) * 1000)
                deps.store.update_step(job_id, step_id, plan_ver, retry_count=attempt + 1)
                deps.logger.log(
                    job_id=job_id,
                    step_id=step_id,
                    simulated_day=sim_day,
                    actor=f"tool:{target}",
                    action_type="read_tool",
                    status="FAILED",
                    request=inputs,
                    response={"error": str(exc), "attempt": attempt + 1, "retrying": attempt < max_retries},
                    latency_ms=lat_ms,
                )
                if attempt < max_retries:
                    time.sleep(0.15 * (attempt + 1))
                    continue
            except Exception as exc:
                last_err = exc
                lat_ms = int((time.perf_counter() - t0) * 1000)
                deps.logger.log(
                    job_id=job_id,
                    step_id=step_id,
                    simulated_day=sim_day,
                    actor=f"tool:{target}",
                    action_type="read_tool",
                    status="FAILED",
                    request=inputs,
                    response={"error": str(exc), "attempt": attempt + 1},
                    latency_ms=lat_ms,
                )
                break

        deps.store.update_step(
            job_id,
            step_id,
            plan_ver,
            status="FAILED",
            output_summary=f"Read tool '{target}' failed: {last_err}",
        )
        return {
            "last_raw_output": None,
            "error_message": str(last_err),
            "needs_replan": True,
            "replan_reason": f"Tool '{target}' failed after retries: {last_err}",
        }

    return tool_executor


def _call_specialist_sync(
    *,
    specialist_id: str,
    tool_name: Any,
    inputs: dict[str, Any],
    eff_scope_query: str,
    job: dict[str, Any],
    deps: OrchestratorDeps,
) -> dict[str, Any]:
    if specialist_id == "risk-assessment-agent":
        from src.specialists.risk_assessment_server import compute_project_risks

        return compute_project_risks(
            scope_query=eff_scope_query,
            as_of_date=str(inputs.get("as_of_date") or job["as_of_date"]),
            delay_gt_days=inputs.get("delay_gt_days"),
            budget_limit_inr=inputs.get("budget_limit_inr"),
            package_id=inputs.get("package_id"),
            data_dir=deps.data_dir,
            store=deps.store,
        ).model_dump()
    if specialist_id == "document-intelligence-agent":
        from src.specialists.document_intelligence_server import inspect_documents_and_knowledge

        return inspect_documents_and_knowledge(
            query=eff_scope_query,
            as_of_date=str(inputs.get("as_of_date") or job["as_of_date"]),
            rel_path=inputs.get("rel_path"),
            category=inputs.get("category"),
            data_dir=deps.data_dir,
            store=deps.store,
        ).model_dump()
    if specialist_id == "schedule-risk-scorer":
        from src.specialists.risk_scorer_server import (
            compute_package_delivery_risk,
            compute_submittal_schedule_risk,
        )

        if tool_name == "score_package_delivery_risk" or "package_id" in inputs:
            return compute_package_delivery_risk(
                package_id=str(inputs.get("package_id") or "PKG-SWG-480V"),
                target_date=str(inputs.get("target_date") or job.get("as_of_date") or "2027-03-15"),
                data_dir=deps.data_dir,
            ).model_dump()
        return compute_submittal_schedule_risk(
            as_of_date=str(inputs.get("as_of_date") or job["as_of_date"]),
            overdue_gt_days=int(inputs.get("overdue_gt_days") or 7),
            data_dir=deps.data_dir,
        ).model_dump()
    if specialist_id == "bid-leveling-specialist":
        from src.specialists.bid_leveling_server import level_bids_for_package

        return level_bids_for_package(
            package_id=str(inputs.get("package_id") or "PKG-SWG-480V"),
            budget_limit_inr=inputs.get("budget_limit_inr"),
            target_date=inputs.get("target_date"),
            data_dir=deps.data_dir,
        ).model_dump()
    if specialist_id == "spec-compliance-checker":
        from src.specialists.compliance_server import evaluate_compliance

        return evaluate_compliance(
            entity_id=str(inputs.get("entity_id") or "BID-001"),
            spec_doc_path=str(inputs.get("spec_doc_path") or "specs/SPEC-26-24-13-480V-Switchgear.pdf"),
            submittal_doc_path=str(inputs.get("submittal_doc_path") or "submittals/SUB-001.pdf"),
            data_dir=deps.data_dir,
        ).model_dump()
    if specialist_id == "vendor-comms-drafter":
        from src.specialists.comms_drafter_server import draft_followup_email

        try:
            return draft_followup_email(
                entity_id=str(inputs.get("entity_id") or "SUB-004"),
                purpose=str(inputs.get("purpose") or "chase_overdue_submittal"),  # type: ignore[arg-type]
                as_of_date=str(inputs.get("as_of_date") or job["as_of_date"]),
                data_dir=deps.data_dir,
            ).model_dump()
        except Exception:
            return deps.registry.call_specialist(specialist_id, tool_name, inputs)
    return deps.registry.call_specialist(specialist_id, tool_name, inputs)


def make_specialist_caller_node(deps: OrchestratorDeps):
    def specialist_caller(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        step_id = state["active_step_id"]
        assert step_id is not None
        job = deps.store.get_job(job_id)
        assert job is not None
        plan_ver = int(job["plan_version"])
        sim_day = int(job["current_sim_day"])

        step = deps.store.get_step(job_id, step_id, plan_ver)
        assert step is not None
        specialist_id = step["target_name"]
        tool_name = step.get("tool_name")
        inputs = dict(step.get("inputs") or {})
        max_retries = int(step.get("max_retries", deps.settings.max_step_retries))

        # Share compact verified upstream findings so specialists collaborate rather than running in isolation
        upstream_steps = [
            ps for ps in deps.store.get_latest_steps(job_id)
            if ps["status"] in ("VERIFIED", "EXECUTED") and ps["step_id"] != step_id and ps.get("output_summary")
        ]
        upstream_context_note = "; ".join(f"{ps['step_id']} ({ps['target_name']}): {ps['output_summary']}" for ps in upstream_steps)[:1200]
        eff_scope_query = str(inputs.get("scope_query") or inputs.get("query") or job["objective"])
        if upstream_context_note and "[Upstream Findings:" not in eff_scope_query:
            eff_scope_query = f"{eff_scope_query} [Upstream Findings: {upstream_context_note}]"

        last_err: Exception | None = None
        for attempt in range(max_retries + 1):
            t0 = time.perf_counter()
            try:
                out = _call_specialist_sync(
                    specialist_id=specialist_id,
                    tool_name=tool_name,
                    inputs=inputs,
                    eff_scope_query=eff_scope_query,
                    job=job,
                    deps=deps,
                )
                lat_ms = int((time.perf_counter() - t0) * 1000)
                deps.logger.log(
                    job_id=job_id,
                    step_id=step_id,
                    simulated_day=sim_day,
                    actor=f"specialist:{specialist_id}",
                    action_type="specialist_call",
                    status="EXECUTED",
                    request={
                        "tool": tool_name,
                        "inputs": inputs,
                        "resolved_scope": eff_scope_query,
                        "upstream_steps": [ps["step_id"] for ps in upstream_steps],
                    },
                    response={
                        "specialist_id": out.get("specialist_id", specialist_id),
                        "confidence": (out.get("confidence") or {}).get("score"),
                        "attempt": attempt + 1,
                    },
                    latency_ms=lat_ms,
                )
                return {"last_raw_output": out, "error_message": None}
            except Exception as exc:
                last_err = exc
                lat_ms = int((time.perf_counter() - t0) * 1000)
                deps.store.update_step(job_id, step_id, plan_ver, retry_count=attempt + 1)
                deps.logger.log(
                    job_id=job_id,
                    step_id=step_id,
                    simulated_day=sim_day,
                    actor=f"specialist:{specialist_id}",
                    action_type="specialist_call",
                    status="FAILED",
                    request={"tool": tool_name, "inputs": inputs},
                    response={"error": str(exc), "attempt": attempt + 1},
                    latency_ms=lat_ms,
                )
                if attempt < max_retries:
                    time.sleep(0.2 * (attempt + 1))
                    continue

        deps.store.update_step(
            job_id,
            step_id,
            plan_ver,
            status="FAILED",
            output_summary=f"Specialist '{specialist_id}' failed: {last_err}",
        )
        return {
            "last_raw_output": None,
            "error_message": str(last_err),
            "needs_replan": True,
            "replan_reason": f"Specialist '{specialist_id}' failed after retries: {last_err}",
        }

    return specialist_caller


def make_parallel_batch_executor_node(deps: OrchestratorDeps):
    def parallel_executor(state: AgentState) -> dict[str, Any]:
        from concurrent.futures import ThreadPoolExecutor, as_completed
        from src.chat.stream_context import emit_stream_event, get_stream_emitter, set_stream_emitter

        job_id = state["job_id"]
        batch_ids = list(state.get("active_batch_step_ids") or [])
        job = deps.store.get_job(job_id)
        assert job is not None
        plan_ver = int(job["plan_version"])
        sim_day = int(job["current_sim_day"])
        as_of_date = str(job["as_of_date"])

        all_steps = deps.store.get_latest_steps(job_id)
        step_by_id = {s["step_id"]: s for s in all_steps}
        upstream_steps = [
            ps
            for ps in all_steps
            if ps["status"] in ("VERIFIED", "EXECUTED") and ps["step_id"] not in set(batch_ids) and ps.get("output_summary")
        ]
        upstream_context_note = "; ".join(
            f"{ps['step_id']} ({ps['target_name']}): {ps['output_summary']}" for ps in upstream_steps
        )[:1200]
        parent_emitter = get_stream_emitter()

        def _exec_one(sid: str) -> tuple[str, dict[str, Any]]:
            set_stream_emitter(parent_emitter)
            step = step_by_id.get(sid)
            if not step:
                return sid, {"raw": None, "error": f"Step {sid} not found"}
            kind = step["step_kind"]
            target = step["target_name"]
            tool_name = step.get("tool_name")
            inputs = dict(step.get("inputs") or {})
            max_retries = int(step.get("max_retries", deps.settings.max_step_retries))
            eff_scope_query = str(inputs.get("scope_query") or inputs.get("query") or job["objective"])
            if upstream_context_note and "[Upstream Findings:" not in eff_scope_query:
                eff_scope_query = f"{eff_scope_query} [Upstream Findings: {upstream_context_note}]"

            last_err: Exception | None = None
            for attempt in range(max_retries + 1):
                t0 = time.perf_counter()
                try:
                    if kind == "specialist":
                        out = _call_specialist_sync(
                            specialist_id=target,
                            tool_name=tool_name,
                            inputs=inputs,
                            eff_scope_query=eff_scope_query,
                            job=job,
                            deps=deps,
                        )
                    else:
                        out = _run_read_tool(target, inputs, deps, as_of_date, job_id=job_id)
                    lat_ms = int((time.perf_counter() - t0) * 1000)
                    deps.logger.log(
                        job_id=job_id,
                        step_id=sid,
                        simulated_day=sim_day,
                        actor=f"specialist:{target}" if kind == "specialist" else f"tool:{target}",
                        action_type="specialist_call" if kind == "specialist" else "read_tool",
                        status="EXECUTED",
                        request={
                            "tool": tool_name or target,
                            "inputs": inputs,
                            "resolved_scope": eff_scope_query,
                            "upstream_steps": [ps["step_id"] for ps in upstream_steps],
                            "parallel_batch": True,
                            "attempt": attempt + 1,
                        },
                        response={"keys": list(out.keys())[:10], "attempt": attempt + 1},
                        latency_ms=lat_ms,
                    )
                    emit_stream_event("progress", {"mode": "steps", "label": f"Completed {target}..."})
                    return sid, {"raw": out, "error": None}
                except Exception as exc:
                    last_err = exc
                    if attempt < max_retries:
                        time.sleep(0.15 * (attempt + 1))
                        continue
            deps.store.update_step(
                job_id,
                sid,
                plan_ver,
                status="FAILED",
                output_summary=f"{kind} '{target}' failed: {last_err}",
            )
            return sid, {"raw": None, "error": str(last_err)}

        results_map: dict[str, dict[str, Any]] = {}
        first_err: str | None = None
        any_failed = False
        if batch_ids:
            with ThreadPoolExecutor(max_workers=min(4, len(batch_ids))) as pool:
                futs = {pool.submit(_exec_one, sid): sid for sid in batch_ids}
                for fut in as_completed(futs):
                    sid, payload = fut.result()
                    results_map[sid] = payload
                    if payload.get("error"):
                        any_failed = True
                        if first_err is None:
                            first_err = str(payload["error"])

        return {
            "batch_raw_outputs": results_map,
            "last_raw_output": None,
            "error_message": first_err,
            "needs_replan": any_failed,
            "replan_reason": f"Parallel batch failure: {first_err}" if first_err else None,
        }

    return parallel_executor
