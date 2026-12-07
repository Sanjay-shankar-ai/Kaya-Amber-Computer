"""Session job bootstrapping, user-isolated conversation persistence, confirmation send,
conversational replies, and active briefing reminder handlers."""
from __future__ import annotations

import time
import uuid
from typing import Any, Optional

from src.chat.budget_monitor import format_budget_reminder_summary
from src.chat.memory_manager import persist_turn_memory
from src.project.service import confidence_word
from src.schemas.chat import (
    BatchApprovalRequest,
    ChatQueryRequest,
    ChatQueryResponse,
    SingleApprovalDecision,
)
from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.storage.pg_workspace import ws_read_json
from src.tools.ground_truth import GroundTruthVerifier
from src.tools.vendor_mail import build_briefing_reminders


class SessionMemoryHandlersMixin:
    def _ensure_session_job(self, session_id: str) -> dict[str, Any]:
        cached = self._job_cache.get(session_id)
        if cached and (time.monotonic() - cached[0]) < 15.0:
            return cached[1]
        job = self.store.get_job(session_id)
        if not job:
            as_of = "2026-08-10"
            proj = ws_read_json(self.data_dir, "project.json", {}) or {}
            as_of = str(proj.get("baseline_as_of_date") or as_of)
            job = self.store.create_job(
                job_id=session_id,
                objective="Query-driven Project Alpha procurement workspace",
                as_of_date=as_of,
                confidence_threshold=self.confidence_threshold,
                sim_day=1,
            )
        self._job_cache[session_id] = (time.monotonic(), job)
        return job

    def _load_vendor_contacts(self, session_id: Optional[str] = None) -> dict[str, dict[str, Any]]:
        raw = ws_read_json(self.data_dir, "vendors.json", []) or []
        by_id = {v["vendor_id"]: dict(v) for v in raw}
        if session_id:
            for mc in self.store.list_vendor_contacts_memory(session_id):
                vid = mc.get("vendor_id")
                if vid and vid in by_id:
                    if not by_id[vid].get("email") and mc.get("email"):
                        by_id[vid]["email"] = mc["email"]
                    if not by_id[vid].get("phone") and mc.get("phone"):
                        by_id[vid]["phone"] = mc["phone"]
                    if not by_id[vid].get("contact_name") and mc.get("contact_person"):
                        by_id[vid]["contact_name"] = mc["contact_person"]
        return by_id

    def _load_materials_raw(self) -> dict[str, dict[str, Any]]:
        raw = ws_read_json(self.data_dir, "materials_bom.json", []) or []
        return {m["material_id"]: m for m in raw}

    def _auto_title(self, query: str) -> str:
        clean = " ".join(query.strip().split())
        if len(clean) <= 44:
            return clean
        return clean[:41].rstrip(" .,?!") + "..."

    def _verify_response_provenance(self, resp: ChatQueryResponse) -> ChatQueryResponse:
        if not resp.citations:
            return resp
        if not hasattr(self, "_gt_verifier"):
            self._gt_verifier = GroundTruthVerifier(self.data_dir)
        verified_cites, failures = self._gt_verifier.verify_citations(resp.citations)
        resp.citations = verified_cites
        if failures:
            resp.needs_human_review = True
            resp.confidence.requires_human_handoff = True
            resp.confidence.score = min(float(resp.confidence.score), 0.72)
            resp.confidence_label = confidence_word(resp.confidence.score)
            note = f"Citation verification flagged {len(failures)} unverified reference(s) for review."
            if resp.confidence.rationale:
                if note not in resp.confidence.rationale:
                    resp.confidence.rationale = f"{resp.confidence.rationale} {note}"
            else:
                resp.confidence.rationale = note
        return resp

    def _persist_turn(
        self,
        req: ChatQueryRequest,
        resp: ChatQueryResponse,
        *,
        resolved_ctx: Optional[Any] = None,
    ) -> ChatQueryResponse:
        from src.chat.stream_context import emit_stream_event

        emit_stream_event(
            "partial",
            {
                "answer_text": resp.answer_text,
                "risk_assessment": getattr(resp, "risk_assessment", None),
                "vendor_ranking": getattr(resp, "vendor_ranking", None),
                "cost_summary": getattr(resp, "cost_summary", None),
                "sourcing_result": getattr(resp, "sourcing_result", None),
            },
        )
        resp = self._verify_response_provenance(resp)
        if not req.conversation_id:
            return resp
        cid = req.conversation_id
        uid = (req.user_id or "guest").strip() or "guest"
        conv = self.store.get_conversation(cid, user_id=uid)
        if not conv:
            other = self.store.get_conversation(cid)
            if other is not None:
                raise PermissionError(f"Conversation '{cid}' belongs to a different user.")
            conv = self.store.create_conversation(
                cid,
                session_id=resp.session_id,
                title=self._auto_title(req.query),
                user_id=uid,
            )
        elif conv.get("title") in ("New conversation", "New chat", ""):
            self.store.rename_conversation(cid, self._auto_title(req.query), user_id=uid)
        resp.conversation_id = cid
        self.store.append_messages_batch(
            cid,
            [
                (f"MSG-U-{uuid.uuid4().hex[:8].upper()}", "user", req.query, None),
                (f"MSG-A-{uuid.uuid4().hex[:8].upper()}", "assistant", resp.answer_text, resp.model_dump()),
            ],
        )
        if resolved_ctx is not None:
            llm_settings = getattr(self.llm, "settings", None) if self.llm is not None else None
            prov_name = getattr(llm_settings, "llm_provider", None)
            mod_name = getattr(llm_settings, "llm_strong_model", None)
            alt_meta = [
                {
                    "vendor_id": str(v.get("vendor_id") or ""),
                    "vendor_name": str(v.get("vendor_name") or ""),
                    "estimated_landed_cost_inr": v.get("estimated_landed_cost_inr"),
                    "mandatory_passed": v.get("mandatory_passed"),
                }
                for v in (resp.vendors_table or [])[:5]
                if isinstance(v, dict)
            ] or None
            persist_turn_memory(
                self.store,
                memory=resolved_ctx.memory,
                resolved=resolved_ctx,
                query=req.query,
                resp=resp,
                alternatives=alt_meta,
                recommendation=(
                    resp.answer_text[:500]
                    if resp.intent in ("vendor_decision", "delay_analysis", "cost_budget")
                    else None
                ),
                provider_name=prov_name,
                model_name=mod_name,
            )
        return resp

    def _handle_send_pending_confirmation(
        self,
        *,
        query_id: str,
        session_id: str,
        req: ChatQueryRequest,
        resolved_ctx: Any,
        q_log_id: Optional[int],
    ) -> ChatQueryResponse:
        """Execute an idempotent, user-scoped send of the email draft staged in THIS conversation."""
        conv_ap_ids = list(resolved_ctx.memory.pending_approval_ids or [])
        if not conv_ap_ids:
            for msg in reversed(resolved_ctx.recent_messages or []):
                payload = msg.get("payload") or {}
                if isinstance(payload, dict):
                    for d in payload.get("email_drafts") or []:
                        if isinstance(d, dict) and d.get("approval_id"):
                            conv_ap_ids.append(str(d["approval_id"]))
                    if conv_ap_ids:
                        break

        if not conv_ap_ids:
            return ChatQueryResponse(
                currency="INR",
                query_id=query_id,
                session_id=session_id,
                conversation_id=req.conversation_id,
                intent="vendor_followup_email",
                intent_confidence=0.95,
                answer_text=(
                    "There is no email draft staged in this conversation yet. "
                    "Tell me which delayed vendor or material you'd like to follow up on, and I'll draft it for your review before sending."
                ),
                pending_count=self.get_pending(session_id).count,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=0.95,
                    rationale="No pending email draft was associated with this user conversation; prevented accidental unapproved outreach.",
                    missing_data=[],
                    requires_human_handoff=False,
                ),
                confidence_label="High confidence",
                log_id=q_log_id,
            )

        target_vid = (resolved_ctx.resolved_vendor_id or "").upper()
        chosen_id = conv_ap_ids[0]
        if target_vid:
            for ap_id in conv_ap_ids:
                ap = self.store.get_approval(ap_id)
                pa = (ap.proposed_action or {}) if ap else {}
                if str(pa.get("vendor_id") or "").upper() == target_vid:
                    chosen_id = ap_id
                    break

        ap_obj = self.store.get_approval(chosen_id)
        if not ap_obj or ap_obj.job_id != session_id:
            return ChatQueryResponse(
                currency="INR",
                query_id=query_id,
                session_id=session_id,
                conversation_id=req.conversation_id,
                intent="vendor_followup_email",
                intent_confidence=0.90,
                answer_text="The referenced approval draft could not be verified for this workspace session.",
                pending_count=self.get_pending(session_id).count,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=0.80,
                    rationale="Approval ownership check failed; blocked dispatch.",
                    missing_data=["Verified approval record in session."],
                    requires_human_handoff=True,
                ),
                confidence_label="Medium confidence",
                needs_human_review=True,
                log_id=q_log_id,
            )

        batch_res = self.decide_approvals(
            BatchApprovalRequest(
                session_id=session_id,
                conversation_id=req.conversation_id,
                user_id=req.user_id,
                decisions=[
                    SingleApprovalDecision(
                        approval_id=chosen_id,
                        decision="send",
                        note="Approved in conversation follow-up ('Send it.')",
                    )
                ],
            )
        )
        item = batch_res.results[0]
        if item.status == "SENT":
            ans = (
                f"**Sent** follow-up email to **{item.vendor_name}** ({item.vendor_id})"
                + (f" at `{item.to_email}`" if item.to_email else "")
                + f".\n\n- {item.confirmation_text}"
            )
        elif item.status == "SKIPPED_DUPLICATE":
            ans = (
                f"This email to **{item.vendor_name}** ({item.vendor_id}) was **already sent** earlier "
                f"— duplicate send prevented.\n\n- {item.confirmation_text}"
            )
        else:
            ans = f"Could not send automatically (**{item.status}**): {item.confirmation_text}"
        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            conversation_id=req.conversation_id,
            intent="vendor_followup_email",
            intent_confidence=0.98,
            scope_note="Executed conversation-scoped idempotent email dispatch via approval gate.",
            answer_text=ans,
            pending_count=self.get_pending(session_id).count,
            citations=[],
            confidence=ConfidenceAssessment(
                score=0.98 if item.status in ("SENT", "SKIPPED_DUPLICATE") else 0.72,
                rationale=item.confirmation_text,
                missing_data=[],
                requires_human_handoff=(item.status == "NEEDS_HUMAN_REVIEW"),
            ),
            confidence_label=confidence_word(0.98 if item.status in ("SENT", "SKIPPED_DUPLICATE") else 0.72),
            needs_human_review=(item.status == "NEEDS_HUMAN_REVIEW"),
            log_id=q_log_id,
        )

    def _handle_conversational(
        self,
        *,
        query_id: str,
        session_id: str,
        req: ChatQueryRequest,
        cls_confidence: float,
        q_log_id: Optional[int],
    ) -> ChatQueryResponse:
        """Handle greetings, check-ins, thanks, and capability questions naturally without triggering project dumps."""
        import re as _re

        q = (req.query or "").strip()
        low = q.lower()
        history_snippet = ""
        if req.conversation_id:
            try:
                msgs = self.store.list_messages(req.conversation_id) or []
                recent = msgs[-4:]
                if recent:
                    history_snippet = "\nRecent conversation context:\n" + "\n".join(
                        f"- {m.get('role', 'user')}: {str(m.get('content') or '')[:180]}"
                        for m in recent
                    )
            except Exception:
                history_snippet = ""

        answer_text: Optional[str] = None
        if req.use_llm and self.llm is not None:
            try:
                answer_text = self.llm.call_text(
                    system_prompt=(
                        "You are Amber Computer, a helpful, calm, natural construction project assistant for Project Alpha (24MW Tier III Data Center). "
                        "First carefully analyze what the user just wrote and reply appropriately and concisely in plain English.\n"
                        "STRICT RULES:\n"
                        "- If the user simply greets you ('hello', 'hi', 'hey', 'good morning') or checks in ('how are you'), greet them warmly and ask what they'd like help with on Project Alpha — DO NOT dump budgets, completion percentages, delays, or material tables.\n"
                        "- If they ask who you are or what you can do, briefly introduce Amber and list 3–4 concrete ways you can help (floor & material tracking, delay analysis, vendor quotes/RFQs/follow-ups, budget overview, uploaded docs, or PDF/DOCX reports).\n"
                        "- If they say thanks, ok, or goodbye, respond naturally in one short friendly sentence.\n"
                        "- Keep the reply concise (1–3 short sentences) with zero internal jargon or fake data."
                    ),
                    user_prompt=f"USER MESSAGE:\n{q}{history_snippet}\n\nWrite the best conversational reply.",
                    tier="cheap",
                    job_id=session_id,
                    node_name="chat_conversational",
                    temperature=0.4,
                ).strip()
            except Exception:
                answer_text = None

        if not answer_text:
            if _re.search(r"\b(bye|goodbye|see you)\b", low):
                answer_text = "Take care! Whenever you're ready, I'll be here to help with Project Alpha."
            elif _re.search(r"\b(thanks|thank you|thx|ty|got it|sounds good|ok|okay|cool|great|awesome|nice)\b", low):
                answer_text = (
                    "You're welcome! Let me know anytime you want me to check floors, materials, "
                    "delays, vendor quotes, or budgets for Project Alpha."
                )
            elif _re.search(r"\b(who are you|what are you|what can you do|how can you help|introduce)\b", low):
                answer_text = (
                    "I'm Amber, your construction assistant for Project Alpha (24MW Tier III Data Center). "
                    "I can check floor and material status, investigate delivery delays, compare vendor quotes and draft RFQ/follow-up emails, "
                    "review project budget and POs, search your uploaded documents, or generate PDF/DOCX reports — just tell me what you'd like to work on."
                )
            else:
                answer_text = (
                    "Hello! I'm Amber, your Project Alpha assistant. How can I help today — would you like to check "
                    "floors and materials, review delivery delays, compare vendor quotes, or look at the project budget?"
                )

        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            conversation_id=req.conversation_id,
            intent="conversational",
            intent_confidence=cls_confidence,
            scope_note=None,
            answer_text=answer_text,
            pending_count=self.get_pending(session_id).count,
            citations=[],
            steps_taken=[],
            execution_trail=[],
            confidence=ConfidenceAssessment(
                score=0.98,
                rationale="Direct conversational reply tailored to the user's prompt.",
                missing_data=[],
                requires_human_handoff=False,
            ),
            confidence_label="High confidence",
            log_id=q_log_id,
        )

    def _handle_fetch_reminders(
        self,
        *,
        query_id: str,
        session_id: str,
        sim_day: int,
        req: ChatQueryRequest,
    ) -> Optional[ChatQueryResponse]:
        """Fetch active RFQ status reminders, pending vendor approvals/replies, and budget alerts into chat."""
        briefing = build_briefing_reminders(self.store, self.data_dir, session_id)
        pending_res = self.get_pending(session_id)
        all_alerts = self.store.list_vendor_budget_alerts(session_id)

        q_log_id = self.logger.log(
            job_id=session_id,
            simulated_day=sim_day,
            actor="reminder_fetcher",
            action_type="fetch_reminders",
            status="EXECUTED",
            request={"query_id": query_id, "query": req.query},
            response={
                "briefing_count": len(briefing["reminders"]),
                "pending_count": pending_res.count,
                "alerts_count": len(all_alerts),
            },
        )

        sections: list[str] = []
        if briefing["reminders"]:
            sections.append(
                "**Status Reminders (While You Were Away):**\n"
                + "\n".join(f"- {rem}" for rem in briefing["reminders"])
            )
        if pending_res.items:
            sections.append(
                f"**Waiting for You ({pending_res.count} Pending Item(s)):**\n"
                + "\n".join(f"- **{it.title}**: {it.summary}" for it in pending_res.items[:10])
            )
        if all_alerts and not any("raised pricing" in r for r in briefing["reminders"]):
            sections.append(
                f"**Vendor Budget Alerts ({len(all_alerts)}):**\n"
                + "\n".join(
                    f"- {format_budget_reminder_summary(a)} ({a['status'].replace('_', ' ').title()})"
                    for a in all_alerts
                )
            )

        if sections:
            ans = (
                "Here are your current **Amber Reminders & Waiting Items** for Project Alpha:\n\n"
                + "\n\n".join(sections)
            )
        else:
            ans = (
                "Everything is up to date — there are no active status reminders, "
                "pending vendor approvals, or open RFQ barriers waiting for you right now."
            )

        drafts = [it.draft for it in pending_res.items if it.draft is not None][:6]
        cits: list[SourceCitation] = []
        for it in pending_res.items:
            for c in it.citations or []:
                cits.append(c)

        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            conversation_id=req.conversation_id,
            intent="general_project_question",
            intent_confidence=0.96,
            scope_note="Live reminders, active RFQs, pending approvals & vendor budget alerts from Supabase PostgreSQL.",
            answer_text=ans,
            email_drafts=drafts,
            pending_count=pending_res.count,
            citations=cits[:12],
            confidence=ConfidenceAssessment(
                score=0.96,
                rationale="Fetched live active reminders, RFQ barriers, and pending items directly from the database.",
                missing_data=[],
                requires_human_handoff=bool(pending_res.count),
            ),
            confidence_label="High confidence",
            needs_human_review=bool(pending_res.count),
            log_id=q_log_id,
        )
