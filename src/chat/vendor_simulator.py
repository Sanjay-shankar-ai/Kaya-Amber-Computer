"""Profile-driven Vendor Reply Simulator, Replanner, and Crash Recovery engine.

Every simulated vendor reply is derived from the vendor's structured `reply_profile`
in `data/vendors.json` (never hardcoded). Supports:
  - confirms_date: returns a delivery date RANGE (earliest / likely / latest) and
    optional expedite quote; recalculates schedule finish range & cost forecast and
    resumes dependent work under an updated plan.
  - vague_reply: returns an unspecific response with NO binding dates; never invents
    a date; drafts a pointed follow-up email requiring human approval.
  - asks_for_info: requests specific engineering clarification from the vendor profile;
    creates a pending item and drafts a clarification reply requiring human approval.
  - silent: once the simulated date passes `reply_by_date` without a response, drafts
    an escalation reminder requiring human approval.

Crash recovery (`recover_in_flight_work`):
  - Resumes any approval left in `APPROVED_PENDING_SEND` (process killed between
    human approval and email dispatch) via IdempotencyGuard — guaranteeing zero
    duplicate sends even if the crash happened right after writing to the outbox.
  - Reloads all `WAITING` vendor replies and emits a plain-language recovery notice
    ("Resumed where it left off").
"""
from __future__ import annotations

import hashlib
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from src.schemas.chat import VendorEmailDraftApproval
from src.storage.pg_workspace import ws_read_json, ws_write_file
from src.schemas.common import SourceCitation, utc_now_iso
from src.schemas.governance import ApprovalRequest
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.storage.idempotency import IdempotencyGuard
from src.tools.side_effects import send_vendor_email
from src.utils.formatting import format_indian_date, format_inr


def _add_days(iso_date: str, days: int) -> str:
    return (date.fromisoformat(iso_date[:10]) + timedelta(days=days)).isoformat()


def _stable_id(prefix: str, key: str) -> str:
    return f"{prefix}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:8].upper()}"


def _load_json_dict(path: Path, key_field: str) -> dict[str, dict[str, Any]]:
    rows = ws_read_json(path.parent, path.name, []) or []
    return {str(r[key_field]): r for r in rows}


def _load_project_meta(data_dir: Path) -> dict[str, Any]:
    return ws_read_json(data_dir, "project.json", {}) or {}


def process_vendor_replies_for_day(
    *,
    data_dir: Path,
    store: StateStore,
    action_logger: ActionLogger,
    session_id: str,
    sim_day: int,
    as_of_date: str,
) -> list[dict[str, Any]]:
    """Evaluate all WAITING vendor follow-ups against vendor profiles for the current simulated day."""
    waiting_rows = store.list_waiting_replies(job_id=session_id, status="WAITING")
    if not waiting_rows:
        return []

    vendors = _load_json_dict(data_dir / "vendors.json", "vendor_id")
    materials = _load_json_dict(data_dir / "materials_bom.json", "material_id")
    delays = _load_json_dict(data_dir / "delay_events.json", "material_id")
    project = _load_project_meta(data_dir)
    delay_rate_inr = int(project.get("delay_cost_rate_per_day_inr") or 155_000)
    contract_finish = str(project.get("contract_finish_date") or "2027-05-30")

    processed_outcomes: list[dict[str, Any]] = []

    for w in waiting_rows:
        vendor_id = w["vendor_id"]
        vendor_name = w["vendor_name"]
        material_id = w["material_id"]
        material_name = w["material_name"]
        po_number = w["po_number"]
        sent_day = int(w["sent_sim_day"])
        reply_by = str(w["reply_by_date"])

        v = vendors.get(vendor_id) or {}
        profile = v.get("reply_profile") or {
            "behavior": "vague_reply",
            "typical_response_days": 2,
            "expedite_available": False,
        }
        behavior = str(profile.get("behavior") or "vague_reply")
        resp_days = profile.get("typical_response_days")
        mat = materials.get(material_id) or {}
        dly = delays.get(material_id)

        # Case 1: Vendor is silent (or hasn't replied yet) and reply-by date has passed -> draft reminder
        if behavior == "silent" or (resp_days is None and as_of_date > reply_by):
            if as_of_date <= reply_by:
                continue  # Still within reply window; keep waiting
            reminder_idem = f"vendor_reminder|{material_id}|{vendor_id}|{as_of_date}"
            reminder_ap_id = _stable_id("APR", reminder_idem)
            new_deadline = _add_days(as_of_date, 2)
            subject = f"REMINDER: Overdue Delivery Confirmation — {material_name} ({material_id})"
            body = (
                f"Hello {vendor_name} Project Team,\n\n"
                f"We did not receive a response by our {format_indian_date(reply_by)} deadline regarding "
                f"{material_name} ({material_id}, {po_number}).\n\n"
                f"Because this item affects our Project Alpha schedule, please reply by {format_indian_date(new_deadline)} "
                f"with an earliest, likely, and latest delivery window (and any expedite option in INR, excl. GST).\n\n"
                f"Best regards,\n"
                f"Project Alpha Procurement Team"
            )
            why = (
                f"No reply arrived from {vendor_name} ({vendor_id}) by {format_indian_date(reply_by)} "
                f"for {material_name} ({material_id}). A reminder draft is ready for your approval."
            )
            cite = SourceCitation(
                source_type="email",
                document=f"emails/outbox/OUT-{hashlib.sha256(w['idempotency_key'].encode('utf-8')).hexdigest()[:10].upper()}.json",
                locator=f"wait_id={w['wait_id']}",
                excerpt=f"Sent on {format_indian_date(w['sent_date'])}; reply-by {format_indian_date(reply_by)} elapsed without vendor response.",
                verified=True,
            )
            draft = VendorEmailDraftApproval(
                approval_id=reminder_ap_id,
                material_id=material_id,
                material_name=material_name,
                quantity_display=f"{mat.get('quantity', 1)} {mat.get('unit', 'unit')}",
                po_number=po_number,
                vendor_id=vendor_id,
                vendor_name=vendor_name,
                to_email=w["to_email"],
                subject=subject,
                body=body,
                why=why,
                response_deadline=new_deadline,
                idempotency_key=reminder_idem,
                confidence=0.90,
                irreversible=True,
                needs_human_review=False,
                missing_contact=False,
                status="PENDING",
                citations=[cite],
            )
            if not store.get_approval(reminder_ap_id):
                store.create_approval(
                    ApprovalRequest(
                        approval_id=reminder_ap_id,
                        job_id=session_id,
                        step_id=material_id,
                        reason="irreversible_action",
                        idempotency_key=reminder_idem,
                        summary=f"Send reminder to {vendor_name} ({vendor_id}) on {material_name} ({material_id})",
                        proposed_action={
                            "action_type": "send_email",
                            "material_id": material_id,
                            "material_name": material_name,
                            "vendor_id": vendor_id,
                            "vendor_name": vendor_name,
                            "to_email": w["to_email"],
                            "po_number": po_number,
                            "why": why,
                            "idempotency_key": reminder_idem,
                            "draft": draft.model_dump(),
                        },
                        citations=[cite],
                        confidence=0.90,
                        status="PENDING",
                    )
                )
            replan_text = (
                f"{vendor_name} did not reply by {format_indian_date(reply_by)}. "
                f"No delivery date was assumed or invented. A reminder email is waiting for your approval, "
                f"while independent project tasks continue unaffected."
            )
            store.update_waiting_reply(
                w["wait_id"],
                status="OVERDUE_REMINDER_DRAFTED",
                reply_outcome="silent_overdue",
                replan_summary=replan_text,
            )
            action_logger.log(
                job_id=session_id,
                simulated_day=sim_day,
                actor="vendor_reply_simulator",
                action_type="vendor_silence_reminder_drafted",
                status="EXECUTED",
                request={"wait_id": w["wait_id"], "vendor_id": vendor_id, "material_id": material_id},
                response={"reminder_approval_id": reminder_ap_id, "reply_by_date": reply_by},
            )
            processed_outcomes.append({
                "wait_id": w["wait_id"],
                "outcome": "silent_overdue",
                "vendor_name": vendor_name,
                "material_id": material_id,
                "reminder_approval_id": reminder_ap_id,
                "replan_summary": replan_text,
            })
            continue

        # Not yet time for this vendor to reply
        if resp_days is not None and sim_day < sent_day + int(resp_days):
            continue

        email_id = _stable_id("EML-REP", f"{w['wait_id']}|{sim_day}")
        event_id = _stable_id("EVT-REP", f"{w['wait_id']}|{sim_day}")

        # Case 2: Vendor confirms a delivery date RANGE (never a single guess!)
        if behavior == "confirms_date":
            base_earliest = (dly or {}).get("forecast_earliest") or mat.get("required_on_site_date") or _add_days(as_of_date, 120)
            base_likely = (dly or {}).get("forecast_likely") or _add_days(base_earliest, 14)
            base_latest = (dly or {}).get("forecast_latest") or _add_days(base_likely, 14)
            exp_avail = bool(profile.get("expedite_available"))
            exp_saved = int(profile.get("expedite_days_saved") or 0)
            exp_cost = int(profile.get("expedite_cost_inr") or 0)

            if exp_avail and exp_saved > 0:
                new_earliest = _add_days(base_earliest, -exp_saved)
                new_likely = _add_days(base_likely, -exp_saved)
                new_latest = _add_days(base_latest, -exp_saved)
                req_date = str(mat.get("required_on_site_date") or base_earliest)
                remaining_slip = max(0, (date.fromisoformat(new_likely) - date.fromisoformat(req_date)).days)
                gross_delay_savings = exp_saved * delay_rate_inr
                net_savings = gross_delay_savings - exp_cost
                new_finish_likely = _add_days(contract_finish, remaining_slip)
                new_finish_earliest = _add_days(new_finish_likely, -10)
                new_finish_latest = _add_days(new_finish_likely, 14)

                subject = (
                    f"RE: {material_name} ({material_id}) — Confirmed Window "
                    f"{format_indian_date(new_earliest)} to {format_indian_date(new_latest)}"
                )
                body = (
                    f"Hello Project Alpha Team,\n\n"
                    f"Thank you for following up on {material_name} ({material_id}, {po_number}). "
                    f"We reviewed our factory build schedule:\n"
                    f"- Standard delivery window remains {format_indian_date(base_earliest)} to {format_indian_date(base_latest)} "
                    f"(likely {format_indian_date(base_likely)}).\n"
                    f"- Expedite option (+{format_inr(exp_cost)} excl. GST): recovers {exp_saved} days, moving delivery to "
                    f"{format_indian_date(new_earliest)} – {format_indian_date(new_latest)} (likely {format_indian_date(new_likely)}).\n\n"
                    f"Please let us know if you would like to lock the expedited slot.\n\n"
                    f"Regards,\n{vendor_name}"
                )
                updated_range = {
                    "earliest": new_earliest,
                    "likely": new_likely,
                    "latest": new_latest,
                    "confidence": 0.86,
                    "confidence_label": "High confidence",
                    "expedite_cost_inr": exp_cost,
                    "days_recovered": exp_saved,
                    "recalculated_project_finish_range": {
                        "earliest": new_finish_earliest,
                        "likely": new_finish_likely,
                        "latest": new_finish_latest,
                    },
                    "net_cost_impact_inr": -net_savings,
                }
                replan_text = (
                    f"{vendor_name} confirmed a revised delivery window of {format_indian_date(new_earliest)} to "
                    f"{format_indian_date(new_latest)} (likely {format_indian_date(new_likely)}, High confidence) "
                    f"with a {format_inr(exp_cost)} expedite option recovering {exp_saved} days. "
                    f"Recalculated project finish moves to {format_indian_date(new_finish_earliest)} – "
                    f"{format_indian_date(new_finish_latest)} (likely {format_indian_date(new_finish_likely)}), "
                    f"saving an estimated {format_inr(max(0, net_savings))} net of expedite fees. "
                    f"Dependent installation steps are updated; independent site work continues on plan."
                )
            else:
                new_earliest, new_likely, new_latest = base_earliest, base_likely, base_latest
                subject = (
                    f"RE: {material_name} ({material_id}) — Delivery Window Confirmed "
                    f"{format_indian_date(new_earliest)} to {format_indian_date(new_latest)}"
                )
                body = (
                    f"Hello Project Alpha Team,\n\n"
                    f"We confirm our delivery window for {material_name} ({material_id}, {po_number}) is "
                    f"{format_indian_date(new_earliest)} to {format_indian_date(new_latest)} "
                    f"(likely {format_indian_date(new_likely)}).\n\n"
                    f"Regards,\n{vendor_name}"
                )
                updated_range = {
                    "earliest": new_earliest,
                    "likely": new_likely,
                    "latest": new_latest,
                    "confidence": 0.84,
                    "confidence_label": "High confidence",
                    "expedite_cost_inr": 0,
                    "days_recovered": 0,
                }
                replan_text = (
                    f"{vendor_name} confirmed a delivery window of {format_indian_date(new_earliest)} to "
                    f"{format_indian_date(new_latest)} (likely {format_indian_date(new_likely)}, High confidence). "
                    f"Dependent steps are now unblocked and replanned around this confirmed window."
                )

            email_obj = {
                "email_id": email_id,
                "date": as_of_date,
                "sim_day": sim_day,
                "from": w["to_email"],
                "to": "procurement@ambercomputer.in",
                "vendor_id": vendor_id,
                "vendor_name": vendor_name,
                "related_entities": [material_id, po_number],
                "subject": subject,
                "body": body,
                "reply_outcome": "confirmed_range",
                "updated_range": updated_range,
                "replan_summary": replan_text,
            }
            ws_write_file(data_dir, f"emails/inbox/{email_id}.json", text_content=json.dumps(email_obj, indent=2))
            store.update_waiting_reply(
                w["wait_id"],
                status="REPLIED",
                reply_outcome="confirmed_range",
                vendor_reply=email_obj,
                updated_range=updated_range,
                replan_summary=replan_text,
            )
            store.record_event_if_new(
                event_id=event_id,
                job_id=session_id,
                simulated_day=sim_day,
                event_type="vendor_reply",
                description=replan_text,
                payload={
                    "vendor_id": vendor_id,
                    "vendor_name": vendor_name,
                    "material_id": material_id,
                    "material_name": material_name,
                    "reply_outcome": "confirmed_range",
                    "updated_range": updated_range,
                    "replan_summary": replan_text,
                    "email": email_obj,
                },
            )
            store.upsert_vendor_note(
                vendor_id=vendor_id,
                vendor_name=vendor_name,
                note=f"Confirmed range {format_indian_date(new_earliest)}–{format_indian_date(new_latest)} for {material_id}",
                sim_day=sim_day,
                avg_reply_days=float(max(1, sim_day - sent_day)),
            )
            action_logger.log(
                job_id=session_id,
                simulated_day=sim_day,
                actor="vendor_reply_simulator",
                action_type="vendor_reply_replanned",
                status="EXECUTED",
                request={"wait_id": w["wait_id"], "vendor_id": vendor_id, "behavior": behavior},
                response={"email_id": email_id, "updated_range": updated_range},
            )
            processed_outcomes.append({
                "wait_id": w["wait_id"],
                "outcome": "confirmed_range",
                "vendor_name": vendor_name,
                "material_id": material_id,
                "updated_range": updated_range,
                "replan_summary": replan_text,
            })
            continue

        # Case 3: Vague reply OR asks for info -> NEVER invent a date; draft follow-up for human approval!
        is_info_req = behavior == "asks_for_info"
        clarification = str(
            profile.get("clarification_needed")
            or "Please confirm final site connection details before we commit to a fabrication slot."
        )
        if is_info_req:
            subject = f"RE: {material_name} ({material_id}) — Engineering Clarification Needed"
            body = (
                f"Hello Project Alpha Team,\n\n"
                f"Before we can issue a binding delivery window for {material_name} ({material_id}, {po_number}), "
                f"our engineering team needs one clarification:\n"
                f"- {clarification}\n\n"
                f"Once you confirm, we will send earliest/likely/latest ship dates.\n\n"
                f"Regards,\n{vendor_name}"
            )
            outcome_code = "asks_for_info"
            replan_text = (
                f"{vendor_name} replied asking for more information before committing to delivery dates: "
                f"{clarification} No delivery date was invented. A clarification reply draft is ready for your approval."
            )
            followup_subject = f"Clarification & Date Request: {material_name} ({material_id})"
            followup_body = (
                f"Hello {vendor_name} Engineering Team,\n\n"
                f"Thank you for your reply on {material_name} ({material_id}, {po_number}). "
                f"Regarding your question ({clarification}), please review the project specification requirements "
                f"and confirm an earliest, likely, and latest delivery range by {format_indian_date(_add_days(as_of_date, 2))}.\n\n"
                f"Best regards,\nProject Alpha Procurement Team"
            )
        else:
            subject = f"RE: {material_name} ({material_id}) — Reviewing Schedule"
            body = (
                f"Hello Project Alpha Team,\n\n"
                f"Thanks for checking in on {material_name} ({material_id}). Our production planners are still "
                f"reviewing shop capacity and hope to share an update sometime soon.\n\n"
                f"Regards,\n{vendor_name}"
            )
            outcome_code = "vague_reply"
            replan_text = (
                f"{vendor_name} sent a vague reply with no binding delivery dates for {material_name} ({material_id}). "
                f"Amber did not invent a date. A follow-up requesting firm earliest/likely/latest dates is ready for your approval."
            )
            followup_subject = f"Firm Delivery Window Needed: {material_name} ({material_id})"
            followup_body = (
                f"Hello {vendor_name} Project Team,\n\n"
                f"Thank you for acknowledging our message on {material_name} ({material_id}, {po_number}). "
                f"Because your reply did not include concrete dates, we cannot update our installation schedule. "
                f"Please reply by {format_indian_date(_add_days(as_of_date, 2))} with a firm earliest, likely, and latest delivery window.\n\n"
                f"Best regards,\nProject Alpha Procurement Team"
            )

        email_obj = {
            "email_id": email_id,
            "date": as_of_date,
            "sim_day": sim_day,
            "from": w["to_email"],
            "to": "procurement@ambercomputer.in",
            "vendor_id": vendor_id,
            "vendor_name": vendor_name,
            "related_entities": [material_id, po_number],
            "subject": subject,
            "body": body,
            "reply_outcome": outcome_code,
            "updated_range": None,  # NEVER invent dates on vague/info replies!
            "replan_summary": replan_text,
        }
        ws_write_file(data_dir, f"emails/inbox/{email_id}.json", text_content=json.dumps(email_obj, indent=2))

        # Draft follow-up requiring human approval
        fu_idem = f"vendor_followup_after_{outcome_code}|{material_id}|{vendor_id}|{as_of_date}"
        fu_ap_id = _stable_id("APR", fu_idem)
        cite = SourceCitation(
            source_type="email",
            document=f"emails/inbox/{email_id}.json",
            locator=f"email_id={email_id}",
            excerpt=body[:200],
            verified=True,
        )
        fu_draft = VendorEmailDraftApproval(
            approval_id=fu_ap_id,
            material_id=material_id,
            material_name=material_name,
            quantity_display=f"{mat.get('quantity', 1)} {mat.get('unit', 'unit')}",
            po_number=po_number,
            vendor_id=vendor_id,
            vendor_name=vendor_name,
            to_email=w["to_email"],
            subject=followup_subject,
            body=followup_body,
            why=replan_text,
            response_deadline=_add_days(as_of_date, 2),
            idempotency_key=fu_idem,
            confidence=0.88,
            irreversible=True,
            needs_human_review=True,
            missing_contact=False,
            human_review_prompt=replan_text,
            status="PENDING",
            citations=[cite],
        )
        if not store.get_approval(fu_ap_id):
            store.create_approval(
                ApprovalRequest(
                    approval_id=fu_ap_id,
                    job_id=session_id,
                    step_id=material_id,
                    reason="irreversible_action",
                    idempotency_key=fu_idem,
                    summary=f"Follow up with {vendor_name} ({vendor_id}) after {outcome_code.replace('_', ' ')}",
                    proposed_action={
                        "action_type": "send_email",
                        "material_id": material_id,
                        "material_name": material_name,
                        "vendor_id": vendor_id,
                        "vendor_name": vendor_name,
                        "to_email": w["to_email"],
                        "po_number": po_number,
                        "why": replan_text,
                        "idempotency_key": fu_idem,
                        "draft": fu_draft.model_dump(),
                    },
                    citations=[cite],
                    confidence=0.88,
                    status="PENDING",
                )
            )

        store.update_waiting_reply(
            w["wait_id"],
            status="REPLIED",
            reply_outcome=outcome_code,
            vendor_reply=email_obj,
            updated_range=None,
            replan_summary=replan_text,
        )
        store.record_event_if_new(
            event_id=event_id,
            job_id=session_id,
            simulated_day=sim_day,
            event_type="vendor_reply",
            description=replan_text,
            payload={
                "vendor_id": vendor_id,
                "vendor_name": vendor_name,
                "material_id": material_id,
                "material_name": material_name,
                "reply_outcome": outcome_code,
                "updated_range": None,
                "replan_summary": replan_text,
                "followup_approval_id": fu_ap_id,
                "email": email_obj,
            },
        )
        action_logger.log(
            job_id=session_id,
            simulated_day=sim_day,
            actor="vendor_reply_simulator",
            action_type=f"vendor_reply_{outcome_code}",
            status="EXECUTED",
            request={"wait_id": w["wait_id"], "vendor_id": vendor_id, "behavior": behavior},
            response={"email_id": email_id, "followup_approval_id": fu_ap_id},
        )
        processed_outcomes.append({
            "wait_id": w["wait_id"],
            "outcome": outcome_code,
            "vendor_name": vendor_name,
            "material_id": material_id,
            "updated_range": None,
            "followup_approval_id": fu_ap_id,
            "replan_summary": replan_text,
        })

    return processed_outcomes


def recover_in_flight_work(
    *,
    data_dir: Path,
    store: StateStore,
    action_logger: ActionLogger,
    session_id: str,
) -> dict[str, Any]:
    """Recover cleanly after a crash or process restart without ever duplicating a sent email.

    Handles both crash windows:
      1. Crash between 'email approved' (APPROVED_PENDING_SEND) and 'email sent':
         completes dispatch through IdempotencyGuard — if already executed prior to crash,
         reuses the existing receipt and prevents any duplicate send.
      2. Crash between 'email sent' and 'vendor reply received':
         reloads all WAITING vendor replies from SQLite and prepares a plain-language
         'Resumed where it left off' status message.
    """
    job = store.get_job(session_id)
    if not job:
        return {
            "resumed": False,
            "badge": None,
            "summary": None,
            "recovered_sends": 0,
            "duplicates_prevented": 0,
            "waiting_items": [],
        }

    sim_day = int(job["current_sim_day"])
    as_of_date = str(job["as_of_date"])
    guard = IdempotencyGuard(store, action_logger)

    recovered_sends = 0
    duplicates_prevented = 0
    recovered_names: list[str] = []

    # 1. Recover any approvals left in APPROVED_PENDING_SEND (mid-dispatch crash)
    in_flight_approvals = store.list_approvals(session_id, status="APPROVED_PENDING_SEND")
    for ap in in_flight_approvals:
        pa = dict(ap.proposed_action or {})
        draft = dict(pa.get("draft") or {})
        override = store.get_approval_override(ap.approval_id) or {}

        material_id = str(pa.get("material_id") or draft.get("material_id") or ap.step_id)
        material_name = str(pa.get("material_name") or draft.get("material_name") or material_id)
        vendor_id = str(pa.get("vendor_id") or draft.get("vendor_id") or "UNKNOWN")
        vendor_name = str(pa.get("vendor_name") or draft.get("vendor_name") or "Vendor")
        to_email = str(pa.get("to_email") or draft.get("to_email") or "").strip()
        po_number = str(pa.get("po_number") or draft.get("po_number") or "PO pending release")
        idem_key = str(ap.idempotency_key or pa.get("idempotency_key") or ap.approval_id)
        subject = str(override.get("edited_subject") or draft.get("subject") or ap.summary).strip()
        body = str(override.get("edited_body") or draft.get("body") or "").strip()
        reply_by = str(draft.get("response_deadline") or _add_days(as_of_date, 2))

        if not to_email:
            continue

        was_executed, effect_resp = guard.execute_once(
            job_id=session_id,
            step_id=ap.approval_id,
            simulated_day=sim_day,
            actor="crash_recovery",
            action_type="send_email",
            idempotency_key=idem_key,
            request={
                "to": to_email,
                "vendor_id": vendor_id,
                "vendor_name": vendor_name,
                "material_id": material_id,
                "subject": subject,
                "body": body,
                "recovered_after_restart": True,
            },
            approval_id=ap.approval_id,
            effect_fn=lambda _to=to_email, _subj=subject, _body=body, _vid=vendor_id, _vname=vendor_name, _mid=material_id, _ik=idem_key: send_vendor_email(
                data_dir,
                to_email=_to,
                vendor_id=_vid,
                vendor_name=_vname,
                subject=_subj,
                body=_body,
                related_entity=_mid,
                simulated_day=sim_day,
                idempotency_key=_ik,
            ),
        )
        receipt = guard.get_executed_receipt(idem_key)
        log_id = receipt["log_id"] if receipt else None
        msg_id = (effect_resp or {}).get("email_id")

        if was_executed:
            recovered_sends += 1
        else:
            duplicates_prevented += 1

        store.decide_approval(
            ap.approval_id,
            status="APPROVED",
            human_note=f"Completed after restart recovery (Log #{log_id})",
            override_payload={"sent_log_id": log_id, "sent_message_id": msg_id},
        )
        store.create_waiting_reply(
            wait_id=_stable_id("WAIT", idem_key),
            job_id=session_id,
            approval_id=ap.approval_id,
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
        recovered_names.append(f"{material_name} ({material_id})")

    # 2. Gather currently WAITING vendor replies
    waiting = store.list_waiting_replies(job_id=session_id, status="WAITING")
    has_recovery_context = bool(recovered_sends or duplicates_prevented or waiting)

    if not has_recovery_context:
        return {
            "resumed": False,
            "badge": None,
            "summary": None,
            "recovered_sends": 0,
            "duplicates_prevented": 0,
            "waiting_items": [],
        }

    parts: list[str] = []
    if waiting:
        first = waiting[0]
        if len(waiting) == 1:
            parts.append(
                f"I was waiting for {first['vendor_name']}'s reply on {first['material_name']} ({first['material_id']}); "
                f"nothing was sent twice."
            )
        else:
            item_list = ", ".join(f"{w['material_name']} ({w['material_id']})" for w in waiting[:3])
            parts.append(
                f"I was waiting for vendor replies on {len(waiting)} items ({item_list}); nothing was sent twice."
            )
    elif recovered_names:
        parts.append(
            f"Finished sending your approved follow-up for {', '.join(recovered_names[:2])} and moved to waiting for the vendor's reply; nothing was sent twice."
        )

    summary = " ".join(parts)
    action_logger.log(
        job_id=session_id,
        simulated_day=sim_day,
        actor="crash_recovery",
        action_type="state_recovered",
        status="EXECUTED",
        request={"session_id": session_id},
        response={
            "recovered_sends": recovered_sends,
            "duplicates_prevented": duplicates_prevented,
            "waiting_count": len(waiting),
            "summary": summary,
        },
    )
    return {
        "resumed": True,
        "badge": "Resumed where it left off",
        "summary": summary,
        "recovered_sends": recovered_sends,
        "duplicates_prevented": duplicates_prevented,
        "waiting_items": waiting,
    }
