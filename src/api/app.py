"""Unified pure-Starlette + FastMCP application factory (zero FastAPI)."""
from __future__ import annotations

import os
import threading
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.responses import FileResponse
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from src.api.routes.auth import LoginUserRequest, RegisterUserRequest, build_auth_router
from src.api.routes.chat_and_project import build_chat_and_project_router
from src.api.routes.daily_reports import build_daily_reports_router
from src.api.routes.sourcing_and_ecosystem import build_sourcing_and_ecosystem_router
from src.api.routes.jobs_and_reports import (
    AdvanceDayRequest,
    SimulationEventRequest,
    StartJobRequest,
    build_jobs_and_reports_router,
)
from src.api.routes.sources import build_sources_router
from src.api.routes.vendor_mail import build_vendor_mail_router
from src.config import Settings, get_settings
from src.orchestrator.runner import AmberOrchestrator
from src.orchestrator.scheduler import AmberEventScheduler
from src.simulator.event_simulator import MultiDayEventSimulator

__all__ = [
    "AdvanceDayRequest",
    "AppRuntime",
    "DEMO_PRESETS",
    "LoginUserRequest",
    "RegisterUserRequest",
    "SimulationEventRequest",
    "StartJobRequest",
    "create_app",
]

DEMO_PRESETS = [
    {
        "id": "1.1",
        "label": "1.1 Submittal Chase & Schedule Risk",
        "objective": (
            "Chase every submittal more than a week late as of today, reconcile any submittals "
            "already received via email by updating the submittal log, draft and send vendor chase "
            "emails for truly overdue items, and tell me which ones put the Project Alpha schedule at risk."
        ),
    },
    {
        "id": "1.2",
        "label": "1.2 The Conductor — 480V Switchgear Package",
        "objective": (
            "Evaluate all vendor bids for the 480V Main Switchgear package (PKG-SWG-480V) for Project Alpha "
            "to get it ordered by 15-03-2027 within the ₹12,20,00,000 budget. Run bid leveling to expose hidden "
            "exclusions, verify spec compliance against SPEC-26-24-13, check delivery schedule risk including "
            "latest vendor emails, catch any disagreements between specialists, and recommend how to proceed."
        ),
    },
    {
        "id": "1.3",
        "label": "1.3 Multi-Day Resilient Procurement",
        "objective": (
            "Manage overdue critical submittals on Project Alpha over multiple simulated days: "
            "score schedule risks, reconcile inbox replies, chase overdue critical vendors (never sending "
            "duplicate emails across restarts or replans), and keep the PM updated as dates slip or replies arrive."
        ),
    },
    {
        "id": "unseen",
        "label": "Unseen Job — Fire & Generator Seismic Audit",
        "objective": (
            "Audit all fire-protection (SPEC-21-22-00) and standby generator (SPEC-26-32-13) submittals "
            "that have PDFs for Seismic Zone 4 certification compliance, flag missing certifications for "
            "human review without guessing, and produce a prioritized readiness checklist for tomorrow's owner meeting."
        ),
    },
]


class AppRuntime:
    """Holds active AmberOrchestrator and supports genuine cold-restart swaps."""

    def __init__(self, settings: Settings, llm_client: Optional[Any] = None) -> None:
        self.settings = settings
        self._lock = threading.RLock()
        self.boot_id = uuid.uuid4().hex[:10]
        self._llm_client = llm_client
        self.orchestrator = AmberOrchestrator(settings=settings, llm_client=llm_client)
        self.simulator = MultiDayEventSimulator(
            orchestrator_factory=lambda: AmberOrchestrator(settings=settings, llm_client=llm_client),
            data_dir=settings.data_dir,
        )

    def cold_restart(self) -> AmberOrchestrator:
        with self._lock:
            self.boot_id = uuid.uuid4().hex[:10]
            self.orchestrator.close()
            self.orchestrator = AmberOrchestrator(settings=self.settings, llm_client=self._llm_client)
            return self.orchestrator


def create_app(settings: Optional[Settings] = None, *, llm_client: Optional[Any] = None) -> Starlette:
    from src import mcp_gateway
    from src.utils.mcp_runtime import build_transport_security

    cfg = settings or get_settings()
    runtime = AppRuntime(cfg, llm_client=llm_client)
    try:
        runtime.orchestrator.store.ensure_demo_user()
    except Exception:
        pass
    scheduler = AmberEventScheduler(runtime, interval_seconds=20)
    runtime.scheduler = scheduler  # type: ignore[attr-defined]

    mcp_gateway.bind_runtime(runtime)
    mcp_gateway.mcp._session_manager = None
    mcp_gateway.mcp.settings.transport_security = build_transport_security()
    if os.getenv("MCP_STATELESS_HTTP", "").strip().lower() in ("1", "true", "yes"):
        mcp_gateway.mcp.settings.stateless_http = True
    mcp_http_app = mcp_gateway.mcp.streamable_http_app()
    session_mgr = mcp_gateway.mcp.session_manager

    @asynccontextmanager
    async def _lifespan(_app: Starlette):
        is_serverless = bool(os.getenv("VERCEL") or os.getenv("DISABLE_SCHEDULER"))
        if not is_serverless:
            scheduler.start()
        try:
            async with session_mgr.run():
                yield
        finally:
            if not is_serverless:
                scheduler.stop()

    static_dir = Path(__file__).parent / "static"

    def serve_dashboard(_request: Any) -> FileResponse:
        return FileResponse(static_dir / "index.html")

    routes = [
        *build_jobs_and_reports_router(runtime, cfg, DEMO_PRESETS).routes,
        *build_sources_router(runtime, cfg).routes,
        *build_chat_and_project_router(runtime, cfg).routes,
        *build_vendor_mail_router(runtime, cfg).routes,
        *build_sourcing_and_ecosystem_router(runtime, cfg).routes,
        *build_daily_reports_router(runtime, cfg).routes,
        *build_auth_router(runtime).routes,
        *mcp_http_app.routes,
    ]
    if static_dir.exists():
        routes.append(Route("/", endpoint=serve_dashboard, methods=["GET"]))
        routes.append(Mount("/static", app=StaticFiles(directory=str(static_dir)), name="static"))

    cors_list = [o.strip() for o in cfg.cors_origins.split(",") if o.strip()] or ["*"]
    middleware = list(getattr(mcp_http_app, "user_middleware", [])) + [
        Middleware(
            CORSMiddleware,
            allow_origins=cors_list,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=[
                "Content-Disposition",
                "X-Amber-Report-Id",
                "X-Amber-State-Hash",
                "X-Amber-Cache-Hit",
                "mcp-session-id",
            ],
        )
    ]

    app = Starlette(
        routes=routes,
        middleware=middleware,
        lifespan=_lifespan,
    )
    app.state.runtime = runtime
    return app


_DEFAULT_APP: Optional[Starlette] = None


def __getattr__(name: str) -> Any:
    """Lazily build default ASGI app on attribute lookup so importing `create_app` in tests has zero side effects."""
    global _DEFAULT_APP
    if name == "app":
        if _DEFAULT_APP is None:
            _DEFAULT_APP = create_app()
        return _DEFAULT_APP
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
