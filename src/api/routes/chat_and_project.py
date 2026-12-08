"""Chat, pending proactivity, document memory, conversations, and project-view routes."""
from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any, Optional

from src.api.starlette_router import (
    APIRouter,
    File,
    Form,
    Header,
    HTTPException,
    Query,
    Response,
    StreamingResponse,
    UploadFile,
)

from src.api.routes.jobs_and_reports import SimulationEventRequest
from src.chat.document_memory import DocumentMemoryService
from src.chat.intent_router import classify_intent
from src.chat.query_service import QueryDrivenChatService
from src.config import Settings
from src.project.service import ProjectViewService
from src.schemas.chat import (
    BatchApprovalRequest,
    ChatQueryRequest,
    CreateConversationRequest,
    RenameConversationRequest,
)
from src.storage.audit_log import (
    build_audit_log_payload,
    render_audit_csv,
    render_audit_markdown,
    sync_audit_markdown_document,
)
from src.tools.vendor_mail import build_briefing_reminders
from src.utils.formatting import usd_to_inr


def build_chat_and_project_router(runtime: Any, cfg: Settings) -> APIRouter:
    """Create chat, document memory, conversation, and interactive project view routes."""
    router = APIRouter()

    def _chat_service() -> QueryDrivenChatService:
        return QueryDrivenChatService(
            data_dir=cfg.data_dir,
            store=runtime.orchestrator.store,
            action_logger=runtime.orchestrator.logger,
            llm_client=runtime.orchestrator.llm,
            confidence_threshold=cfg.confidence_threshold,
            usd_inr_rate=cfg.usd_inr_rate,
            orchestrator=runtime.orchestrator,
        )

    def _doc_memory_service() -> DocumentMemoryService:
        return DocumentMemoryService(
            data_dir=cfg.data_dir,
            store=runtime.orchestrator.store,
            action_logger=runtime.orchestrator.logger,
            llm_client=runtime.orchestrator.llm,
        )

    def _resolve_user_id(
        authorization: Optional[str] = None,
        x_user_id: Optional[str] = None,
        fallback_user_id: Optional[str] = None,
    ) -> str:
        if authorization and authorization.lower().startswith("bearer "):
            tok = authorization[7:].strip()
            if tok:
                user = runtime.orchestrator.store.get_user_by_token(tok)
                if not user:
                    raise HTTPException(status_code=401, detail="Invalid or expired session token.")
                return str(user["user_id"])
        if x_user_id and x_user_id.strip():
            return x_user_id.strip()
        if fallback_user_id and fallback_user_id.strip():
            return fallback_user_id.strip()
        return "guest"

    def _project_service() -> ProjectViewService:
        return ProjectViewService(
            data_dir=cfg.data_dir,
            store=runtime.orchestrator.store,
            confidence_threshold=cfg.confidence_threshold,
            usd_inr_rate=cfg.usd_inr_rate,
        )

    @router.get("/pending")
    @router.get("/api/pending")
    def get_pending_items(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> dict[str, Any]:
        return _chat_service().get_pending(session_id).model_dump()

    @router.get("/api/pending/stream")
    async def stream_pending(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> StreamingResponse:
        async def _gen():
            last_sig = ""
            for _ in range(30):
                p = _chat_service().get_pending(session_id).model_dump()
                sig = f"{p['count']}:{[i['item_id'] for i in p['items']]}:{p['simulated_day']}"
                if sig != last_sig:
                    last_sig = sig
                    yield f"data: {json.dumps(p, default=str)}\n\n"
                await asyncio.sleep(2.0)

        return StreamingResponse(_gen(), media_type="text/event-stream")

    @router.post("/chat/query")
    @router.post("/api/chat/query")
    def chat_query(
        req: ChatQueryRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_user_id(authorization, x_user_id, req.user_id)
        req.user_id = uid
        try:
            return _chat_service().handle_query(req).model_dump()
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    def _describe_query_progress(intent: str, query: str) -> tuple[str, list[str]]:
        """Map analyzed intent to accurate visual indicator mode ('typing' or 'steps') and step messages."""
        if intent == "conversational":
            return ("typing", ["Amber is replying..."])
        if intent == "out_of_scope":
            return ("typing", ["Checking query scope..."])
        if intent == "reminders" or any(
            k in (query or "").lower()
            for k in ("reminder", "reminders", "remainder", "remainders", "pending", "waiting for me", "while i was away", "missed while")
        ):
            return (
                "steps",
                [
                    "Checking active reminders & RFQs...",
                    "Fetching pending approvals & vendor updates...",
                    "Formatting your reminder summary...",
                ],
            )
        if intent == "generate_report":
            low = (query or "").lower()
            if any(w in low for w in ("bid", "vendor", "comparison", "leveling")):
                return (
                    "steps",
                    [
                        "Analyzing bid report request & leveling vendor quotes...",
                        "Calculating INR caps & exclusions...",
                        "Preparing downloadable bid comparison report...",
                    ],
                )
            return (
                "steps",
                [
                    "Analyzing report request & compiling project metrics...",
                    "Drafting executive report summary...",
                    "Preparing downloadable report card...",
                ],
            )
        if intent == "delay_analysis":
            return (
                "steps",
                [
                    "Checking delivery schedules & critical path...",
                    "Analyzing delayed items & impact on finish...",
                    "Preparing grounded summary...",
                ],
            )
        if intent in ("vendor_decision", "vendor_followup_email", "vendor_info"):
            return (
                "steps",
                [
                    "Checking vendor directory & quotes...",
                    "Comparing pricing & delivery lead times...",
                    "Preparing vendor recommendations...",
                ],
            )
        if intent == "cost_budget":
            return (
                "steps",
                [
                    "Reviewing approved budget & purchase orders...",
                    "Calculating committed spend & variance...",
                    "Summarizing financial figures...",
                ],
            )
        if intent == "document_memory_question":
            return (
                "steps",
                [
                    "Searching uploaded documents...",
                    "Checking saved vendor contacts...",
                    "Preparing grounded answer...",
                ],
            )
        if intent in ("materials_status", "floor_product_question"):
            return (
                "steps",
                [
                    "Searching 30 materials & 7 building floors...",
                    "Verifying site stock & order status...",
                    "Preparing verified summary...",
                ],
            )
        return (
            "steps",
            [
                "Analyzing your request...",
                "Searching Project Alpha records...",
                "Preparing verified response...",
            ],
        )

    @router.post("/chat/query/stream")
    @router.post("/api/chat/query/stream")
    async def chat_query_stream(
        req: ChatQueryRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> StreamingResponse:
        """Analyze the query first, stream contextual visual progress events via SSE, then return the final response."""
        uid = _resolve_user_id(authorization, x_user_id, req.user_id)
        req.user_id = uid
        svc = _chat_service()
        sid = req.session_id or svc.default_session_id

        async def _sse():
            def _fmt(event_name: str, payload: dict[str, Any]) -> str:
                return f"event: {event_name}\ndata: {json.dumps(payload, default=str)}\n\n"

            yield _fmt("progress", {"mode": "typing", "label": "Analyzing your query...", "intent": None})

            loop = asyncio.get_running_loop()
            ev_queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()

            def _emit(ev_name: str, payload: dict[str, Any]) -> None:
                loop.call_soon_threadsafe(ev_queue.put_nowait, (ev_name, payload))

            from src.chat.memory_manager import load_conversation_context, resolve_follow_up_context
            from src.chat.stream_context import set_stream_emitter

            def _run_pipeline() -> dict[str, Any]:
                set_stream_emitter(_emit)
                try:
                    mem, msgs = load_conversation_context(
                        svc.store,
                        conversation_id=req.conversation_id,
                        user_id=uid,
                        session_id=sid,
                    )
                    known_vendors = list(svc._load_vendor_contacts(sid).values())
                    known_materials = list(svc._load_materials_raw().values())
                    resolved_ctx = resolve_follow_up_context(
                        req.query,
                        mem,
                        msgs,
                        known_vendors=known_vendors,
                        known_materials=known_materials,
                    )
                    cls = classify_intent(
                        req.query,
                        llm_client=svc.llm,
                        use_llm=req.use_llm,
                        job_id=sid,
                        conversation_context=resolved_ctx.prompt_context_summary,
                        resolved_context=resolved_ctx,
                    )
                    intent_name = cls.intent if cls else "general_project_question"
                    mode, steps = _describe_query_progress(intent_name, req.query)
                    _emit("progress", {"mode": mode, "label": steps[0], "intent": intent_name})
                    return svc.handle_query(req, precomputed_intent=cls).model_dump()
                finally:
                    set_stream_emitter(None)

            task = asyncio.create_task(asyncio.to_thread(_run_pipeline))
            try:
                last_ping = asyncio.get_running_loop().time()
                while not task.done():
                    try:
                        ev_name, payload = await asyncio.wait_for(ev_queue.get(), timeout=0.35)
                        yield _fmt(ev_name, payload)
                        last_ping = asyncio.get_running_loop().time()
                    except asyncio.TimeoutError:
                        now_t = asyncio.get_running_loop().time()
                        if (now_t - last_ping) >= 3.5:
                            yield ": keepalive\n\n"
                            last_ping = now_t
                        continue
                while not ev_queue.empty():
                    ev_name, payload = ev_queue.get_nowait()
                    yield _fmt(ev_name, payload)
                result = await task
                yield _fmt("result", {"response": result})
            except PermissionError as exc:
                yield _fmt("error", {"detail": str(exc)})
            except Exception as exc:
                yield _fmt("error", {"detail": str(exc)})

        return StreamingResponse(_sse(), media_type="text/event-stream")

    @router.post("/chat/approvals/decide")
    @router.post("/api/chat/approvals/decide")
    def chat_decide_approvals(
        req: BatchApprovalRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_user_id(authorization, x_user_id, req.user_id)
        req.user_id = uid
        if req.conversation_id:
            conv = runtime.orchestrator.store.get_conversation(req.conversation_id, user_id=uid)
            if conv is None and runtime.orchestrator.store.get_conversation(req.conversation_id) is not None:
                raise HTTPException(status_code=403, detail="Unauthorized for this conversation's approvals.")
        try:
            with runtime._lock:
                return _chat_service().decide_approvals(req).model_dump()
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    @router.post("/api/chat/pending/{event_id}/ack")
    def acknowledge_pending_reply(
        event_id: str, session_id: str = Query(default="CHAT-ALPHA-MAIN")
    ) -> dict[str, Any]:
        remaining = _chat_service().acknowledge_pending_reply(event_id, session_id=session_id)
        return {"acknowledged": event_id, "remaining_pending_count": remaining}

    @router.get("/api/chat/briefing")
    def get_returning_user_briefing(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> dict[str, Any]:
        """Returning-user proactive reminder summarizing arrived quotes, price hikes, waiting vendors & approvals."""
        store = runtime.orchestrator.store
        briefing = build_briefing_reminders(store, cfg.data_dir, session_id)
        quotes = store.list_vendor_quotations(job_id=session_id, active_only=True)
        payments = store.list_payment_approvals(job_id=session_id)
        cost_meter = store.get_cost_meter_summary(session_id, usd_inr_rate=cfg.usd_inr_rate)

        return {
            "session_id": session_id,
            "has_updates": bool(
                briefing["reminders"] or briefing["pending_approvals"] or briefing["alerts"]
            ),
            "reminders": briefing["reminders"],
            "barriers": briefing["barriers"],
            "quotations_count": len(quotes),
            "pending_approvals_count": len(briefing["pending_approvals"]),
            "budget_alerts_count": len(briefing["alerts"]),
            "waiting_replies_count": len(briefing["waiting"]),
            "payment_approvals_count": len(payments),
            "cost_meter": cost_meter,
        }

    @router.get("/api/chat/budget-alerts")
    def list_budget_alerts(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> dict[str, Any]:
        return _chat_service().get_budget_alerts(session_id=session_id)

    @router.post("/api/chat/budget-alerts/{alert_id}/ack")
    def acknowledge_budget_alert(
        alert_id: str, session_id: str = Query(default="CHAT-ALPHA-MAIN")
    ) -> dict[str, Any]:
        remaining = _chat_service().acknowledge_budget_alert(alert_id, session_id=session_id)
        return {"acknowledged": alert_id, "remaining_pending_count": remaining}

    @router.post("/api/chat/documents/upload")
    async def upload_chat_document(
        file: UploadFile = File(...),
        session_id: str = Form("CHAT-ALPHA-MAIN"),
        conversation_id: Optional[str] = Form(None),
        use_llm: bool = Form(True),
    ) -> dict[str, Any]:
        try:
            content_bytes = await file.read()
            with runtime._lock:
                return _chat_service().upload_document_to_memory(
                    filename=file.filename or "document.pdf",
                    content_bytes=content_bytes,
                    session_id=session_id,
                    conversation_id=conversation_id or None,
                    use_llm=use_llm,
                )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=str(exc))

    @router.get("/api/chat/documents")
    def list_memorized_documents(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> dict[str, Any]:
        res = _doc_memory_service().list_memory(session_id)
        return {
            "session_id": res["session_id"],
            "documents_count": res["documents_count"],
            "contacts_count": res["contacts_count"],
            "documents": [d.model_dump() for d in res["documents"]],
            "vendor_contacts": [c.model_dump() for c in res["vendor_contacts"]],
        }

    @router.delete("/api/chat/documents/{doc_id}")
    def delete_memorized_document(
        doc_id: str, session_id: str = Query(default="CHAT-ALPHA-MAIN")
    ) -> dict[str, Any]:
        if not runtime.orchestrator.store.delete_uploaded_document(doc_id):
            raise HTTPException(status_code=404, detail="Uploaded document not found")
        res = _doc_memory_service().list_memory(session_id)
        return {
            "deleted": True,
            "doc_id": doc_id,
            "documents_count": res["documents_count"],
            "contacts_count": res["contacts_count"],
        }

    @router.get("/api/chat/activity")
    def get_chat_activity(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> dict[str, Any]:
        logs = runtime.orchestrator.store.get_action_logs(session_id)
        tel = runtime.orchestrator.store.get_run_telemetry(session_id)
        return {
            "session_id": session_id,
            "currency": "INR",
            "action_logs": logs,
            "telemetry": {
                "total_llm_calls": tel.total_llm_calls,
                "total_cost_inr": usd_to_inr(tel.total_cost_usd, cfg.usd_inr_rate),
                "fx_rate_inr": cfg.usd_inr_rate,
                "total_latency_ms": tel.total_latency_ms,
                "models_used": tel.models_used,
            },
        }

    @router.get("/api/chat/audit-log")
    def get_audit_log(
        session_id: str = Query(default="CHAT-ALPHA-MAIN"),
        scope: str = Query(default="all"),
        limit: int = Query(default=300, ge=1, le=2000),
    ) -> dict[str, Any]:
        sync_audit_markdown_document(
            store=runtime.orchestrator.store,
            checkpoint_db_path=cfg.checkpoint_db_path,
            jsonl_path=runtime.orchestrator.logger.jsonl_path,
            audit_doc_path=runtime.orchestrator.logger.audit_doc_path,
            usd_inr_rate=cfg.usd_inr_rate,
        )
        return build_audit_log_payload(
            store=runtime.orchestrator.store,
            checkpoint_db_path=cfg.checkpoint_db_path,
            jsonl_path=runtime.orchestrator.logger.jsonl_path,
            audit_doc_path=runtime.orchestrator.logger.audit_doc_path,
            session_id=session_id,
            scope=scope,
            limit=limit,
            usd_inr_rate=cfg.usd_inr_rate,
        )

    @router.get("/api/chat/audit-log/download")
    def download_audit_log(
        format: str = Query(default="md"),
        session_id: str = Query(default="CHAT-ALPHA-MAIN"),
        scope: str = Query(default="all"),
        limit: int = Query(default=2000, ge=1, le=5000),
    ) -> Response:
        fmt = format.strip().lower()
        if fmt not in ("md", "json", "csv"):
            raise HTTPException(status_code=400, detail="Unsupported audit format; use md, csv, or json")
        sync_audit_markdown_document(
            store=runtime.orchestrator.store,
            checkpoint_db_path=cfg.checkpoint_db_path,
            jsonl_path=runtime.orchestrator.logger.jsonl_path,
            audit_doc_path=runtime.orchestrator.logger.audit_doc_path,
            usd_inr_rate=cfg.usd_inr_rate,
        )
        if fmt == "md":
            md = render_audit_markdown(
                store=runtime.orchestrator.store,
                checkpoint_db_path=cfg.checkpoint_db_path,
                jsonl_path=runtime.orchestrator.logger.jsonl_path,
                audit_doc_path=runtime.orchestrator.logger.audit_doc_path,
                session_id=session_id,
                scope=scope,
                limit=limit,
                usd_inr_rate=cfg.usd_inr_rate,
            )
            return Response(
                content=md.encode("utf-8"),
                media_type="text/markdown; charset=utf-8",
                headers={"Content-Disposition": 'attachment; filename="Amber-Audit-Log.md"'},
            )
        payload = build_audit_log_payload(
            store=runtime.orchestrator.store,
            checkpoint_db_path=cfg.checkpoint_db_path,
            jsonl_path=runtime.orchestrator.logger.jsonl_path,
            audit_doc_path=runtime.orchestrator.logger.audit_doc_path,
            session_id=session_id,
            scope=scope,
            limit=limit,
            usd_inr_rate=cfg.usd_inr_rate,
        )
        if fmt == "csv":
            csv_txt = render_audit_csv(payload)
            return Response(
                content=csv_txt.encode("utf-8-sig"),
                media_type="text/csv; charset=utf-8",
                headers={"Content-Disposition": 'attachment; filename="Amber-Audit-Log.csv"'},
            )
        return Response(
            content=json.dumps(payload, indent=2, default=str).encode("utf-8"),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="Amber-Audit-Log.json"'},
        )

    @router.post("/api/chat/dev/simulate")
    def chat_dev_simulate(
        req: SimulationEventRequest,
        session_id: str = Query(default="CHAT-ALPHA-MAIN"),
    ) -> dict[str, Any]:
        with runtime._lock:
            if req.kind == "force_restart":
                runtime.cold_restart()
            res = _chat_service().simulate_dev_event(kind=req.kind, session_id=session_id)
            if res.recovery_notice:
                res.recovery_notice.boot_id = runtime.boot_id
            return res.model_dump()

    @router.get("/api/chat/recovery")
    def chat_recovery_status(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> dict[str, Any]:
        with runtime._lock:
            notice = _chat_service().recover_session(session_id)
            notice.boot_id = runtime.boot_id
            return notice.model_dump()

    @router.get("/api/conversations")
    def list_conversations(
        session_id: Optional[str] = Query(default=None),
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> list[dict[str, Any]]:
        uid = _resolve_user_id(authorization, x_user_id)
        return runtime.orchestrator.store.list_conversations(session_id=session_id, user_id=uid)

    @router.post("/api/conversations")
    def create_conversation(
        req: CreateConversationRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_user_id(authorization, x_user_id, req.user_id)
        cid = (req.conversation_id or "").strip() or f"CONV-{uuid.uuid4().hex[:10].upper()}"
        existing_other = runtime.orchestrator.store.get_conversation(cid)
        if existing_other is not None and (existing_other.get("user_id") or "guest") != uid:
            raise HTTPException(status_code=403, detail="Unauthorized for this conversation.")
        return runtime.orchestrator.store.create_conversation(
            cid, session_id=req.session_id, title=req.title, user_id=uid
        )

    @router.get("/api/conversations/batch")
    def get_conversations_batch(
        ids: str = Query(default=""),
        include_memory: bool = Query(default=False),
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_user_id(authorization, x_user_id)
        id_list = [part.strip() for part in (ids or "").split(",") if part.strip()][:10]
        items = runtime.orchestrator.store.get_conversations_batch(
            id_list, user_id=uid, include_memory=include_memory
        )
        return {"conversations": items}

    @router.get("/api/conversations/{conversation_id}")
    def get_conversation_detail(
        conversation_id: str,
        include_memory: bool = Query(default=True),
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_user_id(authorization, x_user_id)
        bundle, other_owner = runtime.orchestrator.store.get_conversation_bundle(
            conversation_id, user_id=uid, include_memory=include_memory
        )
        if not bundle:
            if other_owner:
                raise HTTPException(status_code=403, detail="Unauthorized for this conversation.")
            raise HTTPException(status_code=404, detail="Conversation not found")
        return bundle

    @router.get("/api/conversations/{conversation_id}/memory")
    def get_conversation_memory_state(
        conversation_id: str,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_user_id(authorization, x_user_id)
        conv = runtime.orchestrator.store.get_conversation(conversation_id, user_id=uid)
        if not conv:
            if runtime.orchestrator.store.get_conversation(conversation_id) is not None:
                raise HTTPException(status_code=403, detail="Unauthorized for this conversation.")
            raise HTTPException(status_code=404, detail="Conversation not found")
        mem = runtime.orchestrator.store.get_conversation_memory(conversation_id, user_id=uid) or {}
        return {"conversation_id": conversation_id, "user_id": uid, "memory": mem}

    @router.patch("/api/conversations/{conversation_id}")
    def rename_conversation(
        conversation_id: str,
        req: RenameConversationRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_user_id(authorization, x_user_id)
        updated = runtime.orchestrator.store.rename_conversation(conversation_id, req.title, user_id=uid)
        if not updated:
            if runtime.orchestrator.store.get_conversation(conversation_id) is not None:
                raise HTTPException(status_code=403, detail="Unauthorized for this conversation.")
            raise HTTPException(status_code=404, detail="Conversation not found")
        return updated

    @router.delete("/api/conversations/{conversation_id}")
    def delete_conversation(
        conversation_id: str,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_user_id(authorization, x_user_id)
        if not runtime.orchestrator.store.delete_conversation(conversation_id, user_id=uid):
            if runtime.orchestrator.store.get_conversation(conversation_id) is not None:
                raise HTTPException(status_code=403, detail="Unauthorized for this conversation.")
            raise HTTPException(status_code=404, detail="Conversation not found")
        return {"deleted": True, "conversation_id": conversation_id}

    @router.get("/project/summary")
    @router.get("/api/project/summary")
    def get_project_summary(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> dict[str, Any]:
        return _project_service().get_summary(session_id).model_dump()

    @router.get("/project/floors")
    @router.get("/api/project/floors")
    def list_project_floors(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> list[dict[str, Any]]:
        return [f.model_dump() for f in _project_service().list_floors(session_id)]

    @router.get("/floors/{floor_id}")
    @router.get("/api/floors/{floor_id}")
    def get_floor_detail(floor_id: str, session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> dict[str, Any]:
        res = _project_service().get_floor_detail(floor_id, session_id)
        if not res:
            raise HTTPException(status_code=404, detail=f"Floor {floor_id} not found")
        return res.model_dump()

    @router.get("/project/products")
    @router.get("/api/project/products")
    def list_project_products(session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> list[dict[str, Any]]:
        return [p.model_dump() for p in _project_service().list_products(session_id)]

    @router.get("/products/{code}")
    @router.get("/api/products/{code}")
    def get_product_detail(code: str, session_id: str = Query(default="CHAT-ALPHA-MAIN")) -> dict[str, Any]:
        res = _project_service().get_product_detail(code, session_id)
        if not res:
            raise HTTPException(status_code=404, detail=f"Product {code} not found")
        return res.model_dump()

    return router
