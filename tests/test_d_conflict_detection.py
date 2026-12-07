"""Test (d): Conflicting specialists on 480V Switchgear (1.2) are flagged and escalated, never silently merged."""
from __future__ import annotations

from src.schemas.governance import HumanDecision
from src.schemas.planning import PlannerOutput, PlanStep
from tests.conftest import ScriptedTestLLM, make_orchestrator


def test_d_conflicting_specialists_flagged_and_escalated(isolated_settings):
    def plan_fn(call_num: int, prompt: str) -> PlannerOutput:
        return PlannerOutput(
            goal_summary="Evaluate 480V Switchgear package PKG-SWG-480V across Bid Leveler, Compliance, and Schedule Risk",
            reasoning="Invoke all three independent MCP specialists so Verifier can cross-check and catch conflicts.",
            steps=[
                PlanStep(
                    step_id="S1",
                    title="Level 480V Switchgear Bids",
                    description="Expose hidden exclusions & rank bids commercially",
                    step_kind="specialist",
                    target_name="bid-leveling-specialist",
                    tool_name="level_package_bids",
                    inputs={"package_id": "PKG-SWG-480V", "budget_limit_inr": 122000000, "target_date": "2027-03-15"},
                ),
                PlanStep(
                    step_id="S2",
                    title="Verify Meridian BID-002 Spec Compliance",
                    description="Check BID-002 against SPEC-26-24-13",
                    step_kind="specialist",
                    target_name="spec-compliance-checker",
                    tool_name="check_spec_compliance",
                    depends_on=["S1"],
                    inputs={
                        "entity_id": "BID-002",
                        "spec_doc_path": "specs/SPEC-26-24-13-480V-Switchgear.pdf",
                        "submittal_doc_path": "bids/BID-002-Meridian-Switchgear-Works.pdf",
                    },
                ),
                PlanStep(
                    step_id="S3",
                    title="Score Package Delivery Schedule Risk",
                    description="Cross-check bid delivery dates against ACT-105 and latest inbox notices",
                    step_kind="specialist",
                    target_name="schedule-risk-scorer",
                    tool_name="score_package_delivery_risk",
                    depends_on=["S2"],
                    inputs={"package_id": "PKG-SWG-480V", "target_date": "2027-03-15"},
                ),
            ],
        )

    orch = make_orchestrator(isolated_settings, llm=ScriptedTestLLM(plan_fn))
    snap = orch.start_job(
        "Get the 480V switchgear package (PKG-SWG-480V) ordered by 2027-03-15 within ₹12,20,00,000 budget.",
        job_id="JOB-TEST-D",
    )

    # Verifier MUST catch the disagreement between bid-leveling/compliance vs schedule-risk on Meridian (VND-002 / BID-002)
    assert snap["job"]["status"] == "WAITING_HUMAN"
    assert len(snap["disagreements"]) >= 1
    conflict = snap["disagreements"][0]
    assert conflict["status"] == "ESCALATED_TO_HUMAN"
    assert len(conflict["sources_a"]) >= 1
    assert len(conflict["sources_b"]) >= 1
    specialists_involved = {conflict["specialist_a"], conflict["specialist_b"]}
    assert "schedule-risk-scorer" in specialists_involved
    assert specialists_involved & {"bid-leveling-specialist", "spec-compliance-checker"}

    assert len(snap["pending_approvals"]) == 1
    ap = snap["pending_approvals"][0]
    assert ap["reason"] == "specialist_conflict"

    # Human resolves the CapEx vs Schedule trade-off -> final JobReport records full trail
    done = orch.resolve_approval(
        "JOB-TEST-D",
        ap["approval_id"],
        HumanDecision(
            decision="override",
            note="Hold PO; request written expedite quote from Meridian (₹29.5 L) vs Director change order for Northstar (₹56.5 L).",
        ),
    )
    assert done["job"]["status"] == "COMPLETED"
    report = done["report"]
    assert report is not None
    assert len(report["disagreements"]) >= 1
    assert report["disagreements"][0]["status"] == "HUMAN_RESOLVED"
    assert all(c["verified"] is True for c in report["citations"])
    assert len(report["citations"]) >= 10
    orch.close()
