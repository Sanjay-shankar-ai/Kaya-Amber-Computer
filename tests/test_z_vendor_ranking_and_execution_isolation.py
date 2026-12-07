"""Three Mandatory End-to-End Verification Scenarios for Amber Multi-Agent Repair & Intelligence."""
from __future__ import annotations

from pathlib import Path

from starlette.testclient import TestClient

from src.api.app import create_app
from src.orchestrator.nodes.executor import SynthesisOutput
from src.orchestrator.nodes.router import _is_dependency_satisfied, _resolve_package_from_context
from src.schemas.common import ConfidenceAssessment
from src.schemas.planning import PlannerOutput, PlanStep
from tests.conftest import ScriptedTestLLM, make_orchestrator
from tests.test_v_memory_and_intelligence import ContextAwareTestLLM


class _MultiAgentRiskTestLLM(ContextAwareTestLLM):
    """Simulates 1.1 Planner + 1.2 Multi-Specialist Coordination + Cautious Synthesis LLM."""

    def __init__(self, *, provider_label: str = "google") -> None:
        super().__init__(provider_label=provider_label, fail_calls=False)

    def call_structured(self, *, schema, system_prompt, user_prompt, tier, job_id, node_name, step_id=None, temperature=0.1):
        if schema is PlannerOutput:
            low = user_prompt.lower()
            if "critical risk" in low or "missing approval" in low:
                return PlannerOutput(
                    goal_summary="Coordinate multi-specialist risk, approval, budget, and schedule analysis",
                    reasoning="Invoke overview, risk-assessment-agent, document-intelligence-agent, schedule-risk-scorer, then synthesize.",
                    steps=[
                        PlanStep(
                            step_id="S1",
                            title="Read project overview and budget",
                            description="Fetch project CapEx, completion, and timeline",
                            step_kind="read_tool",
                            target_name="read_project_overview",
                            inputs={},
                        ),
                        PlanStep(
                            step_id="S2",
                            title="Run project risk specialist",
                            description="Analyze delays, missing approvals, and overruns",
                            step_kind="specialist",
                            target_name="risk-assessment-agent",
                            tool_name="assess_project_risks",
                            inputs={"scope_query": "critical risks approvals budget dependencies"},
                            depends_on=["S1"],
                        ),
                        PlanStep(
                            step_id="S3",
                            title="Inspect missing submittal approvals",
                            description="Check missing and unstamped submittals",
                            step_kind="specialist",
                            target_name="document-intelligence-agent",
                            tool_name="inspect_project_documents",
                            inputs={"query": "missing approvals", "category": "missing_docs"},
                            depends_on=["S1"],
                        ),
                        PlanStep(
                            step_id="S4",
                            title="Score critical-path schedule dependencies",
                            description="Analyze critical-path float erosion",
                            step_kind="specialist",
                            target_name="schedule-risk-scorer",
                            tool_name="score_submittal_schedule_risk",
                            inputs={"overdue_gt_days": 0},
                            depends_on=["S1"],
                        ),
                        PlanStep(
                            step_id="S5",
                            title="Synthesize cross-agent risk findings",
                            description="Aggregate multi-specialist evidence",
                            step_kind="synthesis",
                            target_name="synthesize",
                            depends_on=["S1", "S2", "S3", "S4"],
                        ),
                    ],
                )
        if schema is SynthesisOutput:
            return SynthesisOutput(
                summary="Synthesized verified findings across risk, submittal compliance, budget, and schedule specialists.",
                key_findings=["Verified cross-specialist evidence aggregated."],
                confidence=ConfidenceAssessment(
                    score=0.58,
                    rationale="Some vendor baseline fields contain gaps.",
                    missing_data=["Historical delivery baseline unavailable for unverified vendor"],
                    requires_human_handoff=True,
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


def test_mandatory_scenarios_1_2_3_and_router_repairs(isolated_settings):
    isolated_settings.llm_validate_models_on_startup = False

    # Router Defect Checks: CANCELLED != satisfied; SKIPPED_DUPLICATE without output != satisfied; no hardcoded PKG-SWG-480V
    assert _is_dependency_satisfied({"status": "VERIFIED", "output": {"ok": True}}) is True
    assert _is_dependency_satisfied({"status": "CANCELLED", "output": {"ok": True}}) is False
    assert _is_dependency_satisfied({"status": "FAILED"}) is False
    assert _is_dependency_satisfied({"status": "SKIPPED_DUPLICATE", "output": None, "output_summary": None}) is False
    assert _resolve_package_from_context({}, [], None) is None  # type: ignore[arg-type]

    # Verify read-only multi-specialist DAG NEVER stalls on S5 synthesize WAITING_HUMAN + shares upstream context
    orch = make_orchestrator(isolated_settings, llm=_MultiAgentRiskTestLLM())
    snap_ro = orch.start_job(
        "Analyze Project Alpha and identify the five most critical risks considering procurement delays, missing approvals, budget overruns and schedule dependencies.",
        job_id="JOB-MA-RISK",
    )
    assert snap_ro["job"]["status"] == "COMPLETED"
    assert snap_ro["pending_approvals"] == []
    assert snap_ro["report"] is not None
    # Verify upstream findings were shared into specialists in action_logs
    spec_calls = [l for l in snap_ro["action_logs"] if l.get("action_type") == "specialist_call"]
    assert len(spec_calls) >= 2
    assert any("[Upstream Findings:" in str(l.get("request") or "") for l in spec_calls)
    orch.close()

    # End-to-End Unified Chatbot Flow across Test 1, Test 2, and Test 3 (with Gemini -> Groq failover)
    gemini_llm = _MultiAgentRiskTestLLM(provider_label="google")
    app1 = create_app(isolated_settings, llm_client=gemini_llm)
    with TestClient(app1) as c1:
        reg = c1.post(
            "/api/auth/register",
            json={"full_name": "Procurement Lead", "email": "lead.master@example.com", "password": "Passw0rd123!"},
        )
        assert reg.status_code == 200, reg.text
        hdr = {"Authorization": f"Bearer {reg.json()['token']}"}
        conv = c1.post(
            "/api/conversations",
            headers=hdr,
            json={"conversation_id": "CONV-MASTER-QA", "session_id": "CHAT-ALPHA-MAIN", "title": "Master QA"},
        )
        assert conv.status_code == 200, conv.text
        cid = "CONV-MASTER-QA"
        sid = "CHAT-ALPHA-MAIN"

        # TEST 1A: Single-agent baseline delayed materials
        r_t1a = c1.post(
            "/api/chat/query",
            headers=hdr,
            json={"query": "Which materials are delayed in Project Alpha?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r_t1a.status_code == 200
        d_t1a = r_t1a.json()
        assert len(d_t1a["materials_table"]) >= 1
        assert d_t1a["needs_human_review"] is False
        assert "WAITING_HUMAN" not in d_t1a["answer_text"]

        # TEST 1B: Vendor performance ranking (10 associated vendors, 60/40 weights, no trace leak)
        r_t1b = c1.post(
            "/api/chat/query",
            headers=hdr,
            json={
                "query": "What are the vendors associated with this project, and rank them based on on-time delivery and communication speed?",
                "conversation_id": cid,
                "session_id": sid,
                "use_llm": True,
            },
        )
        assert r_t1b.status_code == 200
        d_t1b = r_t1b.json()
        assert d_t1b["vendor_ranking"]["total_associated_vendors"] == 10
        assert d_t1b["vendor_ranking"]["ranked_vendors"][-1]["vendor_id"] == "VND-004"
        assert d_t1b["needs_human_review"] is False
        for tok in ("WAITING_HUMAN", "PostgresSaver", "Unified 1.1+1.2+1.3", "query_project_postgres"):
            assert tok not in f"{d_t1b['answer_text']} {d_t1b.get('scope_note', '')}"

        # TEST 2: Complex Multi-Agent Collaboration (5 most critical risks across delays, approvals, budget, dependencies)
        r_t2 = c1.post(
            "/api/chat/query",
            headers=hdr,
            json={
                "query": "Analyze Project Alpha and identify the five most critical risks considering procurement delays, missing approvals, budget overruns and schedule dependencies. Recommend mitigation actions.",
                "conversation_id": cid,
                "session_id": sid,
                "use_llm": True,
            },
        )
        assert r_t2.status_code == 200, r_t2.text
        d_t2 = r_t2.json()
        ra = d_t2["risk_assessment"]
        assert ra is not None
        top5 = ra["prioritized_risks"]
        assert len(top5) == 5
        assert len({r["entity_id"] for r in top5}) == 5
        # Correlated causality: SUB-004 unified into MAT-013 cluster and SUB-009 into MAT-014 cluster (not duplicated in Top 5)
        top_ids = [r["entity_id"] for r in top5]
        assert not any(eid == "SUB-004" for eid in top_ids), f"SUB-004 must be correlated inside MAT-013 cluster: {top_ids}"
        assert not any(eid == "SUB-009" for eid in top_ids), f"SUB-009 must be correlated inside MAT-014 cluster: {top_ids}"
        mat13_cluster = next((r for r in top5 if r["entity_id"] == "MAT-013"), None)
        assert mat13_cluster is not None and "SUB-004" in (mat13_cluster.get("correlated_records") or [])
        assert any(r["category"] == "COST_OVERRUN" for r in ra["all_risks"])

        # Reproducible financial & schedule reconciliation against metrics_engine
        from src.reports.metrics_engine import build_executive_report_skeleton

        skel_ref = build_executive_report_skeleton(data_dir=isolated_settings.data_dir)
        fs = ra["financial_summary"]
        ss = ra["schedule_summary"]
        eb = ra["exposure_breakdown"]
        assert fs["total_budget_inr"] == skel_ref.cost_and_budget.total_budget_inr == 1045000000
        assert fs["committed_po_inr"] == skel_ref.cost_and_budget.committed_inr
        assert fs["spent_to_date_inr"] == skel_ref.cost_and_budget.spent_to_date_inr
        assert fs["uncommitted_budget_inr"] == fs["total_budget_inr"] - fs["committed_po_inr"]
        assert fs["remaining_estimated_costs_inr"] > 0
        assert fs["forecast_at_completion_inr"] == skel_ref.cost_and_budget.forecast_at_completion_inr
        assert fs["direct_package_overrun_inr"] == sum(max(0, int(p.variance_inr)) for p in skel_ref.cost_and_budget.packages) > 0
        assert ra["deduplicated_exposure_inr"] == (
            eb["critical_path_delay_exposure_inr"]
            + eb["direct_package_overruns_inr"]
            + eb["price_escalation_exposure_inr"]
        )
        assert ss["contract_finish_date"] == "2027-05-30"
        assert ss["forecast_likely"] == "2027-07-13"
        assert ss["critical_slip_days_likely"] == 44
        assert "not free savings" in d_t2["answer_text"].lower() or "uncommitted" in d_t2["answer_text"].lower()
        assert "MAT-013" in d_t2["answer_text"] and "SUB-004" in d_t2["answer_text"]
        assert "+44d" in d_t2["answer_text"]

        assert len(ra["specialists_contributed"]) >= 3
        assert ra["domains_covered"]["procurement_delays"] is True
        assert ra["domains_covered"]["missing_approvals"] is True
        assert ra["domains_covered"]["budget_overruns"] is True
        assert ra["domains_covered"]["schedule_dependencies"] is True
        assert 0.5 <= float(d_t2["confidence"]["score"]) <= 0.99
        assert d_t2["needs_human_review"] is False
        assert len(d_t2["citations"]) >= 3
        assert "WAITING_HUMAN" not in d_t2["answer_text"]

    # Controlled comparison: offline/provider-outage deterministic fallback produces complete findings without live API calls
    outage_llm = ContextAwareTestLLM(provider_label="google", fail_calls=True)
    with TestClient(create_app(isolated_settings, llm_client=outage_llm)) as c_off:
        log_off = c_off.post("/api/auth/login", json={"email": "lead.master@example.com", "password": "Passw0rd123!"})
        hdr_off = {"Authorization": f"Bearer {log_off.json()['token']}"}
        r_off = c_off.post(
            "/api/chat/query",
            headers=hdr_off,
            json={
                "query": "Analyze Project Alpha and identify the five most critical risks considering procurement delays, missing approvals, budget overruns and schedule dependencies. Recommend mitigation actions.",
                "use_llm": False,
            },
        )
        assert r_off.status_code == 200
        assert len(r_off.json()["risk_assessment"]["prioritized_risks"]) == 5

    # TEST 3: Contextual Follow-Ups + Cold Restart + Gemini -> Groq Provider Failover
    groq_llm = _MultiAgentRiskTestLLM(provider_label="groq")
    app2 = create_app(isolated_settings, llm_client=groq_llm)
    with TestClient(app2) as c2:
        log = c2.post("/api/auth/login", json={"email": "lead.master@example.com", "password": "Passw0rd123!"})
        hdr2 = {"Authorization": f"Bearer {log.json()['token']}"}

        # 3a. "Missing approvals."
        r_ap = c2.post(
            "/api/chat/query",
            headers=hdr2,
            json={"query": "Missing approvals.", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r_ap.status_code == 200
        d_ap = r_ap.json()
        assert d_ap["needs_human_review"] is False
        assert any(k in d_ap["answer_text"].lower() for k in ("approval", "submittal", "safe order"))

        # 3b. "Which risk should I resolve first and why?"
        r_p1 = c2.post(
            "/api/chat/query",
            headers=hdr2,
            json={"query": "Which risk should I resolve first and why?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r_p1.status_code == 200
        assert "Resolve First" in r_p1.json()["answer_text"] or "#1" in r_p1.json()["answer_text"]

        # 3c. "Is there another way to resolve it without increasing the budget?"
        r_alt = c2.post(
            "/api/chat/query",
            headers=hdr2,
            json={"query": "Is there another way to resolve it without increasing the budget?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r_alt.status_code == 200
        d_alt = r_alt.json()
        assert any(k in d_alt["answer_text"].lower() for k in ("budget", "capex", "no additional", "partial"))
        assert d_alt["needs_human_review"] is False
        assert list((isolated_settings.data_dir / "emails/outbox").glob("*.json")) == []

        # 3d. Material-specific mitigation follow-up: "For the 4000A, can you tell me the mitigation?"
        r_mit = c2.post(
            "/api/chat/query",
            headers=hdr2,
            json={"query": "For the 4000A, can you tell me the mitigation?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r_mit.status_code == 200
        d_mit = r_mit.json()
        assert d_mit["intent"] == "vendor_decision"
        assert "Mitigation Strategy" in d_mit["answer_text"]
        assert "Recommended Mitigation" in d_mit["answer_text"]
        assert "Actionable Options" in d_mit["answer_text"]
        assert "Next Action & Owner" in d_mit["answer_text"]
        assert "MAT-013" in d_mit["answer_text"] and "SUB-004" in d_mit["answer_text"]
        assert "MAT-014" in d_mit["answer_text"] and "SUB-009" in d_mit["answer_text"]
        assert "Root Cause Status:" not in d_mit["answer_text"]

        # 3e. Ordinal risk mitigation follow-up: "What is the mitigation for the second risk?"
        r_r2 = c2.post(
            "/api/chat/query",
            headers=hdr2,
            json={"query": "What is the mitigation for the second risk?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r_r2.status_code == 200
        d_r2 = r_r2.json()
        assert d_r2["intent"] == "vendor_decision"
        assert "MAT-014" in d_r2["answer_text"] and "SUB-009" in d_r2["answer_text"]

        # 3f. Fresh conversation material mitigation query + regression checks for delay_analysis & status
        r_fresh_mit = c2.post(
            "/api/chat/query",
            headers=hdr2,
            json={"query": "What is the mitigation for 4000A switchgear?", "use_llm": True},
        )
        assert r_fresh_mit.status_code == 200
        d_fm = r_fresh_mit.json()
        assert d_fm["intent"] == "vendor_decision"
        assert "MAT-013" in d_fm["answer_text"] and "Recommended Mitigation" in d_fm["answer_text"]
        assert "MAT-014" not in d_fm["answer_text"]

        r_status = c2.post(
            "/api/chat/query",
            headers=hdr2,
            json={"query": "What is the status of 4000A switchgear?", "use_llm": False},
        )
        assert r_status.status_code == 200
        assert r_status.json()["intent"] == "floor_product_question"
        assert r_status.json()["highlight_target"]["id"] == "MAT-013"

        r_delay = c2.post(
            "/api/chat/query",
            headers=hdr2,
            json={"query": "Why is 480V switchgear delayed?", "use_llm": False},
        )
        assert r_delay.status_code == 200
        assert r_delay.json()["intent"] == "delay_analysis"

    # Verify UI isolation & RiskAssessmentCard presence
    qcards_src = (Path(__file__).resolve().parents[1] / "frontend" / "components" / "chat" / "query-cards.tsx").read_text(encoding="utf-8")
    assert "VendorRankingCard" in qcards_src and "RiskAssessmentCard" in qcards_src
    assert "Unified 1.1+1.2+1.3 Trail" not in qcards_src
