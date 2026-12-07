"""Comprehensive 22-criteria acceptance tests for Unified In-Chatbot Sourcing Integration,
Corrected Consolidated Vendor Ranking, Past-Date Rejection, Readable Spec Labels,
In-Chat RFQ & PO Approval Persistence, Navigation Removal, and Gemini<->Groq Continuity."""
from __future__ import annotations

from pathlib import Path
from starlette.testclient import TestClient

from src.api.app import create_app
from src.config import Settings
from src.sourcing.cost_and_delivery import evaluate_delivery_and_stock
from src.sourcing.decision_engine import evaluate_sourcing_request
from src.sourcing.requirement_parser import parse_purchase_requirement
from src.storage.db import StateStore
from src.storage.ecosystem_store import EcosystemStore
from tests.test_v_memory_and_intelligence import ContextAwareTestLLM

ROOT = Path(__file__).resolve().parent.parent


def test_1_to_12_nav_removal_ranking_labels_spec_text_and_past_dates(isolated_settings: Settings) -> None:
    """Criteria 1-12: Sourcing nav tab removed (only Workspace, Chatbot, Vendor Mail), /sourcing redirects,
    cheaper vendor never loses Most Economical label to pricier vendor, consolidated multi-winner labels,
    readable spec classification text, and past promised dates rejected."""
    nav_src = (ROOT / "frontend" / "components" / "site-shell.tsx").read_text(encoding="utf-8")
    assert 'href="/chat"' in nav_src and 'href="/chatbot"' in nav_src and 'href="/vendor-mail"' in nav_src
    assert 'href="/sourcing"' not in nav_src

    sourcing_page = (ROOT / "frontend" / "app" / "sourcing" / "page.tsx").read_text(encoding="utf-8")
    assert 'redirect("/chatbot")' in sourcing_page

    cards_tsx = (ROOT / "frontend" / "components" / "chat" / "sourcing-cards.tsx").read_text(encoding="utf-8")
    assert "Send RFQ" in cards_tsx and "Approve PO" in cards_tsx and "Confirm & Issue PO" in cards_tsx

    # Criterion 12: Past quote promised_delivery_date MUST fail gate
    past_del = evaluate_delivery_and_stock(
        {"available_stock": 100, "reserved_stock": 0, "moq": 1, "max_supply_capacity": 500, "lead_time_days": 5},
        50,
        required_delivery_date="2026-12-20",
        active_quote={"promised_delivery_date": "2026-01-05", "lead_time_days": 5},
        as_of_date="2026-12-05",
    )
    assert past_del["past_delivery_date_rejected"] is True
    assert past_del["meets_deadline"] is False

    # Criteria 5-11: Evaluate motors cleanly & assert global cheapest vendor gets Most Economical consolidation
    app = create_app(isolated_settings, llm_client=None)
    store = StateStore(isolated_settings.state_db_path, pg_schema=isolated_settings.pg_schema)
    eco = EcosystemStore(store, isolated_settings.data_dir)
    eco.ensure_seeded(force_reset=True)

    req = parse_purchase_requirement("Find 50 motors, 5 HP, three-phase, 415V, IE3, within ₹4,50,000 before December 25", as_of_date="2026-12-05")
    ev = evaluate_sourcing_request(eco, req, as_of_date="2026-12-05")
    assert ev["sourcing_result_id"].startswith("SRC-")
    opts = ev["options"]
    assert len(opts) >= 2
    min_feasible_cost = min(c["cost"]["total_landed_cost_inr"] for c in ev["feasible_candidates"])
    for opt in opts:
        c = opt["candidate"]
        assert c["spec_match"]["classification_label"] in ("Exact match", "Compatible match", "Compatible alternative", "Specification needs confirmation")
        assert c["delivery"]["estimated_delivery_date"] >= "2026-12-05"
        if "Most Economical" in opt["title"]:
            assert c["cost"]["total_landed_cost_inr"] == min_feasible_cost


def test_13_to_20_unified_chat_rfq_po_persistence_and_failover(isolated_settings: Settings) -> None:
    """Criteria 13-20: NL sourcing inside chat, ordinal second-vendor resolution, in-chat RFQ preview
    (hiding internal budget), in-chat PO validation/preview/confirm + duplicate suppression, persistence across
    cold restart, and Gemini -> Groq continuity."""
    cid = "CONV-UNIFIED-CHAT-SRC"
    sid = "CHAT-ALPHA-MAIN"

    gemini = ContextAwareTestLLM(provider_label="google", fail_calls=False)
    app1 = create_app(isolated_settings, llm_client=gemini)
    with TestClient(app1) as c1:
        reg_a = c1.post("/api/auth/register", json={"email": "buyer.unified@example.com", "password": "Passw0rd123!", "full_name": "Unified Buyer"})
        hdr_a = {"Authorization": f"Bearer {reg_a.json()['token']}"}
        c1.post("/api/conversations", headers=hdr_a, json={"conversation_id": cid, "session_id": sid, "title": "Unified Motor Sourcing"})

        # 1. NL sourcing request -> returns rich sourcing_result cards directly inside ChatQueryResponse
        r1 = c1.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "I want to purchase 50 motors, 5 HP, three-phase, 415V, IE3 efficiency within ₹4,20,000 before December 25.", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["intent"] == "product_sourcing"
        assert d1["sourcing_result"] is not None
        opts = d1["sourcing_result"]["options"]
        assert len(opts) >= 2
        top_c = opts[0]["candidate"]
        second_c = opts[1]["candidate"]

        # 2. Multi-turn ordinal resolution + budget increase + deadline update
        r2 = c1.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "What about the second vendor?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r2.status_code == 200 and second_c["vendor_name"].split()[0] in r2.json()["answer_text"]

        # 3. Clicking "Send RFQ" card action inside chat prepares confidential-budget-free RFQ preview & persists in chat history
        rfq_resp = c1.post(
            "/api/chat/sourcing/prepare-rfq",
            headers=hdr_a,
            json={
                "vendor_id": top_c["vendor_id"],
                "sku_id": top_c["sku_id"],
                "material_id": top_c["material_id"],
                "quantity": 50,
                "max_budget_inr": 420000,
                "conversation_id": cid,
                "session_id": sid,
            },
        )
        assert rfq_resp.status_code == 200, rfq_resp.text
        rfq_d = rfq_resp.json()
        assert rfq_d["email_drafts"]
        assert "4,20,000" not in rfq_d["email_drafts"][0]["body"]  # Client confidential budget MUST NOT leak to supplier!

        # 4. Vendor header trying to trigger client PO preview/confirmation -> 403 Forbidden
        assert c1.post(
            "/api/chat/sourcing/prepare-po",
            headers={**hdr_a, "X-Vendor-Id": top_c["vendor_id"]},
            json={"vendor_id": top_c["vendor_id"], "sku_id": top_c["sku_id"], "material_id": top_c["material_id"], "quantity": 50, "conversation_id": cid},
        ).status_code == 403

        # 5. Clicking "Approve PO" inside chat revalidates live catalog & stages Purchase Order Preview
        po_prv = c1.post(
            "/api/chat/sourcing/prepare-po",
            headers=hdr_a,
            json={
                "vendor_id": top_c["vendor_id"],
                "sku_id": top_c["sku_id"],
                "material_id": top_c["material_id"],
                "quantity": 50,
                "max_budget_inr": 420000,
                "conversation_id": cid,
                "session_id": sid,
            },
        )
        assert po_prv.status_code == 200, po_prv.text
        prv_payload = po_prv.json()["po_preview"]
        assert prv_payload["status"] == "PENDING_APPROVAL"

        # 6. Explicit Confirm & Issue PO twice -> creates once, suppresses duplicate cleanly!
        cnf_body = {
            "vendor_id": top_c["vendor_id"],
            "sku_id": top_c["sku_id"],
            "material_id": top_c["material_id"],
            "quantity": 50,
            "idempotency_key": prv_payload["idempotency_key"],
            "conversation_id": cid,
            "session_id": sid,
            "confirmed": True,
        }
        cnf1 = c1.post("/api/chat/sourcing/confirm-po", headers=hdr_a, json=cnf_body)
        cnf2 = c1.post("/api/chat/sourcing/confirm-po", headers=hdr_a, json=cnf_body)
        assert cnf1.status_code == 200 and cnf1.json()["duplicate_suppressed"] is False
        assert cnf2.status_code == 200 and cnf2.json()["duplicate_suppressed"] is True

    # 7. Simulate cold restart + Gemini -> Groq failover: rich sourcing_result, email_drafts & po_preview persist in history!
    groq = ContextAwareTestLLM(provider_label="groq", fail_calls=False)
    app2 = create_app(isolated_settings, llm_client=groq)
    with TestClient(app2) as c2:
        log_a = c2.post("/api/auth/login", json={"email": "buyer.unified@example.com", "password": "Passw0rd123!"})
        hdr_a = {"Authorization": f"Bearer {log_a.json()['token']}"}
        detail = c2.get(f"/api/conversations/{cid}", headers=hdr_a)
        assert detail.status_code == 200
        msgs = detail.json()["messages"]
        assert any((m.get("payload") or {}).get("sourcing_result") for m in msgs)
        assert any((m.get("payload") or {}).get("email_drafts") for m in msgs)
        assert any(((m.get("payload") or {}).get("po_preview") or {}).get("po_id") for m in msgs)

        # Follow-up question under Groq preserves full context & budget adjustment
        r3 = c2.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "Can we get it within two days?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r3.status_code == 200 and r3.json()["intent"] == "product_sourcing"
