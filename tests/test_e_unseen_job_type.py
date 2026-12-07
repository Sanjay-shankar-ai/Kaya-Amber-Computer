"""Test (e): An unseen construction job type gets a sensible dynamic plan and verified execution."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

from src.config import get_settings
from src.schemas.governance import HumanDecision
from src.schemas.report import JobReport
from tests.conftest import make_orchestrator


def test_e_unseen_job_type_live_llm_or_dynamic_plan(isolated_settings):
    """Uses the real configured LLM (from .env) to prove zero hardcoded answers on a brand-new job type."""
    live = get_settings()
    if not (live.google_api_key or live.openai_api_key or live.anthropic_api_key or live.openrouter_api_key):
        pytest.skip("No live LLM API key configured in .env")

    # Wire real API key/provider into isolated test settings
    isolated_settings.llm_provider = live.llm_provider
    isolated_settings.strong_model = live.strong_model
    isolated_settings.cheap_model = live.cheap_model
    isolated_settings.google_api_key = live.google_api_key
    isolated_settings.openai_api_key = live.openai_api_key
    isolated_settings.anthropic_api_key = live.anthropic_api_key
    isolated_settings.openrouter_api_key = live.openrouter_api_key

    unseen_objective = (
        "Audit fire-protection submittals SUB-011 and SUB-012 against SPEC-21-22-00 for Seismic Zone 4 "
        "certification compliance, check the project schedule for PKG-FIRE float, and produce a concise "
        "readiness summary for tomorrow's owner meeting without inventing missing certifications."
    )

    orch = make_orchestrator(isolated_settings)
    snap = orch.start_job(unseen_objective, job_id="JOB-TEST-E")

    # Planner must have created a sensible multi-step DAG dynamically
    steps = snap["latest_steps"]
    assert len(steps) >= 2, f"Expected multi-step plan for unseen job, got {len(steps)}"
    used_targets = {s["target_name"] for s in steps}
    assert "spec-compliance-checker" in used_targets or "read_pdf" in used_targets

    # Resolve any human handoffs triggered (e.g. SUB-012 missing Seismic Zone 4 cert -> low confidence!)
    guard = 0
    while snap["pending_approvals"] and guard < 6:
        guard += 1
        ap = snap["pending_approvals"][0]
        snap = orch.resolve_approval(
            "JOB-TEST-E",
            ap["approval_id"],
            HumanDecision(decision="approve", note="Acknowledged during unseen job audit."),
        )

    assert snap["job"]["status"] == "COMPLETED"
    report = JobReport.model_validate(snap["report"])
    assert len(report.citations) >= 2
    assert all(c.verified for c in report.citations)
    assert report.telemetry.total_llm_calls >= 1
    assert report.telemetry.total_latency_ms > 0
    assert len(report.telemetry.models_used) >= 1
    orch.close()
