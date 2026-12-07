"""Build-quality, modularization, route parity, and single-command launcher checks."""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from src.api.app import create_app

ROOT = Path(__file__).resolve().parent.parent


def test_core_modules_respect_modular_line_budgets() -> None:
    app_lines = len((ROOT / "src" / "api" / "app.py").read_text(encoding="utf-8").splitlines())
    qs_lines = len((ROOT / "src" / "chat" / "query_service.py").read_text(encoding="utf-8").splitlines())
    qc_lines = len((ROOT / "frontend" / "components" / "chat" / "query-cards.tsx").read_text(encoding="utf-8").splitlines())

    assert app_lines <= 250, f"src/api/app.py grew back to {app_lines} lines"
    assert qs_lines <= 600, f"src/chat/query_service.py grew back to {qs_lines} lines"
    assert qc_lines <= 1050, f"query-cards.tsx grew back to {qc_lines} lines"

    for rel in (
        "src/api/routes/auth.py",
        "src/api/routes/sources.py",
        "src/api/routes/jobs_and_reports.py",
        "src/api/routes/chat_and_project.py",
        "src/chat/handlers/project_handlers.py",
        "src/chat/handlers/procurement_handlers.py",
        "src/chat/handlers/report_memory_handlers.py",
        "src/chat/handlers/approval_sim_handlers.py",
        "src/storage/auth_store.py",
        "frontend/components/chat/bid-comparison-card.tsx",
        "frontend/components/chat/structured-bulletin.tsx",
        "frontend/components/chat/vendor-approval-card.tsx",
        "frontend/components/chat/workspace-drawers.tsx",
    ):
        assert (ROOT / rel).exists(), f"Missing extracted module: {rel}"


def test_run_stack_dry_run_resolves_all_three_ports() -> None:
    proc = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "run_stack.py"), "--dry-run"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        check=True,
    )
    out = proc.stdout
    assert "mcp-gateway" in out and "8100" in out
    assert "nextjs-frontend" in out and "3000" in out


def test_modularized_app_preserves_all_expected_routes(isolated_settings) -> None:
    isolated_settings.llm_validate_models_on_startup = False
    app = create_app(settings=isolated_settings)
    paths = {getattr(r, "path", "") for r in app.routes}
    for expected in (
        "/mcp",
        "/health",
        "/api/health",
        "/pending",
        "/api/pending",
        "/api/chat/query",
        "/api/chat/approvals/decide",
        "/api/chat/documents/upload",
        "/api/jobs/{job_id}/report",
        "/api/sources",
        "/api/project/summary",
        "/api/auth/register",
        "/api/auth/login",
        "/api/auth/me",
        "/api/auth/logout",
    ):
        assert expected in paths, f"Missing expected route after FastMCP+Starlette unification: {expected}"
