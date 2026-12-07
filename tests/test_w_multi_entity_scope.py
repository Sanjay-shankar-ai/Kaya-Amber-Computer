"""Targeted tests for multi-entity scope resolution, dynamic ranking, consolidated vendor follow-ups, and date consistency."""
from __future__ import annotations

import json
import uuid

from src.chat.intent_router import classify_intent
from src.chat.memory_manager import load_conversation_context, resolve_follow_up_context
from src.chat.procurement_intelligence import build_consolidated_vendor_followups
from src.chat.query_service import QueryDrivenChatService
from src.orchestrator.nodes.executor import SynthesisOutput
from src.schemas.chat import ChatQueryRequest
from src.schemas.common import ConfidenceAssessment
from src.schemas.planning import PlannerOutput, PlanStep
from tests.conftest import ScriptedTestLLM, make_orchestrator


class _ScopeTestLLM(ScriptedTestLLM):
    def call_structured(self, *, schema, system_prompt, user_prompt, tier, job_id, node_name, step_id=None, temperature=0.1):
        if schema is SynthesisOutput:
            return SynthesisOutput(
                summary="Synthesized verified delayed delivery findings.",
                key_findings=["Verified against BOM, delay events, PO, and schedule records."],
                confidence=ConfidenceAssessment(
                    score=0.92,
                    rationale="Direct deterministic workspace evidence.",
                    missing_data=[],
                    requires_human_handoff=False,
                ),
            )  # type: ignore[return-value]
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


def _make_unified_chat(isolated_settings) -> tuple[QueryDrivenChatService, object]:
    def plan_fn(call_num: int, prompt: str) -> PlannerOutput:
        return PlannerOutput(
            goal_summary="Inspect delayed deliveries and prepare follow-up drafts",
            reasoning="Run read_delayed_deliveries and synthesize findings.",
            steps=[
                PlanStep(
                    step_id="S1",
                    title="Read delayed material deliveries",
                    description="Fetch delayed deliveries from workspace",
                    step_kind="read_tool",
                    target_name="read_delayed_deliveries",
                    inputs={},
                ),
                PlanStep(
                    step_id="S2",
                    title="Synthesize delayed delivery analysis",
                    description="Summarize verified delayed items",
                    step_kind="synthesis",
                    target_name="synthesize",
                    depends_on=["S1"],
                ),
            ],
        )

    orch = make_orchestrator(isolated_settings, llm=_ScopeTestLLM(plan_fn))
    svc = QueryDrivenChatService(
        data_dir=isolated_settings.data_dir,
        store=orch.store,
        action_logger=orch.logger,
        llm_client=None,
        confidence_threshold=isolated_settings.confidence_threshold,
        usd_inr_rate=isolated_settings.usd_inr_rate,
        orchestrator=orch,
    )
    return svc, orch


def test_w1_most_delayed_materials_tie_and_no_mat014_override(isolated_settings) -> None:
    """Most-delayed query ranks by days_late (18d MAT-018 & MAT-019 tied), ignores prior MAT-014, and keeps dates consistent."""
    svc, orch = _make_unified_chat(isolated_settings)
    cid = f"CONV-W1-{uuid.uuid4().hex[:8]}"
    svc.store.create_conversation(cid, user_id="guest", title="W1")
    try:
        # Turn 1 puts MAT-013/MAT-014 at top in memory; verify descending days_late ordering (44d, 18d, 18d)
        r_list = svc.handle_query(
            ChatQueryRequest(query="Which materials are delayed?", conversation_id=cid, use_llm=False)
        )
        list_mids = [m.material_id for m in (r_list.materials_table or [])]
        assert len(list_mids) == 7
        assert list_mids[0] == "MAT-013" and set(list_mids[1:3]) == {"MAT-018", "MAT-019"}

        # Turn 2: after discussing MAT-014 specifically, plural superlative must NOT narrow to MAT-014
        svc.handle_query(ChatQueryRequest(query="What is the status of MAT-014?", conversation_id=cid, use_llm=False))

        # Test via unified orchestrator bridge path (the live execution path)
        mem, msgs = load_conversation_context(
            svc.store, conversation_id=cid, user_id="guest", session_id=svc.default_session_id
        )
        rctx = resolve_follow_up_context(
            "Write a follow-up mail for the most delayed materials.",
            mem,
            msgs,
            known_vendors=list(svc._load_vendor_contacts(svc.default_session_id).values()),
            known_materials=list(svc._load_materials_raw().values()),
        )
        cls = classify_intent("Write a follow-up mail for the most delayed materials.", use_llm=False, resolved_context=rctx)
        assert cls.intent == "vendor_followup_email"
        assert cls.target_entity is None

        from src.chat.orchestrator_bridge import execute_unified_chat_job

        r_uni = execute_unified_chat_job(
            svc,
            query_id="Q-W1-UNI",
            session_id=svc.default_session_id,
            req=ChatQueryRequest(query="Write a follow-up mail for the most delayed materials.", conversation_id=cid, use_llm=False),
            cls=cls,
            q_log_id=1,
            resolved_ctx=rctx,
        )
        uni_mids = [m.material_id for m in (r_uni.materials_table or [])]
        # MAT-018 and MAT-019 are tied at 18 days late (highest days_late)
        assert set(uni_mids) == {"MAT-018", "MAT-019"}, f"Unexpected selection: {uni_mids}"
        assert "MAT-014" not in uni_mids

        # Date consistency: Expected delivery range NEVER equals required_on_site_date when days_late > 0
        for row in r_uni.materials_table or []:
            assert row.days_late > 0
            assert row.expected_delivery_range != row.required_on_site_date

        # Missing email vendor (VND-004 / VoltEdge) reported cleanly without blocking VND-003 (MAT-018)
        drafts_by_mid = {d.material_id: d for d in (r_uni.email_drafts or [])}
        assert drafts_by_mid["MAT-018"].status == "PENDING"
        assert drafts_by_mid["MAT-018"].to_email == "estimating@northstarelec.example.com"
        assert drafts_by_mid["MAT-019"].missing_contact is True
        assert drafts_by_mid["MAT-019"].to_email is None
        assert "VoltEdge" in r_uni.answer_text
    finally:
        orch.close()  # type: ignore[attr-defined]


def test_w2_thresholds_top_n_critical_path_and_singular_vs_plural_context(isolated_settings) -> None:
    """Verify word thresholds ('ten'), top-3 vendors, critical-path filtering, 400kVA lookup, and singular/plural context."""
    svc, orch = _make_unified_chat(isolated_settings)
    cid = f"CONV-W2-{uuid.uuid4().hex[:8]}"
    svc.store.create_conversation(cid, user_id="guest", title="W2")
    try:
        # 1. Word threshold: "more than ten days" -> excludes MAT-017 (10d), selects 6 items sorted by days_late
        r_gt10 = svc.handle_query(
            ChatQueryRequest(query="Chase every material delayed by more than ten days.", conversation_id=cid, use_llm=False)
        )
        gt10_mids = [m.material_id for m in (r_gt10.materials_table or [])]
        assert len(gt10_mids) == 6
        assert "MAT-017" not in gt10_mids
        assert gt10_mids[:3] == ["MAT-013", "MAT-018", "MAT-019"]

        # 2. Top-3 most delayed vendors -> routes via unified orchestrator bridge ("delayed vendors" marker)
        #    On read_delayed_deliveries(), top 3 by days_late are VND-003 (18d), VND-004 (18d), VND-008 (16d)
        r_top3 = svc.handle_query(
            ChatQueryRequest(query="Follow up with the three most delayed vendors.", conversation_id=cid, use_llm=False)
        )
        top3_vids = [m.vendor_id for m in (r_top3.materials_table or [])]
        assert top3_vids == ["VND-003", "VND-004", "VND-008"]

        # 3. Critical-path delays -> selects critical-path materials ordered by schedule impact / cp
        r_cp = svc.handle_query(
            ChatQueryRequest(query="Contact vendors responsible for critical-path delays.", conversation_id=cid, use_llm=False)
        )
        cp_mids = [m.material_id for m in (r_cp.materials_table or [])]
        assert set(cp_mids) == {"MAT-013", "MAT-014", "MAT-015", "MAT-017"}
        assert cp_mids[0] == "MAT-013"

        # 4. Plural follow-up: "Prepare follow-up emails for all of them." after full delayed list
        cid_pl = f"CONV-W2PL-{uuid.uuid4().hex[:8]}"
        svc.store.create_conversation(cid_pl, user_id="guest", title="W2PL")
        svc.handle_query(ChatQueryRequest(query="Which materials are delayed?", conversation_id=cid_pl, use_llm=False))
        r_all = svc.handle_query(
            ChatQueryRequest(query="Prepare follow-up emails for all of them.", conversation_id=cid_pl, use_llm=False)
        )
        assert len(r_all.materials_table or []) == 7

        # 5. Singular contextual follow-up: "Write a follow-up email for this material." after MAT-014
        cid_sg = f"CONV-W2SG-{uuid.uuid4().hex[:8]}"
        svc.store.create_conversation(cid_sg, user_id="guest", title="W2SG")
        svc.handle_query(ChatQueryRequest(query="What is the status of MAT-014?", conversation_id=cid_sg, use_llm=False))
        r_sg = svc.handle_query(
            ChatQueryRequest(query="Write a follow-up email for this material.", conversation_id=cid_sg, use_llm=False)
        )
        assert [m.material_id for m in (r_sg.materials_table or [])] == ["MAT-014"]
        assert len(r_sg.email_drafts or []) == 1

        # 6. Explicit descriptive product follow-up: "write a follow up mail to 400kva power distribution"
        r_400kva = svc.handle_query(
            ChatQueryRequest(query="write a follow up mail to 400kva power distribution", conversation_id=cid_sg, use_llm=False)
        )
        assert r_400kva.intent == "vendor_followup_email"
        assert [m.material_id for m in (r_400kva.materials_table or [])] == ["MAT-018"]
        assert len(r_400kva.email_drafts or []) == 1
        assert (r_400kva.email_drafts or [])[0].vendor_id == "VND-003"
    finally:
        orch.close()  # type: ignore[attr-defined]


def test_w3_consolidated_vendor_email_drafting(isolated_settings) -> None:
    """When multiple delayed materials share one vendor, produce ONE consolidated email draft covering both items."""
    bom_path = isolated_settings.data_dir / "materials_bom.json"
    bom = json.loads(bom_path.read_text(encoding="utf-8"))
    # Assign both MAT-018 and MAT-016 to VND-003 in this isolated test copy
    for row in bom:
        if row["material_id"] in ("MAT-018", "MAT-016"):
            row["vendor_id"] = "VND-003"
            row["vendor_name"] = "Northstar Electrical Supply"
    bom_path.write_text(json.dumps(bom, indent=2), encoding="utf-8")

    orch = make_orchestrator(isolated_settings)
    svc = QueryDrivenChatService(
        data_dir=isolated_settings.data_dir,
        store=orch.store,
        action_logger=orch.logger,
        llm_client=None,
        confidence_threshold=isolated_settings.confidence_threshold,
        usd_inr_rate=isolated_settings.usd_inr_rate,
        orchestrator=orch,
    )
    try:
        svc._ensure_session_job("CHAT-ALPHA-MAIN")
        rows = [
            {
                "material_id": "MAT-018",
                "material_name": "400kVA Power Distribution Units",
                "vendor_id": "VND-003",
                "vendor_name": "Northstar Electrical Supply",
                "vendor_email": "estimating@northstarelec.example.com",
                "po_number": "Not issued",
                "days_late": 18,
                "impact_on_finish_days": 4,
                "required_on_site_date": "2027-01-15",
                "expected_delivery_range": "2027-01-18 to 2027-02-18 (likely 2027-02-02)",
                "reason": "Factory delay",
                "confidence": 0.90,
            },
            {
                "material_id": "MAT-016",
                "material_name": "Electrical Room Seismic Zone 4 Bracing",
                "vendor_id": "VND-003",
                "vendor_name": "Northstar Electrical Supply",
                "vendor_email": "estimating@northstarelec.example.com",
                "po_number": "Not issued",
                "days_late": 16,
                "impact_on_finish_days": 11,
                "required_on_site_date": "2026-11-15",
                "expected_delivery_range": "2026-11-22 to 2026-12-14 (likely 2026-12-01)",
                "reason": "Steel fabrication delay",
                "confidence": 0.90,
            },
        ]
        drafts, missing = build_consolidated_vendor_followups(
            rows,
            store=svc.store,
            session_id="CHAT-ALPHA-MAIN",
            as_of_date="2026-08-10",
            citations=[],
        )
        assert not missing
        assert len(drafts) == 1
        assert "MAT-018" in drafts[0].material_id and "MAT-016" in drafts[0].material_id
        assert "CONSOLIDATED" in drafts[0].subject
        assert "MAT-018" in drafts[0].body and "MAT-016" in drafts[0].body
    finally:
        orch.close()
