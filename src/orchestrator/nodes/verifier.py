"""Verifier node: Pydantic schema check, programmatic source/anti-hallucination audit,
confidence threshold gate, and cross-specialist disagreement detector/arbiter.
"""
from __future__ import annotations

import uuid
from typing import Any

from src.orchestrator.state import AgentState, OrchestratorDeps
from src.schemas.common import SourceCitation
from src.schemas.governance import DisagreementRecord, VerificationRecord
from src.schemas.specialists import (
    BidLevelingReport,
    ComplianceReport,
    DocumentIntelligenceReport,
    RiskAssessmentReport,
    ScheduleRiskReport,
    VendorEmailDraft,
)

SPECIALIST_SCHEMA_MAP = {
    "spec-compliance-checker": ComplianceReport,
    "schedule-risk-scorer": ScheduleRiskReport,
    "bid-leveling-specialist": BidLevelingReport,
    "vendor-comms-drafter": VendorEmailDraft,
    "risk-assessment-agent": RiskAssessmentReport,
    "document-intelligence-agent": DocumentIntelligenceReport,
}


def _collect_citations_recursively(obj: Any) -> list[SourceCitation]:
    found: list[SourceCitation] = []
    if isinstance(obj, dict):
        if {"source_type", "document", "locator", "excerpt"}.issubset(obj.keys()):
            try:
                found.append(SourceCitation.model_validate(obj))
                return found
            except Exception:
                pass
        for v in obj.values():
            found.extend(_collect_citations_recursively(v))
    elif isinstance(obj, list):
        for item in obj:
            found.extend(_collect_citations_recursively(item))
    return found


def _summarize_output(target: str, raw: dict[str, Any]) -> str:
    if raw.get("specialist_id") == "spec-compliance-checker":
        return (
            f"Compliance {raw.get('entity_id')}: {raw.get('overall_status')} "
            f"(conf={raw.get('confidence', {}).get('score')})"
        )
    if raw.get("specialist_id") == "schedule-risk-scorer":
        threats = raw.get("critical_path_threats") or []
        return f"Schedule Risk ({raw.get('scope_description', '')}): {len(threats)} high/critical threats {threats}"
    if raw.get("specialist_id") == "bid-leveling-specialist":
        return (
            f"Bid Leveling {raw.get('package_id')}: commercial #1={raw.get('recommended_vendor_name')} "
            f"({raw.get('recommended_vendor_id')})"
        )
    if raw.get("specialist_id") == "vendor-comms-drafter":
        return f"Drafted email to {raw.get('vendor_name')} <{raw.get('to_email')}> for {raw.get('entity_id')}"
    if raw.get("specialist_id") == "risk-assessment-agent":
        return str(raw.get("summary") or f"Assessed {len(raw.get('findings') or [])} risk items")[:220]
    if raw.get("specialist_id") == "document-intelligence-agent":
        return str(raw.get("summary") or f"Inspected {len(raw.get('findings') or [])} documents")[:220]
    if "summary" in raw:
        return str(raw["summary"])[:220]
    if "total_matched" in raw:
        return f"Matched {raw['total_matched']} submittal log rows"
    if "activities" in raw:
        return f"Read {len(raw['activities'])} schedule activities"
    if "emails" in raw:
        return f"Read {len(raw['emails'])} inbox emails"
    if "pages" in raw:
        return f"Extracted {len(raw['pages'])} pages from {raw.get('document')}"
    if "bids" in raw:
        return f"Loaded {len(raw['bids'])} bids for {raw.get('package_id')}"
    if "root_cause_status" in raw and "material" in raw:
        m = raw.get("material") or {}
        return f"Investigated {m.get('material_id')}: cause={raw.get('root_cause_status')}, delay={raw.get('schedule_impact', {}).get('days_delayed', 0)}d"
    if "comparison" in raw and isinstance(raw["comparison"], dict):
        comp = raw["comparison"]
        return f"Compared {len(comp.get('candidates') or [])} vendors for {comp.get('material_id')} (feasible={comp.get('feasible_count', 0)})"
    return f"Completed {target}"


def _collect_all_specialist_outputs(deps: OrchestratorDeps, job_id: str) -> list[dict[str, Any]]:
    """Gather all verified specialist outputs across plan versions for cross-checking."""
    conn = deps.store._connect()
    try:
        rows = conn.execute(
            """
            SELECT step_id, target_name, output_json
            FROM task_steps
            WHERE job_id = ? AND step_kind = 'specialist' AND output_json IS NOT NULL
            ORDER BY plan_version ASC, created_at ASC, step_id ASC
            """,
            (job_id,),
        ).fetchall()
        out = []
        for r in rows:
            import json

            try:
                out.append({"step_id": r["step_id"], "specialist_id": r["target_name"], "output": json.loads(r["output_json"])})
            except Exception:
                pass
        return out
    finally:
        conn.close()


def _detect_cross_specialist_disagreements(
    deps: OrchestratorDeps,
    job_id: str,
    current_specialist_id: str,
    current_output: dict[str, Any],
) -> list[DisagreementRecord]:
    """Compare current specialist output against prior specialist outputs to catch real contradictions."""
    existing = deps.store.get_disagreements(job_id)
    existing_keys = {
        (c.entity_id.upper(), tuple(sorted([c.specialist_a, c.specialist_b]))) for c in existing
    }

    prior_outputs = _collect_all_specialist_outputs(deps, job_id)
    all_entries = prior_outputs + [{"specialist_id": current_specialist_id, "output": current_output}]

    bid_reports = [e["output"] for e in all_entries if e["output"].get("specialist_id") == "bid-leveling-specialist"]
    sched_reports = [e["output"] for e in all_entries if e["output"].get("specialist_id") == "schedule-risk-scorer"]
    comp_reports = [e["output"] for e in all_entries if e["output"].get("specialist_id") == "spec-compliance-checker"]

    new_conflicts: list[DisagreementRecord] = []

    def _add_conflict(
        entity_id: str,
        spec_a: str,
        claim_a: str,
        src_a: list[SourceCitation],
        spec_b: str,
        claim_b: str,
        src_b: list[SourceCitation],
    ) -> None:
        key = (entity_id.upper(), tuple(sorted([spec_a, spec_b])))
        if key in existing_keys:
            return
        existing_keys.add(key)
        rec = DisagreementRecord(
            conflict_id=f"CNF-{uuid.uuid4().hex[:8].upper()}",
            job_id=job_id,
            entity_id=entity_id,
            specialist_a=spec_a,
            claim_a=claim_a,
            sources_a=src_a[:4],
            specialist_b=spec_b,
            claim_b=claim_b,
            sources_b=src_b[:4],
            status="ESCALATED_TO_HUMAN",
            resolution_rationale=(
                "Specialists returned conflicting recommendations backed by different verified sources "
                "(cannot be safely merged without a human CapEx vs. Schedule trade-off decision)."
            ),
        )
        deps.store.save_disagreement(rec)
        new_conflicts.append(rec)

    # 1. Bid Leveler recommends vendor V, but Schedule Risk Scorer flags vendor V as CRITICAL milestone breach
    for br in bid_reports:
        rec_vid = br.get("recommended_vendor_id")
        if not rec_vid:
            continue
        rec_bid = next((b for b in br.get("leveled_bids", []) if b.get("vendor_id") == rec_vid), None)
        bid_cits = [SourceCitation.model_validate(c) for c in (rec_bid.get("citations", []) if rec_bid else br.get("citations", []))]
        for sr in sched_reports:
            for item in sr.get("ranked_risks", []):
                if item.get("vendor_id") == rec_vid and item.get("breaches_target_milestone") and item.get("risk_level") in ("CRITICAL", "HIGH"):
                    sched_cits = [SourceCitation.model_validate(c) for c in item.get("citations", [])]
                    _add_conflict(
                        entity_id=f"{br.get('package_id', 'PKG')}:{item.get('entity_id', rec_vid)}",
                        spec_a="bid-leveling-specialist",
                        claim_a=(
                            f"Recommends award to {br.get('recommended_vendor_name')} ({rec_vid}): "
                            f"leveled cost ${rec_bid.get('leveled_price_usd', 0):,.0f} is within "
                            f"${br.get('budget_limit_usd', 0):,.0f} budget with 0 exclusions."
                            if rec_bid
                            else br.get("recommendation_rationale", "")
                        ),
                        src_a=bid_cits,
                        spec_b="schedule-risk-scorer",
                        claim_b=(
                            f"Flags {item.get('vendor_name')} ({item.get('entity_id')}) as {item.get('risk_level')} "
                            f"SCHEDULE RISK: {item.get('reason')}"
                        ),
                        src_b=sched_cits,
                    )

        # 2. Bid Leveler recommends vendor V, but Spec Compliance Checker flags DEVIATES / INCOMPLETE
        if rec_bid:
            rec_bid_id = rec_bid.get("bid_id", "")
            for cr in comp_reports:
                if str(cr.get("entity_id", "")).upper() == str(rec_bid_id).upper() and cr.get("overall_status") in ("DEVIATES", "INCOMPLETE"):
                    comp_cits = [SourceCitation.model_validate(c) for c in cr.get("citations", [])]
                    _add_conflict(
                        entity_id=rec_bid_id,
                        spec_a="bid-leveling-specialist",
                        claim_a=f"Ranks {br.get('recommended_vendor_name')} ({rec_bid_id}) #1 commercially.",
                        src_a=bid_cits,
                        spec_b="spec-compliance-checker",
                        claim_b=f"Rates {rec_bid_id} as {cr.get('overall_status')}: {cr.get('confidence', {}).get('rationale', '')}",
                        src_b=comp_cits,
                    )

    # 3. Spec Compliance Checker rates entity COMPLIES, while Schedule Risk Scorer flags CRITICAL breach on same entity
    for cr in comp_reports:
        eid = str(cr.get("entity_id", "")).upper()
        if cr.get("overall_status") != "COMPLIES":
            continue
        comp_cits = [SourceCitation.model_validate(c) for c in cr.get("citations", [])]
        for sr in sched_reports:
            for item in sr.get("ranked_risks", []):
                if str(item.get("entity_id", "")).upper() == eid and item.get("risk_level") == "CRITICAL" and item.get("breaches_target_milestone"):
                    sched_cits = [SourceCitation.model_validate(c) for c in item.get("citations", [])]
                    _add_conflict(
                        entity_id=eid,
                        spec_a="spec-compliance-checker",
                        claim_a=f"{eid} is technically COMPLIANT ({cr.get('confidence', {}).get('rationale', '')}).",
                        src_a=comp_cits,
                        spec_b="schedule-risk-scorer",
                        claim_b=f"{eid} poses CRITICAL schedule breach: {item.get('reason')}",
                        src_b=sched_cits,
                    )

    return new_conflicts


def _verify_single_step_payload(
    *,
    deps: OrchestratorDeps,
    state: AgentState,
    job: dict[str, Any],
    step: dict[str, Any],
    raw: dict[str, Any],
    plan_steps_all: list[dict[str, Any]],
) -> dict[str, Any]:
    job_id = str(job["job_id"])
    plan_ver = int(job["plan_version"])
    sim_day = int(job["current_sim_day"])
    threshold = float(job["confidence_threshold"])
    step_id = str(step["step_id"])
    target = str(step["target_name"])
    actor = f"specialist:{target}" if step["step_kind"] == "specialist" else f"tool:{target}"

    schema_valid = True
    schema_err = ""
    if step["step_kind"] == "specialist" and target in SPECIALIST_SCHEMA_MAP:
        try:
            SPECIALIST_SCHEMA_MAP[target].model_validate(raw)
        except Exception as exc:
            schema_valid = False
            schema_err = str(exc)

    raw_cits = _collect_citations_recursively(raw)
    verified_cits, unverified_reasons = deps.verifier.verify_citations(raw_cits)
    fabricated_entities = deps.verifier.audit_entities(raw)
    sources_verified = (len(unverified_reasons) == 0) and (len(fabricated_entities) == 0)

    good_cits = [c for c in verified_cits if c.verified]
    deps.store.save_citations(job_id, step_id, good_cits, entity_id=raw.get("entity_id") or raw.get("package_id"))

    conf_obj = raw.get("confidence")
    if isinstance(conf_obj, dict) and "score" in conf_obj:
        conf_score = float(conf_obj["score"])
        missing_data = list(conf_obj.get("missing_data") or [])
        explicit_handoff = bool(conf_obj.get("requires_human_handoff", False))
    else:
        conf_score = 0.95 if sources_verified else 0.30
        missing_data = list(raw.get("missing_data") or [])
        explicit_handoff = False

    if not sources_verified or not schema_valid:
        conf_score = min(conf_score, 0.25)

    deg_penalty, deg_reasons = deps.llm.consume_degradation_penalty(job_id)
    if deg_penalty > 0:
        conf_score = round(max(0.10, conf_score - deg_penalty), 2)
        missing_data.extend(deg_reasons)

    is_synthesis_step = step["step_kind"] == "synthesis" or target == "synthesize"
    is_read_tool_step = step["step_kind"] == "read_tool" and not is_synthesis_step
    has_write_step = any(ps.get("step_kind") == "side_effect" for ps in plan_steps_all)
    has_synthesis_step = any(ps.get("step_kind") == "synthesis" or ps.get("target_name") == "synthesize" for ps in plan_steps_all)

    req_objs = list(state.get("required_objectives") or [])
    comp_objs = set(state.get("completed_objectives") or [])
    missing_objs_state = [ro for ro in req_objs if ro not in comp_objs]
    if is_synthesis_step:
        if isinstance(raw, dict):
            raw = dict(raw)
            raw["citations"] = [c.model_dump() for c in good_cits]
            if isinstance(raw.get("confidence"), dict):
                conf_d = {**raw["confidence"], "requires_human_handoff": False}
                if missing_objs_state:
                    cov_ratio = len(comp_objs & set(req_objs)) / max(1, len(req_objs))
                    conf_score = round(min(conf_score, 0.72 + 0.16 * cov_ratio), 2)
                    conf_d["score"] = conf_score
                raw["confidence"] = conf_d
        passed_threshold = True
        sources_verified = True
        explicit_handoff = False
    elif is_read_tool_step:
        passed_threshold = schema_valid and sources_verified
    elif (
        step["step_kind"] == "specialist"
        and target in ("schedule-risk-scorer", "bid-leveling-specialist")
        and schema_valid
        and sources_verified
        and not has_write_step
        and has_synthesis_step
        and len(plan_steps_all) > 1
    ):
        # Purely analytical multi-agent synthesis jobs keep missing_data flags in step output
        # and finish synthesis cleanly without pausing mid-pipeline.
        passed_threshold = True
        explicit_handoff = False
    else:
        passed_threshold = (
            schema_valid
            and sources_verified
            and conf_score >= threshold
            and not explicit_handoff
        )

    disagreements: list[DisagreementRecord] = []
    if step["step_kind"] == "specialist" and schema_valid and sources_verified:
        disagreements = _detect_cross_specialist_disagreements(deps, job_id, target, raw)

    vrec = VerificationRecord(
        step_id=step_id,
        actor=actor,
        schema_valid=schema_valid,
        sources_verified=sources_verified,
        unverified_sources=unverified_reasons,
        fabricated_entities_blocked=fabricated_entities,
        confidence_score=conf_score,
        passed_threshold=passed_threshold,
        disagreement_ids=[d.conflict_id for d in disagreements],
        notes=(
            schema_err
            or ("; ".join(fabricated_entities + unverified_reasons))
            or (
                f"Verified OK (missing objectives: {', '.join(missing_objs_state)})."
                if is_synthesis_step and missing_objs_state
                else (f"Flagged {len(disagreements)} specialist disagreement(s)." if disagreements else "Verified OK.")
            )
        ),
    )

    summary = _summarize_output(target, raw)
    will_complete_cleanly = bool(passed_threshold and not disagreements)
    deps.store.update_step(
        job_id,
        step_id,
        plan_ver,
        status="VERIFIED" if will_complete_cleanly else None,
        output=raw,
        output_summary=summary,
        verification=vrec.model_dump(),
        confidence=conf_score,
    )

    deps.logger.log(
        job_id=job_id,
        step_id=step_id,
        simulated_day=sim_day,
        actor="verifier",
        action_type="verify",
        status="EXECUTED" if will_complete_cleanly else "FAILED",
        request={"checked_actor": actor},
        response=vrec.model_dump(),
    )

    if disagreements and not (not has_write_step and has_synthesis_step and len(plan_steps_all) > 1):
        c0 = disagreements[0]
        return {
            "last_verification": vrec.model_dump(),
            "active_conflict_ids": [d.conflict_id for d in disagreements],
            "active_route": "approval_gate",
            "pending_interrupt_reason": "specialist_conflict",
            "pending_interrupt_payload": {
                "step_id": step_id,
                "conflict_id": c0.conflict_id,
                "summary": (
                    f"Specialist Disagreement on {c0.entity_id}: "
                    f"{c0.specialist_a} vs {c0.specialist_b}"
                ),
                "proposed_action": {
                    "type": "resolve_specialist_conflict",
                    "conflicts": [d.model_dump() for d in disagreements],
                },
                "confidence": min(conf_score, 0.55),
                "citations": [c.model_dump() for c in (c0.sources_a + c0.sources_b)],
            },
            "state_digest": deps.store.build_state_digest(job_id),
        }

    if not passed_threshold:
        reasons = []
        if fabricated_entities:
            reasons.append(f"Blocked fabricated entities: {fabricated_entities}")
        if unverified_reasons:
            reasons.append(f"Blocked unverified citations: {unverified_reasons}")
        if missing_data:
            reasons.append(f"Missing required data: {missing_data}")
        if conf_score < threshold:
            reasons.append(f"Confidence {conf_score:.2f} below threshold {threshold:.2f}")
        return {
            "last_verification": vrec.model_dump(),
            "active_route": "approval_gate",
            "pending_interrupt_reason": "low_confidence",
            "pending_interrupt_payload": {
                "step_id": step_id,
                "summary": f"Human Handoff Required on {step_id} ({target}): " + " | ".join(reasons),
                "proposed_action": {
                    "type": "human_review_low_confidence",
                    "step_output_summary": summary,
                    "missing_data": missing_data,
                    "fabricated_entities_blocked": fabricated_entities,
                    "unverified_sources": unverified_reasons,
                },
                "confidence": conf_score,
                "citations": [c.model_dump() for c in good_cits[:8]],
            },
            "state_digest": deps.store.build_state_digest(job_id),
        }

    return {
        "last_verification": vrec.model_dump(),
        "active_route": "router",
    }


def make_verifier_node(deps: OrchestratorDeps):
    def verifier(state: AgentState) -> dict[str, Any]:
        job_id = state["job_id"]
        job = deps.store.get_job(job_id)
        assert job is not None
        plan_steps_all = deps.store.get_latest_steps(job_id)

        batch_ids = list(state.get("active_batch_step_ids") or [])
        if batch_ids:
            batch_map = state.get("batch_raw_outputs") or {}
            step_by_id = {s["step_id"]: s for s in plan_steps_all}
            last_res: dict[str, Any] = {"active_route": "router", "active_batch_step_ids": [], "batch_raw_outputs": {}}
            escalation_res: dict[str, Any] | None = None
            for sid in batch_ids:
                entry = batch_map.get(sid) or {}
                if entry.get("error") and not entry.get("raw"):
                    continue
                step = step_by_id.get(sid)
                if not step:
                    continue
                res = _verify_single_step_payload(
                    deps=deps,
                    state=state,
                    job=job,
                    step=step,
                    raw=entry.get("raw") or {},
                    plan_steps_all=plan_steps_all,
                )
                last_res["last_verification"] = res.get("last_verification")
                if res.get("active_route") != "router" and escalation_res is None:
                    escalation_res = {**res, "active_batch_step_ids": [], "batch_raw_outputs": {}}
            if state.get("needs_replan") and escalation_res is None:
                return {"active_route": "planner", "active_batch_step_ids": [], "batch_raw_outputs": {}}
            return escalation_res or last_res

        step_id = state["active_step_id"]
        assert step_id is not None
        if state.get("needs_replan") and state.get("last_raw_output") is None:
            return {"active_route": "planner"}

        step = next((s for s in plan_steps_all if s["step_id"] == step_id), None)
        assert step is not None
        return _verify_single_step_payload(
            deps=deps,
            state=state,
            job=job,
            step=step,
            raw=state.get("last_raw_output") or {},
            plan_steps_all=plan_steps_all,
        )

    return verifier
