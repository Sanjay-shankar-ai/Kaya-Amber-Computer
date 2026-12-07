"""Test (a): Kill + cold restart mid-job -> zero duplicate side effects, transient fault recovery, exact resume."""
from __future__ import annotations

import json
from pathlib import Path

from src.schemas.governance import HumanDecision
from src.schemas.planning import PlannerOutput, PlanStep
from src.simulator.event_simulator import MultiDayEventSimulator
from tests.conftest import ScriptedTestLLM, make_orchestrator


def test_a_kill_restart_idempotency_and_multiday_resilience(isolated_settings):
    def plan_fn(call_num: int, prompt: str) -> PlannerOutput:
        if call_num == 1:
            return PlannerOutput(
                goal_summary="Chase late critical submittals SUB-004 and SUB-009 on Day 1",
                reasoning="Score schedule risk, draft chase emails, then send with approval.",
                steps=[
                    PlanStep(
                        step_id="S1",
                        title="Score overdue submittal schedule risk",
                        description="Call schedule-risk-scorer MCP server",
                        step_kind="specialist",
                        target_name="schedule-risk-scorer",
                        tool_name="score_submittal_schedule_risk",
                        inputs={"as_of_date": "2026-08-10", "overdue_gt_days": 7},
                    ),
                    PlanStep(
                        step_id="S2",
                        title="Draft SUB-004 vendor chase email",
                        description="Call vendor-comms-drafter for SUB-004",
                        step_kind="specialist",
                        target_name="vendor-comms-drafter",
                        tool_name="draft_vendor_followup",
                        depends_on=["S1"],
                        inputs={"entity_id": "SUB-004", "purpose": "chase_overdue_submittal", "as_of_date": "2026-08-10"},
                    ),
                    PlanStep(
                        step_id="S3",
                        title="Send SUB-004 chase email",
                        description="Irreversible side-effect gated by human approval",
                        step_kind="side_effect",
                        target_name="send_email",
                        depends_on=["S2"],
                        inputs={"entity_id": "SUB-004", "vendor_id": "VND-002", "purpose": "chase_overdue_submittal"},
                    ),
                    PlanStep(
                        step_id="S4",
                        title="Send SUB-009 chase email",
                        description="Second chase email after SUB-004",
                        step_kind="side_effect",
                        target_name="send_email",
                        depends_on=["S3"],
                        inputs={"entity_id": "SUB-009", "vendor_id": "VND-006", "purpose": "chase_overdue_submittal"},
                    ),
                ],
            )
        # Replan on Day 2 after vendor reply + 14d slip + injected HTTP 503 outage on read_inbox.
        # Deliberately includes a duplicate send_email for SUB-004 to prove CODE-level idempotency blocks it!
        return PlannerOutput(
            goal_summary="Day 2 replan after Helios reply, Cascade slip, and transient outage",
            reasoning="Read inbox (hits simulated 503 and recovers), update SUB-009 log, and verify SUB-004 is never double-emailed.",
            steps=[
                PlanStep(
                    step_id="D2_S1",
                    title="Read updated inbox (triggers simulated 503 retry)",
                    description="Verify transient tool outage recovery",
                    step_kind="read_tool",
                    target_name="read_inbox",
                    inputs={},
                ),
                PlanStep(
                    step_id="D2_S2",
                    title="Attempt duplicate SUB-004 chase email (must be skipped by idempotency)",
                    description="Tests code-level duplicate suppression across replans/restarts",
                    step_kind="side_effect",
                    target_name="send_email",
                    depends_on=["D2_S1"],
                    inputs={"entity_id": "SUB-004", "vendor_id": "VND-002", "purpose": "chase_overdue_submittal"},
                ),
                PlanStep(
                    step_id="D2_S3",
                    title="Update SUB-009 submittal log status to SUBMITTED",
                    description="Reflect EML-101 vendor reply in submittal_log.csv",
                    step_kind="side_effect",
                    target_name="update_submittal_log",
                    depends_on=["D2_S2"],
                    inputs={"submittal_id": "SUB-009", "new_status": "SUBMITTED", "submitted_date": "2026-08-11"},
                ),
            ],
        )

    llm = ScriptedTestLLM(plan_fn)
    orch1 = make_orchestrator(isolated_settings, llm=llm)
    snap = orch1.start_job("Chase late submittals >7 days overdue and track schedule impact", job_id="JOB-TEST-A")

    # Note: score_submittal_schedule_risk flags SUB-017 missing attachment, lowering conf if < threshold;
    # resolve any low_confidence review first if present, then approve S3 (SUB-004 email).
    while snap["pending_approvals"]:
        ap = snap["pending_approvals"][0]
        if ap["step_id"] == "S4":
            break  # Pause right before S4 to simulate hard process kill mid-job!
        snap = orch1.resolve_approval("JOB-TEST-A", ap["approval_id"], HumanDecision(decision="approve", note="Approved on Day 1"))

    outbox = Path(isolated_settings.data_dir) / "emails" / "outbox"
    day1_emails = list(outbox.glob("*.json"))
    assert len(day1_emails) == 1, f"Expected strictly 1 email sent before crash, got {len(day1_emails)}"
    assert snap["job"]["status"] == "WAITING_HUMAN"
    assert snap["pending_approvals"][0]["step_id"] == "S4"

    # --- SIMULATE HARD PROCESS KILL & COLD RESTART ---
    orch1.close()
    del orch1

    orch2 = make_orchestrator(isolated_settings, llm=llm)
    resumed = orch2.resume_job("JOB-TEST-A")
    # Must still be waiting cleanly at S4 without duplicating S3!
    assert resumed["job"]["status"] == "WAITING_HUMAN"
    assert resumed["pending_approvals"][0]["step_id"] == "S4"
    assert len(list(outbox.glob("*.json"))) == 1

    # Approve S4 after restart -> completes Day 1 cleanly (2 total distinct emails: SUB-004 + SUB-009)
    ap_s4 = resumed["pending_approvals"][0]
    snap_d1_done = orch2.resolve_approval("JOB-TEST-A", ap_s4["approval_id"], HumanDecision(decision="approve", note="Post-restart approve"))
    assert snap_d1_done["job"]["status"] == "COMPLETED"
    assert len(list(outbox.glob("*.json"))) == 2

    # --- ADVANCE TO DAY 2 (injects EML-101 reply, ACT-112 slip, and HTTP 503 on read_inbox) ---
    sim = MultiDayEventSimulator(
        orchestrator_factory=lambda: make_orchestrator(isolated_settings, llm=llm),
        data_dir=isolated_settings.data_dir,
    )
    orch3, adv = sim.advance_day(orch2, "JOB-TEST-A", auto_resume=True)
    assert adv.current_day == 2
    assert adv.replan_triggered is True
    assert len(adv.injected_events) >= 3

    snap_d2 = orch3.get_job_snapshot("JOB-TEST-A")
    # Approve the submittal log update on Day 2 (note: duplicate SUB-004 email must NOT even ask or re-send!)
    while snap_d2["pending_approvals"]:
        ap = snap_d2["pending_approvals"][0]
        assert ap["step_id"] != "D2_S2", "Duplicate SUB-004 email should have been skipped before approval!"
        snap_d2 = orch3.resolve_approval("JOB-TEST-A", ap["approval_id"], HumanDecision(decision="approve", note="Log update OK"))

    # Verify ZERO duplicate emails for SUB-004!
    sent_payloads = [json.loads(p.read_text(encoding="utf-8")) for p in outbox.glob("*.json")]
    sub004_emails = [e for e in sent_payloads if e["related_entity"] == "SUB-004"]
    assert len(sub004_emails) == 1, f"Duplicate SUB-004 email detected! Count={len(sub004_emails)}"

    # Verify transient HTTP 503 failure was logged and recovered on retry
    logs = snap_d2["action_logs"]
    failed_reads = [l for l in logs if l["actor"] == "tool:read_inbox" and l["status"] == "FAILED"]
    ok_reads = [l for l in logs if l["actor"] == "tool:read_inbox" and l["status"] == "EXECUTED"]
    assert len(failed_reads) >= 1, "Expected simulated HTTP 503 failure in action_log"
    assert len(ok_reads) >= 1, "Expected recovered read_inbox execution after retry"

    # Verify SKIPPED_DUPLICATE recorded for D2_S2
    d2_steps = {s["step_id"]: s for s in snap_d2["latest_steps"]}
    assert d2_steps["D2_S2"]["status"] == "SKIPPED_DUPLICATE"

    # Verify append-only JSONL action log exists and has entries
    jsonl_lines = Path(isolated_settings.action_log_jsonl_path).read_text(encoding="utf-8").strip().splitlines()
    assert len(jsonl_lines) >= len(logs) - 2
    orch3.close()
