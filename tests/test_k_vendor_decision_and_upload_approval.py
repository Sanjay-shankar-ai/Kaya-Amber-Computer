"""Tests for Autonomous Vendor Cost/Delay Decision & Human-Approved Contacting."""
from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from scripts.generate_data import generate_dataset
from src.api.app import create_app
from src.config import Settings
from src.tools.side_effects import send_vendor_email


@pytest.fixture()
def decision_client(tmp_path: Path):
    data_dir = tmp_path / "data"
    generate_dataset(data_dir, clean=True)
    cfg = Settings(
        data_dir=data_dir,
        database_url=None,
        state_db_path=tmp_path / "decision.db",
        checkpoint_db_path=tmp_path / "decision_ckpt.db",
        action_log_jsonl_path=tmp_path / "logs" / "decision_actions.jsonl",
        llm_validate_models_on_startup=False,
    )
    app = create_app(settings=cfg)
    client = TestClient(app)
    return client, data_dir


def test_upload_vendor_list_ranks_cheapest_and_stages_approval_email(decision_client):
    """Uploading a vendor quote list parses prices/lead times, picks cheapest vendor, and stages PENDING approval."""
    client, data_dir = decision_client

    vendor_list_txt = (
        "Alternate Vendor Quotes for 480V Main Switchgear (MAT-013)\n"
        "Vendor: Titan Power Equip | Contact: Arjun Nair | quotes@titanpower.example.in | +91-98201-44551 | Product: 480V Switchgear | ₹11,80,00,000 | 14 weeks\n"
        "Vendor: Zenith Electricals Ltd | Contact: Meera Rao | bids@zenithelec.example.in | +91-99001-77882 | Product: 480V Switchgear | ₹9,40,00,000 | 10 weeks\n"
        "Vendor: Orion Switchgear Co | Contact: Ravi Verma | sales@orionswg.example.in | +91-98111-22334 | Product: 480V Switchgear | ₹10,95,00,000 | 8 weeks\n"
    ).encode("utf-8")

    up_resp = client.post(
        "/api/chat/documents/upload",
        data={"session_id": "CHAT-ALPHA-MAIN", "use_llm": "false"},
        files={"file": ("alternate_switchgear_quotes.txt", vendor_list_txt, "text/plain")},
    )
    assert up_resp.status_code == 200, up_resp.text
    payload = up_resp.json()
    turn = payload["assistant_turn"]
    assert turn["intent"] == "vendor_decision"
    assert "Zenith Electricals Ltd" in turn["answer_text"]
    assert "₹9,40,00,000" in turn["answer_text"]

    # Nothing sent before human approval!
    outbox = data_dir / "emails/outbox"
    assert not outbox.exists() or len(list(outbox.glob("*.json"))) == 0

    # Must stage PENDING approval email to cheapest vendor (Zenith Electricals Ltd)
    drafts = turn["email_drafts"]
    assert len(drafts) >= 1
    zenith_draft = next((d for d in drafts if d["vendor_name"] == "Zenith Electricals Ltd"), None)
    assert zenith_draft is not None
    assert zenith_draft["to_email"] == "bids@zenithelec.example.in"
    assert zenith_draft["status"] == "PENDING"

    # Also test natural language follow-up decision query
    q_resp = client.post(
        "/api/chat/query",
        json={
            "session_id": "CHAT-ALPHA-MAIN",
            "query": "Our switchgear is making too long delay. Analyze the vendor list and decide who gives less money and contact them.",
            "use_llm": False,
        },
    )
    assert q_resp.status_code == 200
    q_body = q_resp.json()
    assert q_body["intent"] == "vendor_decision"
    assert "Zenith Electricals Ltd" in q_body["answer_text"]
    assert len(q_body["email_drafts"]) >= 1

    # Human clicks Send -> writes exactly ONE outbox email & rejects duplicate retry
    apr_id = q_body["email_drafts"][0]["approval_id"]
    dec_resp = client.post(
        "/api/chat/approvals/decide",
        json={
            "session_id": "CHAT-ALPHA-MAIN",
            "decisions": [{"approval_id": apr_id, "decision": "send"}],
        },
    )
    assert dec_resp.status_code == 200
    assert dec_resp.json()["results"][0]["status"] == "SENT"
    assert dec_resp.json()["results"][0]["to_email"] == "bids@zenithelec.example.in"
    assert len(list(outbox.glob("*.json"))) == 1

    # Double-approve must skip duplicate
    dec2_resp = client.post(
        "/api/chat/approvals/decide",
        json={
            "session_id": "CHAT-ALPHA-MAIN",
            "decisions": [{"approval_id": apr_id, "decision": "send"}],
        },
    )
    assert dec2_resp.status_code == 200
    assert dec2_resp.json()["results"][0]["status"] == "SKIPPED_DUPLICATE"
    assert len(list(outbox.glob("*.json"))) == 1


def test_side_effect_blocks_unverified_memory_email(decision_client):
    """Unverified/fabricated email addresses must still be rejected even when memory contacts are supplied."""
    _, data_dir = decision_client
    with pytest.raises(ValueError, match="Refusing to email unverified"):
        send_vendor_email(
            data_dir,
            to_email="attacker@evil.example.com",
            vendor_id="VCM-FAKE-01",
            vendor_name="Zenith Electricals Ltd",
            subject="Test",
            body="Test",
            related_entity="MAT-013",
            simulated_day=1,
            idempotency_key="fake-key",
            verified_memory_contacts=[
                {
                    "contact_id": "VCM-DOC1-01",
                    "vendor_name": "Zenith Electricals Ltd",
                    "email": "bids@zenithelec.example.in",
                }
            ],
        )
