"""Automated end-to-end tests for ALL 6 user scenarios through ONE unified 1.1+1.2+1.3 LangGraph pipeline."""
from __future__ import annotations

from starlette.testclient import TestClient

from src.api.app import create_app
from src.chat.orchestrator_bridge import should_use_unified_orchestrator
from src.chat.intent_router import classify_intent
from src.orchestrator.nodes.executor import SynthesisOutput
from src.schemas.common import ConfidenceAssessment
from src.schemas.planning import PlannerOutput, PlanStep
from tests.conftest import ScriptedTestLLM


class UnifiedScenarioLLM(ScriptedTestLLM):
    """Scripted planner + synthesis test double routed through real AmberOrchestrator & FastAPI."""

    def __init__(self) -> None:
        super().__init__(self._plan)

    def _plan(self, call_num: int, prompt: str) -> PlannerOutput:
        low = prompt.lower()
        if "10days" in low or "10 days" in low:
            return PlannerOutput(
                goal_summary="List vendor deliveries delayed strictly >10 days and stage approval follow-ups.",
                reasoning="Use read_delayed_deliveries with gt_days=10 and synthesize.",
                steps=[
                    PlanStep(
                        step_id="S1",
                        title="Read delayed deliveries (>10d)",
                        description="Filter deliveries strictly greater than 10 days late",
                        step_kind="read_tool",
                        target_name="read_delayed_deliveries",
                        inputs={"gt_days": 10},
                    ),
                    PlanStep(
                        step_id="S2",
                        title="Synthesize delayed vendors",
                        description="Summarize >10d delayed deliveries",
                        step_kind="synthesis",
                        target_name="synthesize",
                        depends_on=["S1"],
                    ),
                ],
            )
        if "why the site" in low:
            return PlannerOutput(
                goal_summary="Diagnose construction site delay root causes.",
                reasoning="Read project overview, delayed deliveries, risk specialist, and synthesize.",
                steps=[
                    PlanStep(
                        step_id="S1",
                        title="Read project overview",
                        description="Inspect finish timeline and building progress",
                        step_kind="read_tool",
                        target_name="read_project_overview",
                        inputs={},
                    ),
                    PlanStep(
                        step_id="S2",
                        title="Run Risk Assessment MCP specialist",
                        description="Analyze critical path delay drivers",
                        step_kind="specialist",
                        target_name="risk-assessment-agent",
                        tool_name="assess_project_risks",
                        inputs={"scope_query": "construction site delay root causes"},
                        depends_on=["S1"],
                    ),
                    PlanStep(
                        step_id="S3",
                        title="Synthesize root causes",
                        description="Combine overview and risk findings",
                        step_kind="synthesis",
                        target_name="synthesize",
                        depends_on=["S1", "S2"],
                    ),
                ],
            )
        if "current status" in low:
            return PlannerOutput(
                goal_summary="Report live construction progress, budget/spent, and remaining time.",
                reasoning="Call read_project_overview and synthesize.",
                steps=[
                    PlanStep(
                        step_id="S1",
                        title="Read live project overview",
                        description="Fetch floor completion, INR budget, spent, and finish forecast",
                        step_kind="read_tool",
                        target_name="read_project_overview",
                        inputs={},
                    ),
                    PlanStep(
                        step_id="S2",
                        title="Synthesize current status",
                        description="Summarize status clearly",
                        step_kind="synthesis",
                        target_name="synthesize",
                        depends_on=["S1"],
                    ),
                ],
            )
        if "idea" in low or "complete it in time" in low:
            return PlannerOutput(
                goal_summary="Generate adaptive schedule recovery options to finish on time.",
                reasoning="Inspect overview, evaluate faster alternates, score risk, synthesize.",
                steps=[
                    PlanStep(
                        step_id="S1",
                        title="Read overview",
                        description="Check schedule delay gap",
                        step_kind="read_tool",
                        target_name="read_project_overview",
                        inputs={},
                    ),
                    PlanStep(
                        step_id="S2",
                        title="Assess schedule recovery risk",
                        description="Evaluate schedule recovery impacts via specialist",
                        step_kind="specialist",
                        target_name="risk-assessment-agent",
                        tool_name="assess_project_risks",
                        inputs={"scope_query": "schedule recovery options"},
                        depends_on=["S1"],
                    ),
                    PlanStep(
                        step_id="S3",
                        title="Synthesize recovery ideas",
                        description="Compile actionable recovery options",
                        step_kind="synthesis",
                        target_name="synthesize",
                        depends_on=["S1", "S2"],
                    ),
                ],
            )
        if "quotation of the products" in low or "exact specifications" in low:
            return PlannerOutput(
                goal_summary="Evaluate vendor quotations by specs, budget, and delivery date.",
                reasoning="Run evaluate_vendor_quotations_and_bids and synthesize.",
                steps=[
                    PlanStep(
                        step_id="S1",
                        title="Evaluate quotations and bids",
                        description="Compare specs, budget ceiling, and delivery target",
                        step_kind="read_tool",
                        target_name="evaluate_vendor_quotations_and_bids",
                        inputs={},
                    ),
                    PlanStep(
                        step_id="S2",
                        title="Synthesize winning vendor",
                        description="Identify qualifying vendor and stage payment approval",
                        step_kind="synthesis",
                        target_name="synthesize",
                        depends_on=["S1"],
                    ),
                ],
            )
        return PlannerOutput(
            goal_summary="Resume pending work and flag overdue RFQ vendors for human-approved follow-up.",
            reasoning="Call check_overdue_rfq_vendors and synthesize.",
            steps=[
                PlanStep(
                    step_id="S1",
                    title="Check overdue RFQ vendors",
                    description="Detect active barriers & overdue vendors",
                    step_kind="read_tool",
                    target_name="check_overdue_rfq_vendors",
                    inputs={"force": True},
                ),
                PlanStep(
                    step_id="S2",
                    title="Synthesize pending state",
                    description="Summarize waiting barriers and staged follow-ups",
                    step_kind="synthesis",
                    target_name="synthesize",
                    depends_on=["S1"],
                ),
            ],
        )

    def call_structured(self, *, schema, system_prompt, user_prompt, tier, job_id, node_name, step_id=None, temperature=0.1):
        if schema is SynthesisOutput:
            return SynthesisOutput(
                summary="Synthesized verified findings from PostgreSQL and specialists.",
                key_findings=["Verified end-to-end execution."],
                confidence=ConfidenceAssessment(
                    score=0.90,
                    rationale="All read tools and specialist outputs verified.",
                    missing_data=[],
                    requires_human_handoff=False,
                ),
                citations=[],
            )
        return super().call_structured(
            schema=schema,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            tier=tier,
            job_id=job_id,
            node_name=node_name,
            step_id=step_id,
            temperature=temperature,
        )


def test_all_six_scenarios_route_through_unified_orchestrator() -> None:
    prompts = [
        "get the delay delivery more than 10days",
        "why the site is taking to delay to finish the construction",
        "tell me the current status",
        "is there any other idea to make it complete it in time",
        "can you check the quotation of the products from the vendor who has the exact specifications and with the budget and delivery date near",
        "check the resume work properly if a vendor delays for the quotation wait till all vendor quotation and send a reminder and follow up mail with approval for human",
    ]
    for p in prompts:
        cls = classify_intent(p, use_llm=False)
        assert should_use_unified_orchestrator(p, cls, use_llm=True) is True


def test_end_to_end_six_unified_user_scenarios(isolated_settings) -> None:
    app = create_app(isolated_settings, llm_client=UnifiedScenarioLLM())
    sid = "TEST-U-SIX"
    with TestClient(app) as client:
        print("U: S1 start", flush=True)
        # Scenario 1: Delay delivery > 10 days + approve follow-up mail
        r1 = client.post(
            "/api/chat/query",
            json={"query": "get the delay delivery more than 10days", "session_id": sid, "use_llm": True},
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["orchestrator_job_id"]
        assert d1["materials_table"] and all(int(m["days_late"]) > 10 for m in d1["materials_table"])
        assert d1["email_drafts"]

        dec1 = client.post(
            "/api/chat/approvals/decide",
            json={
                "session_id": sid,
                "decisions": [{"approval_id": d1["email_drafts"][0]["approval_id"], "decision": "send"}],
            },
        )
        assert dec1.status_code == 200, dec1.text
        assert dec1.json()["results"][0]["status"] == "SENT"

        print("U: S2 start", flush=True)
        # Scenario 2: Why the site is taking delay to finish construction
        r2 = client.post(
            "/api/chat/query",
            json={"query": "why the site is taking to delay to finish the construction", "session_id": sid, "use_llm": True},
        )
        assert r2.status_code == 200, r2.text
        assert r2.json()["orchestrator_job_id"]
        assert "clarif" not in r2.json()["answer_text"].lower()

        print("U: S3 start", flush=True)
        # Scenario 3: Tell me the current status (must NOT ask clarification)
        r3 = client.post(
            "/api/chat/query",
            json={"query": "tell me the current status", "session_id": sid, "use_llm": True},
        )
        assert r3.status_code == 200, r3.text
        d3 = r3.json()
        assert d3["orchestrator_job_id"]
        assert d3["intent"] != "clarification_needed"
        assert d3["cost_summary"] and "total_budget_inr" in d3["cost_summary"]

        print("U: S4 start", flush=True)
        # Scenario 4: Adaptive ideas to complete on time
        r4 = client.post(
            "/api/chat/query",
            json={"query": "is there any other idea to make it complete it in time", "session_id": sid, "use_llm": True},
        )
        assert r4.status_code == 200, r4.text
        assert r4.json()["orchestrator_job_id"]
        assert len(r4.json()["answer_text"]) > 60

        print("U: S5 start", flush=True)
        # Scenario 5: Evaluate vendor quotation/bids + approve PO & Payment email + subsequent overview safety
        r5 = client.post(
            "/api/chat/query",
            json={
                "query": "can you check the quotation of the products from the vendor who has the exact specifications and with the budget and delivery date near",
                "session_id": sid,
                "use_llm": True,
            },
        )
        assert r5.status_code == 200, r5.text
        d5 = r5.json()
        assert d5["orchestrator_job_id"]
        pay_drafts = [d for d in d5["email_drafts"] if d["approval_id"].startswith("APR-PAY")]
        assert pay_drafts

        dec5 = client.post(
            "/api/chat/approvals/decide",
            json={
                "session_id": sid,
                "decisions": [{"approval_id": pay_drafts[0]["approval_id"], "decision": "send"}],
            },
        )
        assert dec5.status_code == 200, dec5.text
        assert dec5.json()["results"][0]["status"] == "SENT"

        # Verify subsequent project overview / status STILL works cleanly after PO creation (paid_inr guard)
        r3_after = client.post(
            "/api/chat/query",
            json={"query": "tell me the current status", "session_id": sid, "use_llm": True},
        )
        assert r3_after.status_code == 200, r3_after.text

        print("U: S6 start", flush=True)
        # Scenario 6: Multi-vendor RFQ waiting barrier, overdue chase draft, reminder, restart recovery & completion
        rfq_res = client.post(
            "/api/vendor-mail/rfq",
            json={
                "job_id": sid,
                "session_id": sid,
                "package_or_item": "480V Switchgear Package (Test S6)",
                "vendor_ids": ["VND-001", "VND-002", "VND-003"],
                "budget_limit_inr": 5000000,
                "deadline_date": "2026-09-10",
                "due_sim_day": 1,
            },
        )
        assert rfq_res.status_code == 200, rfq_res.text
        rfq_id = rfq_res.json()["barrier"]["rfq_batch_id"]

        rep1 = client.post(
            "/api/vendor-mail/reply",
            json={
                "rfq_batch_id": rfq_id,
                "job_id": sid,
                "vendor_id": "VND-003",
                "subject": "RE: Quote 45L",
                "body": "Quote INR 45,00,000 meeting specs, 22 days.",
                "quoted_amount_inr": 4500000,
                "delivery_days": 22,
                "proposed_delivery_date": "2026-09-02",
                "spec_compliant": True,
                "sim_day": 2,
            },
        )
        assert rep1.status_code == 200, rep1.text
        assert rep1.json()["barrier"]["status"] == "WAITING_ALL_QUOTES"

        r6 = client.post(
            "/api/chat/query",
            json={
                "query": "check the resume work properly if a vendor delays for the quotation wait till all vendor quotation and send a reminder and follow up mail with approval for human",
                "session_id": sid,
                "use_llm": True,
            },
        )
        assert r6.status_code == 200, r6.text
        d6 = r6.json()
        assert d6["orchestrator_job_id"]
        assert d6["rfq_barrier"] and d6["rfq_barrier"]["status"] == "WAITING_ALL_QUOTES"
        chase_drafts = [d for d in d6["email_drafts"] if d["approval_id"].startswith("APR-RFQ-CHASE-")]
        assert len(chase_drafts) == 2

        dec6 = client.post(
            "/api/chat/approvals/decide",
            json={"session_id": sid, "decisions": [{"approval_id": chase_drafts[0]["approval_id"], "decision": "send"}]},
        )
        assert dec6.status_code == 200 and dec6.json()["results"][0]["status"] == "SENT"

        brief = client.get("/api/chat/briefing", params={"session_id": sid})
        assert brief.status_code == 200
        assert brief.json()["has_updates"] is True and brief.json()["reminders"]

        assert client.post(f"/api/jobs/{sid}/simulate-restart").status_code == 200

        # Remaining two vendor replies complete the barrier -> selects VND-003 -> issues final Payment Approval
        assert client.post(
            "/api/vendor-mail/reply",
            json={
                "rfq_batch_id": rfq_id,
                "job_id": sid,
                "vendor_id": "VND-001",
                "subject": "RE: Quote 44L non-compliant",
                "body": "Missing harmonic filter.",
                "quoted_amount_inr": 4400000,
                "delivery_days": 19,
                "proposed_delivery_date": "2026-08-29",
                "spec_compliant": False,
                "sim_day": 4,
            },
        ).status_code == 200

        rep3 = client.post(
            "/api/vendor-mail/reply",
            json={
                "rfq_batch_id": rfq_id,
                "job_id": sid,
                "vendor_id": "VND-002",
                "subject": "RE: Quote 52L over cap",
                "body": "Meets specs at 52L.",
                "quoted_amount_inr": 5200000,
                "delivery_days": 25,
                "proposed_delivery_date": "2026-09-05",
                "spec_compliant": True,
                "sim_day": 5,
            },
        )
        assert rep3.status_code == 200, rep3.text
        rep3_d = rep3.json()
        assert rep3_d["barrier"]["status"] == "AWAITING_HUMAN_APPROVAL"
        assert rep3_d["evaluation"]["winner"]["vendor_id"] == "VND-003"
        final_ap = rep3_d["approval_request"]["approval_id"]

        dec_final = client.post(
            "/api/chat/approvals/decide",
            json={"session_id": sid, "decisions": [{"approval_id": final_ap, "decision": "send"}]},
        )
        assert dec_final.status_code == 200
        assert dec_final.json()["results"][0]["status"] == "SENT"
