"""Pending items, recovery, budget alerts, approval execution, and simulator event handlers."""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from src.chat.answer_enhancer import enhance_answer_with_llm
from src.chat.budget_monitor import detect_and_record_budget_event, format_budget_reminder_summary
from src.chat.document_memory import DocumentMemoryService
from src.chat.handlers import add_days as _add_days, stable_id as _stable_id
from src.chat.intent_router import classify_intent, infer_product_filter
from src.chat.vendor_decision import build_vendor_decision
from src.chat.vendor_simulator import process_vendor_replies_for_day, recover_in_flight_work
from src.llm.client import BaseLLMClient
from src.project.service import ProjectViewService, confidence_word, invalidate_project_view_cache
from src.reports.metrics_engine import DATA_NOT_AVAILABLE, build_executive_report_skeleton
from src.reports.service import ExecutiveReportService
from src.schemas.chat import (
    ApprovalExecutionItem,
    BatchApprovalRequest,
    BatchApprovalResponse,
    ChatQueryRequest,
    ChatQueryResponse,
    DelayedMaterialRow,
    KeyMetricTile,
    PendingItem,
    PendingListResponse,
    ProjectHighlightTarget,
    RecoveryNotice,
    ReportCardPayload,
    StructuredAnswerPayload,
    SuggestedActionItem,
    SuspectedCauseNote,
    VendorEmailDraftApproval,
)
from src.schemas.common import ConfidenceAssessment, SourceCitation, utc_now_iso
from src.schemas.governance import ApprovalRequest
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.storage.idempotency import IdempotencyGuard
from src.tools.ground_truth import GroundTruthVerifier
from src.tools.side_effects import send_vendor_email
from src.utils.formatting import format_indian_date, format_inr


class ApprovalSimHandlersMixin:
    def recover_session(self, session_id: Optional[str] = None) -> RecoveryNotice:
        sid = session_id or self.default_session_id
        data = recover_in_flight_work(
            data_dir=self.data_dir,
            store=self.store,
            action_logger=self.logger,
            session_id=sid,
        )
        return RecoveryNotice.model_validate(data)

    def get_pending(
        self,
        session_id: Optional[str] = None,
        *,
        recovery_notice: Optional[RecoveryNotice] = None,
    ) -> PendingListResponse:
        sid = session_id or self.default_session_id
        job = self.store.get_job(sid)
        sim_day = int(job["current_sim_day"]) if job else 1
        as_of = str(job["as_of_date"]) if job else "2026-08-10"

        items: list[PendingItem] = []
        waiting_list: list[dict[str, Any]] = []
        if job:
            # 1. Pending email drafts / approval gates persisted in SQLite
            for ap in self.store.list_approvals(sid, status="PENDING"):
                pa = ap.proposed_action or {}
                draft_obj: Optional[VendorEmailDraftApproval] = None
                if pa.get("draft"):
                    try:
                        draft_obj = VendorEmailDraftApproval.model_validate(pa["draft"])
                    except Exception:
                        draft_obj = None
                items.append(
                    PendingItem(
                        item_id=ap.approval_id,
                        kind="approval_email" if pa.get("action_type") == "send_email" else "approval_gate",
                        title=ap.summary,
                        summary=str(pa.get("why") or ap.summary),
                        vendor_id=pa.get("vendor_id"),
                        vendor_name=pa.get("vendor_name"),
                        material_id=pa.get("material_id"),
                        material_name=pa.get("material_name"),
                        created_at=ap.created_at,
                        draft=draft_obj,
                        citations=ap.citations,
                    )
                )

            # 2. Unread arrived vendor replies awaiting user action
            for ev in self.store.get_events(sid, status="RECEIVED"):
                if ev.get("event_type") == "vendor_reply":
                    ep = ev.get("payload") or {}
                    eml = ep.get("email") or {}
                    items.append(
                        PendingItem(
                            item_id=str(ev["event_id"]),
                            kind="vendor_reply",
                            title=f"Vendor reply arrived: {eml.get('subject', 'Reply received')}",
                            summary=str(ep.get("replan_summary") or ev.get("description") or eml.get("body", "")[:180]),
                            vendor_id=ep.get("vendor_id") or eml.get("vendor_id"),
                            vendor_name=ep.get("vendor_name") or eml.get("from"),
                            material_id=ep.get("material_id"),
                            material_name=ep.get("material_name"),
                            created_at=str(ev.get("processed_at") or utc_now_iso()),
                            reply_email=eml,
                            replan_summary=ep.get("replan_summary"),
                            updated_range=ep.get("updated_range"),
                            citations=[
                                SourceCitation(
                                    source_type="email",
                                    document=f"emails/inbox/{eml.get('email_id', 'EML')}.json",
                                    locator=f"email_id={eml.get('email_id', 'EML')}",
                                    excerpt=str(eml.get("body", ""))[:200],
                                    verified=True,
                                )
                            ]
                            if eml.get("email_id")
                            else [],
                        )
                    )

            # 3. Unacknowledged Vendor Budget Increase Reminders
            for ba in self.store.list_vendor_budget_alerts(sid, status="PENDING_REMINDER"):
                items.append(
                    PendingItem(
                        item_id=str(ba["alert_id"]),
                        kind="vendor_reply",
                        title=f"Budget increase alert: {ba['vendor_name']} ({ba['product_or_scope']})",
                        summary=format_budget_reminder_summary(ba).replace("**", ""),
                        vendor_id=ba.get("vendor_id"),
                        vendor_name=ba["vendor_name"],
                        material_name=ba.get("product_or_scope"),
                        created_at=str(ba.get("updated_at") or utc_now_iso()),
                        replan_summary=format_budget_reminder_summary(ba).replace("**", ""),
                    )
                )

            waiting_list = self.store.list_waiting_replies(job_id=sid, status="WAITING")

        return PendingListResponse(
            count=len(items),
            items=items,
            waiting_replies_count=len(waiting_list),
            waiting_replies=waiting_list,
            recovery_notice=recovery_notice,
            simulated_day=sim_day,
            as_of_date=as_of,
        )

    def acknowledge_pending_reply(self, event_id: str, session_id: Optional[str] = None) -> int:
        sid = session_id or self.default_session_id
        if str(event_id).startswith("BGA-"):
            self.store.acknowledge_vendor_budget_alert(event_id)
        else:
            self.store.mark_event_processed(event_id, replan_triggered=False)
        return self.get_pending(sid).count

    def get_budget_alerts(self, session_id: Optional[str] = None) -> dict[str, Any]:
        sid = session_id or self.default_session_id
        alerts = self.store.list_vendor_budget_alerts(sid)
        pending_cnt = sum(1 for a in alerts if a.get("status") == "PENDING_REMINDER")
        return {"session_id": sid, "pending_count": pending_cnt, "alerts": alerts}

    def acknowledge_budget_alert(self, alert_id: str, session_id: Optional[str] = None) -> int:
        sid = session_id or self.default_session_id
        self.store.acknowledge_vendor_budget_alert(alert_id)
        return self.get_budget_alerts(sid)["pending_count"]

    def decide_approvals(self, req: BatchApprovalRequest) -> BatchApprovalResponse:
        sid = req.session_id or self.default_session_id
        job = self._ensure_session_job(sid)
        sim_day = int(job["current_sim_day"])
        as_of_date = str(job["as_of_date"])

        mem_contacts_for_send = list(self.store.list_vendor_contacts_memory(sid))
        try:
            conn = self.store._connect()
            try:
                eco_rows = conn.execute("SELECT vendor_id, company_name, email FROM eco_vendors").fetchall()
                for er in eco_rows:
                    mem_contacts_for_send.append(
                        {"vendor_id": er["vendor_id"], "vendor_name": er["company_name"], "email": er["email"]}
                    )
            finally:
                conn.close()
        except Exception:
            pass
        results: list[ApprovalExecutionItem] = []
        for dec in req.decisions:
            ap = self.store.get_approval(dec.approval_id)
            if not ap:
                results.append(
                    ApprovalExecutionItem(
                        approval_id=dec.approval_id,
                        status="NEEDS_HUMAN_REVIEW",
                        vendor_id="UNKNOWN",
                        vendor_name="Unknown vendor",
                        confirmation_text=f"Approval {dec.approval_id} not found or requires manual review.",
                        idempotency_key=dec.approval_id,
                    )
                )
                continue

            pa = dict(ap.proposed_action or {})
            draft_dict = dict(pa.get("draft") or {})
            material_id = str(pa.get("material_id") or draft_dict.get("material_id") or ap.step_id)
            vendor_id = str(pa.get("vendor_id") or draft_dict.get("vendor_id") or "UNKNOWN")
            vendor_name = str(pa.get("vendor_name") or draft_dict.get("vendor_name") or "Vendor")
            to_email = str(pa.get("to_email") or draft_dict.get("to_email") or "").strip()
            idem_key = str(ap.idempotency_key or pa.get("idempotency_key") or dec.approval_id)

            if dec.decision == "reject":
                if ap.status == "PENDING":
                    self.store.decide_approval(
                        dec.approval_id,
                        status="REJECTED",
                        human_note=dec.note or "Rejected by user in chat",
                    )
                log_id = self.logger.log(
                    job_id=sid,
                    simulated_day=sim_day,
                    actor="human_operator",
                    action_type="reject_vendor_email",
                    status="REJECTED",
                    approval_id=dec.approval_id,
                    request={"approval_id": dec.approval_id, "vendor_id": vendor_id},
                    response={"note": dec.note or "Rejected"},
                )
                results.append(
                    ApprovalExecutionItem(
                        approval_id=dec.approval_id,
                        status="REJECTED",
                        vendor_id=vendor_id,
                        vendor_name=vendor_name,
                        to_email=to_email or None,
                        confirmation_text=f"Cancelled draft to {vendor_name} ({vendor_id}) · Log #{log_id}",
                        log_id=log_id,
                        idempotency_key=idem_key,
                    )
                )
                continue

            # Special handling for PO & Payment Approval emails from Vendor Mail / Multi-Quote barriers
            if pa.get("type") == "po_and_payment_approval":
                from src.tools.vendor_mail import issue_po_and_payment_approval_email

                po_num = str(pa.get("po_number") or "PO-ALPHA")
                amt_inr = int(pa.get("amount_inr") or 0)
                pkg_item = str(pa.get("package_or_item") or "Procurement Package")
                rfq_bid = pa.get("rfq_batch_id")

                def _exec_po_pay(
                    _job=ap.job_id,
                    _vid=vendor_id,
                    _amt=amt_inr,
                    _pkg=pkg_item,
                    _po=po_num,
                    _rfq=rfq_bid,
                    _aid=dec.approval_id,
                    _note=dec.note,
                    _day=sim_day,
                    _dt=as_of_date,
                ) -> dict[str, Any]:
                    return issue_po_and_payment_approval_email(
                        self.store,
                        self.data_dir,
                        job_id=_job,
                        vendor_id=_vid,
                        amount_inr=_amt,
                        package_or_item=_pkg,
                        po_number=_po,
                        rfq_batch_id=_rfq,
                        approval_id=_aid,
                        note=_note,
                        sim_day=_day,
                        as_of_date=_dt,
                    )

                was_executed, po_resp = self.guard.execute_once(
                    job_id=ap.job_id,
                    step_id=dec.approval_id,
                    simulated_day=sim_day,
                    actor="human_operator",
                    action_type="approve_payment_and_po",
                    idempotency_key=idem_key,
                    request=pa,
                    approval_id=dec.approval_id,
                    effect_fn=_exec_po_pay,
                )
                receipt = self.guard.get_executed_receipt(idem_key)
                log_id = receipt["log_id"] if receipt else None
                email_obj = (po_resp or {}).get("email") or {}
                results.append(
                    ApprovalExecutionItem(
                        approval_id=dec.approval_id,
                        status="SENT" if was_executed else "SKIPPED_DUPLICATE",
                        vendor_id=vendor_id,
                        vendor_name=vendor_name,
                        to_email=email_obj.get("to") or to_email or None,
                        confirmation_text=(
                            f"Approved PO {po_num} ({format_inr(amt_inr)}) and sent Payment Approval reply "
                            f"to {vendor_name} · Log #{log_id}"
                        ),
                        waiting_status="COMPLETED",
                        log_id=log_id,
                        message_id=email_obj.get("email_id"),
                        idempotency_key=idem_key,
                    )
                )
                continue

            # Guard: NEVER send if verified contact email is missing!
            if not to_email:
                results.append(
                    ApprovalExecutionItem(
                        approval_id=dec.approval_id,
                        status="NEEDS_HUMAN_REVIEW",
                        vendor_id=vendor_id,
                        vendor_name=vendor_name,
                        to_email=None,
                        confirmation_text=(
                            f"Cannot send to {vendor_name} ({vendor_id}): no verified contact email in dataset. "
                            f"Needs human review."
                        ),
                        idempotency_key=idem_key,
                    )
                )
                continue

            subject = (dec.edited_subject or draft_dict.get("subject") or ap.summary).strip()
            body = (dec.edited_body or draft_dict.get("body") or "").strip()
            material_name = str(pa.get("material_name") or draft_dict.get("material_name") or material_id)
            po_number = str(pa.get("po_number") or draft_dict.get("po_number") or "PO pending release")
            reply_by = str(draft_dict.get("response_deadline") or _add_days(as_of_date, 2))

            # Phase 1: Durable crash-safe checkpoint BEFORE executing side effect
            if ap.status == "PENDING":
                self.store.decide_approval(
                    dec.approval_id,
                    status="APPROVED_PENDING_SEND",
                    human_note=dec.note or "Approved by user; queued for send",
                    override_payload={"edited_subject": subject, "edited_body": body},
                )

            # Phase 2: Execute via code-enforced IdempotencyGuard (double-approve NEVER writes a 2nd email!)
            was_executed, effect_resp = self.guard.execute_once(
                job_id=sid,
                step_id=dec.approval_id,
                simulated_day=sim_day,
                actor="chat_vendor_outbox",
                action_type="send_email",
                idempotency_key=idem_key,
                request={
                    "to": to_email,
                    "vendor_id": vendor_id,
                    "vendor_name": vendor_name,
                    "material_id": material_id,
                    "subject": subject,
                    "body": body,
                },
                approval_id=dec.approval_id,
                effect_fn=lambda _to=to_email, _subj=subject, _body=body, _vid=vendor_id, _vname=vendor_name, _mid=material_id, _ik=idem_key: send_vendor_email(
                    self.data_dir,
                    to_email=_to,
                    vendor_id=_vid,
                    vendor_name=_vname,
                    subject=_subj,
                    body=_body,
                    related_entity=_mid,
                    simulated_day=sim_day,
                    idempotency_key=_ik,
                    verified_memory_contacts=mem_contacts_for_send,
                ),
            )

            receipt = self.guard.get_executed_receipt(idem_key)
            log_id = receipt["log_id"] if receipt else None
            msg_id = (effect_resp or {}).get("email_id")

            # Phase 3: Finalize APPROVED status & track 'Waiting for vendor reply'
            if ap.status in ("PENDING", "APPROVED_PENDING_SEND"):
                self.store.decide_approval(
                    dec.approval_id,
                    status="APPROVED",
                    human_note=dec.note or f"Sent to {vendor_name} (Log #{log_id})",
                    override_payload={"sent_log_id": log_id, "sent_message_id": msg_id},
                )
            self.store.create_waiting_reply(
                wait_id=_stable_id("WAIT", idem_key),
                job_id=sid,
                approval_id=dec.approval_id,
                material_id=material_id,
                material_name=material_name,
                vendor_id=vendor_id,
                vendor_name=vendor_name,
                to_email=to_email,
                po_number=po_number,
                idempotency_key=idem_key,
                sent_sim_day=sim_day,
                sent_date=as_of_date,
                reply_by_date=reply_by,
                dependent_step_ids=[f"install_{material_id}"],
            )

            if was_executed:
                # Track if approved outgoing email communicated a budget/target figure to this vendor
                detect_and_record_budget_event(
                    store=self.store,
                    session_id=sid,
                    text=f"{subject}\n{body}",
                    known_vendors=list(self._load_vendor_contacts(sid).values()),
                    source_channel="email",
                    source_ref=str(msg_id or dec.approval_id),
                    explicit_vendor_name=vendor_name,
                    explicit_vendor_id=vendor_id,
                    explicit_product=material_name,
                )

            if not was_executed:
                results.append(
                    ApprovalExecutionItem(
                        approval_id=dec.approval_id,
                        status="SKIPPED_DUPLICATE",
                        vendor_id=vendor_id,
                        vendor_name=vendor_name,
                        to_email=to_email,
                        confirmation_text=f"Already sent to {vendor_name} — nothing was sent twice.",
                        waiting_status="Waiting for vendor reply",
                        log_id=log_id,
                        message_id=msg_id,
                        idempotency_key=idem_key,
                    )
                )
                continue

            results.append(
                ApprovalExecutionItem(
                    approval_id=dec.approval_id,
                    status="SENT",
                    vendor_id=vendor_id,
                    vendor_name=vendor_name,
                    to_email=to_email,
                    confirmation_text=f"Sent to {vendor_name} (vendor {vendor_id})",
                    waiting_status="Waiting for vendor reply",
                    log_id=log_id,
                    message_id=msg_id,
                    idempotency_key=idem_key,
                )
            )

        invalidate_project_view_cache(sid)
        remaining = self.get_pending(sid).count
        return BatchApprovalResponse(results=results, remaining_pending_count=remaining)

    def simulate_dev_event(
        self,
        *,
        kind: str,
        session_id: Optional[str] = None,
    ) -> PendingListResponse:
        sid = session_id or self.default_session_id
        invalidate_project_view_cache(sid)
        job = self._ensure_session_job(sid)
        cur_day = int(job["current_sim_day"])
        cur_date = str(job["as_of_date"])

        if kind == "advance_day":
            new_day = cur_day + 1
            new_date = _add_days(cur_date, 1)
            self.store.update_job_sim_day(sid, new_day, new_date)
            self.logger.log(
                job_id=sid,
                simulated_day=new_day,
                actor="dev_simulator",
                action_type="advance_day",
                status="EXECUTED",
                request={"from_day": cur_day, "to_day": new_day},
                response={"as_of_date": new_date},
            )
            # Profile-driven vendor simulator evaluates WAITING replies & overdue silence reminders
            process_vendor_replies_for_day(
                data_dir=self.data_dir,
                store=self.store,
                action_logger=self.logger,
                session_id=sid,
                sim_day=new_day,
                as_of_date=new_date,
            )
            return self.get_pending(sid)

        if kind == "force_restart":
            notice = self.recover_session(sid)
            self.logger.log(
                job_id=sid,
                simulated_day=cur_day,
                actor="dev_simulator",
                action_type="forced_restart",
                status="EXECUTED",
                request={"session_id": sid},
                response={
                    "message": notice.summary or "State reloaded from SQLite; nothing was sent twice.",
                    "recovered_sends": notice.recovered_sends,
                    "duplicates_prevented": notice.duplicates_prevented,
                },
            )
            return self.get_pending(sid, recovery_notice=notice)

        # Default: inject simulated vendor reply -> shows up in GET /pending
        eid = f"EML-SIM-{uuid.uuid4().hex[:6].upper()}"
        evt_id = f"EVT-REPLY-{uuid.uuid4().hex[:6].upper()}"
        email_obj = {
            "email_id": eid,
            "date": cur_date,
            "sim_day": cur_day,
            "from": "bids@meridianswg.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-002",
            "related_entities": ["MAT-013", "PKG-SWG-480V", "SUB-004"],
            "subject": "RE: 480V Switchgear Expedite Option (+₹29,50,000 -> 10-03-2027)",
            "body": (
                "Confirmed: for a ₹29,50,000 air-freight expedite fee (₹12,14,50,000 total excl. GST, within your ₹12,20,00,000 CapEx cap), "
                "Meridian Switchgear Works can deliver MAT-013 by 10-03-2027 — 5 days ahead of your 15-03-2027 milestone."
            ),
            "attachments": [],
        }
        try:
            inbox_dir = self.data_dir / "emails/inbox"
            inbox_dir.mkdir(parents=True, exist_ok=True)
            (inbox_dir / f"{eid}.json").write_text(json.dumps(email_obj, indent=2), encoding="utf-8")
        except OSError:
            pass
        try:
            from src.storage.pg_workspace import ws_write_file

            ws_write_file(self.data_dir, f"emails/inbox/{eid}.json", text_content=json.dumps(email_obj, indent=2))
        except Exception:
            pass

        self.store.record_event_if_new(
            event_id=evt_id,
            job_id=sid,
            simulated_day=cur_day,
            event_type="vendor_reply",
            description="Meridian Switchgear Works (VND-002) replied with an expedite quote (+₹29,50,000 -> 10-03-2027) requiring PM decision.",
            payload={"vendor_name": "Meridian Switchgear Works", "email": email_obj},
        )
        self.logger.log(
            job_id=sid,
            simulated_day=cur_day,
            actor="dev_simulator",
            action_type="vendor_reply_received",
            status="EXECUTED",
            request={"event_id": evt_id, "email_id": eid},
            response={"vendor_id": "VND-002", "subject": email_obj["subject"]},
        )
        return self.get_pending(sid)
