"""Tests for #5C Gemini LLM Layer: startup model check, cache, backoff, strong->cheap fallback
with confidence penalty + action log, validation retry + human escalation, hybrid PDF fallback,
and API key redaction.
"""
from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import BaseModel
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from src.config import get_settings
from src.llm.cache import DiskResponseCache
from src.llm.client import (
    LLMRouter,
    ModelUnavailableError,
    StructuredOutputEscalationError,
)
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.tools.workspace import read_pdf
from tests.conftest import make_orchestrator


class SampleSchema(BaseModel):
    item_id: str
    status: str


def test_startup_model_validation_passes_and_fails_clearly(isolated_settings, tmp_path):
    store = StateStore(
        isolated_settings.state_db_path,
        database_url=isolated_settings.database_url,
        data_dir=isolated_settings.data_dir,
        pg_schema=isolated_settings.pg_schema,
    )
    logger = ActionLogger(store, isolated_settings.action_log_jsonl_path)
    isolated_settings.google_api_key = "TEST_FAKE_KEY_999"

    router = LLMRouter(isolated_settings, store=store, action_logger=logger)
    fake_client = SimpleNamespace(
        models=SimpleNamespace(
            list=lambda: [
                SimpleNamespace(name="models/gemini-4-hydrogen"),
                SimpleNamespace(name="models/gemini-3.5-flash-lite"),
            ]
        )
    )
    router._google_client = fake_client

    avail = router.validate_configured_models()
    assert "gemini-4-hydrogen" in avail
    assert "gemini-3.5-flash-lite" in avail

    # Invalid configured model MUST fail clearly with available model choices
    isolated_settings.strong_model = "gemini-does-not-exist-99"
    bad_router = LLMRouter(isolated_settings, store=store, action_logger=logger)
    bad_router._google_client = fake_client
    with pytest.raises(ModelUnavailableError) as exc:
        bad_router.validate_configured_models()
    assert "gemini-does-not-exist-99" in str(exc.value)
    assert "gemini-4-hydrogen" in str(exc.value)


def test_disk_cache_hits_are_free_and_deterministic(isolated_settings, tmp_path):
    store = StateStore(
        isolated_settings.state_db_path,
        database_url=isolated_settings.database_url,
        data_dir=isolated_settings.data_dir,
        pg_schema=isolated_settings.pg_schema,
    )
    store.create_job("JOB-CACHE", "Cache test", "2026-08-10")
    cache = DiskResponseCache(tmp_path / "llm_cache", enabled=True)
    router = LLMRouter(isolated_settings, store=store, cache=cache)

    calls = {"n": 0}

    def fake_single(**kwargs):
        calls["n"] += 1
        return ('{"item_id": "SUB-004", "status": "OVERDUE"}', 120, 25, 450)

    router._single_provider_call = fake_single  # type: ignore[method-assign]

    r1 = router.call_structured(
        schema=SampleSchema,
        system_prompt="Extract status",
        user_prompt="Check SUB-004",
        tier="cheap",
        job_id="JOB-CACHE",
        node_name="extract",
    )
    r2 = router.call_structured(
        schema=SampleSchema,
        system_prompt="Extract status",
        user_prompt="Check SUB-004",
        tier="cheap",
        job_id="JOB-CACHE",
        node_name="extract",
    )

    assert calls["n"] == 1, "Second identical call must hit on-disk cache"
    assert r1 == r2
    tel = store.get_run_telemetry("JOB-CACHE")
    assert tel.total_llm_calls == 2
    assert tel.cache_hits == 1


def test_backoff_and_strong_to_cheap_fallback_logs_and_penalizes_confidence(isolated_settings, tmp_path):
    isolated_settings.llm_max_retries = 1
    isolated_settings.llm_cache_enabled = False
    isolated_settings.llm_degraded_confidence_penalty = 0.15
    store = StateStore(
        isolated_settings.state_db_path,
        database_url=isolated_settings.database_url,
        data_dir=isolated_settings.data_dir,
        pg_schema=isolated_settings.pg_schema,
    )
    logger = ActionLogger(store, isolated_settings.action_log_jsonl_path)
    store.create_job("JOB-DEG", "Degradation test", "2026-08-10")
    router = LLMRouter(
        isolated_settings,
        store=store,
        action_logger=logger,
        cache=DiskResponseCache(tmp_path / "nc", enabled=False),
    )

    attempted_models: list[str] = []

    def fake_single(**kwargs):
        m = kwargs["model_name"]
        attempted_models.append(m)
        if m == isolated_settings.strong_model:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: strong model rate limited")
        return ('{"item_id": "BID-002", "status": "COMPLIES"}', 200, 30, 320)

    router._single_provider_call = fake_single  # type: ignore[method-assign]

    res = router.call_structured(
        schema=SampleSchema,
        system_prompt="Analyze bid",
        user_prompt="Check BID-002",
        tier="strong",
        job_id="JOB-DEG",
        node_name="planner",
    )
    assert res.item_id == "BID-002"
    # Retried strong model (1 + llm_max_retries = 2 attempts) then degraded to cheap model
    assert attempted_models.count(isolated_settings.strong_model) == 2
    assert attempted_models[-1] == isolated_settings.cheap_model

    # Verify non-silent logging in SQLite action_log + append-only JSONL
    logs = store.get_action_logs("JOB-DEG")
    deg_logs = [l for l in logs if l["action_type"] == "llm_fallback_degraded"]
    assert len(deg_logs) == 1
    assert deg_logs[0]["response"]["fallback_model"] == isolated_settings.cheap_model
    jsonl = Path(isolated_settings.action_log_jsonl_path).read_text(encoding="utf-8")
    assert "llm_fallback_degraded" in jsonl

    # Verify telemetry + confidence penalty queue
    tel = store.get_run_telemetry("JOB-DEG")
    assert tel.degraded_calls == 1
    penalty, reasons = router.consume_degradation_penalty("JOB-DEG")
    assert penalty == pytest.approx(0.15)
    assert len(reasons) == 1


def test_structured_validation_retries_once_then_escalates_to_human(isolated_settings, tmp_path):
    isolated_settings.llm_cache_enabled = False
    store = StateStore(
        isolated_settings.state_db_path,
        database_url=isolated_settings.database_url,
        data_dir=isolated_settings.data_dir,
        pg_schema=isolated_settings.pg_schema,
    )
    logger = ActionLogger(store, isolated_settings.action_log_jsonl_path)
    router = LLMRouter(
        isolated_settings,
        store=store,
        action_logger=logger,
        cache=DiskResponseCache(tmp_path / "nc2", enabled=False),
    )

    calls = {"n": 0}

    def always_bad_json(**kwargs):
        calls["n"] += 1
        return ('{"wrong_field": 123}', 80, 15, 100)

    router._single_provider_call = always_bad_json  # type: ignore[method-assign]

    orch = make_orchestrator(isolated_settings, llm=router)
    snap = orch.start_job("Plan a broken-output escalation test", job_id="JOB-VAL-ESC")

    assert calls["n"] == 2, "Must retry validation exactly ONCE before escalating"
    assert snap["job"]["status"] == "WAITING_HUMAN"
    assert len(snap["pending_approvals"]) == 1
    ap = snap["pending_approvals"][0]
    assert ap["reason"] == "low_confidence"
    assert "validation failed" in ap["summary"].lower()
    orch.close()


def test_hybrid_pdf_local_first_and_multimodal_fallback_only_for_empty_pages(isolated_settings):
    calls: list[tuple[str, int, int]] = []

    class SpyMultimodalLLM:
        def extract_pdf_page_multimodal(self, *, image_bytes: bytes, document: str, page_num: int, job_id: str = ""):
            calls.append((document, page_num, len(image_bytes)))
            return "EXTRACTED VIA GEMINI MULTIMODAL: 65 kAIC Seismic Zone 4 PE Stamp #9921"

    spy = SpyMultimodalLLM()

    # 1. Normal text PDF -> local pdfplumber ONLY, zero multimodal calls
    text_res = read_pdf(
        isolated_settings.data_dir,
        "specs/SPEC-26-24-13-480V-Switchgear.pdf",
        llm_client=spy,
    )
    assert text_res["multimodal_fallback_pages"] == []
    assert len(calls) == 0
    assert all(p["extraction_method"] in ("pymupdf_fitz", "pdfplumber_local") for p in text_res["pages"])

    # 2. Scanned / empty-text PDF page -> triggers multimodal fallback ONLY on that page with page=1 citation kept
    blank_pdf = Path(isolated_settings.data_dir) / "submittals/SCANNED-EMPTY-TEST.pdf"
    c = canvas.Canvas(str(blank_pdf), pagesize=letter)
    c.rect(72, 600, 200, 80, stroke=1, fill=0)  # graphics only, zero extractable text
    c.showPage()
    c.save()

    mm_res = read_pdf(
        isolated_settings.data_dir,
        "submittals/SCANNED-EMPTY-TEST.pdf",
        llm_client=spy,
    )
    assert mm_res["multimodal_fallback_pages"] == [1]
    assert len(calls) == 1
    assert calls[0][1] == 1 and calls[0][2] > 100  # non-empty PNG rendered
    assert mm_res["pages"][0]["extraction_method"] == "gemini_multimodal_fallback"
    assert "65 kAIC" in mm_res["pages"][0]["text"]
    assert mm_res["citations"][0]["locator"] == "page=1"
    assert mm_res["citations"][0]["document"] == "submittals/SCANNED-EMPTY-TEST.pdf"


def test_api_key_never_leaked_and_live_startup_check(isolated_settings):
    live = get_settings()
    if not live.google_api_key and not live.groq_api_key:
        pytest.skip("No GEMINI_API_KEY or GROQ_API_KEY configured")

    isolated_settings.llm_provider = live.llm_provider
    isolated_settings.google_api_key = live.google_api_key
    isolated_settings.groq_api_key = live.groq_api_key
    isolated_settings.strong_model = live.strong_model
    isolated_settings.cheap_model = live.cheap_model
    router = LLMRouter(isolated_settings)

    if live.google_api_key:
        sanitized = router._sanitize_error(f"Error with key={live.google_api_key} failed")
        assert live.google_api_key not in sanitized
        assert "[REDACTED_GEMINI_KEY]" in sanitized
    if live.groq_api_key:
        sanitized_groq = router._sanitize_error(f"Error with key={live.groq_api_key} failed")
        assert live.groq_api_key not in sanitized_groq
        assert "[REDACTED_GROQ_KEY]" in sanitized_groq

    # Live startup model list verification against real active provider API
    models = router.validate_configured_models()
    assert live.strong_model in models
    assert live.cheap_model in models
