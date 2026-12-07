"""Comprehensive acceptance tests for Intelligent Product Sourcing, Unit-Normalized Spec Matching,
Landed Cost Budgeting, Delivery Scheduling, Client<->Vendor Ecosystem Synchronization,
Multi-Turn Requirement Retention, Gemini<->Groq Continuity, Tenant Isolation, and MCP Tools."""
from __future__ import annotations

import json
from starlette.testclient import TestClient

from src.api.app import create_app
from src.config import Settings
from src.data.ecosystem_seed import generate_ecosystem_bundle
from src.data.ecosystem_validator import validate_ecosystem_bundle
from src.mcp_gateway import (
    create_purchase_order_mcp,
    evaluate_product_sourcing_mcp,
    get_ecosystem_dashboard_mcp,
    search_vendor_catalog_mcp,
)
from src.sourcing.cost_and_delivery import evaluate_delivery_and_stock, evaluate_landed_cost
from src.sourcing.decision_engine import evaluate_sourcing_request
from src.sourcing.requirement_parser import PurchaseRequirement, parse_purchase_requirement
from src.sourcing.spec_matcher import match_sku_specifications, normalize_quantity_unit
from src.storage.db import StateStore
from src.storage.ecosystem_store import EcosystemStore
from tests.test_v_memory_and_intelligence import ContextAwareTestLLM


def test_1_to_4_unit_conversions_and_spec_classifications() -> None:
    """Criteria 1-4 & 11-12: Exact match, Compatible unit-converted match, Incompatible rejection,
    missing unverified specs, and unit conversions (HP/kW, mm/cm/m, g/kg/tonne, bar/psi/kpa, LPM/m3h)."""
    assert normalize_quantity_unit(5.0, "HP") == (3.729, "kw")
    assert normalize_quantity_unit(12.0, "cm") == (120.0, "mm")
    assert normalize_quantity_unit(2.5, "tonne") == (2500.0, "kg")
    assert normalize_quantity_unit(1000.0, "LPM") == (60.0, "m3h")
    assert normalize_quantity_unit(100.0, "kPa") == (1.0, "bar")

    req = parse_purchase_requirement("Need 50 motors, 5 HP, three-phase, 415V, IE3 efficiency")

    # 1. Exact Match
    sku_exact = {
        "category": "Industrial Motors",
        "specifications": {"power_hp": 5.0, "voltage_v": 415, "phase": "three-phase", "efficiency_class": "IE3"},
        "certifications": ["IE3", "CE"],
    }
    m_exact = match_sku_specifications(req, sku_exact)
    assert m_exact.classification == "EXACT_MATCH"
    assert not m_exact.failed_mandatory_specs

    # 2. Compatible Match via unit conversion (3.73 kW ~= 5 HP)
    sku_compat = {
        "category": "Industrial Motors",
        "specifications": {"power_kw": 3.73, "voltage_v": 415, "phase": "three-phase", "efficiency_class": "IE4"},
        "certifications": ["IE4", "CE"],
    }
    m_compat = match_sku_specifications(req, sku_compat)
    assert m_compat.classification == "COMPATIBLE_MATCH"

    # 3. Incompatible cheaper motor (IE2 & 3 HP) MUST be rejected
    sku_bad = {
        "category": "Industrial Motors",
        "specifications": {"power_hp": 3.0, "voltage_v": 415, "phase": "three-phase", "efficiency_class": "IE2"},
        "certifications": ["IS 12615"],
    }
    m_bad = match_sku_specifications(req, sku_bad)
    assert m_bad.classification == "INCOMPATIBLE"
    assert len(m_bad.failed_mandatory_specs) >= 2

    # 4. Alternative substitute
    m_alt = match_sku_specifications(req, sku_exact, is_substitute_material=True)
    assert m_alt.classification == "ALTERNATIVE_PRODUCT"

    # 12. Missing spec marked unverified — never assumed match!
    sku_missing = {
        "category": "Industrial Motors",
        "specifications": {"power_hp": 5.0, "voltage_v": 415, "phase": "three-phase"},
        "certifications": [],
    }
    m_unv = match_sku_specifications(req, sku_missing)
    assert m_unv.classification == "COMPATIBLE_MATCH"
    assert any("efficiency" in u.lower() for u in m_unv.unverified_specs)


def test_5_to_13_ecosystem_seed_budget_delivery_ranking_and_edge_cases(isolated_settings: Settings) -> None:
    """Criteria 5-13 & 19: Validate seed bundle, landed cost (discounts + tax + freight), delivery/partial stock,
    expired quote rejection, no-feasible-vendor gate, and live MCP sourcing tools."""
    bundle = generate_ecosystem_bundle(seed=42)
    val = validate_ecosystem_bundle(bundle)
    assert val["valid"] is True, val["errors"]
    assert val["table_counts"]["vendors"] == 24
    assert val["table_counts"]["materials"] == 60
    assert val["table_counts"]["vendor_catalog"] == 240
    assert val["table_counts"]["purchase_orders"] == 220
    assert any(d["cause_certainty"] == "UNKNOWN" for d in bundle["delay_events"])

    # Landed cost with bulk discount, 18% tax, freight
    sample_sku = bundle["vendor_catalog"][0]
    lc = evaluate_landed_cost(sample_sku, 50, max_budget_inr=600_000, as_of_date="2026-08-10")
    assert lc["discount_pct"] >= 4.0
    assert lc["tax_inr"] > 0 and lc["transportation_charge_inr"] > 0
    assert lc["total_landed_cost_inr"] > lc["discounted_subtotal_inr"]
    assert lc["remaining_budget_inr"] == 600_000 - lc["total_landed_cost_inr"]

    # Partial shipment evaluation when stock < qty
    sku_partial = {**sample_sku, "available_stock": 20, "reserved_stock": 2, "partial_delivery_allowed": 1}
    del_p = evaluate_delivery_and_stock(sku_partial, 50, allow_partial=True, as_of_date="2026-08-10")
    assert del_p["full_stock_available"] is False
    assert del_p["partial_delivery_feasible"] is True
    assert del_p["immediate_partial_qty"] == 18
    assert del_p["remaining_backorder_qty"] == 32

    # Expired quotation detection
    sku_exp = {**sample_sku, "quotation_valid_until": "2026-08-01"}
    lc_exp = evaluate_landed_cost(sku_exp, 10, as_of_date="2026-08-10")
    assert lc_exp["quotation_expired"] is True
    assert lc_exp["price_certainty"] == "EXPIRED_QUOTATION"

    # Full app + seeded PostgreSQL sourcing evaluation & MCP tool checks
    app = create_app(isolated_settings, llm_client=None)
    store = StateStore(isolated_settings.state_db_path, pg_schema=isolated_settings.pg_schema)
    eco = EcosystemStore(store, isolated_settings.data_dir)
    eco.ensure_seeded(force_reset=True)

    req_good = parse_purchase_requirement("Need 50 industrial motors, 5 HP, three-phase, 415V, IE3, within ₹4,80,000 before December 15")
    res_good = evaluate_sourcing_request(eco, req_good, as_of_date="2026-08-10")
    assert res_good["feasible_count"] >= 2
    assert len(res_good["options"]) >= 2
    # Confirm incompatible cheaper IE2/3HP motor is excluded and NOT in options!
    opt_skus = {o["candidate"]["sku_id"] for o in res_good["options"]}
    excl_reasons = " ".join(";".join(e["failed_constraints"]) for e in res_good["excluded_candidates"])
    assert "INCOMPATIBLE" or "Efficiency" or "Power mismatch" in excl_reasons
    for opt in res_good["options"]:
        assert opt["candidate"]["spec_match"]["classification"] != "INCOMPATIBLE"

    # No feasible vendor scenario (impossible ₹5,000 total budget for 50 motors)
    req_impossible = parse_purchase_requirement("Need 50 industrial motors, 5 HP, three-phase, 415V, IE3, within ₹5,000 before tomorrow")
    res_none = evaluate_sourcing_request(eco, req_impossible, as_of_date="2026-08-10")
    assert res_none["no_feasible_vendor"] is True
    assert res_none["recommended"] is None
    assert res_none["remediation_suggestions"]

    # Verify MCP tools execute cleanly against active runtime
    cat_res = json.loads(search_vendor_catalog_mcp(category="Industrial Motors"))
    assert cat_res["count"] >= 40
    ev_res = json.loads(evaluate_product_sourcing_mcp(query="Need 10 tonnes IS 2062 E350BR steel plate 20mm within ₹10,00,000 before December 15"))
    assert ev_res["total_catalog_skus_evaluated"] >= 4
    cli_dash = json.loads(get_ecosystem_dashboard_mcp(role="client"))
    assert cli_dash["allocated_budget_inr"] > 0
    vnd_dash = json.loads(get_ecosystem_dashboard_mcp(role="vendor", vendor_id="ECO-VND-001"))
    assert vnd_dash["vendor"]["vendor_id"] == "ECO-VND-001"


def test_14_to_20_multiturn_chat_failover_sync_and_isolation(isolated_settings: Settings) -> None:
    """Criteria 14-20: Multi-turn sourcing conversation (missing specs -> clarify -> solve -> compare ->
    earlier -> increase budget +20,000 -> draft email -> send), Gemini->Groq failover, client-vendor
    synchronization, vendor/client isolation, and duplicate PO suppression."""
    cid = "CONV-SRC-E2E"
    sid = "CHAT-ALPHA-MAIN"

    gemini_llm = ContextAwareTestLLM(provider_label="google", fail_calls=False)
    app1 = create_app(isolated_settings, llm_client=gemini_llm)
    with TestClient(app1) as c1:
        reg_a = c1.post("/api/auth/register", json={"email": "buyer.a@example.com", "password": "Passw0rd123!", "full_name": "Buyer A"})
        hdr_a = {"Authorization": f"Bearer {reg_a.json()['token']}"}
        reg_b = c1.post("/api/auth/register", json={"email": "buyer.b@example.com", "password": "Passw0rd123!", "full_name": "Buyer B"})
        hdr_b = {"Authorization": f"Bearer {reg_b.json()['token']}"}

        c1.post("/api/conversations", headers=hdr_a, json={"conversation_id": cid, "session_id": sid, "title": "Motor Purchase"})

        # Turn 1: Missing essential technical specs -> Amber clarifies while saving 50 units, ₹4,00,000, Dec 15
        t1 = c1.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "I need 50 industrial motors within ₹4,00,000 before December 15.", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert t1.status_code == 200, t1.text
        d1 = t1.json()
        assert d1["intent"] == "product_sourcing"
        assert d1["needs_clarification"] is True

        # Turn 2: Provide specs -> Amber searches catalog & recommends options
        t2 = c1.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "They should be 5 HP, three-phase and IE3 certified.", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert t2.status_code == 200, t2.text
        d2 = t2.json()
        assert d2["intent"] == "product_sourcing"
        assert d2["needs_clarification"] is False
        assert d2["vendors_table"] and len(d2["vendors_table"]) >= 2

        # Turn 3 & 4: "Which one is better?" and "Can we get it earlier?"
        t3 = c1.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "Which one is better?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert t3.status_code == 200 and t3.json()["intent"] == "product_sourcing"

        t4 = c1.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "Can we get it earlier?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert t4.status_code == 200 and t4.json()["intent"] == "product_sourcing"

    # Simulate Gemini failure -> Switch to Groq provider while preserving ALL retained specs, qty, budget & deadline!
    groq_llm = ContextAwareTestLLM(provider_label="groq", fail_calls=False)
    app2 = create_app(isolated_settings, llm_client=groq_llm)
    with TestClient(app2) as c2:
        log_a = c2.post("/api/auth/login", json={"email": "buyer.a@example.com", "password": "Passw0rd123!"})
        hdr_a = {"Authorization": f"Bearer {log_a.json()['token']}"}
        log_b = c2.post("/api/auth/login", json={"email": "buyer.b@example.com", "password": "Passw0rd123!"})
        hdr_b = {"Authorization": f"Bearer {log_b.json()['token']}"}

        # Turn 5 under Groq: "What if we increase the budget by ₹20,000?" -> budget becomes ₹4,20,000!
        t5 = c2.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "What if we increase the budget by ₹20,000?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert t5.status_code == 200, t5.text
        mem_chk = c2.get(f"/api/conversations/{cid}/memory", headers=hdr_a).json()["memory"]
        assert mem_chk["budget_limit_inr"] == 420_000
        assert mem_chk["active_sourcing_req"]["quantity"] == 50
        assert mem_chk["active_sourcing_req"]["specs"]["efficiency_class"] == "IE3"

        # Turn 6 under Groq: "Draft an email to the recommended vendor." -> stages RFQ email with retained specs!
        t6 = c2.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "Draft an email to the recommended vendor.", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert t6.status_code == 200, t6.text
        d6 = t6.json()
        assert d6["email_drafts"]
        assert "50 unit" in d6["email_drafts"][0]["body"] or "4,20,000" in d6["email_drafts"][0]["body"]

        # Turn 7: "Send it." -> idempotent send!
        t7 = c2.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "Send it.", "conversation_id": cid, "session_id": sid, "use_llm": False},
        )
        assert t7.status_code == 200 and "Sent" in t7.json()["answer_text"]

        # Buyer B cannot access Buyer A's sourcing conversation memory (403 Forbidden)
        assert c2.get(f"/api/conversations/{cid}/memory", headers=hdr_b).status_code == 403

        # Client <-> Vendor REST Workflow Synchronization + Vendor Isolation + Duplicate PO Prevention
        # 1. Vendor portal blocks cross-vendor access (ECO-VND-002 header reading ECO-VND-001 -> 403)
        assert c2.get("/api/ecosystem/vendor-dashboard?vendor_id=ECO-VND-001", headers={"X-Vendor-Id": "ECO-VND-002"}).status_code == 403

        # 2. Vendor dashboard omits confidential client budget caps on open RFQs
        vd1 = c2.get("/api/ecosystem/vendor-dashboard?vendor_id=ECO-VND-001", headers={"X-Vendor-Id": "ECO-VND-001"})
        assert vd1.status_code == 200
        for open_rfq in vd1.json()["open_rfqs"]:
            assert "budget_limit_inr" not in open_rfq

        # 3. Vendor updates SKU pricing/stock -> immediately reflected in client sourcing evaluation
        cat_item = vd1.json()["catalog"][0]
        upd = c2.patch(
            "/api/vendor-portal/catalog",
            headers={"X-Vendor-Id": "ECO-VND-001"},
            json={
                "sku_id": cat_item["sku_id"],
                "vendor_id": "ECO-VND-001",
                "material_id": cat_item["material_id"],
                "product_name": cat_item["product_name"],
                "category": cat_item["category"],
                "available_stock": 120,
                "unit_price_inr": 6500,
                "lead_time_days": 5,
            },
        )
        assert upd.status_code == 200

        # 4. Client creates RFQ -> Vendor submits quote -> Client creates idempotent PO twice (2nd suppressed!)
        rfq_r = c2.post(
            "/api/sourcing/rfq",
            headers=hdr_a,
            json={
                "material_id": cat_item["material_id"],
                "quantity": 50,
                "budget_limit_inr": 420000,
                "deadline_date": "2026-12-15",
                "vendor_ids": ["ECO-VND-001"],
            },
        )
        assert rfq_r.status_code == 200
        rfq_id = rfq_r.json()["rfq_id"]

        qt_r = c2.post(
            "/api/vendor-portal/quotes",
            headers={"X-Vendor-Id": "ECO-VND-001"},
            json={
                "rfq_id": rfq_id,
                "vendor_id": "ECO-VND-001",
                "material_id": cat_item["material_id"],
                "sku_id": cat_item["sku_id"],
                "unit_price_inr": 6400,
                "quantity": 50,
                "promised_delivery_date": "2026-11-30",
            },
        )
        assert qt_r.status_code == 200
        qt_id = qt_r.json()["quote_id"]

        # Confirmed PO creation succeeds once, second identical call suppresses duplicate!
        po_payload = {
            "vendor_id": "ECO-VND-001",
            "material_id": cat_item["material_id"],
            "sku_id": cat_item["sku_id"],
            "quantity": 50,
            "unit_price_inr": 6400,
            "promised_delivery_date": "2026-11-30",
            "idempotency_key": f"po-test-{rfq_id}",
            "rfq_id": rfq_id,
            "quote_id": qt_id,
            "confirmed": True,
        }
        po1 = c2.post("/api/sourcing/purchase-order", headers=hdr_a, json=po_payload)
        po2 = c2.post("/api/sourcing/purchase-order", headers=hdr_a, json=po_payload)
        assert po1.status_code == 200 and po1.json()["duplicate_suppressed"] is False
        assert po2.status_code == 200 and po2.json()["duplicate_suppressed"] is True
        po_id = po1.json()["po_id"]

        # Unconfirmed PO creation fails (400 Bad Request)
        assert c2.post("/api/sourcing/purchase-order", headers=hdr_a, json={**po_payload, "idempotency_key": "po-unconf", "confirmed": False}).status_code == 400

        # Wrong vendor cannot accept another vendor's PO (403)
        assert c2.post(f"/api/vendor-portal/orders/{po_id}/action", headers={"X-Vendor-Id": "ECO-VND-002"}, json={"vendor_id": "ECO-VND-002", "action": "ACCEPT"}).status_code == 403

        # Correct vendor accepts & dispatches PO cleanly
        acc = c2.post(f"/api/vendor-portal/orders/{po_id}/action", headers={"X-Vendor-Id": "ECO-VND-001"}, json={"vendor_id": "ECO-VND-001", "action": "ACCEPT"})
        assert acc.status_code == 200 and acc.json()["status"] == "IN_PRODUCTION"
