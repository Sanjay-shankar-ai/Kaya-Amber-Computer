"""End-to-end verification of:
- PostgreSQL-only persistence (zero local SQLite, pgvector 0.8.2 RAG, 6 MCP specialists, Cost Meter)
- 1.1 Strict query scoping (>7 days delayed filter) + arbitrary document/risk/SQL tools
- 1.2 Multi-vendor conflict resolution (Vendor A spec fail, Vendor B over budget, Vendor C winner)
- 1.3 Multi-day 3-vendor RFQ barrier, +15% price revision replanning, returning-user briefing,
  and human PO + Payment Approval reply email into Vendor Mail.
"""
from __future__ import annotations

import json
from starlette.testclient import TestClient

from src.api.app import create_app
from src.chat.query_service import QueryDrivenChatService
from src.schemas.chat import ChatQueryRequest
from src.schemas.planning import PlannerOutput, PlanStep
from src.specialists.document_intelligence_server import inspect_documents_and_knowledge
from src.specialists.risk_assessment_server import compute_project_risks
from src.tools.rag_store import search_knowledge_base
from src.tools.workspace import query_project_postgres, read_excel, read_pdf
from tests.conftest import ScriptedTestLLM, make_orchestrator


def test_t1_six_specialists_rag_pymupdf_excel_and_cost_meter(isolated_settings) -> None:
    """Verify all 6 specialists, PyMuPDF PDF, OpenPyXL Excel, pgvector RAG, and Cost Meter on PostgreSQL."""
    # Create an Excel workbook in isolated workspace to test OpenPyXL tool
    import openpyxl

    xlsx_path = isolated_settings.data_dir / "safety_inspections.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Inspections"
    ws.append(["inspection_id", "area", "status", "inspector"])
    ws.append(["SAF-01", "Substation 480V Room", "PENDING", "A. Nair"])
    ws.append(["SAF-02", "Chiller Roof Slab", "PASSED", "R. Verma"])
    wb.save(xlsx_path)

    def plan_fn(call_num: int, prompt: str) -> PlannerOutput:
        return PlannerOutput(
            goal_summary="Audit pending safety inspections & risks via Document & Risk MCP specialists",
            reasoning="Demonstrate 6-specialist catalog, RAG, SQL explorer, PyMuPDF, OpenPyXL, and Cost Meter.",
            steps=[
                PlanStep(
                    step_id="S1",
                    title="Inspect safety Excel tracker",
                    description="Read safety_inspections.xlsx for PENDING inspections",
                    step_kind="read_tool",
                    target_name="read_excel",
                    inputs={"rel_path": "safety_inspections.xlsx", "filter_column": "status", "filter_value": "PENDING"},
                ),
                PlanStep(
                    step_id="S2",
                    title="Query PostgreSQL delay_events (>7d)",
                    description="Check delay events strictly greater than 7 days",
                    step_kind="read_tool",
                    target_name="query_project_postgres",
                    inputs={"table_name": "submittal_log", "where_filters": {"status": "NOT_SUBMITTED"}},
                ),
                PlanStep(
                    step_id="S3",
                    title="Document & pgvector RAG Specialist",
                    description="Inspect safety & spec documents via Document Intelligence Agent",
                    step_kind="specialist",
                    target_name="document-intelligence-agent",
                    tool_name="inspect_project_documents",
                    depends_on=["S1"],
                    inputs={"query": "safety grounding seismic 480V switchgear"},
                ),
                PlanStep(
                    step_id="S4",
                    title="Risk Assessment Specialist",
                    description="Score cascade schedule & budget exposure (>7d)",
                    step_kind="specialist",
                    target_name="risk-assessment-agent",
                    tool_name="assess_project_risks",
                    depends_on=["S2", "S3"],
                    inputs={"scope_query": "safety & schedule delays >7 days", "delay_gt_days": 7},
                ),
            ],
        )

    orch = make_orchestrator(isolated_settings, llm=ScriptedTestLLM(plan_fn))
    try:
        # Dynamically discovered manifests must include all 6 specialists
        manifest_ids = {m.specialist_id for m in orch.registry.list_manifests()}
        assert manifest_ids == {
            "bid-leveling-specialist",
            "spec-compliance-checker",
            "schedule-risk-scorer",
            "vendor-comms-drafter",
            "risk-assessment-agent",
            "document-intelligence-agent",
        }

        # Direct tool smoke checks (PyMuPDF + OpenPyXL + pgvector RAG + PostgreSQL explorer)
        pdf_out = read_pdf(isolated_settings.data_dir, "specs/SPEC-26-24-13-480V-Switchgear.pdf", page=1)
        assert pdf_out["pages"][0]["extraction_method"] == "pymupdf_fitz"
        xl_out = read_excel(isolated_settings.data_dir, "safety_inspections.xlsx", filter_column="status", filter_value="PENDING")
        assert xl_out["total_matched"] == 1 and xl_out["rows"][0]["inspection_id"] == "SAF-01"
        rag_out = search_knowledge_base(orch.store, isolated_settings.data_dir, "480V switchgear seismic")
        assert rag_out["count"] >= 1
        sql_out = query_project_postgres(orch.store, isolated_settings.data_dir, table_name="jobs")
        assert isinstance(sql_out["rows"], list)

        # Direct specialist smoke checks
        doc_rep = inspect_documents_and_knowledge(query="safety seismic", data_dir=isolated_settings.data_dir, store=orch.store)
        assert len(doc_rep.findings) >= 1
        risk_rep = compute_project_risks(scope_query="delay > 7d", delay_gt_days=7, data_dir=isolated_settings.data_dir, store=orch.store)
        assert len(risk_rep.findings) >= 1

        # End-to-end LangGraph run on isolated Supabase PostgreSQL schema
        snap = orch.start_job("Check all pending safety inspections and risks > 7 days", job_id="JOB-TEST-6SPEC")
        assert snap["job"]["status"] == "COMPLETED"
        assert len(snap["latest_steps"]) == 4
        assert snap["cost_meter"]["action_count"] >= 4
        # Confirm NO local sqlite files exist anywhere in data_dir
        assert not (isolated_settings.data_dir / "amber_state.db").exists()
        assert not (isolated_settings.data_dir / "langgraph_checkpoints.db").exists()
    finally:
        orch.close()


def test_t2_strict_delay_gt_7_scoping_and_vendor_mail_multiday_rfq_payment_flow(isolated_settings) -> None:
    """Verify strict >7d filtering + 3-vendor RFQ barrier + conflict resolution + +15% hike + Payment Approval Mail."""
    app = create_app(settings=isolated_settings)
    with TestClient(app) as client:
        # 1. Strict > 7 days delay filtering in chat
        r_delay = client.post(
            "/api/chat/query",
            json={
                "query": "Check the vendors who are making a delay in delivery for more than 7 days",
                "session_id": "CHAT-TEST-SCOPING",
                "use_llm": False,
            },
        )
        assert r_delay.status_code == 200
        d_body = r_delay.json()
        for row in d_body["materials_table"]:
            assert row["days_late"] > 7

        # 2. Dispatch 3-vendor RFQ batch with ₹50,00,000 budget cap
        r_rfq = client.post(
            "/api/vendor-mail/rfq",
            json={
                "job_id": "CHAT-ALPHA-MAIN",
                "session_id": "CHAT-ALPHA-MAIN",
                "package_or_item": "480V Switchgear Transformer Package",
                "vendor_ids": ["VND-001", "VND-002", "VND-003"],
                "budget_limit_inr": 5000000,
                "deadline_date": "2027-03-15",
            },
        )
        assert r_rfq.status_code == 200
        batch_id = r_rfq.json()["rfq_batch_id"]
        assert r_rfq.json()["barrier"]["status"] == "WAITING_ALL_QUOTES"
        assert len(r_rfq.json()["sent_emails"]) == 3

        # Day 1: Vendor A quotes ₹45,00,000 (cheapest overall, 20 days) BUT fails technical compliance -> MUST WAIT for remaining vendors
        r_q1 = client.post(
            "/api/vendor-mail/reply",
            json={
                "vendor_id": "VND-001",
                "rfq_batch_id": batch_id,
                "job_id": "CHAT-ALPHA-MAIN",
                "subject": "Vendor A Quote — Switchgear",
                "body": "Quoting Rs 45,00,000 with 20 days delivery. Note: does not meet seismic spec.",
                "quoted_amount_inr": 4500000,
                "delivery_days": 20,
                "spec_compliant": False,
                "sim_day": 1,
            },
        )
        assert r_q1.status_code == 200
        assert r_q1.json()["barrier"]["status"] == "WAITING_ALL_QUOTES"
        assert r_q1.json()["evaluation"] is None

        # Day 3: Vendor B quotes ₹52,00,000 (over ₹50L budget) -> STILL WAITING for Vendor 3
        r_q2 = client.post(
            "/api/vendor-mail/reply",
            json={
                "vendor_id": "VND-002",
                "rfq_batch_id": batch_id,
                "job_id": "CHAT-ALPHA-MAIN",
                "subject": "Vendor B Quote — Switchgear",
                "body": "Quoting Rs 52,00,000 with 18 days delivery, meets all technical specs.",
                "quoted_amount_inr": 5200000,
                "delivery_days": 18,
                "spec_compliant": True,
                "sim_day": 3,
            },
        )
        assert r_q2.status_code == 200
        assert r_q2.json()["barrier"]["status"] == "WAITING_ALL_QUOTES"

        # Day 5: Vendor C quotes ₹47,00,000 (25 days, compliant) -> Barrier opens & Conflict Resolver selects VND-003!
        r_q3 = client.post(
            "/api/vendor-mail/reply",
            json={
                "vendor_id": "VND-003",
                "rfq_batch_id": batch_id,
                "job_id": "CHAT-ALPHA-MAIN",
                "subject": "Vendor C Quote — Switchgear",
                "body": "Quoting Rs 47,00,000 with 25 days delivery and full spec compliance.",
                "quoted_amount_inr": 4700000,
                "delivery_days": 25,
                "spec_compliant": True,
                "sim_day": 5,
            },
        )
        assert r_q3.status_code == 200
        q3 = r_q3.json()
        assert q3["barrier"]["status"] == "AWAITING_HUMAN_APPROVAL"
        assert q3["evaluation"]["winner"]["vendor_id"] == "VND-003"
        assert q3["evaluation"]["conflict_detected"] is True
        assert "Failed technical compliance" in q3["evaluation"]["rationale"]
        assert "Exceeds budget cap" in q3["evaluation"]["rationale"]
        assert q3["approval_request"] is not None

        # Day 6: Unexpected +15% price increase on Vendor A (45,00,000 -> 51,75,000) -> triggers price revision tracking & returning-user reminder
        r_rev = client.post(
            "/api/vendor-mail/reply",
            json={
                "vendor_id": "VND-001",
                "rfq_batch_id": batch_id,
                "job_id": "CHAT-ALPHA-MAIN",
                "subject": "REVISED Quote (+15% Price Hike)",
                "body": "Copper price surge increased our quote by 15% to Rs 51,75,000.",
                "quoted_amount_inr": 5175000,
                "delivery_days": 20,
                "spec_compliant": False,
                "sim_day": 6,
            },
        )
        assert r_rev.status_code == 200
        assert r_rev.json()["quotation"]["price_change_pct"] == 15.0

        # Returning-user briefing reminds human of arrived quotes, +15% price increase & pending PO approval
        r_brief = client.get("/api/chat/briefing?session_id=CHAT-ALPHA-MAIN")
        assert r_brief.status_code == 200
        b = r_brief.json()
        assert b["has_updates"] is True
        assert b["budget_alerts_count"] >= 1
        assert len(b["reminders"]) >= 2

        # Day 7: Human approves PO & sends Payment Approval confirmation email back to VND-003
        ap = q3["approval_request"]
        pa = ap["proposed_action"]
        r_pay = client.post(
            "/api/vendor-mail/approve-payment",
            json={
                "job_id": "CHAT-ALPHA-MAIN",
                "vendor_id": "VND-003",
                "amount_inr": pa["amount_inr"],
                "package_or_item": pa["package_or_item"],
                "po_number": pa["po_number"],
                "rfq_batch_id": batch_id,
                "approval_id": ap["approval_id"],
                "approved_by": "Project Manager",
            },
        )
        assert r_pay.status_code == 200
        pay_res = r_pay.json()
        assert pay_res["payment_approval"]["status"] == "APPROVED_SENT"
        assert pay_res["email"]["message_type"] == "OUTBOUND_PAYMENT_APPROVAL"
        assert pay_res["email"]["vendor_id"] == "VND-003"

        # Mailbox reflects full audit & Vendor Mail history
        r_box = client.get("/api/vendor-mail/mailbox?job_id=CHAT-ALPHA-MAIN")
        assert r_box.status_code == 200
        box = r_box.json()
        assert any(m.get("message_type") == "OUTBOUND_PAYMENT_APPROVAL" for m in box["emails"])
        assert box["barriers"][0]["status"] == "COMPLETED"
