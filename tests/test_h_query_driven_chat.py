"""Automated tests for Amber Computer's Query-Driven, Chat-Only Architecture.

Verifies all 6 hard requirements:
  (a) Idle agent sends nothing and GET /pending is empty until user acts or an event arrives.
  (b) Report is generated strictly ONLY on explicit `generate_report` intent (never attached to other intents).
  (c) Delayed-materials query produces vendor email drafts ONLY for delayed/at-risk items (not on-track items).
  (d) Nothing writes to outbox before explicit human approval.
  (e) Double-approve executes strictly ONE email (second attempt returns SKIPPED_DUPLICATE & 1 file in outbox).
  (f) Vendor with missing contact email (VND-004) is flagged "Needs human review" and never guessed or emailed.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from starlette.testclient import TestClient

from scripts.generate_data import generate_dataset
from src.api.app import create_app
from src.config import Settings


@pytest.fixture()
def chat_client(isolated_settings):
    isolated_settings.llm_validate_models_on_startup = False
    app = create_app(settings=isolated_settings)
    with TestClient(app) as client:
        yield client, isolated_settings.data_dir, isolated_settings.action_log_jsonl_path


def test_a_idle_agent_sends_nothing_and_pending_is_empty(chat_client):
    """(a) Idle agent sends nothing, writes nothing to outbox, generates no report, and GET /pending is empty."""
    client, data_dir, log_path = chat_client

    resp = client.get("/pending")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 0
    assert body["items"] == []

    outbox = list((data_dir / "emails/outbox").glob("*.json"))
    assert outbox == []
    assert not (data_dir / "report_cache").exists() or list((data_dir / "report_cache").glob("*")) == []
    assert not log_path.exists()


def test_b_report_generated_only_on_request(chat_client):
    """(b) Report is NEVER generated on materials/delay/cost/out_of_scope queries — ONLY on explicit generate_report."""
    client, data_dir, _ = chat_client

    # Non-report queries must NEVER return a report_card or write report_cache
    for prompt, expected_intent in [
        ("What is the total project budget and spent so far?", "cost_budget"),
        ("What is the weather in Tokyo tomorrow?", "out_of_scope"),
        ("Show vendor reliability and past purchase history", "vendor_info"),
    ]:
        r = client.post("/api/chat/query", json={"query": prompt, "use_llm": False})
        assert r.status_code == 200
        d = r.json()
        assert d["intent"] == expected_intent
        assert d["report_card"] is None
        if expected_intent == "out_of_scope":
            assert "can't answer that from the project data" in d["answer_text"].lower()

    assert not (data_dir / "report_cache").exists() or list((data_dir / "report_cache").glob("*.pdf")) == []

    # Explicit report request generates the verified report card + real PDF
    r_rep = client.post(
        "/api/chat/query",
        json={"query": "Generate today's report", "use_llm": False},
    )
    assert r_rep.status_code == 200
    d_rep = r_rep.json()
    assert d_rep["intent"] == "generate_report"
    assert d_rep["report_card"] is not None
    assert d_rep["scope_note"]
    assert d_rep["report_card"]["verdict"] in ("ON TRACK", "AT RISK", "DELAYED")
    assert d_rep["report_card"]["pdf_url"].startswith("/jobs/")

    # Downloading the PDF from the returned URL yields a valid PDF
    pdf_resp = client.get(d_rep["report_card"]["pdf_url"])
    assert pdf_resp.status_code == 200
    assert pdf_resp.content.startswith(b"%PDF-")


def test_c_d_e_delayed_materials_drafts_only_delayed_and_idempotent_send(chat_client):
    """(c) Drafts only for delayed/at-risk items, (d) nothing sends before approval, (e) double-approve sends 1 email."""
    client, data_dir, log_path = chat_client

    r = client.post(
        "/api/chat/query",
        json={"query": "Which materials are yet to arrive and which are delayed?", "use_llm": False},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["intent"] in ("materials_status", "delay_analysis")
    assert body["report_card"] is None

    table = body["materials_table"]
    drafts = body["email_drafts"]
    assert len(table) > 0
    assert len(drafts) > 0

    # (c) Every drafted material must be delayed/at-risk — healthy IN_TRANSIT/ORDERED items must NOT get drafts
    delayed_ids = {row["material_id"] for row in table if row["is_delayed_or_at_risk"]}
    healthy_ids = {row["material_id"] for row in table if not row["is_delayed_or_at_risk"]}
    draft_mat_ids = {d["material_id"] for d in drafts}
    assert draft_mat_ids == delayed_ids
    assert draft_mat_ids.isdisjoint(healthy_ids)

    # (d) Outbox MUST still be strictly empty before human approval!
    outbox_dir = data_dir / "emails/outbox"
    assert list(outbox_dir.glob("*.json")) == []

    # GET /pending now reflects actionable pending drafts
    pend = client.get("/pending").json()
    assert pend["count"] >= 1

    # Pick first actionable draft with verified contact (e.g., Meridian VND-002)
    actionable = next(d for d in drafts if not d["missing_contact"] and d["to_email"])
    ap_id = actionable["approval_id"]

    # First approval -> sends exactly 1 email
    first_send = client.post(
        "/api/chat/approvals/decide",
        json={
            "decisions": [
                {
                    "approval_id": ap_id,
                    "decision": "send",
                    "edited_body": actionable["body"] + "\n\n[Confirmed by PM]",
                }
            ]
        },
    )
    assert first_send.status_code == 200
    res1 = first_send.json()["results"][0]
    assert res1["status"] == "SENT"
    assert actionable["vendor_id"] in res1["confirmation_text"]
    assert res1["log_id"] is not None
    assert len(list(outbox_dir.glob("*.json"))) == 1

    # (e) Double-approve the EXACT same approval_id -> MUST NOT send a second email!
    second_send = client.post(
        "/api/chat/approvals/decide",
        json={"decisions": [{"approval_id": ap_id, "decision": "send"}]},
    )
    assert second_send.status_code == 200
    res2 = second_send.json()["results"][0]
    assert res2["status"] == "SKIPPED_DUPLICATE"
    assert len(list(outbox_dir.glob("*.json"))) == 1
    assert "SKIPPED_DUPLICATE" in log_path.read_text(encoding="utf-8")


def test_f_vendor_with_missing_contact_flagged_not_guessed_and_simulated_reply_pending(chat_client):
    """(f) Vendor with missing contact (VND-004) is flagged Needs human review and never guessed; simulated reply enters /pending."""
    client, data_dir, _ = chat_client

    r = client.post(
        "/api/chat/query",
        json={"query": "Which items are delayed and why?", "use_llm": False},
    )
    assert r.status_code == 200
    drafts = r.json()["email_drafts"]

    voltedge_drafts = [d for d in drafts if d["vendor_id"] == "VND-004"]
    assert len(voltedge_drafts) == 1
    vd = voltedge_drafts[0]
    assert vd["missing_contact"] is True
    assert vd["to_email"] is None
    assert vd["needs_human_review"] is True
    assert vd["status"] == "NEEDS_HUMAN_REVIEW"
    assert vd["human_review_prompt"] and "VND-004" in vd["human_review_prompt"]

    # Attempting to approve a missing-contact draft MUST NOT send or invent an email
    attempt = client.post(
        "/api/chat/approvals/decide",
        json={"decisions": [{"approval_id": vd["approval_id"], "decision": "send"}]},
    )
    assert attempt.status_code == 200
    assert attempt.json()["results"][0]["status"] == "NEEDS_HUMAN_REVIEW"
    assert list((data_dir / "emails/outbox").glob("*.json")) == []

    # Simulated vendor reply (dev toggle) surfaces in GET /pending
    sim = client.post("/api/chat/dev/simulate", json={"kind": "inject_late_reply"})
    assert sim.status_code == 200
    pend_items = sim.json()["items"]
    assert any(it["kind"] == "vendor_reply" and it["vendor_id"] == "VND-002" for it in pend_items)
