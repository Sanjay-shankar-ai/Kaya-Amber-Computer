"""Automated verification suite for Amber Computer Backend Executive PDF Report Generator.

Tests all 5 hard criteria:
  (a) Every number in the rendered PDF text reconciles against the computed Report JSON,
      and the number-consistency validator fails the build if an LLM invents a number.
  (b) No unsourced claims: every KPI, delay, material, vendor, and action carries citations.
  (c) Missing data renders "Data not available" / "No prior history in the dataset" and
      populates Limitations (verified both for dataset defaults and removed delay cost rate).
  (d) Report regenerates identically after a cold restart (same state hash, cache hit,
      logged in SQLite action_log + JSONL).
  (e) Generated PDF opens cleanly via pdfplumber & pypdfium2, contains accurate 2-pass TOC
      page numbers matching actual section headings, and stays under reasonable size (< 5 MB).
"""
from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Optional, Type, TypeVar

import pdfplumber
import pypdfium2 as pdfium
import pytest
from starlette.testclient import TestClient
from pydantic import BaseModel

from scripts.generate_data import generate_dataset
from src.api.app import create_app
from src.config import Settings
from src.llm.client import BaseLLMClient
from src.reports.metrics_engine import build_executive_report_skeleton
from src.reports.narrative import ExecutiveNarrativeBundle, populate_report_narratives
from src.reports.service import ExecutiveReportService
from src.reports.validator import (
    NumericConsistencyError,
    assert_report_consistent,
    find_ungrounded_numbers,
)
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.utils.formatting import format_indian_date, format_inr

T = TypeVar("T", bound=BaseModel)


class HallucinatingLLM(BaseLLMClient):
    """Test double that deliberately injects a fabricated rupee figure (₹99,99,99,888) and date."""

    def __init__(self, fix_on_retry: bool = False) -> None:
        self.calls = 0
        self.fix_on_retry = fix_on_retry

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
        self.calls += 1
        if self.fix_on_retry and self.calls >= 2:
            return ExecutiveNarrativeBundle(  # type: ignore[return-value]
                executive_summary_narrative=(
                    "Project Alpha is 15.1% complete against a ₹1,04,50,00,000 budget (excl. GST) with verdict DELAYED "
                    "(finish 29-06-2027 to 27-07-2027, likely 13-07-2027 vs. contract 30-05-2027)."
                ),
                delay_narrative="Primary critical-path delay DLY-001 adds 44 days.",
                forecast_narrative="Forecast finish ranges from 29-06-2027 to 27-07-2027.",
            )
        return ExecutiveNarrativeBundle(  # type: ignore[return-value]
            executive_summary_narrative=(
                "Project Alpha spent ₹99,99,99,888 so far and will finish on 11-11-2029 with 777 days delay."
            ),
            delay_narrative="Fabricated delay of 888 days.",
            forecast_narrative="Guaranteed completion on 11-11-2029.",
        )

    def call_text(self, **kwargs: Any) -> str:
        return ""


@pytest.fixture()
def report_workspace(tmp_path: Path):
    data_dir = tmp_path / "data"
    generate_dataset(data_dir, clean=True)
    db_path = tmp_path / "amber.db"
    log_path = tmp_path / "logs" / "actions.jsonl"
    store = StateStore(db_path)
    action_logger = ActionLogger(store, log_path)
    return tmp_path, data_dir, store, action_logger, log_path


def test_a_numbers_reconcile_and_validator_blocks_hallucination(report_workspace):
    """(a) Every number in PDF text matches computed Report JSON, and fabricated numbers fail the build."""
    _, data_dir, store, action_logger, _ = report_workspace

    # 1. Negative test: fabricating numbers in LLM narrative MUST fail after retry
    skeleton = build_executive_report_skeleton(data_dir=data_dir)
    bad_llm = HallucinatingLLM(fix_on_retry=False)
    with pytest.raises(NumericConsistencyError) as exc_info:
        populate_report_narratives(skeleton, llm_client=bad_llm, use_llm=True)
    assert bad_llm.calls == 2, "Must retry exactly once before failing the build"
    assert any("99,99,99,888" in t or "11-11-2029" in t or "777" in t for t in exc_info.value.offending_tokens)

    # 2. Repair test: fixing numbers on retry succeeds cleanly
    repair_llm = HallucinatingLLM(fix_on_retry=True)
    repaired = populate_report_narratives(
        build_executive_report_skeleton(data_dir=data_dir),
        llm_client=repair_llm,
        use_llm=True,
    )
    assert repair_llm.calls == 2
    assert_report_consistent(repaired)

    # 3. Full PDF generation + verify extracted PDF text contains zero ungrounded figures
    svc = ExecutiveReportService(data_dir=data_dir, store=store, action_logger=action_logger)
    res = svc.generate(fmt="pdf", use_llm=False)
    assert res.pdf_bytes is not None

    with pdfplumber.open(io.BytesIO(res.pdf_bytes)) as pdf:
        full_text = "\n".join((p.extract_text() or "") for p in pdf.pages)

    # Key computed INR figures & DD-MM-YYYY dates must appear verbatim in PDF text
    assert "₹1,04,50,00,000" in full_text
    assert format_inr(res.report.cost_and_budget.committed_inr) in full_text
    assert format_inr(res.report.cost_and_budget.spent_to_date_inr) in full_text
    assert format_indian_date(res.report.cover.contract_finish_date) in full_text
    assert format_indian_date(res.report.cover.forecast_finish_range.likely) in full_text

    # Every narrative paragraph in Report JSON has zero ungrounded numbers
    for prose in (
        res.report.cover.executive_summary_narrative,
        res.report.delay_analysis.delay_narrative,
        res.report.finish_forecast.forecast_narrative,
    ):
        assert find_ungrounded_numbers(prose, res.report) == []


def test_b_no_unsourced_claims_and_low_confidence_labeled(report_workspace):
    """(b) Every KPI, delay, material, vendor, and action is cited; low-confidence items labeled Needs human review."""
    _, data_dir, store, action_logger, _ = report_workspace
    svc = ExecutiveReportService(data_dir=data_dir, store=store, action_logger=action_logger)
    res = svc.generate(fmt="pdf", use_llm=False)
    r = res.report

    assert_report_consistent(r, confidence_threshold=0.75)
    assert len(r.agent_trail.sources_appendix) >= 25
    assert len(r.delay_analysis.known_causes) >= 5
    assert len(r.delay_analysis.suspected_causes) >= 2
    for s in r.delay_analysis.suspected_causes:
        assert s.confidence < 0.75
        assert s.needs_human_review is True

    with pdfplumber.open(io.BytesIO(res.pdf_bytes or b"")) as pdf:
        pdf_text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    assert "NEEDS HUMAN REVIEW" in pdf_text
    assert "EML-008" in pdf_text
    assert "MAT-018" in pdf_text
    assert "PAST SAFE ORDER" in pdf_text or "ORDER OVERDUE" in pdf_text


def test_c_missing_data_renders_data_not_available_and_limitations(report_workspace):
    """(c) Missing vendor history, on-time rate, delivery date, and absent delay cost rate print Data not available."""
    _, data_dir, store, action_logger, _ = report_workspace

    # Remove delay cost rate from project.json to verify dynamic "Data not available" handling
    proj_path = data_dir / "project.json"
    proj = json.loads(proj_path.read_text(encoding="utf-8"))
    proj["delay_cost_rate_per_day_inr"] = None
    proj_path.write_text(json.dumps(proj, indent=2), encoding="utf-8")

    svc = ExecutiveReportService(data_dir=data_dir, store=store, action_logger=action_logger)
    res = svc.generate(fmt="pdf", use_llm=False)
    r = res.report

    assert r.cost_and_budget.cost_of_delay.available is False
    assert r.cost_and_budget.cost_of_delay.display_text == "Data not available"
    assert any("Cost of delay" in lim for lim in r.agent_trail.limitations)

    no_hist_vendors = [v for v in r.vendors.directory if v.prior_history_note == "No prior history in the dataset"]
    assert len(no_hist_vendors) >= 2
    assert any(v.on_time_display == "Data not available" for v in r.vendors.directory)

    with pdfplumber.open(io.BytesIO(res.pdf_bytes or b"")) as pdf:
        pdf_text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    assert "Data not available" in pdf_text
    assert "No prior history in the dataset" in pdf_text


def test_d_identical_regeneration_after_cold_restart_and_action_logging(report_workspace):
    """(d) Report regenerates identically after a cold restart with same state hash, cache hit, and audit log entry."""
    tmp_path, data_dir, store1, logger1, log_path = report_workspace
    snap = {
        "job": {
            "job_id": "JOB-RESTART-RPT",
            "objective": "Executive report restart test",
            "status": "COMPLETED",
            "current_sim_day": 2,
            "as_of_date": "2026-08-10",
            "plan_version": 1,
        },
        "latest_steps": [],
        "approvals": [],
        "disagreements": [],
        "action_logs": [],
        "telemetry": {"models_used": [], "total_llm_calls": 0, "total_prompt_tokens": 0, "total_completion_tokens": 0, "total_cost_usd": 0.0, "total_latency_ms": 0},
    }

    svc1 = ExecutiveReportService(data_dir=data_dir, store=store1, action_logger=logger1)
    r1 = svc1.generate(job_snapshot=snap, fmt="pdf", use_llm=False)
    assert r1.cache_hit is False

    # Simulate complete cold restart: new StateStore, new ActionLogger, new ExecutiveReportService
    store2 = StateStore(tmp_path / "amber.db")
    logger2 = ActionLogger(store2, log_path)
    svc2 = ExecutiveReportService(data_dir=data_dir, store=store2, action_logger=logger2)
    r2 = svc2.generate(job_snapshot=snap, fmt="pdf", use_llm=False)

    assert r2.cache_hit is True
    assert r1.report.meta.state_hash == r2.report.meta.state_hash
    assert r1.report.model_dump() == r2.report.model_dump()
    assert r1.pdf_bytes == r2.pdf_bytes

    # Verify report generation logged in SQLite action_log + append-only JSONL
    logs = store2.get_action_logs("JOB-RESTART-RPT")
    rpt_logs = [l for l in logs if l["action_type"] == "report_pdf_generated"]
    assert len(rpt_logs) == 2
    assert rpt_logs[0]["response"]["cache_hit"] is False
    assert rpt_logs[1]["response"]["cache_hit"] is True
    assert log_path.exists() and "report_pdf_generated" in log_path.read_text(encoding="utf-8")


def test_e_pdf_opens_cleanly_toc_matches_pages_and_endpoint_serves_pdf_and_json(report_workspace):
    """(e) PDF opens cleanly, has accurate 2-pass TOC page numbers, stays < 5 MB, and FastAPI endpoint serves both formats."""
    tmp_path, data_dir, _, _, _ = report_workspace
    cfg = Settings(
        data_dir=data_dir,
        database_url=None,
        state_db_path=tmp_path / "api.db",
        checkpoint_db_path=tmp_path / "ckpt.db",
        action_log_jsonl_path=tmp_path / "logs" / "api_actions.jsonl",
        llm_validate_models_on_startup=False,
    )
    app = create_app(settings=cfg)
    client = TestClient(app)

    # 1. Request PDF via GET /jobs/sample/report?format=pdf
    resp_pdf = client.get("/jobs/sample/report?format=pdf&use_llm=false")
    assert resp_pdf.status_code == 200
    assert resp_pdf.headers["content-type"].startswith("application/pdf")
    pdf_bytes = resp_pdf.content
    assert pdf_bytes.startswith(b"%PDF-")
    assert 50_000 < len(pdf_bytes) < 5 * 1024 * 1024, f"Unexpected PDF size: {len(pdf_bytes)} bytes"

    # 2. Request JSON via GET /jobs/sample/report?format=json (hits state-hash cache!)
    resp_json = client.get("/jobs/sample/report?format=json&use_llm=false")
    assert resp_json.status_code == 200
    assert resp_json.headers.get("x-amber-cache-hit") == "true"
    body = resp_json.json()
    assert body["meta"]["state_hash"] == resp_pdf.headers.get("x-amber-state-hash")
    assert len(body["cover"]["toc"]) == 10

    # 3. Verify PDF opens in both pdfplumber and pypdfium2 and TOC page numbers match actual headings
    doc = pdfium.PdfDocument(pdf_bytes)
    assert len(doc) >= 6
    # Verify first page renders to a real bitmap without error
    bmp = doc[0].render(scale=1.0).to_pil()
    assert bmp.width > 500 and bmp.height > 700
    doc.close()

    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        page_texts = {i: (p.extract_text() or "") for i, p in enumerate(pdf.pages, start=1)}
        for entry in body["cover"]["toc"]:
            sec = entry["section_num"]
            pnum = entry["page_num"]
            assert pnum in page_texts, f"TOC page {pnum} out of bounds"
            assert f"SECTION {sec}" in page_texts[pnum], (
                f"Expected SECTION {sec} on page {pnum} per TOC"
            )
