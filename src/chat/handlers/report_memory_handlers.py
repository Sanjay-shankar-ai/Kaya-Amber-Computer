"""Executive report generation and document upload/memory Q&A handlers."""
from __future__ import annotations

import hashlib
import json
import re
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
from src.project.service import ProjectViewService, confidence_word
from src.reports.bid_report_renderer import render_bid_comparison_docx, render_bid_comparison_pdf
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


class ReportMemoryHandlersMixin:
    def _build_session_snapshot(self, sid: str, job: dict[str, Any]) -> dict[str, Any]:
        return {
            "job": job,
            "latest_steps": self.store.get_latest_steps(sid),
            "approvals": [a.model_dump() for a in self.store.list_approvals(sid)],
            "disagreements": [d.model_dump() for d in self.store.get_disagreements(sid)],
            "action_logs": self.store.get_action_logs(sid),
            "telemetry": self.store.get_run_telemetry(sid).model_dump(),
            "floor_updates": self.store.list_floor_progress_updates(sid),
        }

    def _handle_generate_report(
        self,
        *,
        query_id: str,
        session_id: str,
        job: dict[str, Any],
        snap: dict[str, Any],
        cls_confidence: float,
        report_period: Optional[str],
        use_llm: bool,
        q_log_id: int,
        query: str = "",
        exec_data: Any = None,
    ) -> ChatQueryResponse:
        sim_day = int(job["current_sim_day"])
        as_of_date = str(job["as_of_date"])
        q_low = (query or "").lower()
        wants_bids_report = (report_period == "bids") or bool(
            re.search(r"\b(bid|bids|vendor|vendors|quote|quotes|comparison|compare|leveling|exclusion)\b", q_low)
        )

        if wants_bids_report:
            if exec_data is None:
                exec_data = build_executive_report_skeleton(
                    data_dir=self.data_dir,
                    job_snapshot=snap,
                    confidence_threshold=self.confidence_threshold,
                    usd_inr_rate=self.usd_inr_rate,
                )
            vendors_by_id = self._load_vendor_contacts(session_id)
            dec = build_vendor_decision(
                data_dir=self.data_dir,
                store=self.store,
                session_id=session_id,
                query=query or "Compare all vendor bids and cite every number",
                target_entity=None,
                exec_data=exec_data,
                vendors_by_id=vendors_by_id,
                as_of_date=as_of_date,
            )
            comp = dec.get("bid_comparison")
            if comp is not None:
                bid_hash = hashlib.sha256(comp.model_dump_json().encode("utf-8")).hexdigest()[:12]
                slug_job = re.sub(r"[^A-Za-z0-9_.-]+", "_", session_id).strip("_") or "PROJECT-ALPHA-BASELINE"
                report_id = f"RPT-BIDS-{comp.package_id[:10].upper()}-{bid_hash[:6].upper()}"
                proj_name = getattr(exec_data.meta, "project_name", "Project Alpha — 24MW Tier III Data Center")

                cache_dir = self.data_dir / "report_cache"
                try:
                    import tempfile

                    cache_dir.mkdir(parents=True, exist_ok=True)
                    with tempfile.NamedTemporaryFile(dir=cache_dir, prefix=".probe_", delete=True):
                        pass
                except OSError:
                    cache_dir = Path("/tmp/amber/report_cache")
                    cache_dir.mkdir(parents=True, exist_ok=True)
                pdf_bytes = render_bid_comparison_pdf(
                    comp,
                    project_name=proj_name,
                    report_id=report_id,
                    as_of_date=as_of_date,
                )
                docx_bytes = render_bid_comparison_docx(
                    comp,
                    project_name=proj_name,
                    report_id=report_id,
                    as_of_date=as_of_date,
                )
                (cache_dir / f"BIDS_{slug_job}_{bid_hash}.pdf").write_bytes(pdf_bytes)
                (cache_dir / f"BIDS_{slug_job}_{bid_hash}.docx").write_bytes(docx_bytes)
                (cache_dir / f"BIDS_{slug_job}_{bid_hash}.json").write_text(
                    json.dumps({"report_id": report_id, "bid_comparison": comp.model_dump()}, indent=2),
                    encoding="utf-8",
                )

                win_row = next((b for b in comp.bids if b.vendor_id == comp.recommended_vendor_id), None)
                win_val = format_inr(win_row.leveled_price_inr) if win_row and win_row.leveled_price_inr else "Needs Review"
                within_cap = bool(win_row and win_row.within_budget)
                card = ReportCardPayload(
                    currency="INR",
                    report_id=report_id,
                    job_id=session_id,
                    state_hash=bid_hash,
                    verdict="ON TRACK" if within_cap else "AT RISK",
                    scope_confirmation=(
                        f"Vendor Bid Comparison & Cost Leveling for {comp.package_id} ({comp.bid_count} bids), "
                        f"normalized in INR (excl. GST) as of {format_indian_date(as_of_date)}."
                    ),
                    report_date=as_of_date,
                    simulated_day_range=f"Day {sim_day}",
                    contract_finish_date=comp.target_date,
                    forecast_finish_range=(
                        f"Target {format_indian_date(comp.target_date)} · "
                        + (format_indian_date(win_row.quoted_delivery_date) if win_row and win_row.quoted_delivery_date else "See matrix")
                    ),
                    will_finish_on_time="Recommended bidder meets target delivery & budget." if within_cap else "Escalation required.",
                    kpis=[
                        {"label": "Bids Compared", "value": f"{comp.bid_count} bids", "tone": "navy"},
                        {"label": "Approved Cap (excl. GST)", "value": format_inr(comp.budget_limit_inr), "tone": "navy"},
                        {"label": "Recommended Vendor", "value": comp.recommended_vendor_name or "Needs Review", "tone": "success" if comp.recommended_vendor_id else "warning"},
                        {"label": "Lowest Leveled Total", "value": win_val, "tone": "success" if within_cap else "warning"},
                    ],
                    pdf_url=f"/jobs/{session_id}/report?format=pdf&report_type=bids&state_hash={bid_hash}",
                    docx_url=f"/jobs/{session_id}/report?format=docx&report_type=bids&state_hash={bid_hash}",
                    json_url=f"/jobs/{session_id}/report?format=json&report_type=bids&state_hash={bid_hash}",
                    report_json={"report_id": report_id, "bid_comparison": comp.model_dump()},
                )
                return ChatQueryResponse(
                    currency="INR",
                    query_id=query_id,
                    session_id=session_id,
                    intent="generate_report",
                    intent_confidence=cls_confidence,
                    scope_note=card.scope_confirmation,
                    answer_text=(
                        f"Prepared the **Vendor Bid Comparison & Cost Leveling Report ({report_id})** for **{comp.package_id}** "
                        f"across **{comp.bid_count} bids** in INR (excl. GST). "
                        + (
                            f"**{comp.recommended_vendor_name}** ranks #1 at **{win_val}** against the {format_inr(comp.budget_limit_inr)} cap."
                            if comp.recommended_vendor_name
                            else "Human escalation is flagged because no single bid meets all spec and budget criteria."
                        )
                    ),
                    details_text=comp.rationale,
                    report_card=card,
                    bid_comparison=comp,
                    vendors_table=list(dec.get("vendors_table") or []),
                    pending_count=self.get_pending(session_id).count,
                    citations=list(dec.get("citations") or []),
                    confidence=dec["confidence"],
                    confidence_label=confidence_word(dec["confidence"].score),
                    needs_human_review=bool(dec.get("needs_human_review")),
                    log_id=q_log_id,
                )

        scope_text = (
            f"Covering Project Alpha — 24MW Tier III Data Center through simulated Day {sim_day} "
            f"(as of {format_indian_date(as_of_date)}), in INR (excl. GST), using reconciled schedule, BOM, PO, vendor, and inbox records."
        )

        svc = ExecutiveReportService(
            data_dir=self.data_dir,
            store=self.store,
            action_logger=self.logger,
            llm_client=self.llm if use_llm else None,
            confidence_threshold=self.confidence_threshold,
            usd_inr_rate=self.usd_inr_rate,
        )
        # Generate verified JSON report + KPIs immediately (~1-2s) and warm binary PDF/DOCX in the background
        res = svc.generate(job_snapshot=snap, fmt="json", use_llm=use_llm)
        r = res.report

        if use_llm and not res.pdf_path:
            import threading

            def _warm_binary_exports() -> None:
                try:
                    svc.generate(job_snapshot=snap, fmt="pdf", use_llm=True)
                except Exception:
                    pass

            threading.Thread(target=_warm_binary_exports, daemon=True).start()

        card = ReportCardPayload(
            currency="INR",
            report_id=r.meta.report_id,
            job_id=session_id,
            state_hash=r.meta.state_hash,
            verdict=r.cover.verdict,
            scope_confirmation=scope_text,
            report_date=r.meta.report_date,
            simulated_day_range=r.meta.simulated_day_range,
            contract_finish_date=r.cover.contract_finish_date,
            forecast_finish_range=(
                f"{format_indian_date(r.cover.forecast_finish_range.earliest)} to {format_indian_date(r.cover.forecast_finish_range.latest)} "
                f"(likely {format_indian_date(r.cover.forecast_finish_range.likely)})"
            ),
            will_finish_on_time=r.finish_forecast.direct_answer,
            kpis=[
                {"label": k.label, "value": k.formatted, "delta": k.delta_text, "tone": k.tone}
                for k in r.cover.kpis
            ],
            pdf_url=f"/jobs/{session_id}/report?format=pdf&use_llm={'true' if use_llm else 'false'}&state_hash={r.meta.state_hash}",
            docx_url=f"/jobs/{session_id}/report?format=docx&use_llm={'true' if use_llm else 'false'}&state_hash={r.meta.state_hash}",
            json_url=f"/jobs/{session_id}/report?format=json&use_llm={'true' if use_llm else 'false'}&state_hash={r.meta.state_hash}",
            report_json=r.model_dump(),
        )

        pending_cnt = self.get_pending(session_id).count
        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            intent="generate_report",
            intent_confidence=cls_confidence,
            scope_note=scope_text,
            answer_text=(
                f"Prepared today's verified project report ({r.meta.report_id}). "
                f"Project status is {r.cover.verdict.title()} at {r.work_completed.overall_actual_pct:.1f}% complete "
                f"with a likely finish of {format_indian_date(r.cover.forecast_finish_range.likely)} against contract {format_indian_date(r.cover.contract_finish_date)}."
            ),
            report_card=card,
            pending_count=pending_cnt,
            citations=r.agent_trail.sources_appendix[:8],
            confidence=r.agent_trail.overall_confidence,
            confidence_label=confidence_word(r.agent_trail.overall_confidence.score),
            needs_human_review=r.agent_trail.overall_confidence.requires_human_handoff,
            log_id=q_log_id,
        )

    def _handle_document_memory(
        self,
        *,
        query_id: str,
        session_id: str,
        query: str,
        cls_confidence: float,
        mem_hit: dict[str, Any],
        use_llm: bool,
        q_log_id: int,
    ) -> ChatQueryResponse:
        baseline_vendors = list(self._load_vendor_contacts(session_id).values())
        if not mem_hit.get("has_memory"):
            # Even before any upload, if user asks for vendor names/emails/phones, show baseline vendors clearly!
            if any(k in query.lower() for k in ("vendor", "mail", "email", "phone", "mobile", "contact")):
                lines = [
                    f"- {v['vendor_name']} ({v['vendor_id']}): {v.get('contact_name') or 'Team'} · "
                    f"Email: {v.get('email') or 'Not listed'} · Phone: {v.get('phone') or 'Data not available'}"
                    for v in baseline_vendors[:10]
                ]
                fallback_ans = (
                    f"No documents have been uploaded yet, so phone numbers are currently Data not available. "
                    f"Here are the {len(baseline_vendors)} Project Alpha vendor contacts on file:\n"
                    + "\n".join(lines[:5])
                )
                return ChatQueryResponse(
                    currency="INR",
                    query_id=query_id,
                    session_id=session_id,
                    intent="document_memory_question",
                    intent_confidence=cls_confidence,
                    answer_text=fallback_ans,
                    details_text="\n".join(lines),
                    vendors_table=[
                        {
                            "vendor_id": v["vendor_id"],
                            "vendor_name": v["vendor_name"],
                            "contact_person": v.get("contact_name") or DATA_NOT_AVAILABLE,
                            "email": v.get("email") or DATA_NOT_AVAILABLE,
                            "phone": v.get("phone") or DATA_NOT_AVAILABLE,
                            "total_po_value_inr": 0,
                            "on_time_display": DATA_NOT_AVAILABLE,
                            "prior_history_note": "From baseline vendors.json",
                        }
                        for v in baseline_vendors
                    ],
                    pending_count=self.get_pending(session_id).count,
                    citations=[
                        SourceCitation(
                            source_type="vendor_registry",
                            document="vendors.json",
                            locator="all_vendors",
                            excerpt=f"{len(baseline_vendors)} baseline Project Alpha vendors",
                            verified=True,
                        )
                    ],
                    confidence=ConfidenceAssessment(
                        score=0.88,
                        rationale="Answered from baseline vendors.json; upload a PDF or document to memorize phone numbers and external docs.",
                        missing_data=["No uploaded documents in memory yet for this workspace."],
                        requires_human_handoff=False,
                    ),
                    confidence_label="High confidence",
                    log_id=q_log_id,
                )

            return ChatQueryResponse(
                currency="INR",
                query_id=query_id,
                session_id=session_id,
                intent="document_memory_question",
                intent_confidence=cls_confidence,
                answer_text=(
                    "You haven't uploaded any PDF or document to memory yet. Use the upload button in the message box below "
                    "and I will memorize its contents plus every vendor name, email ID, and contact number automatically."
                ),
                pending_count=self.get_pending(session_id).count,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=0.85,
                    rationale="No uploaded documents stored in session memory yet.",
                    missing_data=["Upload a PDF, Word (.docx), TXT, or CSV file to add it to memory."],
                    requires_human_handoff=False,
                ),
                confidence_label="High confidence",
                log_id=q_log_id,
            )

        matched_docs = mem_hit.get("matched_docs", [])
        matched_contacts = mem_hit.get("matched_contacts", [])
        cites = list(mem_hit.get("citations", []))

        if not matched_docs and not matched_contacts:
            return ChatQueryResponse(
                currency="INR",
                query_id=query_id,
                session_id=session_id,
                intent="document_memory_question",
                intent_confidence=cls_confidence,
                answer_text=(
                    "Not sure — I couldn't find matching clauses or contact details for that question in your uploaded documents. "
                    "Please check with a human or upload the document containing those details."
                ),
                pending_count=self.get_pending(session_id).count,
                citations=[],
                confidence=ConfidenceAssessment(
                    score=0.58,
                    rationale="No uploaded documents or vendor contacts matched the query terms; abstaining rather than guessing.",
                    missing_data=["No matching content found in uploaded document memory."],
                    requires_human_handoff=True,
                ),
                confidence_label=confidence_word(0.58),
                needs_human_review=True,
                log_id=q_log_id,
            )

        contact_lines = [
            f"- {c['vendor_name']}"
            + (f" ({c['vendor_id']})" if c.get("vendor_id") else "")
            + (f" · Contact: {c['contact_person']}" if c.get("contact_person") else "")
            + (f" · Email: {c['email']}" if c.get("email") else "")
            + (f" · Phone: {c['phone']}" if c.get("phone") else "")
            for c in matched_contacts
        ]
        doc_lines = [
            f"- {d['filename']} ({d['page_count']}p): {d['summary']}"
            for d in matched_docs
        ]

        if matched_contacts and matched_docs:
            fallback_ans = (
                f"From your {len(matched_docs)} memorized document(s) and {len(matched_contacts)} saved vendor contact(s):\n"
                + "\n".join(contact_lines[:6] or doc_lines[:4])
            )
        elif matched_docs:
            lead = matched_docs[0]
            facts_str = "\n".join(f"- {f}" for f in (lead.get("key_facts") or lead.get("relevant_excerpts") or [])[:5])
            fallback_ans = f"From {lead['filename']} in memory:\n{lead['summary']}" + (f"\n{facts_str}" if facts_str else "")
        else:
            fallback_ans = "Remembered vendor contacts from uploaded documents:\n" + "\n".join(contact_lines)

        fallback_details = "\n\n".join(
            part for part in ["\n".join(doc_lines), "\n".join(contact_lines)] if part
        ) or None

        verified_mem = {
            "memorized_documents_count": mem_hit.get("all_docs_count", len(matched_docs)),
            "memorized_contacts_count": mem_hit.get("all_contacts_count", len(matched_contacts)),
            "matching_documents": [
                {
                    "filename": d["filename"],
                    "file_type": d["file_type"],
                    "page_count": d["page_count"],
                    "summary": d["summary"],
                    "key_facts": d["key_facts"],
                    "relevant_excerpts": d["relevant_excerpts"],
                }
                for d in matched_docs[:4]
            ],
            "remembered_vendor_contacts": [
                {
                    "vendor_name": c["vendor_name"],
                    "vendor_id": c.get("vendor_id"),
                    "contact_person": c.get("contact_person") or DATA_NOT_AVAILABLE,
                    "email": c.get("email") or DATA_NOT_AVAILABLE,
                    "phone": c.get("phone") or DATA_NOT_AVAILABLE,
                    "role_or_trade": c.get("role_or_trade") or DATA_NOT_AVAILABLE,
                    "source_document": c.get("source_doc_name"),
                }
                for c in matched_contacts
            ],
        }
        answer, details_text = enhance_answer_with_llm(
            query=query,
            intent="document_memory_question",
            verified_data=verified_mem,
            fallback_answer=fallback_ans,
            fallback_details=fallback_details,
            llm_client=self.llm,
            use_llm=use_llm,
            job_id=session_id,
        )

        vendors_table = [
            {
                "vendor_id": c.get("vendor_id") or c["contact_id"],
                "vendor_name": c["vendor_name"],
                "contact_person": c.get("contact_person") or DATA_NOT_AVAILABLE,
                "email": c.get("email") or DATA_NOT_AVAILABLE,
                "phone": c.get("phone") or DATA_NOT_AVAILABLE,
                "total_po_value_inr": 0,
                "on_time_display": c.get("role_or_trade") or DATA_NOT_AVAILABLE,
                "prior_history_note": f"Saved from {c.get('source_doc_name', 'Uploaded document')}",
            }
            for c in matched_contacts
        ]

        return ChatQueryResponse(
            currency="INR",
            query_id=query_id,
            session_id=session_id,
            intent="document_memory_question",
            intent_confidence=cls_confidence,
            answer_text=answer,
            details_text=details_text,
            vendors_table=vendors_table,
            pending_count=self.get_pending(session_id).count,
            citations=cites[:10],
            confidence=ConfidenceAssessment(
                score=0.93,
                rationale="Retrieved directly from uploaded documents and vendor contact memory stored in SQLite.",
                missing_data=[],
                requires_human_handoff=False,
            ),
            confidence_label="High confidence",
            log_id=q_log_id,
        )

    def upload_document_to_memory(
        self,
        *,
        filename: str,
        content_bytes: bytes,
        session_id: Optional[str] = None,
        conversation_id: Optional[str] = None,
        use_llm: bool = True,
    ) -> dict[str, Any]:
        sid = session_id or self.default_session_id
        self._ensure_session_job(sid)

        doc_rec = self.doc_memory.ingest_upload(
            filename=filename,
            content_bytes=content_bytes,
            session_id=sid,
            use_llm=use_llm,
        )

        # Track sent budgets OR vendor budget-increase notices contained inside the uploaded document
        stored_doc = self.store.get_uploaded_document(doc_rec.doc_id)
        raw_doc_text = str((stored_doc or {}).get("raw_text") or "")
        budget_alert = detect_and_record_budget_event(
            store=self.store,
            session_id=sid,
            text=raw_doc_text or doc_rec.summary,
            known_vendors=list(self._load_vendor_contacts(sid).values()),
            source_channel="upload",
            source_ref=doc_rec.filename,
            explicit_vendor_name=(
                doc_rec.vendor_contacts[0].vendor_name if len(doc_rec.vendor_contacts) == 1 else None
            ),
            explicit_product=(
                doc_rec.vendor_contacts[0].offered_product if len(doc_rec.vendor_contacts) == 1 else None
            ),
        )

        # Cross-match photo/audio/transcript/doc entities against BOM, POs, floors, and schedule
        media_matches = self.doc_memory.cross_match_project_entities(
            text=raw_doc_text or doc_rec.summary,
            filename=doc_rec.filename,
            file_type=doc_rec.file_type,
        )

        # Build helpful chat card response summarizing the document + remembered vendors
        v_lines = [
            f"- {vc.vendor_name}"
            + (f" ({vc.contact_person})" if vc.contact_person else "")
            + (f" · Quote: {format_inr(vc.quoted_price_inr)}" if vc.quoted_price_inr else "")
            + (f" · Lead: {vc.lead_time_days}d" if vc.lead_time_days else "")
            + (f" · Email: {vc.email}" if vc.email else "")
            + (f" · Phone: {vc.phone}" if vc.phone else "")
            for vc in doc_rec.vendor_contacts
        ]
        f_lines = [f"- {fact}" for fact in doc_rec.structured_facts[:6]]

        ans = f"Memorized **{doc_rec.filename}** ({doc_rec.page_count} page{'s' if doc_rec.page_count != 1 else ''}). {doc_rec.summary}"
        if budget_alert:
            b_summary = format_budget_reminder_summary(budget_alert)
            if budget_alert.get("status") == "PENDING_REMINDER":
                ans += f"\n\n**Budget Increase Alert Saved (Will remind you on return):**\n- {b_summary}"
            else:
                ans += f"\n\n**Sent Budget Tracked in Memory:**\n- {b_summary}"
        if v_lines:
            ans += f"\n\nSaved {len(v_lines)} vendor contact(s) to memory:\n" + "\n".join(v_lines)

        details_parts: list[str] = []
        if f_lines:
            details_parts.append("Key facts saved:\n" + "\n".join(f_lines))
        if v_lines:
            details_parts.append("Vendor contacts memorized:\n" + "\n".join(v_lines))

        email_drafts: list[VendorEmailDraftApproval] = []
        vendors_table_rows: list[dict[str, Any]] = [
            {
                "vendor_id": vc.vendor_name[:12],
                "vendor_name": vc.vendor_name,
                "contact_person": vc.contact_person or DATA_NOT_AVAILABLE,
                "email": vc.email or DATA_NOT_AVAILABLE,
                "phone": vc.phone or DATA_NOT_AVAILABLE,
                "total_po_value_inr": vc.quoted_price_inr or 0,
                "on_time_display": (
                    f"{vc.lead_time_days}d" if vc.lead_time_days else (vc.role_or_trade or DATA_NOT_AVAILABLE)
                ),
                "prior_history_note": f"Saved from {doc_rec.filename}",
            }
            for vc in doc_rec.vendor_contacts
        ]
        extra_cites: list[SourceCitation] = []
        bid_comp_payload = None
        needs_review = bool(media_matches.get("needs_human_review"))
        scope_note = f"Document memorized permanently ({doc_rec.filename}) — ask about any clause, price, email, or phone number anytime."

        if media_matches.get("matched_materials") or media_matches.get("matched_floors") or media_matches.get("action_items"):
            match_lines: list[str] = []
            for mm in media_matches.get("matched_materials", []):
                po_tag = f"PO {mm['po_number']}" if mm.get("po_number") else "PO N/A"
                loc_tag = mm.get("laydown_area") or mm.get("floor_id") or "Floor N/A"
                act_tag = ", ".join(mm.get("activity_ids", [])) or "No linked activity"
                match_lines.append(f"- {mm['material_id']} ({mm['name']}) · {po_tag} · Area/Floor: {loc_tag} · Schedule: {act_tag}")
            if media_matches.get("matched_materials"):
                extra_cites.append(
                    SourceCitation(
                        source_type="json",
                        document="materials_bom.json",
                        locator=f"material_id={media_matches['matched_materials'][0]['material_id']}",
                        excerpt=match_lines[0][:240],
                        verified=True,
                    )
                )
            for mf in media_matches.get("matched_floors", []):
                match_lines.append(f"- Room/Floor Match: {mf['floor_id']} ({mf['name']}) — {mf.get('status') or 'Tracked'}")
            if media_matches.get("matched_floors"):
                extra_cites.append(
                    SourceCitation(
                        source_type="schedule",
                        document="floors.json",
                        locator=f"floor_id={media_matches['matched_floors'][0]['floor_id']}",
                        excerpt=f"Matched {media_matches['matched_floors'][0]['name']}",
                        verified=True,
                    )
                )
            for act in media_matches.get("matched_activities", []):
                match_lines.append(f"- Dependent Work: {act['activity_id']} ({act.get('name')}) · Target Finish: {act.get('finish_date') or 'TBD'}")
            for ai in media_matches.get("action_items", [])[:4]:
                match_lines.append(f"- Action / Update: {ai}")
            if media_matches.get("extracted_dates"):
                match_lines.append(f"- Dates Referenced: {', '.join(format_indian_date(d) for d in media_matches['extracted_dates'])}")
            details_parts.append("Matched Project BOM, Floors & Schedule:\n" + "\n".join(match_lines))
            ans += "\n\n**Matched Project Equipment, Floors & Actions:**\n" + "\n".join(match_lines[:6])

        # If uploaded doc is a multi-vendor quote/list with pricing, immediately evaluate & stage approval draft!
        priced_count = sum(1 for vc in doc_rec.vendor_contacts if vc.quoted_price_inr is not None)
        if len(doc_rec.vendor_contacts) >= 2 and priced_count >= 1:
            job = self.store.get_job(sid)
            as_of_date = str(job["as_of_date"]) if job else "2026-08-10"
            snap = self._build_session_snapshot(sid, job)
            exec_data = build_executive_report_skeleton(
                data_dir=self.data_dir,
                job_snapshot=snap,
                confidence_threshold=self.confidence_threshold,
                usd_inr_rate=self.usd_inr_rate,
            )
            vendors_by_id = self._load_vendor_contacts(sid)
            dec_bundle = build_vendor_decision(
                data_dir=self.data_dir,
                store=self.store,
                session_id=sid,
                query=f"Analyze {doc_rec.filename} and recommend lowest-cost vendor",
                target_entity=None,
                exec_data=exec_data,
                vendors_by_id=vendors_by_id,
                as_of_date=as_of_date,
                doc_filter_id=doc_rec.doc_id,
            )
            if dec_bundle.get("has_decision"):
                ans = f"Memorized **{doc_rec.filename}** and analyzed vendor quotes:\n\n{dec_bundle['answer_text']}"
                if dec_bundle.get("details_text"):
                    details_parts.insert(0, str(dec_bundle["details_text"]))
                email_drafts = list(dec_bundle.get("email_drafts") or [])
                if dec_bundle.get("vendors_table"):
                    vendors_table_rows = list(dec_bundle["vendors_table"])
                bid_comp_payload = dec_bundle.get("bid_comparison")
                extra_cites = list(dec_bundle.get("citations") or [])
                needs_review = bool(dec_bundle.get("needs_human_review"))
                scope_note = (
                    f"Memorized {doc_rec.filename} · Ranked {len(doc_rec.vendor_contacts)} vendors by lowest cost & delivery — "
                    f"outreach draft staged for your approval."
                )

        base_cite = SourceCitation(
            source_type="pdf" if doc_rec.file_type == "pdf" else "json",
            document=f"uploads/{doc_rec.doc_id}",
            locator=f"doc={doc_rec.filename}",
            excerpt=doc_rec.summary[:300],
            verified=True,
        )

        conf_score = 0.65 if needs_review else 0.96
        resp = ChatQueryResponse(
            currency="INR",
            query_id=f"UPL-{uuid.uuid4().hex[:8].upper()}",
            session_id=sid,
            conversation_id=conversation_id,
            intent="vendor_decision" if email_drafts else "document_memory_question",
            intent_confidence=0.98,
            scope_note=scope_note,
            answer_text=ans,
            details_text="\n\n".join(details_parts) if details_parts else None,
            vendors_table=vendors_table_rows,
            bid_comparison=bid_comp_payload,
            email_drafts=email_drafts,
            needs_human_review=needs_review,
            pending_count=self.get_pending(sid).count,
            citations=[base_cite] + extra_cites[:4],
            confidence=ConfidenceAssessment(
                score=conf_score,
                rationale=(
                    f"Saved media {doc_rec.filename}; automated multimodal inspection was offline/inconclusive — flagged for human review."
                    if media_matches.get("unparsed_media")
                    else f"Parsed and memorized {doc_rec.filename} with {len(doc_rec.vendor_contacts)} extracted vendor contact(s)."
                ),
                missing_data=[f"Manual verification needed for {doc_rec.filename}"] if media_matches.get("unparsed_media") else [],
                requires_human_handoff=needs_review,
            ),
            confidence_label=confidence_word(conf_score),
        )
        resp = self._verify_response_provenance(resp)

        # Persist upload turn into conversation history if conversation_id is supplied (or create one)
        if conversation_id:
            conv = self.store.get_conversation(conversation_id)
            if not conv:
                self.store.create_conversation(
                    conversation_id,
                    session_id=sid,
                    title=f"Doc: {doc_rec.filename}"[:44],
                )
            elif conv.get("title") in ("New conversation", "New chat", ""):
                self.store.rename_conversation(conversation_id, f"Doc: {doc_rec.filename}"[:44])
            self.store.append_message(
                f"MSG-U-{uuid.uuid4().hex[:8].upper()}",
                conversation_id,
                role="user",
                content=f"Uploaded document: {doc_rec.filename}",
                payload=None,
            )
            self.store.append_message(
                f"MSG-A-{uuid.uuid4().hex[:8].upper()}",
                conversation_id,
                role="assistant",
                content=resp.answer_text,
                payload=resp.model_dump(),
            )

        mem = self.doc_memory.list_memory(sid)
        return {
            "document": doc_rec.model_dump(),
            "assistant_turn": resp.model_dump(),
            "documents_count": mem["documents_count"],
            "contacts_count": mem["contacts_count"],
        }
