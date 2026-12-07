"""Test (b): Low confidence & missing documentation trigger human handoff instead of guessing."""
from __future__ import annotations

from src.schemas.governance import HumanDecision
from src.schemas.planning import PlannerOutput, PlanStep
from tests.conftest import ScriptedTestLLM, make_orchestrator


def test_b_low_confidence_triggers_human_handoff(isolated_settings):
    def plan_fn(call_num: int, prompt: str) -> PlannerOutput:
        return PlannerOutput(
            goal_summary="Audit SUB-017 incomplete seismic draft against Spec 26 24 13",
            reasoning="Run spec-compliance-checker on SUB-017 draft PDF.",
            steps=[
                PlanStep(
                    step_id="S1",
                    title="Audit SUB-017 Seismic Bracing Draft",
                    description="Check incomplete unstamped draft against SPEC-26-24-13",
                    step_kind="specialist",
                    target_name="spec-compliance-checker",
                    tool_name="check_spec_compliance",
                    inputs={
                        "entity_id": "SUB-017",
                        "spec_doc_path": "specs/SPEC-26-24-13-480V-Switchgear.pdf",
                        "submittal_doc_path": "submittals/SUB-017-Seismic-Bracing-Draft.pdf",
                    },
                )
            ],
        )

    orch = make_orchestrator(isolated_settings, llm=ScriptedTestLLM(plan_fn))
    snap = orch.start_job("Verify SUB-017 seismic bracing calculations against Spec 26 24 13", job_id="JOB-TEST-B")

    # Must pause automatically for human handoff instead of guessing!
    assert snap["job"]["status"] == "WAITING_HUMAN"
    assert len(snap["pending_approvals"]) == 1
    ap = snap["pending_approvals"][0]
    assert ap["reason"] == "low_confidence"
    assert ap["confidence"] < isolated_settings.confidence_threshold
    assert len(ap["proposed_action"]["missing_data"]) > 0

    # After human acknowledges handoff, report preserves missing_data flags transparently
    done = orch.resolve_approval(
        "JOB-TEST-B",
        ap["approval_id"],
        HumanDecision(decision="approve", note="Confirmed incomplete draft; will instruct Ironclad to submit PE-stamped calc."),
    )
    assert done["job"]["status"] == "COMPLETED"
    assert done["report"] is not None
    assert len(done["report"]["missing_data_flags"]) > 0
    orch.close()
