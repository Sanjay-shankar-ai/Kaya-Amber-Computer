"""Orchestrated Executive Report Service: Metrics -> Narrative -> Validator -> Charts -> PDF + Cache + Audit Log."""
from __future__ import annotations

import io
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Optional

import pdfplumber

from src.config import get_settings
from src.llm.client import BaseLLMClient
from src.utils.formatting import usd_to_inr
from src.reports.charts import render_all_report_charts
from src.reports.docx_renderer import render_executive_docx
from src.reports.narrative import populate_report_narratives
from src.reports.pdf_renderer import SECTION_CATALOG, render_executive_pdf
from src.reports.validator import assert_report_consistent
from src.reports.metrics_engine import (
    build_executive_report_skeleton,
    compute_report_state_hash,
)
from src.schemas.executive_report import ExecutiveReport, TocEntry
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore


@dataclass
class GeneratedReportResult:
    report: ExecutiveReport
    pdf_bytes: Optional[bytes]
    json_path: Path
    pdf_path: Optional[Path]
    cache_hit: bool
    page_count: int
    latency_ms: int
    docx_bytes: Optional[bytes] = None
    docx_path: Optional[Path] = None


def _safe_slug(raw: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("_") or "report"


_RENDER_LOCKS_GUARD = threading.Lock()
_RENDER_LOCKS: dict[str, threading.Lock] = {}


def _get_render_lock(cache_key: str) -> threading.Lock:
    with _RENDER_LOCKS_GUARD:
        lock = _RENDER_LOCKS.get(cache_key)
        if lock is None:
            lock = threading.Lock()
            _RENDER_LOCKS[cache_key] = lock
        return lock


class ExecutiveReportService:
    """Produces cached, validated ExecutiveReport JSON and multi-page print PDFs."""

    def __init__(
        self,
        *,
        data_dir: Path,
        cache_dir: Optional[Path] = None,
        store: Optional[StateStore] = None,
        action_logger: Optional[ActionLogger] = None,
        llm_client: Optional[BaseLLMClient] = None,
        confidence_threshold: float = 0.75,
        usd_inr_rate: Optional[float] = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.cache_dir = Path(cache_dir) if cache_dir else self.data_dir / "report_cache"
        try:
            import tempfile

            self.cache_dir.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=self.cache_dir, prefix=".probe_", delete=True):
                pass
        except OSError:
            self.cache_dir = Path("/tmp/amber/report_cache")
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.store = store
        self.action_logger = action_logger
        self.llm_client = llm_client
        self.confidence_threshold = confidence_threshold
        self.usd_inr_rate = float(usd_inr_rate) if usd_inr_rate is not None else float(get_settings().usd_inr_rate)

    def generate(
        self,
        *,
        job_snapshot: Optional[dict[str, Any]] = None,
        fmt: Literal["pdf", "docx", "json"] = "pdf",
        use_llm: bool = True,
        revision: str = "REV 01",
        force_regenerate: bool = False,
    ) -> GeneratedReportResult:
        t0 = time.perf_counter()
        job = (job_snapshot or {}).get("job") or {}
        job_id = str(job.get("job_id") or "PROJECT-ALPHA-BASELINE")
        sim_day = int(job.get("current_sim_day") or 1)
        as_of_date = str(job.get("as_of_date") or "2026-08-10")

        if self.store and not self.store.get_job(job_id):
            self.store.create_job(
                job_id=job_id,
                objective=str(job.get("objective") or "On-demand Executive Procurement Report generation"),
                as_of_date=as_of_date,
                confidence_threshold=self.confidence_threshold,
                sim_day=sim_day,
            )

        state_hash = compute_report_state_hash(
            self.data_dir, job_snapshot, self.confidence_threshold
        )
        prefix = f"{_safe_slug(job_id)}_{state_hash}"
        json_path = self.cache_dir / f"{prefix}.json"
        pdf_path = self.cache_dir / f"{prefix}.pdf"
        docx_path = self.cache_dir / f"{prefix}.docx"

        # ------------------------------------------------------------------
        # 1. Check state-hash cache (ensures identical regeneration after restarts)
        # ------------------------------------------------------------------
        if not force_regenerate:
            if fmt == "json" and json_path.exists():
                cached_report = ExecutiveReport.model_validate_json(
                    json_path.read_text(encoding="utf-8")
                )
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._log_generation(
                    job_id=job_id,
                    sim_day=sim_day,
                    fmt=fmt,
                    state_hash=state_hash,
                    cache_hit=True,
                    latency_ms=latency_ms,
                    llm_delta={"models": [], "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0},
                    pdf_size=pdf_path.stat().st_size if pdf_path.exists() else 0,
                    page_count=0,
                )
                return GeneratedReportResult(
                    report=cached_report,
                    pdf_bytes=pdf_path.read_bytes() if pdf_path.exists() else None,
                    docx_bytes=docx_path.read_bytes() if docx_path.exists() else None,
                    json_path=json_path,
                    pdf_path=pdf_path if pdf_path.exists() else None,
                    docx_path=docx_path if docx_path.exists() else None,
                    cache_hit=True,
                    page_count=0,
                    latency_ms=latency_ms,
                )

            if fmt == "pdf" and json_path.exists() and pdf_path.exists():
                cached_report = ExecutiveReport.model_validate_json(
                    json_path.read_text(encoding="utf-8")
                )
                pdf_bytes = pdf_path.read_bytes()
                page_cnt = _count_pdf_pages(pdf_bytes)
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._log_generation(
                    job_id=job_id,
                    sim_day=sim_day,
                    fmt=fmt,
                    state_hash=state_hash,
                    cache_hit=True,
                    latency_ms=latency_ms,
                    llm_delta={"models": [], "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0},
                    pdf_size=len(pdf_bytes),
                    page_count=page_cnt,
                )
                return GeneratedReportResult(
                    report=cached_report,
                    pdf_bytes=pdf_bytes,
                    docx_bytes=docx_path.read_bytes() if docx_path.exists() else None,
                    json_path=json_path,
                    pdf_path=pdf_path,
                    docx_path=docx_path if docx_path.exists() else None,
                    cache_hit=True,
                    page_count=page_cnt,
                    latency_ms=latency_ms,
                )

            if fmt == "docx" and json_path.exists() and docx_path.exists():
                cached_report = ExecutiveReport.model_validate_json(
                    json_path.read_text(encoding="utf-8")
                )
                docx_bytes = docx_path.read_bytes()
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._log_generation(
                    job_id=job_id,
                    sim_day=sim_day,
                    fmt=fmt,
                    state_hash=state_hash,
                    cache_hit=True,
                    latency_ms=latency_ms,
                    llm_delta={"models": [], "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0},
                    pdf_size=len(docx_bytes),
                    page_count=0,
                )
                return GeneratedReportResult(
                    report=cached_report,
                    pdf_bytes=pdf_path.read_bytes() if pdf_path.exists() else None,
                    docx_bytes=docx_bytes,
                    json_path=json_path,
                    pdf_path=pdf_path if pdf_path.exists() else None,
                    docx_path=docx_path,
                    cache_hit=True,
                    page_count=0,
                    latency_ms=latency_ms,
                )

        # ------------------------------------------------------------------
        # 2. Reuse verified cached Report JSON if available, else compute fresh
        # ------------------------------------------------------------------
        render_lock = _get_render_lock(f"{self.cache_dir}::{prefix}")
        with render_lock:
            if not force_regenerate:
                if fmt == "pdf" and json_path.exists() and pdf_path.exists():
                    cached_report = ExecutiveReport.model_validate_json(json_path.read_text(encoding="utf-8"))
                    pdf_bytes = pdf_path.read_bytes()
                    page_cnt = _count_pdf_pages(pdf_bytes)
                    latency_ms = int((time.perf_counter() - t0) * 1000)
                    return GeneratedReportResult(
                        report=cached_report,
                        pdf_bytes=pdf_bytes,
                        docx_bytes=docx_path.read_bytes() if docx_path.exists() else None,
                        json_path=json_path,
                        pdf_path=pdf_path,
                        docx_path=docx_path if docx_path.exists() else None,
                        cache_hit=True,
                        page_count=page_cnt,
                        latency_ms=latency_ms,
                    )
                if fmt == "docx" and json_path.exists() and docx_path.exists():
                    cached_report = ExecutiveReport.model_validate_json(json_path.read_text(encoding="utf-8"))
                    docx_bytes = docx_path.read_bytes()
                    latency_ms = int((time.perf_counter() - t0) * 1000)
                    return GeneratedReportResult(
                        report=cached_report,
                        pdf_bytes=pdf_path.read_bytes() if pdf_path.exists() else None,
                        docx_bytes=docx_bytes,
                        json_path=json_path,
                        pdf_path=pdf_path if pdf_path.exists() else None,
                        docx_path=docx_path,
                        cache_hit=True,
                        page_count=0,
                        latency_ms=latency_ms,
                    )

            before_runs = len(self.store.list_llm_runs(job_id)) if (self.store and job_snapshot) else 0

            if not force_regenerate and json_path.exists():
                report = ExecutiveReport.model_validate_json(json_path.read_text(encoding="utf-8"))
            else:
                report = build_executive_report_skeleton(
                    data_dir=self.data_dir,
                    job_snapshot=job_snapshot,
                    confidence_threshold=self.confidence_threshold,
                    revision=revision,
                    usd_inr_rate=self.usd_inr_rate,
                )
                report = populate_report_narratives(
                    report,
                    llm_client=self.llm_client,
                    use_llm=use_llm and (self.llm_client is not None),
                )
                if not report.cover.toc:
                    report.cover.toc = [
                        TocEntry(section_num=num, title=title, page_num=i)
                        for i, (num, title) in enumerate(SECTION_CATALOG, start=1)
                    ]
                assert_report_consistent(report, confidence_threshold=self.confidence_threshold)

            if not report.cover.toc:
                report.cover.toc = [
                    TocEntry(section_num=num, title=title, page_num=i)
                    for i, (num, title) in enumerate(SECTION_CATALOG, start=1)
                ]

            # ------------------------------------------------------------------
            # 3. Render Charts + PDF / DOCX from the EXACT same Report JSON
            # ------------------------------------------------------------------
            pdf_bytes: Optional[bytes] = pdf_path.read_bytes() if pdf_path.exists() and not force_regenerate else None
            docx_bytes: Optional[bytes] = docx_path.read_bytes() if docx_path.exists() and not force_regenerate else None
            page_cnt = 0

            if fmt in ("pdf", "docx"):
                charts = render_all_report_charts(report)
                if fmt == "pdf":
                    pdf_bytes, report = render_executive_pdf(report, charts)
                    assert_report_consistent(report, confidence_threshold=self.confidence_threshold)
                    pdf_path.write_bytes(pdf_bytes)
                    page_cnt = _count_pdf_pages(pdf_bytes)
                    # Also pre-generate DOCX from the exact same Report JSON & charts so downloads are instant & 1:1
                    docx_bytes = render_executive_docx(report, charts)
                    docx_path.write_bytes(docx_bytes)
                elif fmt == "docx":
                    docx_bytes = render_executive_docx(report, charts)
                    docx_path.write_bytes(docx_bytes)

            json_path.write_text(report.model_dump_json(indent=2), encoding="utf-8")

        llm_delta = self._compute_llm_delta(job_id, before_runs)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        self._log_generation(
            job_id=job_id,
            sim_day=sim_day,
            fmt=fmt,
            state_hash=state_hash,
            cache_hit=False,
            latency_ms=latency_ms,
            llm_delta=llm_delta,
            pdf_size=len(pdf_bytes) if pdf_bytes else (len(docx_bytes) if docx_bytes else 0),
            page_count=page_cnt,
        )

        return GeneratedReportResult(
            report=report,
            pdf_bytes=pdf_bytes,
            docx_bytes=docx_bytes,
            json_path=json_path,
            pdf_path=pdf_path if pdf_bytes is not None else None,
            docx_path=docx_path if docx_bytes is not None else None,
            cache_hit=False,
            page_count=page_cnt,
            latency_ms=latency_ms,
        )

    def _compute_llm_delta(self, job_id: str, before_count: int) -> dict[str, Any]:
        if not self.store:
            return {"models": [], "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0}
        runs = self.store.list_llm_runs(job_id)[before_count:]
        return {
            "models": sorted({str(r.get("model_name") or r.get("model")) for r in runs if r.get("model_name") or r.get("model")}),
            "tokens_in": sum(int(r.get("prompt_tokens") or r.get("input_tokens") or 0) for r in runs),
            "tokens_out": sum(int(r.get("completion_tokens") or r.get("output_tokens") or 0) for r in runs),
            "cost_usd": round(sum(float(r.get("cost_usd") or 0.0) for r in runs), 6),
        }

    def _log_generation(
        self,
        *,
        job_id: str,
        sim_day: int,
        fmt: str,
        state_hash: str,
        cache_hit: bool,
        latency_ms: int,
        llm_delta: dict[str, Any],
        pdf_size: int,
        page_count: int,
        report_date: str = "2026-08-10",
    ) -> None:
        if not self.action_logger:
            return
        if self.store and not self.store.get_job(job_id):
            self.store.create_job(
                job_id=job_id,
                objective="On-demand Executive Procurement Report generation",
                as_of_date=report_date,
                confidence_threshold=self.confidence_threshold,
                sim_day=sim_day,
            )
        self.action_logger.log(
            job_id=job_id,
            simulated_day=sim_day,
            actor="executive_report_generator",
            action_type="report_pdf_generated",
            status="EXECUTED",
            request={
                "format": fmt,
                "state_hash": state_hash,
                "inputs_used": [
                    "project.json",
                    "schedule.json",
                    "materials_bom.json",
                    "purchase_orders.json",
                    "vendors.json",
                    "delay_events.json",
                    "submittal_log.csv",
                    "sqlite_job_state",
                ],
            },
            response={
                "cache_hit": cache_hit,
                "page_count": page_count,
                "pdf_size_bytes": pdf_size,
                "models": llm_delta["models"],
                "tokens_in": llm_delta["tokens_in"],
                "tokens_out": llm_delta["tokens_out"],
                "cost_inr": usd_to_inr(llm_delta["cost_usd"], self.usd_inr_rate),
                "currency": "INR",
            },
            latency_ms=latency_ms,
        )


def _count_pdf_pages(pdf_bytes: bytes) -> int:
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        return len(pdf.pages)
