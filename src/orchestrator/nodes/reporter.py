"""Reporter node: compiles verified, source-cited JobReport JSON and next-day PM brief from SQLite."""
from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field

from src.orchestrator.state import AgentState, OrchestratorDeps
from src.schemas.common import ConfidenceAssessment
from src.schemas.governance import VerificationRecord
from src.schemas.report import JobReport, StepExecutionTrailItem


class ExecutiveBriefOutput(BaseModel):
    executive_summary: str = Field(..., description="Concise 3-5 sentence PM morning brief grounded strictly in verified outputs.")
    recommended_next_day_actions: list[str] = Field(
        ..., description="Concrete prioritized actions a site PM or procurement lead can execute tomorrow morning."
    )


def make_reporter_node(deps: OrchestratorDeps):
    def reporter(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        job = deps.store.get_job(job_id)
        assert job is not None
        sim_day = int(job["current_sim_day"])

        plan_versions = deps.store.get_all_plan_versions(job_id)
        latest_steps = deps.store.get_latest_steps(job_id)
        action_logs = deps.store.get_action_logs(job_id)
        disagreements = deps.store.get_disagreements(job_id)
        approvals = deps.store.list_approvals(job_id)
        citations = deps.store.get_citations(job_id)
        telemetry = deps.store.get_run_telemetry(job_id)

        trail: list[StepExecutionTrailItem] = []
        verifications: list[VerificationRecord] = []
        structured_findings: dict[str, Any] = {}
        missing_flags: list[str] = []
        conf_scores: list[float] = []

        # Collect execution trail across all plan versions
        conn = deps.store._connect()
        try:
            all_step_rows = conn.execute(
                "SELECT * FROM task_steps WHERE job_id = ? ORDER BY plan_version ASC, created_at ASC, step_id ASC", (job_id,)
            ).fetchall()
        finally:
            conn.close()

        for r in all_step_rows:
            d = deps.store._deserialize_step(dict(r))
            actor = f"specialist:{d['target_name']}" if d["step_kind"] == "specialist" else d["target_name"]
            out = d.get("output")
            cits_cnt = len(out.get("citations", [])) if isinstance(out, dict) and isinstance(out.get("citations"), list) else 0
            trail.append(
                StepExecutionTrailItem(
                    step_id=d["step_id"],
                    plan_version=int(d["plan_version"]),
                    title=d["title"],
                    step_kind=d["step_kind"],
                    actor=actor,
                    status=d["status"],
                    confidence=d.get("confidence"),
                    idempotency_key=d.get("idempotency_key"),
                    output_summary=d.get("output_summary"),
                    citations_count=cits_cnt,
                )
            )
            if d.get("verification"):
                try:
                    verifications.append(VerificationRecord.model_validate(d["verification"]))
                except Exception:
                    pass
            if d.get("confidence") is not None:
                conf_scores.append(float(d["confidence"]))
            if isinstance(out, dict):
                if out.get("specialist_id"):
                    key = f"{out['specialist_id']}_{d['step_id']}"
                    structured_findings[key] = out
                elif d["step_kind"] == "synthesis":
                    structured_findings[f"synthesis_{d['step_id']}"] = out
                conf = out.get("confidence")
                if isinstance(conf, dict):
                    for md in conf.get("missing_data") or []:
                        if md not in missing_flags:
                            missing_flags.append(md)

        executed_actions = [
            {
                "log_id": a["log_id"],
                "simulated_day": a["simulated_day"],
                "step_id": a["step_id"],
                "action_type": a["action_type"],
                "idempotency_key": a["idempotency_key"],
                "approval_id": a["approval_id"],
                "response": a["response"],
                "created_at": a["created_at"],
            }
            for a in action_logs
            if a["status"] == "EXECUTED" and a.get("idempotency_key")
        ]
        skipped_dups = [
            {
                "log_id": a["log_id"],
                "simulated_day": a["simulated_day"],
                "step_id": a["step_id"],
                "action_type": a["action_type"],
                "idempotency_key": a["idempotency_key"],
                "response": a["response"],
            }
            for a in action_logs
            if a["status"] == "SKIPPED_DUPLICATE"
        ]
        pending_handoffs = [a for a in approvals if a.status == "PENDING"]

        overall_score = round(min(conf_scores), 2) if conf_scores else 0.85
        if missing_flags:
            overall_score = min(overall_score, 0.82)
        if any(d.status == "ESCALATED_TO_HUMAN" for d in disagreements):
            overall_score = min(overall_score, 0.60)
        if telemetry.degraded_calls > 0:
            overall_score = round(
                max(0.20, overall_score - deps.settings.llm_degraded_confidence_penalty), 2
            )
            missing_flags.append(
                f"LLM fallback occurred ({telemetry.degraded_calls} call(s) degraded from strong to cheap model; confidence penalized -{deps.settings.llm_degraded_confidence_penalty:.2f})."
            )

        # Reuse verified synthesis summary when already computed; invoke reporter LLM only when no prior synthesis ran
        digest = deps.store.build_state_digest(job_id)
        prior_synth = [
            s for s in latest_steps
            if s.get("step_kind") == "synthesis" and s.get("status") == "VERIFIED" and s.get("output_summary")
        ]
        if prior_synth:
            last_out = prior_synth[-1].get("output") or {}
            full_sum = last_out.get("summary") if isinstance(last_out, dict) else None
            exec_summary = str(full_sum or prior_synth[-1]["output_summary"])
            next_actions = (
                [f"Approve {len(pending_handoffs)} pending human action(s) when ready."]
                if pending_handoffs
                else [f"Verified across {len(verifications)} step(s) and {len(citations)} citation(s)."]
            )
        else:
            try:
                brief = deps.llm.call_structured(
                    schema=ExecutiveBriefOutput,
                    system_prompt=(
                        "Write a crisp, actionable next-day morning brief for a construction Project Manager. "
                        "Use ONLY verified facts from the provided SQLite Job State Digest and Findings. "
                        "NEVER invent vendors, prices, dates, or model numbers. Call out any missing data or human decisions required."
                    ),
                    user_prompt=(
                        f"JOB DIGEST:\n{digest}\n\n"
                        f"STRUCTURED FINDINGS (truncated):\n{json.dumps(structured_findings, default=str)[:6500]}\n\n"
                        f"MISSING DATA FLAGS: {missing_flags}"
                    ),
                    tier="cheap",
                    job_id=job_id,
                    node_name="reporter",
                )
                exec_summary = brief.executive_summary
                next_actions = brief.recommended_next_day_actions
            except Exception:
                exec_summary = (
                    f"Completed {len(latest_steps)} planned steps across {sim_day} simulated day(s) for '{job['objective']}'. "
                    f"Executed {len(executed_actions)} approved action(s), prevented {len(skipped_dups)} duplicate(s), "
                    f"and logged {len(disagreements)} specialist disagreement(s)."
                )
                next_actions = [f"Review {len(citations)} verified citations and {len(disagreements)} disagreement(s)."]

        # Refresh telemetry after reporter LLM call
        telemetry = deps.store.get_run_telemetry(job_id)

        final_status = (
            "WAITING_HUMAN"
            if pending_handoffs
            else ("PARTIAL_HANDOFF" if any(s["status"] == "FAILED" for s in latest_steps) else "COMPLETED")
        )

        report = JobReport(
            job_id=job_id,
            objective=job["objective"],
            status=final_status,  # type: ignore[arg-type]
            simulated_days_elapsed=sim_day,
            as_of_sim_day=sim_day,
            as_of_date=job["as_of_date"],
            executive_summary=exec_summary,
            recommended_next_day_actions=next_actions,
            plan_versions=plan_versions,
            step_execution_trail=trail,
            verification_trail=verifications,
            disagreements=disagreements,
            executed_actions=executed_actions,
            skipped_duplicate_actions=skipped_dups,
            pending_human_handoffs=pending_handoffs,
            structured_findings=structured_findings,
            missing_data_flags=missing_flags,
            citations=citations,
            overall_confidence=ConfidenceAssessment(
                score=overall_score,
                rationale=(
                    f"Computed from {len(verifications)} verified steps, {len(citations)} ground-truth-checked citations, "
                    f"and {len(disagreements)} cross-specialist conflict check(s)."
                ),
                missing_data=missing_flags,
                requires_human_handoff=bool(pending_handoffs) or overall_score < float(job["confidence_threshold"]),
            ),
            telemetry=telemetry,
        )

        report_dict = report.model_dump()
        # Automatically attach structured ExecutiveReport JSON only when report/brief/audit is requested
        obj_low = str(job.get("objective") or "").lower()
        if (deps.settings.data_dir / "project.json").exists() and any(
            k in obj_low for k in ("report", "brief", "executive", "pdf", "docx", "audit")
        ):
            try:
                from src.reports.service import ExecutiveReportService

                exec_svc = ExecutiveReportService(
                    data_dir=deps.settings.data_dir,
                    store=deps.store,
                    action_logger=deps.logger,
                    llm_client=None,  # Deterministic zero-latency attachment; on-demand PDF uses full LLM narrative
                    confidence_threshold=float(job["confidence_threshold"]),
                )
                snap_for_report = {
                    "job": {k: v for k, v in job.items() if k != "final_report_json"},
                    "latest_steps": latest_steps,
                    "approvals": [a.model_dump() for a in approvals],
                    "disagreements": [d.model_dump() for d in disagreements],
                    "action_logs": action_logs,
                    "telemetry": telemetry.model_dump(),
                }
                exec_res = exec_svc.generate(job_snapshot=snap_for_report, fmt="json", use_llm=False)
                report_dict["executive_report_meta"] = {
                    "report_id": exec_res.report.meta.report_id,
                    "state_hash": exec_res.report.meta.state_hash,
                    "json_path": str(exec_res.json_path),
                    "verdict": exec_res.report.cover.verdict,
                }
            except Exception:
                pass

        deps.store.save_final_report(job_id, report_dict, status=final_status)
        deps.logger.log(
            job_id=job_id,
            simulated_day=sim_day,
            actor="reporter",
            action_type="final_report",
            status="EXECUTED",
            request={"job_id": job_id},
            response={
                "status": final_status,
                "citations": len(citations),
                "disagreements": len(disagreements),
                "executed_actions": len(executed_actions),
                "total_cost_usd": telemetry.total_cost_usd,
                "total_latency_ms": telemetry.total_latency_ms,
            },
        )
        return {"final_report": report_dict, "active_route": None}

    return reporter
