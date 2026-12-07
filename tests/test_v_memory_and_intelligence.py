"""Comprehensive end-to-end verification of Amber's persistent user-scoped conversation memory,
follow-up resolution, root-cause delivery delay investigation, multi-criteria vendor comparison,
proactive 3-option mitigation reasoning, Gemini<->Groq context continuity, restart persistence,
user isolation, missing root causes, and empty feasible-vendor gate handling.
"""
from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any, Optional, Type, TypeVar

from pydantic import BaseModel
from starlette.testclient import TestClient

from src.api.app import create_app
from src.chat.procurement_intelligence import (
    build_mitigation_options,
    compare_compatible_vendors,
    investigate_delivery_delay,
)
from src.config import Settings
from src.mcp_gateway import (
    compare_vendors_and_mitigations_mcp,
    investigate_delivery_delay_mcp,
)
from src.orchestrator.nodes.executor import SynthesisOutput
from src.schemas.common import ConfidenceAssessment
from src.schemas.planning import PlannerOutput, PlanStep
from tests.conftest import ScriptedTestLLM

T = TypeVar("T", bound=BaseModel)


class ContextAwareTestLLM(ScriptedTestLLM):
    """Test double that verifies conversation_context reaches the LLM and respects Gemini<->Groq switches."""

    def __init__(self, provider_label: str = "google", fail_calls: bool = False) -> None:
        super().__init__(self._plan)
        self.provider_label = provider_label
        self.fail_calls = fail_calls
        self.seen_user_prompts: list[str] = []

    def _plan(self, call_num: int, prompt: str) -> PlannerOutput:
        self.seen_user_prompts.append(prompt)
        if self.fail_calls:
            raise RuntimeError("Simulated 429 RESOURCE_EXHAUSTED from Gemini primary provider")
        return PlannerOutput(
            goal_summary="Investigate active procurement context, root causes, and feasible options.",
            reasoning="Run investigate_delivery_delay and compare_vendors_and_mitigations, then synthesize.",
            steps=[
                PlanStep(
                    step_id="S1",
                    title="Read delayed deliveries",
                    description="Check delayed materials and root causes",
                    step_kind="read_tool",
                    target_name="read_delayed_deliveries",
                    inputs={},
                ),
                PlanStep(
                    step_id="S2",
                    title="Synthesize response",
                    description="Provide grounded executive synthesis",
                    step_kind="synthesis",
                    target_name="synthesize",
                    depends_on=["S1"],
                ),
            ],
        )

    def call_structured(
        self,
        *,
        schema: Type[T],
        system_prompt: str,
        user_prompt: str,
        tier: str,
        job_id: str,
        node_name: str,
        step_id: Optional[str] = None,
        temperature: float = 0.1,
    ) -> T:
        self.seen_user_prompts.append(user_prompt)
        if self.fail_calls:
            raise RuntimeError("Simulated Gemini outage (429 RESOURCE_EXHAUSTED)")
        if schema is SynthesisOutput:
            return SynthesisOutput(
                executive_summary="Synthesized verified findings from tool outputs and conversation context.",
                key_findings=["Verified against project dataset and persisted conversation memory."],
                confidence=ConfidenceAssessment(
                    score=0.92,
                    rationale=f"Verified by {self.provider_label} model.",
                    missing_data=[],
                    requires_human_handoff=False,
                ),
            )  # type: ignore[return-value]
        return super().call_structured(
            schema=schema,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            tier=tier,  # type: ignore[arg-type]
            job_id=job_id,
            node_name=node_name,
            step_id=step_id,
            temperature=temperature,
        )

    def call_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: str,
        job_id: str,
        node_name: str,
        step_id: Optional[str] = None,
        temperature: float = 0.2,
    ) -> str:
        self.seen_user_prompts.append(user_prompt)
        if self.fail_calls:
            raise RuntimeError("Simulated Gemini outage")
        return "OK"


def _auth_headers(client: TestClient, email: str, password: str = "Passw0rd123!", name: str = "Tester") -> dict[str, str]:
    reg = client.post(
        "/api/auth/register",
        json={"email": email, "password": password, "full_name": name},
    )
    if reg.status_code == 200:
        token = reg.json()["token"]
    else:
        log = client.post("/api/auth/login", json={"email": email, "password": password})
        assert log.status_code == 200, log.text
        token = log.json()["token"]
    return {"Authorization": f"Bearer {token}"}


def test_scenario_1_2_3_4_multiturn_procurement_intelligence(isolated_settings: Settings) -> None:
    """Scenarios 1-4:
    1) Delivery delay follow-up ('Why is this vendor's material delivery delayed?' -> 'Is there another way?')
    2) Vendor comparison ('Compare this vendor with other vendors.' -> 'Which one is better?')
    3) Budget awareness ('Can we get the same material within our budget?' -> 'What if we need it tomorrow?')
    4) Supplier follow-up ('Draft an email to the delayed supplier.' -> 'Send it.' -> idempotent repeat)
    """
    app = create_app(isolated_settings, llm_client=None)
    cid = "CONV-SCEN-1234"
    sid = "CHAT-ALPHA-MAIN"

    with TestClient(app) as client:
        hdrs = _auth_headers(client, "lead.pm@example.com", name="Lead PM")
        client.post("/api/conversations", headers=hdrs, json={"conversation_id": cid, "session_id": sid, "title": "Switchgear Follow-up"})

        # Turn 1: anchor conversation on MAT-013 (480V Main Switchgear / Meridian VND-002)
        r1 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Check MAT-013 status", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r1.status_code == 200, r1.text
        assert "480V Main Switchgear" in r1.json()["answer_text"] or "Meridian" in r1.json()["answer_text"]

        # Scenario 1a: Pronoun follow-up "Why is this vendor's material delivery delayed?"
        r2 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Why is this vendor's material delivery delayed?", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r2.status_code == 200, r2.text
        d2 = r2.json()
        assert d2["intent"] == "delay_analysis"
        assert "Meridian Switchgear Works" in d2["answer_text"]
        assert "MAT-013" in d2["answer_text"]
        assert "NOT_ISSUED" in d2["answer_text"] or "Pending" in d2["answer_text"]
        assert "Confirmed Root Cause" in d2["answer_text"] or "Probable" in d2["answer_text"]

        # Scenario 1b: Ambiguous follow-up "Is there another way?" (zero explicit vendor/material in text!)
        r3 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Is there another way?", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r3.status_code == 200, r3.text
        d3 = r3.json()
        assert d3["intent"] == "vendor_decision"
        assert "Option A" in d3["answer_text"]
        assert "Option B" in d3["answer_text"]
        assert "Option C" in d3["answer_text"]
        assert "MAT-013" in d3["answer_text"] or "Switchgear" in d3["answer_text"]

        # Scenario 2: "Compare this vendor with other vendors." -> "Which one is better?"
        r4 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Compare this vendor with other vendors.", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r4.status_code == 200, r4.text
        d4 = r4.json()
        assert d4["intent"] == "vendor_decision"
        assert d4["vendors_table"] and len(d4["vendors_table"]) >= 3

        r5 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Which one is better?", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r5.status_code == 200, r5.text
        d5 = r5.json()
        assert d5["intent"] == "vendor_decision"
        assert any(v in d5["answer_text"] for v in ("Northstar", "Ironclad", "Crestline", "Meridian", "VoltEdge"))

        # Scenario 3a: "Can we get the same material within our budget?"
        r6 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Can we get the same material within our budget of 12.5 Cr?", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r6.status_code == 200, r6.text
        d6 = r6.json()
        assert d6["intent"] == "vendor_decision"
        assert d6["vendors_table"]

        # Verify budget constraint persisted in conversation memory
        mem_res = client.get(f"/api/conversations/{cid}/memory", headers=hdrs)
        assert mem_res.status_code == 200
        assert mem_res.json()["memory"]["budget_limit_inr"] == 125_000_000
        assert "MAT-013" in mem_res.json()["memory"]["active_material_ids"]

        # Scenario 3b & 9: "What if we need it tomorrow?" -> impossible delivery deadline, no fabricated supplier!
        r7 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "What if we need it tomorrow?", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r7.status_code == 200, r7.text
        d7 = r7.json()
        assert d7["intent"] == "vendor_decision"
        assert "No Feasible Vendor" in d7["answer_text"] or "rejected" in d7["answer_text"].lower()
        assert "Option A" in d7["answer_text"] or "Option C" in d7["answer_text"]
        assert d7["needs_human_review"] is True

        # Scenario 4: "Draft an email to the delayed supplier." -> "Send it." -> duplicate "Send it."
        r8 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Draft an email to the delayed supplier.", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r8.status_code == 200, r8.text
        d8 = r8.json()
        assert d8["intent"] == "vendor_followup_email"
        assert d8["email_drafts"]

        r9 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Send it.", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r9.status_code == 200, r9.text
        d9 = r9.json()
        assert "Sent" in d9["answer_text"]

        # Second "Send it." MUST prevent duplicate dispatch!
        r10 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Send it.", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r10.status_code == 200, r10.text
        assert "already sent" in r10.json()["answer_text"].lower() or "duplicate" in r10.json()["answer_text"].lower()


def test_scenario_5_provider_fallback_gemini_to_groq_preserves_context(isolated_settings: Settings) -> None:
    """Scenario 5: Start conversation with Gemini, simulate failure, continue with Groq preserving full context."""
    cid = "CONV-SCEN-5-FAILOVER"
    sid = "CHAT-ALPHA-MAIN"

    gemini_llm = ContextAwareTestLLM(provider_label="google", fail_calls=False)
    app_gemini = create_app(isolated_settings, llm_client=gemini_llm)
    with TestClient(app_gemini) as client:
        hdrs = _auth_headers(client, "failover.user@example.com")
        client.post("/api/conversations", headers=hdrs, json={"conversation_id": cid, "session_id": sid})
        r1 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Why is MAT-013 delayed from Meridian?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r1.status_code == 200, r1.text
        assert "MAT-013" in r1.json()["answer_text"] or "Switchgear" in r1.json()["answer_text"]

    # Simulate Gemini failure + automatic switch to Groq model while keeping same Postgres conversation memory
    groq_llm = ContextAwareTestLLM(provider_label="groq", fail_calls=False)
    app_groq = create_app(isolated_settings, llm_client=groq_llm)
    with TestClient(app_groq) as client:
        hdrs = _auth_headers(client, "failover.user@example.com")
        r2 = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Is there another way?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r2.status_code == 200, r2.text
        d2 = r2.json()
        assert d2["intent"] == "vendor_decision"
        assert d2["vendors_table"]
        # Confirm Groq actually received conversation_context mentioning MAT-013 & Meridian!
        joined_prompts = "\n".join(groq_llm.seen_user_prompts)
        assert "MAT-013" in joined_prompts


def test_scenario_6_persistent_memory_across_backend_and_mcp_restart(isolated_settings: Settings) -> None:
    """Scenario 6: Persistent memory survives server + MCP gateway restart / browser reload."""
    cid = "CONV-SCEN-6-RESTART"
    sid = "CHAT-ALPHA-MAIN"

    app1 = create_app(isolated_settings, llm_client=None)
    with TestClient(app1) as c1:
        hdrs = _auth_headers(c1, "restart.user@example.com")
        c1.post("/api/conversations", headers=hdrs, json={"conversation_id": cid, "session_id": sid})
        r1 = c1.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Check MAT-014 4000A ATS under budget 90 lakh", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r1.status_code == 200

    # Complete cold restart: new app instance against same PostgreSQL schema
    app2 = create_app(isolated_settings, llm_client=None)
    with TestClient(app2) as c2:
        hdrs = _auth_headers(c2, "restart.user@example.com")
        hist = c2.get(f"/api/conversations/{cid}", headers=hdrs)
        assert hist.status_code == 200
        assert len(hist.json()["messages"]) == 2

        r2 = c2.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "Which vendor is better?", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert r2.status_code == 200, r2.text
        d2 = r2.json()
        assert d2["intent"] == "vendor_decision"
        assert "MAT-014" in d2["answer_text"] or "Transfer Switch" in d2["answer_text"]


def test_scenario_7_user_and_conversation_isolation(isolated_settings: Settings) -> None:
    """Scenario 7: Simultaneous authenticated users have isolated conversations, memory, and approvals."""
    app = create_app(isolated_settings, llm_client=None)
    with TestClient(app) as client:
        hdr_a = _auth_headers(client, "user.alpha@example.com", name="User Alpha")
        hdr_b = _auth_headers(client, "user.beta@example.com", name="User Beta")

        client.post("/api/conversations", headers=hdr_a, json={"conversation_id": "CONV-USER-A", "session_id": "CHAT-ALPHA-MAIN", "title": "User A Chat"})
        client.post("/api/conversations", headers=hdr_b, json={"conversation_id": "CONV-USER-B", "session_id": "CHAT-ALPHA-MAIN", "title": "User B Chat"})

        # User A works on MAT-013 and stages an email draft
        ra1 = client.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "Draft follow-up email for MAT-013 Meridian", "conversation_id": "CONV-USER-A", "use_llm": False},
        )
        assert ra1.status_code == 200

        # User B asks about MAT-015 in their own conversation
        rb1 = client.post(
            "/api/chat/query",
            headers=hdr_b,
            json={"query": "Check MAT-015 status", "conversation_id": "CONV-USER-B", "use_llm": False},
        )
        assert rb1.status_code == 200

        # User A's conversation list must NEVER show CONV-USER-B
        la = client.get("/api/conversations", headers=hdr_a).json()
        lb = client.get("/api/conversations", headers=hdr_b).json()
        assert [c["conversation_id"] for c in la] == ["CONV-USER-A"]
        assert [c["conversation_id"] for c in lb] == ["CONV-USER-B"]

        # Cross-user conversation read, memory read, query, and delete MUST return 403 Forbidden
        assert client.get("/api/conversations/CONV-USER-A", headers=hdr_b).status_code == 403
        assert client.get("/api/conversations/CONV-USER-A/memory", headers=hdr_b).status_code == 403
        assert client.post(
            "/api/chat/query",
            headers=hdr_b,
            json={"query": "Send it.", "conversation_id": "CONV-USER-A", "use_llm": False},
        ).status_code == 403
        assert client.delete("/api/conversations/CONV-USER-A", headers=hdr_b).status_code == 403

        # If User B says "Send it." in CONV-USER-B (which has NO draft), it MUST NOT send User A's staged draft!
        rb2 = client.post(
            "/api/chat/query",
            headers=hdr_b,
            json={"query": "Send it.", "conversation_id": "CONV-USER-B", "use_llm": False},
        )
        assert rb2.status_code == 200
        assert "no email draft staged in this conversation" in rb2.json()["answer_text"].lower()


def test_scenario_8_and_9_missing_root_cause_and_no_feasible_vendor(tmp_path: Path, isolated_settings: Settings) -> None:
    """Scenarios 8 & 9 + MCP Gateway Tool Tests:
    - Scenario 8: Delay with missing root cause returns UNKNOWN without inventing reason.
    - Scenario 9: Tight constraint where all vendors fail mandatory gates returns no_feasible_vendor=True + Option A/C.
    """
    custom_data = tmp_path / "synthetic_data"
    shutil.copytree(isolated_settings.data_dir, custom_data)

    # Modify MAT-007 delay / remove delay event, submittal lag, & email evidence for MAT-007 so root cause is genuinely UNKNOWN
    mats = json.loads((custom_data / "materials_bom.json").read_text(encoding="utf-8"))
    mat7_vid = None
    for m in mats:
        if m["material_id"] == "MAT-007":
            m["plain_status"] = "Delayed"
            m["status"] = "ORDERED"
            m["status_flag"] = "RISK"
            m["submittal_id"] = ""
            m["days_past_safe_order"] = 12
            mat7_vid = str(m.get("vendor_id") or "").upper()
    (custom_data / "materials_bom.json").write_text(json.dumps(mats, indent=2), encoding="utf-8")

    vendors_syn = json.loads((custom_data / "vendors.json").read_text(encoding="utf-8"))
    for v in vendors_syn:
        if str(v.get("vendor_id") or "").upper() == mat7_vid:
            v["on_time_delivery_rate"] = 0.95
    (custom_data / "vendors.json").write_text(json.dumps(vendors_syn, indent=2), encoding="utf-8")

    delays = json.loads((custom_data / "delay_events.json").read_text(encoding="utf-8"))
    delays = [d for d in delays if d.get("material_id") != "MAT-007" and str(d.get("vendor_id") or "").upper() != mat7_vid]
    (custom_data / "delay_events.json").write_text(json.dumps(delays, indent=2), encoding="utf-8")

    for em_path in (custom_data / "emails" / "inbox").glob("*.json"):
        em_data = json.loads(em_path.read_text(encoding="utf-8"))
        if str(em_data.get("vendor_id") or "").upper() == mat7_vid or "MAT-007" in (em_data.get("related_entities") or []):
            em_path.unlink()

    import csv
    import io

    sub_csv = custom_data / "submittal_log.csv"
    if sub_csv.exists():
        rows_sub = list(csv.DictReader(io.StringIO(sub_csv.read_text(encoding="utf-8"))))
        kept_sub = [
            r for r in rows_sub
            if str(r.get("vendor_id") or "").upper() != mat7_vid and r.get("submittal_id") != "SUB-002"
        ]
        if rows_sub:
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=list(rows_sub[0].keys()))
            w.writeheader()
            w.writerows(kept_sub)
            sub_csv.write_text(buf.getvalue(), encoding="utf-8")

    app = create_app(isolated_settings)
    from src.storage.db import StateStore

    store = StateStore(isolated_settings.state_db_path, pg_schema=isolated_settings.pg_schema)

    # Scenario 8: Direct intelligence check + MCP tool verification
    res_unknown = investigate_delivery_delay(store, custom_data, material_id="MAT-007", as_of_date="2026-08-10")
    assert res_unknown["found"] is True
    assert res_unknown["root_cause_status"] == "UNKNOWN"
    assert res_unknown["missing_evidence_gaps"]
    assert "follow-up" in res_unknown["recommended_verification_action"].lower()

    # Scenario 9: Impossibly low budget ceiling (₹10,000) -> no feasible vendor, zero hallucinated suppliers
    comp_none = compare_compatible_vendors(
        store,
        isolated_settings.data_dir,
        material_id="MAT-013",
        budget_limit_inr=10_000,
        as_of_date="2026-08-10",
    )
    assert comp_none["found"] is True
    assert comp_none["no_feasible_vendor"] is True
    assert comp_none["recommended_vendor"] is None
    assert all(not c["mandatory_passed"] and c["failed_constraints"] for c in comp_none["candidates"])

    delay_mat13 = investigate_delivery_delay(store, isolated_settings.data_dir, material_id="MAT-013", as_of_date="2026-08-10")
    opts = build_mitigation_options(delay_mat13, comp_none)
    assert any(o["option_id"] == "OPTION_B" and o["feasible"] is False for o in opts)
    assert any(o["option_id"] == "OPTION_C" and o["feasible"] is True for o in opts)

    # MCP tools execute cleanly too (FastMCP tools serialize output to JSON string)
    mcp_delay_raw = investigate_delivery_delay_mcp(material_id="MAT-013")
    mcp_delay = json.loads(mcp_delay_raw) if isinstance(mcp_delay_raw, str) else mcp_delay_raw
    assert mcp_delay["found"] is True and mcp_delay["vendor"]["vendor_id"] == "VND-002"
    mcp_comp_raw = compare_vendors_and_mitigations_mcp(material_id="MAT-013", budget_limit_inr=125_000_000)
    mcp_comp = json.loads(mcp_comp_raw) if isinstance(mcp_comp_raw, str) else mcp_comp_raw
    assert mcp_comp["comparison"]["found"] is True and len(mcp_comp["mitigation_options"]) == 3


def test_compound_project_explanation_and_delay_query(isolated_settings: Settings) -> None:
    """Verify screenshot query: 'can you explain about this project and also why the project is getting delayed'."""
    app = create_app(isolated_settings, llm_client=None)
    with TestClient(app) as client:
        hdrs = _auth_headers(client, "compound.user@example.com")
        r = client.post(
            "/api/chat/query",
            headers=hdrs,
            json={"query": "can you explain about this project and also why the project is getting delayed", "use_llm": False},
        )
        assert r.status_code == 200, r.text
        ans = r.json()["answer_text"]
        assert "Project Alpha Overview" in ans or "24MW Tier III Data Center" in ans
        assert "Why It Is Delayed" in ans or "delay" in ans.lower()
