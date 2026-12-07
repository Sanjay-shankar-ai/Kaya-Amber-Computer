"""Job orchestration, simulation, health, reset, and executive report routes."""
from __future__ import annotations

import asyncio
import json
import re
from typing import Any, Literal, Optional

from src.api.starlette_router import (
    APIRouter,
    HTTPException,
    JSONResponse,
    Query,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel, Field

from scripts.generate_data import generate_dataset
from src.config import Settings
from src.reports.bid_report_renderer import render_bid_comparison_docx, render_bid_comparison_pdf
from src.reports.service import ExecutiveReportService
from src.reports.validator import NumericConsistencyError
from src.schemas.events import SimulatedEvent
from src.schemas.governance import HumanDecision
from src.specialists.bid_leveling_server import level_bids_for_package
from src.chat.vendor_decision import _build_bid_comparison_payload
from src.storage.pg_workspace import seed_workspace_data_to_postgres
from src.tools.fault_injector import inject_fault


class StartJobRequest(BaseModel):
    objective: str = Field(..., min_length=5, description="Plain-English construction procurement job")
    job_id: Optional[str] = None
    confidence_threshold: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class AdvanceDayRequest(BaseModel):
    custom_events: Optional[list[SimulatedEvent]] = None
    auto_resume: bool = True


class SimulationEventRequest(BaseModel):
    kind: Literal["advance_day", "inject_late_reply", "inject_tool_outage", "force_restart"]


def build_jobs_and_reports_router(
    runtime: Any,
    cfg: Settings,
    demo_presets: list[dict[str, Any]],
) -> APIRouter:
    """Create orchestration, reporting, and health check routes."""
    router = APIRouter()

    @router.get("/api/health")
    def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "llm_provider": cfg.llm_provider,
            "strong_model": cfg.strong_model,
            "cheap_model": cfg.cheap_model,
            "confidence_threshold": cfg.confidence_threshold,
            "mcp_transport": cfg.mcp_transport,
            "specialists": [m.specialist_id for m in runtime.orchestrator.registry.list_manifests()],
        }

    @router.get("/api/manifests")
    def list_manifests() -> list[dict[str, Any]]:
        runtime.orchestrator.registry.reload()
        return [m.model_dump() for m in runtime.orchestrator.registry.list_manifests()]

    @router.get("/api/demo/presets")
    def list_demo_presets() -> list[dict[str, Any]]:
        return demo_presets

    @router.get("/api/jobs")
    def list_jobs() -> list[dict[str, Any]]:
        return runtime.orchestrator.store.list_jobs()

    @router.post("/api/jobs")
    def start_job(req: StartJobRequest) -> dict[str, Any]:
        try:
            with runtime._lock:
                return runtime.orchestrator.start_job(
                    req.objective,
                    job_id=req.job_id,
                    confidence_threshold=req.confidence_threshold,
                )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    @router.get("/api/jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        try:
            return runtime.orchestrator.get_job_snapshot(job_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/api/jobs/{job_id}/approvals/{approval_id}")
    def resolve_approval(job_id: str, approval_id: str, decision: HumanDecision) -> dict[str, Any]:
        try:
            with runtime._lock:
                return runtime.orchestrator.resolve_approval(job_id, approval_id, decision)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    @router.post("/api/jobs/{job_id}/advance-day")
    def advance_day(job_id: str, req: AdvanceDayRequest) -> dict[str, Any]:
        try:
            with runtime._lock:
                new_orch, res = runtime.simulator.advance_day(
                    runtime.orchestrator,
                    job_id,
                    custom_events=req.custom_events,
                    auto_resume=req.auto_resume,
                )
                runtime.orchestrator = new_orch
                return {
                    "advance_result": res.model_dump(),
                    "snapshot": runtime.orchestrator.get_job_snapshot(job_id),
                }
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    @router.post("/api/jobs/{job_id}/simulate-restart")
    def simulate_restart(job_id: str) -> dict[str, Any]:
        """Destroy the in-memory orchestrator & checkpointer handle, cold-boot from SQLite, and resume."""
        try:
            orch = runtime.cold_restart()
            with runtime._lock:
                job = orch.store.get_job(job_id)
                if not job:
                    raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
                orch.logger.log(
                    job_id=job_id,
                    simulated_day=int(job["current_sim_day"]),
                    actor="operator",
                    action_type="forced_restart",
                    status="EXECUTED",
                    request={"job_id": job_id},
                    response={"message": "Manual cold restart completed; resuming from SQLite"},
                )
                return orch.resume_job(job_id)
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    @router.post("/api/jobs/{job_id}/resume")
    def resume_job(job_id: str) -> dict[str, Any]:
        try:
            with runtime._lock:
                return runtime.orchestrator.resume_job(job_id)
        except ValueError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.get("/api/jobs/{job_id}/stream")
    async def stream_job_updates(job_id: str) -> StreamingResponse:
        """Server-Sent Events stream for real-time plan, specialist, log, and approval updates."""
        async def _gen():
            last_log_count = -1
            for _ in range(30):
                try:
                    snap = runtime.orchestrator.get_job_snapshot(job_id)
                except ValueError:
                    yield f"data: {json.dumps({'error': 'job_not_found'})}\n\n"
                    return
                cnt = len(snap.get("action_logs", []))
                if cnt != last_log_count:
                    last_log_count = cnt
                    yield f"data: {json.dumps({'type': 'snapshot', 'snapshot': snap}, default=str)}\n\n"
                if snap["job"]["status"] in ("COMPLETED", "FAILED"):
                    return
                await asyncio.sleep(1.0)

        return StreamingResponse(_gen(), media_type="text/event-stream")

    @router.post("/api/jobs/{job_id}/events")
    def trigger_sim_event(job_id: str, req: SimulationEventRequest) -> dict[str, Any]:
        if req.kind == "force_restart":
            snap = simulate_restart(job_id)
            return {"kind": req.kind, "snapshot": snap}
        if req.kind == "inject_tool_outage":
            inject_fault(cfg.data_dir, "read_inbox", fail_times=1, error_message="Simulated HTTP 503 Mailbox Outage")
            return {"kind": req.kind, "snapshot": runtime.orchestrator.get_job_snapshot(job_id)}
        if req.kind == "inject_late_reply":
            job = runtime.orchestrator.store.get_job(job_id)
            if not job:
                raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
            next_day = int(job["current_sim_day"]) + 1
            custom = [
                SimulatedEvent(
                    event_id=f"EVT-CUSTOM-D{next_day}",
                    simulated_day=next_day,
                    event_type="vendor_reply",
                    description="Injected late vendor reply confirming expedite quote (+₹29,50,000 -> 10-03-2027).",
                    payload={
                        "email": {
                            "email_id": f"EML-9{next_day:02d}",
                            "date": job["as_of_date"],
                            "sim_day": next_day,
                            "from": "bids@meridianswg.example.com",
                            "to": "procurement@projectalpha.example.com",
                            "vendor_id": "VND-002",
                            "related_entities": ["PKG-SWG-480V", "BID-002"],
                            "subject": "EXPEDITE QUOTE: BID-002 Delivery 10-03-2027 (+₹29,50,000)",
                            "body": "Confirmed: for +₹29,50,000 (₹12,14,50,000 total excl. GST, inside ₹12,20,00,000 budget) we can deliver by 10-03-2027.",
                            "attachments": [],
                        }
                    },
                )
            ]
            return advance_day(job_id, AdvanceDayRequest(custom_events=custom, auto_resume=True))
        return advance_day(job_id, AdvanceDayRequest(auto_resume=True))

    def _serve_executive_report(
        job_id: str,
        fmt: Literal["pdf", "docx", "json"],
        use_llm: bool,
        force: bool,
        download: bool = False,
        state_hash: Optional[str] = None,
        report_type: Literal["project", "bids"] = "project",
    ) -> Response:
        snap = None if job_id.lower() in ("sample", "baseline", "project-alpha") else get_job(job_id)
        service = ExecutiveReportService(
            data_dir=cfg.data_dir,
            store=runtime.orchestrator.store,
            action_logger=runtime.orchestrator.logger,
            llm_client=runtime.orchestrator.llm,
            confidence_threshold=cfg.confidence_threshold,
            usd_inr_rate=cfg.usd_inr_rate,
        )

        if report_type == "bids":
            safe_hash = re.sub(r"[^A-Za-z0-9_-]+", "", state_hash or "")
            slug_job = re.sub(r"[^A-Za-z0-9_.-]+", "_", job_id).strip("_") or "PROJECT-ALPHA-BASELINE"
            if safe_hash and not force:
                json_cached = service.cache_dir / f"BIDS_{slug_job}_{safe_hash}.json"
                target_cached = service.cache_dir / f"BIDS_{slug_job}_{safe_hash}.{fmt}"
                if json_cached.exists() and target_cached.exists():
                    meta_j = json.loads(json_cached.read_text(encoding="utf-8"))
                    rep_id = str(meta_j.get("report_id") or f"RPT-BIDS-{safe_hash[:6].upper()}")
                    headers = {
                        "X-Amber-Report-Format": fmt,
                        "X-Amber-Report-Id": rep_id,
                        "X-Amber-State-Hash": safe_hash,
                        "X-Amber-Cache-Hit": "true",
                    }
                    if fmt == "pdf":
                        disp = "attachment" if download else "inline"
                        headers["Content-Disposition"] = f'{disp}; filename="{rep_id}.pdf"'
                        return Response(content=target_cached.read_bytes(), media_type="application/pdf", headers=headers)
                    if fmt == "docx":
                        headers["Content-Disposition"] = f'attachment; filename="{rep_id}.docx"'
                        return Response(
                            content=target_cached.read_bytes(),
                            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                            headers=headers,
                        )
                    return Response(content=target_cached.read_bytes(), media_type="application/json", headers=headers)

            # Fallback: compute live PKG-SWG-480V 8-bid comparison report
            rep = level_bids_for_package("PKG-SWG-480V", data_dir=cfg.data_dir)
            comp = _build_bid_comparison_payload(rep)
            rep_id = f"RPT-BIDS-{comp.package_id[:10].upper()}"
            as_of = str(((snap or {}).get("job") or {}).get("as_of_date") or "2026-08-10")
            headers = {
                "X-Amber-Report-Format": fmt,
                "X-Amber-Report-Id": rep_id,
                "X-Amber-State-Hash": safe_hash or "LIVE-BIDS",
                "X-Amber-Cache-Hit": "false",
            }
            if fmt == "pdf":
                pdf_b = render_bid_comparison_pdf(
                    comp,
                    project_name="Project Alpha — 24MW Tier III Data Center",
                    report_id=rep_id,
                    as_of_date=as_of,
                )
                disp = "attachment" if download else "inline"
                headers["Content-Disposition"] = f'{disp}; filename="{rep_id}.pdf"'
                return Response(content=pdf_b, media_type="application/pdf", headers=headers)
            if fmt == "docx":
                docx_b = render_bid_comparison_docx(
                    comp,
                    project_name="Project Alpha — 24MW Tier III Data Center",
                    report_id=rep_id,
                    as_of_date=as_of,
                )
                headers["Content-Disposition"] = f'attachment; filename="{rep_id}.docx"'
                return Response(
                    content=docx_b,
                    media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                    headers=headers,
                )
            return JSONResponse(content={"report_id": rep_id, "bid_comparison": comp.model_dump()}, headers=headers)

        if state_hash and not force:
            safe_hash = re.sub(r"[^A-Za-z0-9_-]+", "", state_hash)
            slug_job = re.sub(r"[^A-Za-z0-9_.-]+", "_", job_id).strip("_") or "PROJECT-ALPHA-BASELINE"
            if safe_hash:
                json_cached = service.cache_dir / f"{slug_job}_{safe_hash}.json"
                target_cached = service.cache_dir / f"{slug_job}_{safe_hash}.{fmt}"
                if json_cached.exists() and target_cached.exists():
                    report_id = f"RPT-{slug_job[:12].upper()}"
                    try:
                        report_meta = json.loads(json_cached.read_text(encoding="utf-8")).get("meta") or {}
                        report_id = str(report_meta.get("report_id") or report_id)
                    except Exception:
                        pass
                    headers = {
                        "X-Amber-Report-Format": fmt,
                        "X-Amber-Report-Id": report_id,
                        "X-Amber-State-Hash": safe_hash,
                        "X-Amber-Cache-Hit": "true",
                    }
                    if fmt == "pdf":
                        disp_type = "attachment" if download else "inline"
                        headers["Content-Disposition"] = f'{disp_type}; filename="{report_id}.pdf"'
                        return Response(content=target_cached.read_bytes(), media_type="application/pdf", headers=headers)
                    if fmt == "docx":
                        headers["Content-Disposition"] = f'attachment; filename="{report_id}.docx"'
                        return Response(
                            content=target_cached.read_bytes(),
                            media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                            headers=headers,
                        )
                    return Response(content=target_cached.read_bytes(), media_type="application/json", headers=headers)

        try:
            res = service.generate(job_snapshot=snap, fmt=fmt, use_llm=use_llm, force_regenerate=force)
        except NumericConsistencyError as exc:
            raise HTTPException(
                status_code=422,
                detail={"error": "numeric_consistency_failed", "message": str(exc), "offending": exc.offending_tokens},
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

        headers = {
            "X-Amber-Report-Format": fmt,
            "X-Amber-Report-Id": res.report.meta.report_id,
            "X-Amber-State-Hash": res.report.meta.state_hash,
            "X-Amber-Cache-Hit": "true" if res.cache_hit else "false",
        }
        if fmt == "pdf":
            assert res.pdf_bytes is not None
            disp_type = "attachment" if download else "inline"
            headers["Content-Disposition"] = f'{disp_type}; filename="{res.report.meta.report_id}.pdf"'
            return Response(content=res.pdf_bytes, media_type="application/pdf", headers=headers)
        if fmt == "docx":
            assert res.docx_bytes is not None
            headers["Content-Disposition"] = f'attachment; filename="{res.report.meta.report_id}.docx"'
            return Response(
                content=res.docx_bytes,
                media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                headers=headers,
            )
        return JSONResponse(content=res.report.model_dump(), headers=headers)

    @router.get("/jobs/{job_id}/report")
    def get_job_report_root(
        job_id: str,
        format: Literal["pdf", "docx", "json"] = Query(default="json"),
        use_llm: bool = Query(default=True),
        force: bool = Query(default=False),
        download: bool = Query(default=False),
        state_hash: Optional[str] = Query(default=None),
        report_type: Literal["project", "bids"] = Query(default="project"),
    ) -> Response:
        return _serve_executive_report(
            job_id,
            format,
            use_llm,
            force,
            download=download,
            state_hash=state_hash,
            report_type=report_type,
        )

    @router.get("/api/jobs/{job_id}/report")
    def get_job_report(
        job_id: str,
        format: Literal["pdf", "docx", "json"] = Query(default="json"),
        use_llm: bool = Query(default=True),
        force: bool = Query(default=False),
        download: bool = Query(default=False),
        state_hash: Optional[str] = Query(default=None),
        report_type: Literal["project", "bids"] = Query(default="project"),
    ) -> Response:
        return _serve_executive_report(
            job_id,
            format,
            use_llm,
            force,
            download=download,
            state_hash=state_hash,
            report_type=report_type,
        )

    @router.post("/api/workspace/reset")
    def reset_workspace() -> dict[str, Any]:
        """Regenerate fresh synthetic Project Alpha dataset (clears outbox/orders for repeatable demos)."""
        summary = generate_dataset(cfg.data_dir, clean=True)
        runtime.orchestrator.store.clear_floor_progress_updates()
        if runtime.orchestrator.store.is_postgres and runtime.orchestrator.store.pg_adapter is not None:
            seed_workspace_data_to_postgres(cfg.data_dir, runtime.orchestrator.store.pg_adapter)
        return {"reset": True, "dataset": summary}

    return router
