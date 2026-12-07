"""QA Tests for Structured Delay Answer, Citation/Vendor Grounding, Sync, and Restart-Only Recovery."""
from __future__ import annotations

import json
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from scripts.generate_data import generate_dataset
from src.api.app import create_app
from src.config import Settings


@pytest.fixture()
def qa_client(tmp_path: Path):
    data_dir = tmp_path / "data"
    generate_dataset(data_dir, clean=True)
    cfg = Settings(
        data_dir=data_dir,
        database_url=None,
        state_db_path=tmp_path / "qa.db",
        checkpoint_db_path=tmp_path / "qa_ckpt.db",
        action_log_jsonl_path=tmp_path / "logs" / "qa_actions.jsonl",
        llm_validate_models_on_startup=False,
    )
    app = create_app(settings=cfg)
    client = TestClient(app)
    return client, data_dir, cfg


def test_a_verdict_numbers_match_generated_report(qa_client):
    """(a) Structured delay verdict line numbers and tiles match the verified executive report."""
    client, _, _ = qa_client

    delay_resp = client.post(
        "/api/chat/query",
        json={"session_id": "CHAT-ALPHA-MAIN", "query": "why is the project delayed", "use_llm": False},
    )
    assert delay_resp.status_code == 200, delay_resp.text
    d = delay_resp.json()

    # Intent strictness: no report_card attached and no unsolicited cost exposure tile on pure delay query
    assert d["intent"] == "delay_analysis"
    assert d["report_card"] is None
    sc = d["structured_card"]
    assert sc is not None
    tile_labels = [t["label"] for t in sc["key_numbers"]]
    assert "Cost exposure" not in tile_labels

    # Generate explicit report and verify forecast date & contract date match verdict_line
    rep_resp = client.post(
        "/api/chat/query",
        json={"session_id": "CHAT-ALPHA-MAIN", "query": "Generate today's report", "use_llm": False},
    )
    assert rep_resp.status_code == 200, rep_resp.text
    rc = rep_resp.json()["report_card"]
    assert rc is not None

    from src.utils.formatting import format_indian_date

    likely_raw = rc["report_json"]["finish_forecast"]["forecast_finish_range"]["likely"]
    contract_raw = rc["report_json"]["finish_forecast"]["contract_finish_date"]
    assert format_indian_date(likely_raw) in sc["verdict_line"]
    assert format_indian_date(contract_raw) in sc["verdict_line"]


def test_b_every_vendor_and_citation_exists_in_dataset(qa_client):
    """(b) Every vendor, material, and citation path returned exists in the workspace JSON/data files."""
    client, data_dir, _ = qa_client

    vendors_json = json.loads((data_dir / "vendors.json").read_text(encoding="utf-8"))
    known_vendors = vendors_json if isinstance(vendors_json, list) else vendors_json.get("vendors", [])
    known_vendor_names = {v["vendor_name"] for v in known_vendors}
    known_vendor_ids = {v["vendor_id"] for v in known_vendors}

    resp = client.post(
        "/api/chat/query",
        json={"session_id": "CHAT-ALPHA-MAIN", "query": "why is the project delayed", "use_llm": False},
    )
    assert resp.status_code == 200
    body = resp.json()
    sc = body["structured_card"]
    assert len(sc["top_drivers"]) <= 3
    assert len(sc["top_drivers"]) >= 1

    all_rows = sc["top_drivers"] + sc["other_items"]
    for row in all_rows:
        assert row["citations"], f"{row['material_id']} missing inline source citations"
        for cite in row["citations"]:
            doc_rel = cite["document"]
            assert (data_dir / doc_rel).exists(), f"Citation doc not found: {doc_rel}"
        if row["vendor_name"] != "No vendor linked":
            assert row["vendor_name"] in known_vendor_names
            assert row["vendor_id"] in known_vendor_ids

    # Confidence never bare "Low confidence"; suspected causes are clearly separated
    assert body["confidence"]["rationale"]
    assert sc["suspected_causes"]


def test_c_chat_drafts_and_pending_panel_stay_in_sync(qa_client):
    """(c) Approval cards in chat match GET /pending items (right panel) and sync after approval."""
    client, _, _ = qa_client

    resp = client.post(
        "/api/chat/query",
        json={"session_id": "CHAT-ALPHA-MAIN", "query": "why is the project delayed", "use_llm": False},
    )
    assert resp.status_code == 200
    drafts = resp.json()["email_drafts"]
    actionable_ids = {d["approval_id"] for d in drafts if not d["missing_contact"] and d["status"] == "PENDING"}

    pend_before = client.get("/api/pending?session_id=CHAT-ALPHA-MAIN").json()
    pending_ids = {it["item_id"] for it in pend_before["items"] if it["kind"] == "approval_email"}
    assert actionable_ids == pending_ids

    # Decide one approval -> disappears from /pending immediately
    first_id = next(iter(actionable_ids))
    client.post(
        "/api/chat/approvals/decide",
        json={"session_id": "CHAT-ALPHA-MAIN", "decisions": [{"approval_id": first_id, "decision": "reject"}]},
    )
    pend_after = client.get("/api/pending?session_id=CHAT-ALPHA-MAIN").json()
    after_ids = {it["item_id"] for it in pend_after["items"] if it["kind"] == "approval_email"}
    assert first_id not in after_ids
    assert len(after_ids) == len(actionable_ids) - 1


def test_e_recovery_banner_only_on_restart_not_ordinary_conversation_open(qa_client):
    """(e) Opening an ordinary conversation returns recovery_notice=None; force_restart triggers real recovery."""
    client, _, _ = qa_client

    conv = client.post(
        "/api/conversations",
        json={"session_id": "CHAT-ALPHA-MAIN", "title": "Delay Check"},
    ).json()
    cid = conv["conversation_id"]

    q = client.post(
        "/api/chat/query",
        json={
            "session_id": "CHAT-ALPHA-MAIN",
            "conversation_id": cid,
            "query": "why is the project delayed",
            "use_llm": False,
        },
    )
    assert q.status_code == 200

    # Approve one draft so a WAITING reply exists
    actionable = next(d for d in q.json()["email_drafts"] if not d["missing_contact"])
    client.post(
        "/api/chat/approvals/decide",
        json={
            "session_id": "CHAT-ALPHA-MAIN",
            "decisions": [{"approval_id": actionable["approval_id"], "decision": "send"}],
        },
    )

    # Opening ordinary conversation MUST NOT emit recovery_notice
    detail = client.get(f"/api/conversations/{cid}").json()
    assert detail["recovery_notice"] is None

    # Simulating genuine cold restart emits recovery_notice with a boot_id
    sim = client.post(
        "/api/chat/dev/simulate?session_id=CHAT-ALPHA-MAIN",
        json={"kind": "force_restart"},
    )
    assert sim.status_code == 200
    rec = sim.json()["recovery_notice"]
    assert rec["resumed"] is True
    assert rec["badge"] == "Resumed where it left off"
    assert rec["boot_id"]
