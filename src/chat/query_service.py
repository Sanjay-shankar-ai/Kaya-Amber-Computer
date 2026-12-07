"""Query-Driven Chat Service for Amber Computer.

Enforces strict query-driven, pending-only proactive behavior while delegating domain
intent execution cleanly to cohesive handler mixins under `src/chat/handlers/`.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from src.chat.budget_monitor import detect_and_record_budget_event, format_budget_reminder_summary
from src.chat.document_memory import DocumentMemoryService
from src.chat.floor_progress import parse_floor_progress_update
from src.chat.intent_router import classify_intent, normalize_user_query
from src.chat.memory_manager import load_conversation_context, resolve_follow_up_context
from src.llm.client import BaseLLMClient
from src.project.service import confidence_word
from src.reports.metrics_engine import build_executive_report_skeleton
from src.schemas.chat import ChatQueryRequest, ChatQueryResponse
from src.schemas.common import ConfidenceAssessment
from src.storage.action_logger import ActionLogger
from src.storage.audit_log import is_audit_log_question
from src.storage.db import StateStore
from src.storage.idempotency import IdempotencyGuard

from src.chat.handlers.approval_sim_handlers import ApprovalSimHandlersMixin
from src.chat.handlers.procurement_handlers import ProcurementHandlersMixin
from src.chat.handlers.project_handlers import ProjectHandlersMixin
from src.chat.handlers.report_memory_handlers import ReportMemoryHandlersMixin
from src.chat.handlers.session_memory_handlers import SessionMemoryHandlersMixin


class QueryDrivenChatService(
    SessionMemoryHandlersMixin,
    ProjectHandlersMixin,
    ProcurementHandlersMixin,
    ReportMemoryHandlersMixin,
    ApprovalSimHandlersMixin,
):
    """Backend service backing the chat-only, query-driven Amber Computer interface."""

    def __init__(
        self,
        *,
        data_dir: Path,
        store: StateStore,
        action_logger: ActionLogger,
        llm_client: Optional[BaseLLMClient] = None,
        confidence_threshold: float = 0.75,
        default_session_id: str = "CHAT-ALPHA-MAIN",
        usd_inr_rate: float = 84.0,
        orchestrator: Optional[Any] = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.store = store
        self.logger = action_logger
        self.llm = llm_client
        self.confidence_threshold = confidence_threshold
        self.default_session_id = default_session_id
        self.usd_inr_rate = float(usd_inr_rate)
        self.orchestrator = orchestrator
        self.guard = IdempotencyGuard(store, action_logger)
        self.doc_memory = DocumentMemoryService(
            data_dir=self.data_dir,
            store=self.store,
            action_logger=self.logger,
            llm_client=self.llm,
        )
        self._job_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    _BUDGET_EVENT_HINT_RE = re.compile(
        r"\b(budget|increase|increased|raise|raised|revised|higher|overrun|alert|reminder|remind|away|quote|quoted|sent|inr|rs|lakh|crore)\b|₹",
        re.IGNORECASE,
    )

    def handle_query(
        self,
        req: ChatQueryRequest,
        *,
        precomputed_intent: Optional[Any] = None,
    ) -> ChatQueryResponse:
        sid = req.session_id or self.default_session_id
        job = self._ensure_session_job(sid)
        sim_day = int(job["current_sim_day"])
        as_of_date = str(job["as_of_date"])
        query_id = f"Q-{uuid.uuid4().hex[:8].upper()}"

        # Load persisted conversation memory & resolve pronouns/entities/constraints (enforces user isolation)
        known_vendors = list(self._load_vendor_contacts(sid).values())
        known_materials = list(self._load_materials_raw().values())
        conv_memory, recent_msgs = load_conversation_context(
            self.store,
            conversation_id=req.conversation_id,
            user_id=req.user_id,
            session_id=sid,
            as_of_date=as_of_date,
        )
        resolved_ctx = resolve_follow_up_context(
            req.query,
            conv_memory,
            recent_msgs,
            as_of_date=as_of_date,
            known_vendors=known_vendors,
            known_materials=known_materials,
        )

        def _finish(r: ChatQueryResponse) -> ChatQueryResponse:
            return self._persist_turn(req, r, resolved_ctx=resolved_ctx)

        # 0. Only inspect vendor budget monitor if the normalized message mentions budget/pricing/alert terms
        norm_q = normalize_user_query(req.query)
        budget_ev = None
        if self._BUDGET_EVENT_HINT_RE.search(norm_q or req.query or ""):
            budget_ev = detect_and_record_budget_event(
                store=self.store,
                session_id=sid,
                text=req.query,
                known_vendors=known_vendors,
                source_channel="chat",
                source_ref=query_id,
            )
        if budget_ev is not None:
            st = budget_ev.get("status")
            summary_txt = format_budget_reminder_summary(budget_ev)
            q_log_id = self.logger.log(
                job_id=sid,
                simulated_day=sim_day,
                actor="budget_monitor",
                action_type="record_budget_event",
                status="EXECUTED",
                request={"query_id": query_id, "query": req.query},
                response={"alert_id": budget_ev.get("alert_id"), "status": st},
            )
            if st == "PENDING_REMINDER":
                ans = (
                    f"Saved **budget increase alert** to memory — whenever you return after being away, "
                    f"I will automatically remind you until you acknowledge it.\n\n"
                    f"- {summary_txt}"
                )
            else:
                ans = (
                    f"Saved the **sent budget** to memory so I can monitor if the vendor raises it later:\n\n"
                    f"- {summary_txt}"
                )
            resp = ChatQueryResponse(
                currency="INR",
                query_id=query_id,
                session_id=sid,
                conversation_id=req.conversation_id,
                intent="cost_budget",
                intent_confidence=0.96,
                scope_note="Memorized in SQLite (`vendor_budget_alerts`) — Amber will remind you automatically on return if revised upward.",
                answer_text=ans,
                pending_count=self.get_pending(sid).count,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=0.95,
                    rationale="Persisted vendor budget / increase alert to SQLite memory.",
                    missing_data=[],
                    requires_human_handoff=(st == "PENDING_REMINDER"),
                ),
                confidence_label="High confidence",
                log_id=q_log_id,
            )
            return _finish(resp)

        q_low = (norm_q or req.query).lower()
        if (
            not any(k in q_low for k in ("compare", "cheaper", "alternate", "draft", "report", "pdf", "docx", "quotation", "wait till", "resume work"))
            and any(
                k in q_low
                for k in (
                    "remind",
                    "reminder",
                    "reminders",
                    "remainder",
                    "remainders",
                    "missed while",
                    "while i was away",
                    "while you were away",
                    "what did i miss",
                    "waiting for me",
                    "pending items",
                    "budget increase",
                    "budget alerts",
                    "increased budget",
                )
            )
        ):
            resp = self._handle_fetch_reminders(
                query_id=query_id,
                session_id=sid,
                sim_day=sim_day,
                req=req,
            )
            if resp is not None:
                return _finish(resp)

        # 0b. Natural-language floor progress updates ("3rd floor completed till 60% update it", "3rd floor is completed fully")
        floor_cmd = parse_floor_progress_update(norm_q or req.query)
        if floor_cmd is not None:
            resp = self._handle_floor_progress_update(
                query_id=query_id,
                session_id=sid,
                sim_day=sim_day,
                query=norm_q or req.query,
                cmd=floor_cmd,
            )
            return _finish(resp)

        # 0c. Audit log & persistence storage inspection ("need audit log", "which db", "stored in a document")
        if is_audit_log_question(norm_q or req.query):
            resp = self._handle_audit_log_question(
                query_id=query_id,
                session_id=sid,
                sim_day=sim_day,
                query=norm_q or req.query,
            )
            return _finish(resp)

        # 1. Classify intent via context-aware structured router (reuse precomputed result when streamed)
        cls = precomputed_intent or classify_intent(
            req.query,
            llm_client=self.llm,
            use_llm=req.use_llm,
            job_id=sid,
            conversation_context=resolved_ctx.prompt_context_summary,
            resolved_context=resolved_ctx,
        )

        # Log query classification
        q_log_id = self.logger.log(
            job_id=sid,
            simulated_day=sim_day,
            actor="chat_intent_router",
            action_type="chat_query",
            status="EXECUTED",
            request={"query_id": query_id, "query": req.query, "conversation_id": req.conversation_id},
            response={
                "intent": cls.intent,
                "confidence": cls.confidence,
                "target": cls.target_entity,
                "product_filter": cls.product_filter,
            },
        )

        # 1b. Ambiguous prompt -> ask ONE short clarifying question
        if cls.needs_clarification and cls.clarifying_question:
            resp = ChatQueryResponse(
                query_id=query_id,
                session_id=sid,
                conversation_id=req.conversation_id,
                intent=cls.intent,
                intent_confidence=cls.confidence,
                answer_text=cls.clarifying_question,
                needs_clarification=True,
                clarifying_question=cls.clarifying_question,
                pending_count=self.get_pending(sid).count,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=cls.confidence,
                    rationale="Asked one short clarifying question before looking up a specific record.",
                    missing_data=[],
                    requires_human_handoff=False,
                ),
                confidence_label=confidence_word(cls.confidence),
                log_id=q_log_id,
            )
            return _finish(resp)

        # 1c. Conversational greetings / chit-chat / capability questions -> fast natural LLM reply (no Project Alpha dump)
        if cls.intent == "conversational":
            resp = self._handle_conversational(
                query_id=query_id,
                session_id=sid,
                req=req,
                cls_confidence=cls.confidence,
                q_log_id=q_log_id,
            )
            return _finish(resp)

        # 1d. Reminders & waiting items understood by LLM or heuristic (handles any typo / broken grammar)
        if cls.intent == "reminders":
            resp = self._handle_fetch_reminders(
                query_id=query_id,
                session_id=sid,
                sim_day=sim_day,
                req=req,
            )
            if resp is not None:
                return _finish(resp)

        # 1e. Contextual send confirmation ("Send it.") scoped strictly to this conversation & user
        if resolved_ctx.wants_send_pending:
            resp = self._handle_send_pending_confirmation(
                query_id=query_id,
                session_id=sid,
                req=req,
                resolved_ctx=resolved_ctx,
                q_log_id=q_log_id,
            )
            return _finish(resp)

        effective_q = cls.normalized_query or norm_q or req.query

        # 2. Out-of-scope check BEFORE LangGraph orchestrator — FIRST check uploaded document/contact memory!
        if cls.intent == "out_of_scope":
            mem_hit = self.doc_memory.search_memory(effective_q, sid)
            if mem_hit.get("has_memory") and (
                mem_hit.get("matched_docs") or mem_hit.get("matched_contacts")
            ):
                resp = self._handle_document_memory(
                    query_id=query_id,
                    session_id=sid,
                    query=effective_q,
                    cls_confidence=0.90,
                    mem_hit=mem_hit,
                    use_llm=req.use_llm,
                    q_log_id=q_log_id,
                )
                return _finish(resp)

            pending_cnt = self.get_pending(sid).count
            resp = ChatQueryResponse(
                query_id=query_id,
                session_id=sid,
                conversation_id=req.conversation_id,
                intent="out_of_scope",
                intent_confidence=cls.confidence,
                answer_text=(
                    "I can't answer that from the project data. I can help with building floors, products and materials, "
                    "current delays, vendor contacts, budget, uploaded documents, or generating today's report."
                ),
                pending_count=pending_cnt,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=cls.confidence,
                    rationale="Query falls outside verified Project Alpha records and uploaded documents; no details invented.",
                    missing_data=["Requested topic is not present in the Project Alpha dataset or uploaded documents."],
                    requires_human_handoff=False,
                ),
                confidence_label=confidence_word(cls.confidence),
                log_id=q_log_id,
            )
            return _finish(resp)

        # 3b. Uploaded Document & Saved Vendor Contact Memory Question
        if cls.intent == "document_memory_question":
            mem_hit = self.doc_memory.search_memory(effective_q, sid)
            resp = self._handle_document_memory(
                query_id=query_id,
                session_id=sid,
                query=effective_q,
                cls_confidence=cls.confidence,
                mem_hit=mem_hit,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
            )
            return _finish(resp)

        # 3a. Intelligent Daily Project Progress Reporting & Report Follow-ups (strict calendar-day BI + ReportLab PDF)
        if cls.intent == "generate_report" and cls.report_period == "daily_yesterday":
            from src.reports.daily_chat_handler import execute_daily_report_turn

            resp = execute_daily_report_turn(
                self,
                query_id=query_id,
                session_id=sid,
                conversation_id=req.conversation_id,
                user_id=(req.user_id or "guest").strip() or "guest",
                query=effective_q,
                cls_confidence=cls.confidence,
                as_of_date=as_of_date,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
                resolved_ctx=resolved_ctx,
            )
            return _finish(resp)

        # 0d. Unified 1.1+1.2+1.3 LangGraph Orchestrator Bridge (ONLY for real Project Alpha analysis / tasks)
        from src.chat.orchestrator_bridge import execute_unified_chat_job, should_use_unified_orchestrator

        if self.orchestrator is not None and should_use_unified_orchestrator(effective_q, cls, use_llm=req.use_llm):
            resp = execute_unified_chat_job(
                self,
                query_id=query_id,
                session_id=sid,
                req=req,
                cls=cls,
                q_log_id=q_log_id,
                resolved_ctx=resolved_ctx,
            )
            return _finish(resp)

        # Build deterministic project metrics snapshot from workspace files (zero LLM math)
        snap = self._build_session_snapshot(sid, job)
        exec_data = build_executive_report_skeleton(
            data_dir=self.data_dir,
            job_snapshot=snap,
            confidence_threshold=self.confidence_threshold,
            usd_inr_rate=self.usd_inr_rate,
        )

        # 3. Report ONLY on explicit `generate_report` intent
        if cls.intent == "generate_report":
            resp = self._handle_generate_report(
                query_id=query_id,
                session_id=sid,
                job=job,
                snap=snap,
                query=req.query,
                exec_data=exec_data,
                cls_confidence=cls.confidence,
                report_period=cls.report_period,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
            )
            return _finish(resp)

        # 4. Specific Floor or Product Question
        if cls.intent == "floor_product_question":
            resp = self._handle_floor_product_question(
                query_id=query_id,
                session_id=sid,
                query=effective_q,
                target_entity=cls.target_entity,
                cls_confidence=cls.confidence,
                as_of_date=as_of_date,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
            )
            return _finish(resp)

        # 5a. Product Inventory Slice (available on site, installed, in transit, ordered, yet to buy, or all 20 products)
        if cls.intent == "materials_status" and cls.product_filter in (
            "available_on_site",
            "installed",
            "in_transit",
            "ordered",
            "yet_to_buy",
            "all",
        ):
            resp = self._handle_product_inventory(
                query_id=query_id,
                session_id=sid,
                query=effective_q,
                product_filter=cls.product_filter,
                cls_confidence=cls.confidence,
                as_of_date=as_of_date,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
            )
            return _finish(resp)

        # 5s. Intelligent Product Sourcing, Unit-Normalized Spec Matching & Multi-Criteria Vendor Ranking
        if cls.intent == "product_sourcing":
            from src.sourcing.chat_handler import execute_product_sourcing_turn
            from src.sourcing.decision_engine import enrich_requirement_from_catalog, format_sourcing_markdown
            from src.sourcing.requirement_parser import PurchaseRequirement
            from src.storage.ecosystem_store import EcosystemStore

            if resolved_ctx is not None and resolved_ctx.memory.active_sourcing_req is None and resolved_ctx.resolved_material_id:
                rmid = str(resolved_ctx.resolved_material_id).upper()
                try:
                    eco_s = EcosystemStore(self.store, self.data_dir)
                    eco_mats = {str(m["material_id"]).upper(): m for m in eco_s.list_materials() if m.get("material_id")}
                    bom_rec = next((m for m in known_materials if str(m.get("material_id") or "").upper() == rmid), None)
                    seed_req = PurchaseRequirement(
                        material_id=rmid,
                        product_name=str((bom_rec or {}).get("item") or rmid),
                        quantity=int((bom_rec or {}).get("qty_needed") or 0) or None,
                        unit=str((bom_rec or {}).get("unit") or "unit"),
                        max_budget_inr=resolved_ctx.budget_limit_inr or (int(bom_rec["total_cost_inr"]) if bom_rec and bom_rec.get("total_cost_inr") else None),
                        budget_excludes_tax=bool(bom_rec),
                        required_delivery_date=resolved_ctx.target_delivery_date or (str(bom_rec["required_on_site_date"]) if bom_rec and bom_rec.get("required_on_site_date") else None),
                    )
                    enriched = enrich_requirement_from_catalog(seed_req, eco_mats)
                    resolved_ctx.memory.active_sourcing_req = enriched.model_dump()
                except Exception:
                    pass

            resp = execute_product_sourcing_turn(
                self,
                query_id=query_id,
                session_id=sid,
                conversation_id=req.conversation_id,
                user_id=(req.user_id or "guest").strip() or "guest",
                query=effective_q,
                cls_confidence=cls.confidence,
                as_of_date=as_of_date,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
                resolved_ctx=resolved_ctx,
            )
            if re.search(r"\b(read[- ]?only|do\s+not\s+(?:create|send|issue))\b", effective_q.lower()):
                resp.email_drafts = []
            sr = getattr(resp, "sourcing_result", None)
            if isinstance(sr, dict):
                if (
                    "feasible_candidates" not in sr
                    and not resp.needs_clarification
                    and isinstance(sr.get("requirement"), dict)
                ):
                    from src.sourcing.decision_engine import evaluate_sourcing_request

                    try:
                        full_eval = evaluate_sourcing_request(
                            EcosystemStore(self.store, self.data_dir),
                            PurchaseRequirement.model_validate(sr["requirement"]),
                            as_of_date=str(sr.get("as_of_date") or as_of_date),
                        )
                        sr["feasible_candidates"] = full_eval.get("feasible_candidates") or []
                        sr["unverified_candidates"] = full_eval.get("unverified_candidates") or []
                        sr["excluded_candidates"] = full_eval.get("excluded_candidates") or []
                        sr["unverified_count"] = full_eval.get("unverified_count", 0)
                        sr["excluded_count"] = full_eval.get("excluded_count", len(sr["excluded_candidates"]))
                        sr["outcome_status"] = full_eval.get("outcome_status")
                        sr["feasible_count"] = full_eval.get("feasible_count", sr.get("feasible_count", 0))
                    except Exception:
                        pass
                tot_eval = int(sr.get("total_catalog_skus_evaluated") or 0)
                if tot_eval == 0 and not resp.needs_clarification:
                    resp.answer_text = format_sourcing_markdown(sr)
                    resp.needs_human_review = True
                    resp.confidence = ConfidenceAssessment(
                        score=0.65,
                        rationale="Zero matching catalog SKUs evaluated; returned transparent outcome without claiming vendor rejection.",
                        missing_data=["Matching catalog SKUs or material identification required."],
                        requires_human_handoff=True,
                    )
                    resp.confidence_label = confidence_word(0.65)
                elif tot_eval > 0 and (
                    sr.get("unverified_count", 0) > 0
                    or (sr.get("requirement") or {}).get("budget_excludes_tax")
                ) and not re.search(r"\b(second|2nd|option\s*2|cheaper|lower\s+cost|draft|email|rfq)\b", effective_q.lower()):
                    resp.answer_text = format_sourcing_markdown(sr)
            return _finish(resp)

        # 5b. Autonomous Vendor Comparison, Cost/Delay Decision & Human-Gated Approval Draft
        if cls.intent == "vendor_decision":
            resp = self._handle_vendor_decision(
                query_id=query_id,
                session_id=sid,
                query=effective_q,
                target_entity=cls.target_entity,
                cls_confidence=cls.confidence,
                exec_data=exec_data,
                as_of_date=as_of_date,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
                resolved_ctx=resolved_ctx,
            )
            return _finish(resp)

        # 5c. Materials Yet to Arrive / Delay Analysis / Vendor Follow-up Email
        if cls.intent in ("materials_status", "delay_analysis", "vendor_followup_email"):
            resp = self._handle_materials_and_delays(
                query_id=query_id,
                session_id=sid,
                query=effective_q,
                intent=cls.intent,
                target_entity=cls.target_entity,
                cls_confidence=cls.confidence,
                exec_data=exec_data,
                as_of_date=as_of_date,
                sim_day=sim_day,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
                resolved_ctx=resolved_ctx,
            )
            return _finish(resp)

        # 6. Vendor Info
        if cls.intent == "vendor_info":
            resp = self._handle_vendor_info(
                query_id=query_id,
                session_id=sid,
                query=effective_q,
                target_entity=cls.target_entity,
                cls_confidence=cls.confidence,
                exec_data=exec_data,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
                resolved_ctx=resolved_ctx,
            )
            return _finish(resp)

        # 7. Cost & Budget
        if cls.intent == "cost_budget":
            resp = self._handle_cost_budget(
                query_id=query_id,
                session_id=sid,
                query=effective_q,
                cls_confidence=cls.confidence,
                exec_data=exec_data,
                use_llm=req.use_llm,
                q_log_id=q_log_id,
                resolved_ctx=resolved_ctx,
            )
            return _finish(resp)

        # 8. General Project Question — prefer Unified Agentic Orchestrator if available, else deterministic fallback
        if self.orchestrator is not None:
            from src.chat.orchestrator_bridge import execute_unified_chat_job

            resp = execute_unified_chat_job(
                self,
                query_id=query_id,
                session_id=sid,
                req=req,
                cls=cls,
                q_log_id=q_log_id,
                resolved_ctx=resolved_ctx,
            )
            return _finish(resp)

        resp = self._handle_general_project_question(
            query_id=query_id,
            session_id=sid,
            query=effective_q,
            cls_confidence=cls.confidence,
            exec_data=exec_data,
            use_llm=req.use_llm,
            q_log_id=q_log_id,
            resolved_ctx=resolved_ctx,
        )
        return _finish(resp)
