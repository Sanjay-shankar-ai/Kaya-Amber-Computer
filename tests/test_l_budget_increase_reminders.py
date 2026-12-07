"""Tests for Persistent Vendor Budget Tracking & Budget-Increase Return Reminders."""
from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from scripts.generate_data import generate_dataset
from src.api.app import create_app
from src.config import Settings


@pytest.fixture()
def budget_client(tmp_path: Path):
    data_dir = tmp_path / "data"
    generate_dataset(data_dir, clean=True)
    cfg = Settings(
        data_dir=data_dir,
        database_url=None,
        state_db_path=tmp_path / "budget.db",
        checkpoint_db_path=tmp_path / "budget_ckpt.db",
        action_log_jsonl_path=tmp_path / "logs" / "budget_actions.jsonl",
        llm_validate_models_on_startup=False,
    )
    app = create_app(settings=cfg)
    client = TestClient(app)
    return client, cfg


def test_upload_sent_budget_then_vendor_increase_reminds_on_return(budget_client):
    """Sent budget + vendor increase alert persists across reload/restart until acknowledged."""
    client, cfg = budget_client

    # 1) User shares/uploads proposed budget sent to vendor
    sent_doc = (
        "Sent Budget Proposal\n"
        "Vendor: Zenith Electricals Ltd | Contact: Meera Rao | bids@zenithelec.example.in | +91-99001-77882\n"
        "Scope: 480V Main Switchgear Lineup\n"
        "Proposed budget sent to Zenith Electricals Ltd: ₹9,40,00,000\n"
    ).encode("utf-8")

    up1 = client.post(
        "/api/chat/documents/upload",
        data={"session_id": "CHAT-ALPHA-MAIN", "use_llm": "false"},
        files={"file": ("sent_budget_zenith.txt", sent_doc, "text/plain")},
    )
    assert up1.status_code == 200, up1.text

    alerts_after_send = client.get("/api/chat/budget-alerts?session_id=CHAT-ALPHA-MAIN").json()
    assert alerts_after_send["pending_count"] == 0
    assert len(alerts_after_send["alerts"]) == 1
    assert alerts_after_send["alerts"][0]["vendor_name"] == "Zenith Electricals Ltd"
    assert alerts_after_send["alerts"][0]["sent_budget_inr"] == 94000000
    assert alerts_after_send["alerts"][0]["status"] == "SENT_BUDGET"

    # 2) While user is away, vendor sends revised cost notice reporting budget increase
    inc_doc = (
        "Vendor Revision Notice from Zenith Electricals Ltd\n"
        "Subject: Budget Revision for 480V Main Switchgear Lineup\n"
        "Zenith Electricals Ltd says the budget will increase to ₹10,80,00,000 due to copper busbar tariff hike.\n"
    ).encode("utf-8")

    up2 = client.post(
        "/api/chat/documents/upload",
        data={"session_id": "CHAT-ALPHA-MAIN", "use_llm": "false"},
        files={"file": ("zenith_budget_increase.txt", inc_doc, "text/plain")},
    )
    assert up2.status_code == 200, up2.text

    # 3) Simulate user returning later (new FastAPI/app instance reading same SQLite DB)
    restarted_client = TestClient(create_app(settings=cfg))
    alerts_on_return = restarted_client.get(
        "/api/chat/budget-alerts?session_id=CHAT-ALPHA-MAIN"
    ).json()
    assert alerts_on_return["pending_count"] == 1
    alert = alerts_on_return["alerts"][0]
    assert alert["status"] == "PENDING_REMINDER"
    assert alert["sent_budget_inr"] == 94000000
    assert alert["revised_budget_inr"] == 108000000
    assert alert["increase_inr"] == 14000000
    assert alert["increase_pct"] == pytest.approx(14.89, abs=0.2)

    # Pending feed should also surface the BGA reminder item
    pending_res = restarted_client.get("/api/pending?session_id=CHAT-ALPHA-MAIN").json()
    bga_items = [it for it in pending_res["items"] if it["item_id"].startswith("BGA-")]
    assert len(bga_items) == 1
    assert "Zenith Electricals Ltd" in bga_items[0]["title"]

    # 4) Asking Amber in chat recalls the remembered budget increase
    chat_res = restarted_client.post(
        "/api/chat/query",
        json={
            "session_id": "CHAT-ALPHA-MAIN",
            "query": "Did any vendor increase the budget while I was away? Any reminder?",
            "use_llm": False,
        },
    )
    assert chat_res.status_code == 200, chat_res.text
    chat_body = chat_res.json()
    assert "Zenith Electricals Ltd" in chat_body["answer_text"]
    assert "₹10,80,00,000" in chat_body["answer_text"]

    # 5) Acknowledge clears pending_count to 0
    ack_res = restarted_client.post(
        f"/api/chat/budget-alerts/{alert['alert_id']}/ack?session_id=CHAT-ALPHA-MAIN"
    )
    assert ack_res.status_code == 200, ack_res.text
    assert ack_res.json()["remaining_pending_count"] == 0

    alerts_after_ack = restarted_client.get(
        "/api/chat/budget-alerts?session_id=CHAT-ALPHA-MAIN"
    ).json()
    assert alerts_after_ack["pending_count"] == 0
    assert alerts_after_ack["alerts"][0]["status"] == "ACKNOWLEDGED"


def test_chat_budget_sent_and_increase_tracking(budget_client):
    """Chatting a sent budget then vendor increase creates and updates PENDING_REMINDER."""
    client, _ = budget_client

    q1 = client.post(
        "/api/chat/query",
        json={
            "session_id": "CHAT-ALPHA-MAIN",
            "query": "We sent a proposed budget of ₹5,00,00,000 to CryoPeak Thermal Systems for Liquid Cooling CDU",
            "use_llm": False,
        },
    )
    assert q1.status_code == 200, q1.text

    q2 = client.post(
        "/api/chat/query",
        json={
            "session_id": "CHAT-ALPHA-MAIN",
            "query": "CryoPeak Thermal Systems replied that the budget will increase to ₹5,75,00,000 due to compressor lead cost",
            "use_llm": False,
        },
    )
    assert q2.status_code == 200, q2.text

    alerts = client.get("/api/chat/budget-alerts?session_id=CHAT-ALPHA-MAIN").json()
    assert alerts["pending_count"] == 1
    row = alerts["alerts"][0]
    assert row["vendor_name"] == "CryoPeak Thermal Systems"
    assert row["sent_budget_inr"] == 50000000
    assert row["revised_budget_inr"] == 57500000
    assert row["increase_inr"] == 7500000
    assert row["status"] == "PENDING_REMINDER"
