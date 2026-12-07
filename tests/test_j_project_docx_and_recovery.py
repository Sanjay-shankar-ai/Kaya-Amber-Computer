"""Comprehensive automated test suite (a)-(g) for the Amber Computer upgrade.

Verifies every required criterion:
  (a) Agent answers ONLY the asked question (9-intent router incl. floor_product_question,
      clarifying question when ambiguous, honest out-of-scope handling, zero unsolicited reports).
  (b) Idle agent sends nothing and GET /pending returns empty.
  (c) Report is generated ONLY on request; PDF text AND Word DOCX text/tables match Report JSON
      1:1 with zero '$' or 'USD' tokens anywhere, and DOCX opens cleanly in python-docx.
  (d) Delay follow-up email sends ONLY after explicit approval and EXACTLY ONCE even on
      double-click / retry, and moves to 'Waiting for vendor reply'.
  (e) Simulated crash between 'email approved' (APPROVED_PENDING_SEND) and 'email sent' AND
      between 'email sent' and 'reply received' resumes cleanly after cold restart with ZERO
      duplicate emails, emits 'Resumed where it left off', and preserves SQLite conversation history.
  (f) Floor (/project/floors, /floors/{id}) and product (/project/products, /products/{code})
      endpoints plus /project/summary reconcile 1:1 with the Executive Report totals & counts.
  (g) Profile-driven vendor replies trigger replanning with honest date RANGES (earliest/likely/latest),
      never invent dates on vague/info replies, and silence past deadline drafts a reminder for approval.
"""
from __future__ import annotations

import io
from pathlib import Path

import docx
import pdfplumber
import pytest
from starlette.testclient import TestClient

from scripts.generate_data import generate_dataset
from src.api.app import create_app
from src.chat.query_service import QueryDrivenChatService
from src.chat.vendor_simulator import process_vendor_replies_for_day, recover_in_flight_work
from src.config import Settings
from src.schemas.chat import BatchApprovalRequest, ChatQueryRequest, SingleApprovalDecision
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.tools.fault_injector import inject_fault
from src.utils.formatting import format_indian_date, format_inr


@pytest.fixture()
def isolated_env(tmp_path: Path):
    data_dir = tmp_path / "data"
    generate_dataset(data_dir, clean=True)
    cfg = Settings(
        data_dir=data_dir,
        database_url=None,
        state_db_path=tmp_path / "amber.db",
        checkpoint_db_path=tmp_path / "ckpt.db",
        action_log_jsonl_path=tmp_path / "logs" / "actions.jsonl",
        llm_validate_models_on_startup=False,
        enable_real_email_send=False,
    )
    app = create_app(settings=cfg)
    client = TestClient(app)
    return tmp_path, data_dir, cfg, client


def test_a_and_b_idle_silence_and_strict_intent_routing(isolated_env):
    """(a) Answers only the asked intent (incl. floor/product & clarifying question) & (b) idle sends nothing."""
    _, data_dir, _, client = isolated_env

    # (b) Idle check: /pending empty and zero outbox emails created
    p0 = client.get("/pending?session_id=IDLE-TEST")
    assert p0.status_code == 200
    assert p0.json()["count"] == 0
    assert p0.json()["items"] == []
    outbox = data_dir / "emails/outbox"
    assert not outbox.exists() or len(list(outbox.glob("*.json"))) == 0

    # (a.1) Floor question -> floor_product_question, highlight_target=FLR-03, NO report attached
    r_fl = client.post(
        "/api/chat/query",
        json={"query": "What is the status of Floor 3?", "session_id": "IDLE-TEST", "use_llm": False},
    )
    assert r_fl.status_code == 200
    fl_body = r_fl.json()
    assert fl_body["intent"] == "floor_product_question"
    assert fl_body["report_card"] is None
    assert fl_body["highlight_target"]["kind"] == "floor"
    assert fl_body["highlight_target"]["id"] == "FLR-03"
    assert "Floor 3" in fl_body["answer_text"]

    # (a.2) Product question -> floor_product_question, highlight_target=MAT-013, NO report
    r_pr = client.post(
        "/api/chat/query",
        json={"query": "Tell me about MAT-013", "session_id": "IDLE-TEST", "use_llm": False},
    )
    assert r_pr.status_code == 200
    pr_body = r_pr.json()
    assert pr_body["intent"] == "floor_product_question"
    assert pr_body["report_card"] is None
    assert pr_body["highlight_target"]["kind"] == "product"
    assert pr_body["highlight_target"]["id"] == "MAT-013"
    assert "₹11,85,00,000" in pr_body["answer_text"]

    # (a.3) Ambiguous prompt -> asks ONE short clarifying question
    r_amb = client.post(
        "/api/chat/query",
        json={"query": "status", "session_id": "IDLE-TEST", "use_llm": False},
    )
    assert r_amb.status_code == 200
    amb_body = r_amb.json()
    assert amb_body["needs_clarification"] is True
    assert amb_body["clarifying_question"] and amb_body["clarifying_question"].endswith("?")
    assert amb_body["report_card"] is None

    # (a.4) Out-of-scope -> honest refusal, zero hallucination
    r_oos = client.post(
        "/api/chat/query",
        json={"query": "What is the weather in Tokyo?", "session_id": "IDLE-TEST", "use_llm": False},
    )
    assert r_oos.status_code == 200
    assert r_oos.json()["intent"] == "out_of_scope"
    assert "can't answer" in r_oos.json()["answer_text"].lower()


def test_c_report_on_request_only_and_pdf_matches_docx_1_to_1(isolated_env):
    """(c) Report generated ONLY on explicit request; PDF text and Word DOCX text/tables match Report JSON 1:1 with zero USD."""
    _, _, _, client = isolated_env

    # Ask a non-report question -> report_card MUST be None
    r_cost = client.post(
        "/api/chat/query",
        json={"query": "What is our current budget and spent total?", "session_id": "RPT-TEST", "use_llm": False},
    )
    assert r_cost.status_code == 200
    assert r_cost.json()["report_card"] is None

    # Now explicitly request today's report
    r_gen = client.post(
        "/api/chat/query",
        json={"query": "Generate today's report", "session_id": "RPT-TEST", "use_llm": False},
    )
    assert r_gen.status_code == 200
    body = r_gen.json()
    assert body["intent"] == "generate_report"
    card = body["report_card"]
    assert card is not None
    assert card["pdf_url"]
    assert card["docx_url"]

    # Download JSON, PDF, and DOCX from the exact same job report endpoint
    res_json = client.get("/jobs/RPT-TEST/report?format=json&use_llm=false")
    res_pdf = client.get("/jobs/RPT-TEST/report?format=pdf&use_llm=false")
    res_docx = client.get("/jobs/RPT-TEST/report?format=docx&use_llm=false")

    assert res_json.status_code == 200
    assert res_pdf.status_code == 200 and res_pdf.content.startswith(b"%PDF-")
    assert res_docx.status_code == 200
    assert "wordprocessingml" in res_docx.headers["content-type"]

    rj = res_json.json()
    assert len(rj["cover"]["toc"]) == 10

    # Extract full PDF text
    with pdfplumber.open(io.BytesIO(res_pdf.content)) as pdf:
        pdf_text = "\n".join((p.extract_text() or "") for p in pdf.pages)

    # Open Word DOCX via python-docx & extract paragraphs + real Word table cells
    word_doc = docx.Document(io.BytesIO(res_docx.content))
    assert len(word_doc.tables) >= 10, "DOCX must contain real Word tables across sections"
    docx_parts = [p.text for p in word_doc.paragraphs if p.text.strip()]
    for tbl in word_doc.tables:
        for row in tbl.rows:
            docx_parts.append(" | ".join(cell.text.strip() for cell in row.cells))
    docx_text = "\n".join(docx_parts)

    # Assert key verified numbers & Indian dates match 1:1 across Report JSON, PDF, and DOCX
    expected_tokens = [
        format_inr(rj["cost_and_budget"]["total_budget_inr"]),
        format_inr(rj["cost_and_budget"]["committed_inr"]),
        format_inr(rj["cost_and_budget"]["spent_to_date_inr"]),
        format_inr(rj["cost_and_budget"]["forecast_at_completion_inr"]),
        format_indian_date(rj["cover"]["contract_finish_date"]),
        format_indian_date(rj["cover"]["forecast_finish_range"]["likely"]),
        f"{rj['work_completed']['floors_built']} of {rj['work_completed']['floors_total']}",
        "MAT-013",
        "MAT-018",
        "Meridian Switchgear Works",
        "SECTION 01",
        "SECTION 02",
        "SECTION 10",
    ]
    for tok in expected_tokens:
        assert tok in pdf_text, f"Missing '{tok}' in PDF"
        assert tok in docx_text, f"Missing '{tok}' in DOCX"

    # Zero '$' or 'USD' anywhere in JSON, PDF, or DOCX
    for label, blob in (("JSON", res_json.text), ("PDF", pdf_text), ("DOCX", docx_text)):
        assert "$" not in blob, f"Forbidden '$' found in {label}"
        assert "usd" not in blob.lower(), f"Forbidden 'USD' found in {label}"


def test_d_and_e_approval_once_crash_recovery_both_windows_and_history_persistence(isolated_env):
    """(d) Sends only after approval & once; (e) survives crashes between approved->sent AND sent->reply with history intact."""
    tmp_path, data_dir, cfg, client = isolated_env
    sid = "CRASH-RECOVERY-TEST"

    # 1. Create a persistent SQLite conversation & ask about delays
    c_resp = client.post("/api/conversations", json={"session_id": sid, "title": "New conversation"})
    assert c_resp.status_code == 200
    conv_id = c_resp.json()["conversation_id"]

    q_resp = client.post(
        "/api/chat/query",
        json={
            "query": "Why is the project delayed?",
            "session_id": sid,
            "conversation_id": conv_id,
            "use_llm": False,
        },
    )
    assert q_resp.status_code == 200
    drafts = [d for d in q_resp.json()["email_drafts"] if not d["missing_contact"]]
    assert len(drafts) >= 2
    d_swg = next(d for d in drafts if d["material_id"] == "MAT-013")
    d_ats = next(d for d in drafts if d["material_id"] == "MAT-014")

    # Verify NOTHING sent before human approval
    outbox_dir = data_dir / "emails/outbox"
    assert not outbox_dir.exists() or len(list(outbox_dir.glob("*.json"))) == 0

    # 2. CRASH WINDOW 1: Kill process BETWEEN "email approved" and "email sent"
    # Inject a one-shot send_email crash so Phase 1 commits APPROVED_PENDING_SEND and then fails mid-send!
    inject_fault(data_dir, "send_email", fail_times=1, error_message="Simulated SIGKILL between approved and sent")
    store1 = StateStore(cfg.state_db_path)
    logger1 = ActionLogger(store1, cfg.action_log_jsonl_path)
    svc1 = QueryDrivenChatService(data_dir=data_dir, store=store1, action_logger=logger1)

    with pytest.raises(RuntimeError, match="Simulated SIGKILL"):
        svc1.decide_approvals(
            BatchApprovalRequest(
                session_id=sid,
                decisions=[SingleApprovalDecision(approval_id=d_swg["approval_id"], decision="send")],
            )
        )

    # Confirm approval was durably checkpointed as APPROVED_PENDING_SEND and zero outbox files exist yet
    ap_mid = store1.get_approval(d_swg["approval_id"])
    assert ap_mid is not None and ap_mid.status == "APPROVED_PENDING_SEND"
    assert not outbox_dir.exists() or len(list(outbox_dir.glob("*.json"))) == 0

    # Cold restart: brand-new StateStore & recovery run -> sends EXACTLY ONCE & moves to WAITING
    store2 = StateStore(cfg.state_db_path)
    logger2 = ActionLogger(store2, cfg.action_log_jsonl_path)
    rec1 = recover_in_flight_work(data_dir=data_dir, store=store2, action_logger=logger2, session_id=sid)
    assert rec1["resumed"] is True
    assert rec1["badge"] == "Resumed where it left off"
    assert rec1["recovered_sends"] == 1
    assert rec1["duplicates_prevented"] == 0
    assert "MAT-013" in (rec1["summary"] or "")
    assert "nothing was sent twice" in (rec1["summary"] or "").lower()
    assert len(list(outbox_dir.glob("*.json"))) == 1

    # Double-approve attempt on d_swg MUST be blocked by idempotency lock (still 1 outbox file!)
    dup_resp = client.post(
        "/api/chat/approvals/decide",
        json={
            "session_id": sid,
            "decisions": [{"approval_id": d_swg["approval_id"], "decision": "send"}],
        },
    )
    assert dup_resp.status_code == 200
    assert dup_resp.json()["results"][0]["status"] == "SKIPPED_DUPLICATE"
    assert len(list(outbox_dir.glob("*.json"))) == 1

    # 3. CRASH WINDOW 2: Approve & send d_ats normally, then simulate cold restart BEFORE reply arrives
    send_ats = client.post(
        "/api/chat/approvals/decide",
        json={
            "session_id": sid,
            "decisions": [{"approval_id": d_ats["approval_id"], "decision": "send"}],
        },
    )
    assert send_ats.status_code == 200
    assert send_ats.json()["results"][0]["status"] == "SENT"
    assert send_ats.json()["results"][0]["confirmation_text"].startswith(f"Sent to {d_ats['vendor_name']}")
    assert send_ats.json()["results"][0]["waiting_status"] == "Waiting for vendor reply"
    assert len(list(outbox_dir.glob("*.json"))) == 2

    # Cold-boot a brand-new FastAPI app pointing to the exact same SQLite database!
    app_restarted = create_app(settings=cfg)
    client_restarted = TestClient(app_restarted)

    # Recovery notice reports waiting items & zero duplicate sends
    rec2 = client_restarted.get(f"/api/chat/recovery?session_id={sid}").json()
    assert rec2["resumed"] is True
    assert rec2["badge"] == "Resumed where it left off"
    assert rec2["recovered_sends"] == 0
    assert len(rec2["waiting_items"]) == 2
    assert len(list(outbox_dir.glob("*.json"))) == 2  # Still strictly 2 emails — zero duplicates!

    # Conversation & message history survived the restart intact in SQLite
    convs = client_restarted.get(f"/api/conversations?session_id={sid}").json()
    assert any(c["conversation_id"] == conv_id for c in convs)
    detail = client_restarted.get(f"/api/conversations/{conv_id}").json()
    assert len(detail["messages"]) == 2
    assert detail["messages"][0]["role"] == "user"
    assert detail["messages"][1]["role"] == "assistant"
    assert detail["conversation"]["title"] != "New conversation"


def test_f_floor_and_product_popups_reconcile_1_to_1_with_report(isolated_env):
    """(f) /project/summary, /project/floors, /floors/{id}, /project/products, /products/{code} match Executive Report 1:1."""
    _, _, _, client = isolated_env

    rpt = client.get("/jobs/sample/report?format=json&use_llm=false").json()
    summary = client.get("/project/summary").json()
    floors = client.get("/project/floors").json()
    products = client.get("/project/products").json()

    # Summary tiles reconcile 1:1 with Executive Report JSON
    assert summary["overall_completion_pct"] == rpt["work_completed"]["overall_actual_pct"]
    assert summary["planned_completion_pct"] == rpt["work_completed"]["overall_planned_pct"]
    assert summary["budget_total_inr"] == rpt["cost_and_budget"]["total_budget_inr"]
    assert summary["budget_committed_inr"] == rpt["cost_and_budget"]["committed_inr"]
    assert summary["budget_spent_inr"] == rpt["cost_and_budget"]["spent_to_date_inr"]
    assert summary["forecast_final_cost_inr"] == rpt["cost_and_budget"]["forecast_at_completion_inr"]
    assert summary["floors_built"] == rpt["work_completed"]["floors_built"]
    assert summary["floors_total"] == rpt["work_completed"]["floors_total"]
    assert summary["forecast_finish_likely"] == rpt["cover"]["forecast_finish_range"]["likely"]
    assert len(floors) == len(rpt["work_completed"]["floors"])

    # Floor popup detail check (Floor 3 has MAT-013 & confirmed delays)
    fl3 = client.get("/floors/FLR-03").json()
    assert fl3["status"] == "IN_PROGRESS"
    assert fl3["plain_status"] == "In progress"
    assert any(p["material_id"] == "MAT-013" for p in fl3["products"])
    assert len(fl3["delays"]) >= 2

    # Product popup detail check & inventory conservation across ALL 20 products
    assert len(products) == 20
    for p in products:
        inv_total = p["qty_installed"] + p["qty_on_site"] + p["qty_in_transit"] + p["qty_ordered"] + p["qty_to_buy"]
        assert inv_total == p["qty_needed"], f"Inventory mismatch for {p['material_id']}"

    p13 = client.get("/products/MAT-013").json()
    assert p13["total_cost_inr"] == 118_500_000
    assert p13["vendor_name"] == "Meridian Switchgear Works"
    assert "MAT-013" in p13["suggested_question"]
    assert "$" not in str(p13) and "usd" not in str(p13).lower()


def test_g_profile_driven_vendor_replies_replan_ranges_and_silence_reminder(isolated_env):
    """(g) Profile-driven replies replan with ranges, never invent dates on vague/info replies, and silence drafts reminder."""
    _, data_dir, cfg, client = isolated_env
    sid = "VENDOR-SIM-TEST"

    # Ask about delays to generate drafts for vendors with all 4 distinct profiles:
    # VND-002 (MAT-013): confirms_date (2d, expedite available)
    # VND-006 (MAT-014): vague_reply (3d, no dates -> must NOT invent date, drafts follow-up)
    # VND-005 (MAT-015): asks_for_info (2d, clarification -> must NOT invent date, drafts follow-up)
    # VND-009 (MAT-017): silent (no reply -> past reply_by_date drafts reminder)
    q = client.post(
        "/api/chat/query",
        json={"query": "Why is the project delayed?", "session_id": sid, "use_llm": False},
    ).json()
    by_mat = {d["material_id"]: d for d in q["email_drafts"] if not d["missing_contact"]}

    targets = [by_mat["MAT-013"], by_mat["MAT-014"], by_mat["MAT-015"], by_mat["MAT-017"]]
    send_res = client.post(
        "/api/chat/approvals/decide",
        json={
            "session_id": sid,
            "decisions": [{"approval_id": d["approval_id"], "decision": "send"} for d in targets],
        },
    )
    assert send_res.status_code == 200
    assert all(r["status"] == "SENT" for r in send_res.json()["results"])

    # Advance simulated days 1 -> 2 -> 3 -> 4 so all 4 vendor profiles fire!
    for _ in range(3):
        adv = client.post(
            f"/api/chat/dev/simulate?session_id={sid}",
            json={"kind": "advance_day"},
        )
        assert adv.status_code == 200

    store = StateStore(cfg.state_db_path)
    waits = {w["material_id"]: w for w in store.list_waiting_replies(job_id=sid)}

    # 1. Meridian (MAT-013, confirms_date): replied with honest RANGE + recalculated finish range
    w13 = waits["MAT-013"]
    assert w13["status"] == "REPLIED"
    assert w13["reply_outcome"] == "confirmed_range"
    ur = w13["updated_range"]
    assert ur is not None
    assert ur["earliest"] < ur["likely"] < ur["latest"]
    assert ur["days_recovered"] == 24
    assert ur["recalculated_project_finish_range"]["earliest"] < ur["recalculated_project_finish_range"]["latest"]

    # 2. Helios (MAT-014, vague_reply): NEVER invented a date; drafted follow-up approval
    w14 = waits["MAT-014"]
    assert w14["status"] == "REPLIED"
    assert w14["reply_outcome"] == "vague_reply"
    assert w14["updated_range"] is None
    assert "did not invent a date" in (w14["replan_summary"] or "").lower()

    # 3. Cascade (MAT-015, asks_for_info): NEVER invented a date; asked profile clarification
    w15 = waits["MAT-015"]
    assert w15["status"] == "REPLIED"
    assert w15["reply_outcome"] == "asks_for_info"
    assert w15["updated_range"] is None
    assert "glycol" in (w15["replan_summary"] or "").lower()

    # 4. Crestline (MAT-017, silent): past reply-by date drafted an escalation reminder requiring approval
    w17 = waits["MAT-017"]
    assert w17["status"] == "OVERDUE_REMINDER_DRAFTED"
    assert w17["reply_outcome"] == "silent_overdue"
    assert w17["updated_range"] is None

    # Verify new follow-up / reminder drafts + vendor replies appear in GET /pending
    pending = client.get(f"/pending?session_id={sid}").json()
    assert pending["count"] >= 4
    kinds = {it["kind"] for it in pending["items"]}
    assert "vendor_reply" in kinds
    assert "approval_email" in kinds


def test_h_products_available_query_fetches_data_and_llm_enhancer_guardrails(isolated_env):
    """(h) Plural inventory queries ('what are the products available', 'list all products') fetch verified data,
    never dead-end with 0 sources, and LLM enhancer blocks USD/jargon/hallucinated IDs."""
    from src.chat.answer_enhancer import enhance_answer_with_llm
    from src.llm.prompt_templates import PROMPT_TEMPLATE_REGISTRY
    from src.schemas.chat import GroundedChatAnswer

    _, _, _, client = isolated_env

    # 1. Centralized prompt templates registry contains all 5 required templates
    assert set(PROMPT_TEMPLATE_REGISTRY.keys()) == {
        "intent_router",
        "chat_answer_synthesizer",
        "report_narrative",
        "vendor_followup_email",
        "document_memory_extractor",
    }

    # 2. Exact user query from screenshot: "what are the products available"
    r_avail = client.post(
        "/api/chat/query",
        json={"query": "what are the products available", "session_id": "INV-TEST", "use_llm": False},
    )
    assert r_avail.status_code == 200
    body = r_avail.json()
    assert body["intent"] == "materials_status"
    assert "couldn't find" not in body["answer_text"].lower()
    assert body["email_drafts"] == []  # No unsolicited vendor emails on inventory lookup
    assert body["report_card"] is None
    assert len(body["citations"]) >= 3  # Real verified sources, never 0 sources checked
    mat_ids = {m["material_id"] for m in body["materials_table"]}
    # All 3 staged on-site items + 2 fully installed items must be returned
    assert {"MAT-003", "MAT-002", "MAT-006", "MAT-001", "MAT-004"}.issubset(mat_ids)
    assert body["highlight_target"] is not None
    assert body["highlight_target"]["kind"] == "product"
    assert "$" not in body["answer_text"] and "USD" not in body["answer_text"]

    # 3. Full catalog query: "list all products" -> returns all 20 reconciled products
    r_all = client.post(
        "/api/chat/query",
        json={"query": "list all products", "session_id": "INV-TEST", "use_llm": False},
    )
    assert r_all.status_code == 200
    all_body = r_all.json()
    assert all_body["intent"] == "materials_status"
    assert len(all_body["materials_table"]) == 20
    assert len(all_body["citations"]) >= 5
    assert all_body["email_drafts"] == []

    # 4. Natural-language single product query without ID: "status of fire suppression"
    r_fs = client.post(
        "/api/chat/query",
        json={"query": "status of fire suppression", "session_id": "INV-TEST", "use_llm": False},
    )
    assert r_fs.status_code == 200
    fs_body = r_fs.json()
    assert fs_body["highlight_target"]["id"] == "MAT-010"
    assert "MAT-010" in fs_body["answer_text"]

    # 5. Grounded LLM enhancer guardrails: accepts clean answer, blocks USD, jargon, and invented IDs
    verified_sample = {
        "matching_products": [
            {"name": "Electrical Room Conduit Stub-Ups & Ductbank", "code": "MAT-003", "total_cost_inr": "₹4,80,00,000 (excl. GST)"}
        ]
    }

    class _MockLLM:
        def __init__(self, answer: str, details: str = "Verified breakdown"):
            self._a = answer
            self._d = details

        def call_structured(self, **_kwargs):
            return GroundedChatAnswer(answer_text=self._a, details_text=self._d)

    # (a) Clean grounded output -> accepted
    good_a, good_d = enhance_answer_with_llm(
        query="what are the products available",
        intent="materials_status",
        verified_data=verified_sample,
        fallback_answer="FALLBACK",
        llm_client=_MockLLM(
            "Electrical Room Conduit Stub-Ups & Ductbank (MAT-003) is available on site at ₹4,80,00,000 (excl. GST)."
        ),
        use_llm=True,
    )
    assert "MAT-003" in good_a and good_a != "FALLBACK"
    assert good_d == "Verified breakdown"

    # (b) Output with '$' / USD -> blocked & falls back safely
    bad_usd_a, _ = enhance_answer_with_llm(
        query="what are the products available",
        intent="materials_status",
        verified_data=verified_sample,
        fallback_answer="FALLBACK",
        llm_client=_MockLLM("MAT-003 costs $500,000 USD on site."),
        use_llm=True,
    )
    assert bad_usd_a == "FALLBACK"

    # (c) Output inventing an unverified product ID (MAT-999) -> blocked & falls back safely
    bad_id_a, _ = enhance_answer_with_llm(
        query="what are the products available",
        intent="materials_status",
        verified_data=verified_sample,
        fallback_answer="FALLBACK",
        llm_client=_MockLLM("Phantom Turbine (MAT-999) is staged on site."),
        use_llm=True,
    )
    assert bad_id_a == "FALLBACK"

    # (d) Output leaking internal jargon -> blocked & falls back safely
    bad_jargon_a, _ = enhance_answer_with_llm(
        query="what are the products available",
        intent="materials_status",
        verified_data=verified_sample,
        fallback_answer="FALLBACK",
        llm_client=_MockLLM("Checked via orchestrator idempotency for MAT-003."),
        use_llm=True,
    )
    assert bad_jargon_a == "FALLBACK"


def test_i_document_upload_memory_and_vendor_contacts_persistence(isolated_env):
    """(i) Upload DOCX/PDF/TXT documents, understand & persist contents + all vendor names, emails, and phones in SQLite,
    answer follow-up questions from memory, preview via /api/sources/view, and delete cleanly."""
    _, _, cfg, client = isolated_env
    sid = "DOC-MEM-TEST"

    # Build a real multi-row Word (.docx) vendor schedule & contract addendum
    mem_doc = docx.Document()
    mem_doc.add_heading("Project Alpha Cooling & Electrical Addendum", level=1)
    mem_doc.add_paragraph(
        "Warranty clause: Zenith Cooling Solutions provides a 36-month on-site warranty and "
        "48-hour emergency spares SLA at ₹18,50,000 (excl. GST) for Floor 5 chiller commissioning."
    )
    tbl = mem_doc.add_table(rows=3, cols=4)
    tbl.rows[0].cells[0].text = "Vendor Name"
    tbl.rows[0].cells[1].text = "Contact Person"
    tbl.rows[0].cells[2].text = "Email"
    tbl.rows[0].cells[3].text = "Phone"
    tbl.rows[1].cells[0].text = "Zenith Cooling Solutions"
    tbl.rows[1].cells[1].text = "Vikram Nair"
    tbl.rows[1].cells[2].text = "vikram@zenithcooling.in"
    tbl.rows[1].cells[3].text = "+91-98765-43210"
    tbl.rows[2].cells[0].text = "VoltEdge Distribution"
    tbl.rows[2].cells[1].text = "Dana Morales"
    tbl.rows[2].cells[2].text = "dispatch@voltedge-dist.example.com"
    tbl.rows[2].cells[3].text = "+91-98201-77441"

    docx_buf = io.BytesIO()
    mem_doc.save(docx_buf)
    docx_bytes = docx_buf.getvalue()

    # 1. Upload via POST /api/chat/documents/upload
    up = client.post(
        "/api/chat/documents/upload",
        data={"session_id": sid, "conversation_id": "CONV-MEM-01", "use_llm": "false"},
        files={
            "file": (
                "cooling_addendum.docx",
                docx_bytes,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 200
    up_body = up.json()
    doc_id = up_body["document"]["doc_id"]
    assert up_body["documents_count"] == 1
    assert up_body["contacts_count"] >= 2
    assert up_body["assistant_turn"] is not None
    assert "cooling_addendum.docx" in up_body["assistant_turn"]["answer_text"]

    # 2. Verify GET /api/chat/documents lists both vendor contacts with exact email IDs and phone numbers
    mem_list = client.get(f"/api/chat/documents?session_id={sid}").json()
    assert mem_list["documents_count"] == 1
    by_vendor = {c["vendor_name"]: c for c in mem_list["vendor_contacts"]}
    assert "Zenith Cooling Solutions" in by_vendor
    assert by_vendor["Zenith Cooling Solutions"]["email"] == "vikram@zenithcooling.in"
    assert by_vendor["Zenith Cooling Solutions"]["phone"] == "+91-98765-43210"
    assert by_vendor["VoltEdge Distribution"]["vendor_id"] == "VND-004"
    assert by_vendor["VoltEdge Distribution"]["email"] == "dispatch@voltedge-dist.example.com"
    assert by_vendor["VoltEdge Distribution"]["phone"] == "+91-98201-77441"

    # 3. Ask Amber about the uploaded clause & phone number in a subsequent turn
    q1 = client.post(
        "/api/chat/query",
        json={"query": "What is the warranty clause and Vikram Nair's phone number?", "session_id": sid, "use_llm": False},
    )
    assert q1.status_code == 200
    b1 = q1.json()
    assert b1["intent"] == "document_memory_question"
    assert len(b1["citations"]) >= 1
    combined_txt = b1["answer_text"] + "\n" + (b1["details_text"] or "")
    assert "+91-98765-43210" in combined_txt
    assert "vikram@zenithcooling.in" in combined_txt

    # 4. Ask general vendor info -> includes remembered contacts & phone numbers
    q2 = client.post(
        "/api/chat/query",
        json={"query": "Show Zenith Cooling Solutions vendor email and phone", "session_id": sid, "use_llm": False},
    )
    assert q2.status_code == 200
    assert "+91-98765-43210" in (q2.json()["answer_text"] + str(q2.json()["vendors_table"]))

    # 5. Source viewer previews memorized uploaded doc cleanly
    sv = client.get(f"/api/sources?doc=uploads/{doc_id}&locator=doc=cooling_addendum.docx")
    assert sv.status_code == 200
    assert "cooling_addendum.docx" in sv.json()["title"]

    # 6. Cold-restart StateStore verification (SQLite persistence check)
    reopened = StateStore(cfg.state_db_path)
    assert len(reopened.list_uploaded_documents(sid)) == 1
    assert len(reopened.list_vendor_contacts_memory(sid)) >= 2

    # 7. Delete document removes doc + linked contacts cleanly
    del_res = client.delete(f"/api/chat/documents/{doc_id}?session_id={sid}")
    assert del_res.status_code == 200
    assert del_res.json()["documents_count"] == 0
    assert del_res.json()["contacts_count"] == 0


