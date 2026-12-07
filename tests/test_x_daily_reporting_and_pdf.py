"""Comprehensive 20-criteria acceptance tests for Intelligent Daily Project Progress Reporting & PDF Generation."""
from __future__ import annotations

import io
import json
from datetime import datetime, timezone

import pdfplumber
from starlette.testclient import TestClient

from src.api.app import create_app
from src.config import Settings
from src.data.daily_project_seed import generate_daily_project_bundle
from src.mcp_gateway import (
    generate_daily_project_pdf_mcp,
    get_daily_project_report_context_mcp,
    get_daily_report_download_mcp,
)
from src.reports.daily_analytics import build_daily_project_report_data, resolve_report_date_window
from src.reports.daily_pdf_renderer import render_daily_project_pdf
from src.storage.daily_report_store import DailyReportStore
from src.storage.db import StateStore
from src.storage.ecosystem_store import EcosystemStore
from tests.test_v_memory_and_intelligence import ContextAwareTestLLM


def test_1_to_5_date_timezone_month_year_boundaries_and_exclusions(isolated_settings: Settings) -> None:
    """Criteria 1-5 & 13: Exact calendar-day yesterday resolution across IST, EST, month-end, year-end,
    exclusion of today/historical activities, and zero-activity weekend/holiday handling."""
    # 1 & 2. Timezone boundary around UTC midnight:
    # 2026-12-05T02:00:00Z = Dec 5 07:30 IST (yesterday=Dec 4) vs Dec 4 21:00 EST (yesterday=Dec 3!)
    ref_utc = datetime(2026, 12, 5, 2, 0, 0, tzinfo=timezone.utc)
    w_ist = resolve_report_date_window(reference_utc=ref_utc, timezone_name="Asia/Kolkata")
    w_ny = resolve_report_date_window(reference_utc=ref_utc, timezone_name="America/New_York")
    assert w_ist["today_local_date"] == "2026-12-05" and w_ist["reporting_date"] == "2026-12-04"
    assert w_ny["today_local_date"] == "2026-12-04" and w_ny["reporting_date"] == "2026-12-03"

    # 3. Month-end (Mar 1 -> Feb 28) & Year-end (Jan 1 -> Dec 31)
    w_mon = resolve_report_date_window(reference_utc=datetime(2026, 3, 1, 9, 0, tzinfo=timezone.utc), timezone_name="Asia/Kolkata")
    assert w_mon["reporting_date"] == "2026-02-28"
    w_yr = resolve_report_date_window(reference_utc=datetime(2026, 1, 1, 9, 0, tzinfo=timezone.utc), timezone_name="Asia/Kolkata")
    assert w_yr["reporting_date"] == "2025-12-31"

    # Verify DB filtering strictly excludes today (2026-12-05) & earlier dates, and handles no-activity Sunday (2026-11-30)
    store = StateStore(isolated_settings.state_db_path, pg_schema=isolated_settings.pg_schema)
    d_store = DailyReportStore(store, isolated_settings.data_dir)
    eco = EcosystemStore(store, isolated_settings.data_dir)
    d_store.ensure_seeded(force_reset=True, anchor_today="2026-12-05")

    yday = build_daily_project_report_data(
        d_store, eco, project_id="PRJ-ALPHA-DC", reference_utc=datetime(2026, 12, 5, 10, 0, tzinfo=timezone.utc), timezone_name="Asia/Kolkata",
    )
    assert yday["window"]["reporting_date"] == "2026-12-04"
    notes_joined = " ".join(w.get("notes", "") for w in yday["planned_vs_actual"])
    assert "TODAY-ONLY ACTIVITY" not in notes_joined
    assert all(w["work_date"] == "2026-12-04" for w in yday["planned_vs_actual"])
    assert all(f["txn_date"] == "2026-12-04" for f in yday["financials"]["transactions"])
    assert not any("TODAY-ONLY spend" in f["description"] for f in yday["financials"]["transactions"])

    # No-activity weekend day (anchor 2026-12-05 - 5 days = 2026-11-30 WEEKEND_NO_ACTIVITY)
    no_act = build_daily_project_report_data(
        d_store, eco, project_id="PRJ-ALPHA-DC", explicit_date="2026-11-30", timezone_name="Asia/Kolkata",
    )
    assert no_act["has_recorded_activity"] is False
    assert no_act["workday_type"] == "WEEKEND_NO_ACTIVITY"
    assert no_act["planned_vs_actual"] == []


def test_6_to_15_progress_financials_root_cause_and_pdf_validation(isolated_settings: Settings) -> None:
    """Criteria 6-15: Cumulative vs yesterday delta, planned vs actual statuses, procurement consistency,
    non-double-counted financials, root cause certainty, and validated multi-page ReportLab PDF."""
    store = StateStore(isolated_settings.state_db_path, pg_schema=isolated_settings.pg_schema)
    d_store = DailyReportStore(store, isolated_settings.data_dir)
    eco = EcosystemStore(store, isolated_settings.data_dir)
    d_store.ensure_seeded(force_reset=True, anchor_today="2026-12-05")

    data = build_daily_project_report_data(
        d_store, eco, project_id="PRJ-ALPHA-DC", explicit_date="2026-12-04", timezone_name="Asia/Kolkata",
    )
    ov = data["overall_status"]
    assert ov["overall_completion_pct"] == 69.2
    assert ov["completion_before_yesterday_pct"] == 65.0
    assert ov["completion_end_of_yesterday_pct"] == 68.0
    assert ov["yesterday_contribution_pct"] == 3.0

    statuses = {w["completion_status"] for w in data["planned_vs_actual"]}
    assert {"COMPLETED_AHEAD", "COMPLETED_AS_PLANNED", "AWAITING_VERIFICATION", "DELAYED", "BLOCKED"}.issubset(statuses)

    # Financial reconciliation: commitments & cash payments separated cleanly from incurred cost!
    fin = data["financials"]
    assert fin["actual_incurred_inr"] == 1_780_000 + 595_000 + 145_000
    assert fin["new_commitments_inr"] == 2_130_000
    assert fin["payments_processed_inr"] == 1_650_000

    # Root cause certainty tracking
    certs = {i["issue_id"]: i["root_cause_status"] for i in data["issues"]}
    assert certs["ISS-YDAY-001"] == "CONFIRMED"
    assert certs["ISS-YDAY-002"] == "SUSPECTED"
    assert data["recommendations"]

    # PDF generation & pdfplumber validation
    pdf_path = isolated_settings.data_dir / "Amber_Project_Daily_Report_2026-12-04.pdf"
    rendered = render_daily_project_pdf(data, output_path=pdf_path)
    assert rendered["filename"] == "Amber_Project_Daily_Report_2026-12-04.pdf"
    assert rendered["file_size_bytes"] > 5000
    assert rendered["page_count"] >= 2
    assert rendered["pdf_bytes"].startswith(b"%PDF")
    with pdfplumber.open(io.BytesIO(rendered["pdf_bytes"])) as pdf:
        txt = "\n".join((p.extract_text() or "") for p in pdf.pages)
    assert "Overall Project Status" in txt
    assert "Recommended Next Actions Based on Yesterday's Findings" in txt
    assert "04-12-2026" in txt
    assert "Page 1 of" in txt

    # Missing workforce/no-activity PDF omits unsupported metrics cleanly
    no_act = build_daily_project_report_data(d_store, eco, project_id="PRJ-ALPHA-DC", explicit_date="2026-11-30")
    rendered_na = render_daily_project_pdf(no_act)
    assert rendered_na["page_count"] >= 1


def test_16_to_20_chat_memory_failover_mcp_and_tenant_download_auth(isolated_settings: Settings) -> None:
    """Criteria 16-20: Short chat summary, attachment download auth + expiring signed URL,
    report follow-up memory across Gemini->Groq failover, vendor/tenant 403 blocking, and MCP tools."""
    cid = "CONV-DAILY-RPT"
    sid = "CHAT-ALPHA-MAIN"

    gemini = ContextAwareTestLLM(provider_label="google", fail_calls=False)
    app1 = create_app(isolated_settings, llm_client=gemini)
    with TestClient(app1) as c1:
        reg_a = c1.post("/api/auth/register", json={"email": "pm.a@example.com", "password": "Passw0rd123!", "full_name": "PM Alpha"})
        hdr_a = {"Authorization": f"Bearer {reg_a.json()['token']}"}
        reg_b = c1.post("/api/auth/register", json={"email": "pm.b@example.com", "password": "Passw0rd123!", "full_name": "PM Other"})
        hdr_b = {"Authorization": f"Bearer {reg_b.json()['token']}"}

        c1.post("/api/conversations", headers=hdr_a, json={"conversation_id": cid, "session_id": sid, "title": "Daily Progress"})

        # Seed dated logs first so yesterday (2026-12-04) aligns even if test host date differs
        store = StateStore(isolated_settings.state_db_path, pg_schema=isolated_settings.pg_schema)
        DailyReportStore(store, isolated_settings.data_dir).ensure_seeded(force_reset=True, anchor_today="2026-12-05")

        # Turn 1: Ask "What happened yesterday?" -> Generates PDF + returns concise summary + report_card
        r1 = c1.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "What happened yesterday?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["intent"] == "generate_report"
        assert d1["report_card"] is not None
        assert d1["report_card"]["filename"].startswith("Amber_Project_Daily_Report_")
        words = d1["answer_text"].split()
        assert 40 <= len(words) <= 175
        pdf_url = d1["report_card"]["pdf_url"]
        rpt_id = d1["report_card"]["report_id"]

        # Criterion 16 & 20: Authorized download works (valid PDF); wrong user & vendor role blocked (403)!
        dl_ok = c1.get(pdf_url, headers=hdr_a)
        assert dl_ok.status_code == 200 and dl_ok.content.startswith(b"%PDF")
        assert "Amber_Project_Daily_Report_" in dl_ok.headers.get("Content-Disposition", "")
        assert c1.get(f"/api/reports/daily/{rpt_id}/download", headers=hdr_b).status_code == 403
        assert c1.get(f"/api/reports/daily/{rpt_id}/download", headers={"X-Vendor-Id": "ECO-VND-020"}).status_code == 403
        assert c1.get(f"/api/reports/daily/{rpt_id}/download?exp=9999999999&sig=tampered&uid=guest").status_code == 403

        # Verify MCP tools execute cleanly against live runtime
        ctx_res = json.loads(get_daily_project_report_context_mcp(explicit_date="2026-12-04"))
        assert ctx_res["overall_status"]["yesterday_contribution_pct"] == 3.0
        gen_res = json.loads(generate_daily_project_pdf_mcp(explicit_date="2026-12-04"))
        assert gen_res["filename"] == "Amber_Project_Daily_Report_2026-12-04.pdf"
        dl_meta = json.loads(get_daily_report_download_mcp(report_id=gen_res["report_id"]))
        assert "signed_download_url" in dl_meta

    # Criterion 18 & 19: Cold restart + Gemini -> Groq switch preserving active_daily_report follow-up memory!
    groq = ContextAwareTestLLM(provider_label="groq", fail_calls=False)
    app2 = create_app(isolated_settings, llm_client=groq)
    with TestClient(app2) as c2:
        log_a = c2.post("/api/auth/login", json={"email": "pm.a@example.com", "password": "Passw0rd123!"})
        hdr_a = {"Authorization": f"Bearer {log_a.json()['token']}"}

        f1 = c2.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "Why was that task delayed?", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert f1.status_code == 200 and ("TSK-003" in f1.json()["answer_text"] or "Meridian" in f1.json()["answer_text"])

        f2 = c2.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "Compare yesterday with the previous day.", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert f2.status_code == 200 and f2.json()["intent"] == "generate_report"

        f3 = c2.post(
            "/api/chat/query",
            headers=hdr_a,
            json={"query": "Draft an email to that supplier.", "conversation_id": cid, "session_id": sid, "use_llm": True},
        )
        assert f3.status_code == 200 and f3.json()["email_drafts"]
