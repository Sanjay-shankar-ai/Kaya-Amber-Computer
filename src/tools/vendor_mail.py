"""Vendor Mail, Multi-Vendor RFQ Barrier, Quotation Ingest & Payment Approval Service.

Backed strictly by Supabase PostgreSQL 17 (`project_emails`, `vendor_quotations`,
`rfq_barriers`, `payment_approvals`, `purchase_orders`, `processed_events`, `approvals`).
Used identically by:
  - FastMCP Gateway tools (`src/mcp_gateway.py`)
  - FastAPI Vendor Mail REST endpoints (`src/api/routes/vendor_mail.py`)
  - Amber Unified Orchestrator (`1.1 -> 1.2 -> 1.3`) & APScheduler
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from src.orchestrator.conflict_resolver import resolve_vendor_quotes_conflict
from src.schemas.common import SourceCitation, utc_now_iso
from src.schemas.governance import ApprovalRequest
from src.storage.db import StateStore
from src.storage.pg_workspace import ws_read_json, ws_write_file
from src.utils.formatting import format_inr


def _load_vendor_map(data_dir: Path | str) -> dict[str, dict[str, Any]]:
    raw = ws_read_json(data_dir, "vendors.json", []) or []
    return {str(v["vendor_id"]).upper(): dict(v) for v in raw}


def send_rfq_batch(
    store: StateStore,
    data_dir: Path | str,
    *,
    job_id: str,
    session_id: str,
    package_or_item: str,
    vendor_ids: list[str],
    budget_limit_inr: Optional[int] = None,
    deadline_date: Optional[str] = None,
    due_sim_day: Optional[int] = None,
    sim_day: int = 1,
    as_of_date: str = "2026-08-10",
    rfq_batch_id: Optional[str] = None,
) -> dict[str, Any]:
    """Open a Multi-Vendor RFQ Barrier and dispatch RFQ emails to every invited vendor."""
    vmap = _load_vendor_map(data_dir)
    clean_vids = [v.strip().upper() for v in vendor_ids if v.strip().upper() in vmap]
    if not clean_vids:
        raise ValueError(f"No valid vendor_ids found from {vendor_ids}")

    batch_id = rfq_batch_id or f"RFQ-{uuid.uuid4().hex[:8].upper()}"
    barrier = store.upsert_rfq_barrier(
        rfq_batch_id=batch_id,
        job_id=job_id,
        session_id=session_id,
        package_or_item=package_or_item,
        expected_vendor_ids=clean_vids,
        budget_limit_inr=budget_limit_inr,
        deadline_date=deadline_date,
        due_sim_day=due_sim_day,
        status="WAITING_ALL_QUOTES",
    )

    sent_emails: list[dict[str, Any]] = []
    for vid in clean_vids:
        v = vmap[vid]
        vname = str(v["vendor_name"])
        to_email = str(v.get("email") or "")
        subj = f"RFQ [{batch_id}]: Quotation Request — {package_or_item}"
        body = (
            f"Dear {v.get('contact_name') or vname} Team,\n\n"
            f"Please submit your formal commercial & technical quotation for:\n"
            f"  - Scope / Package: {package_or_item}\n"
            + (f"  - Budget Ceiling Reference: {format_inr(budget_limit_inr)} (excl. GST)\n" if budget_limit_inr else "")
            + (f"  - Required Delivery Deadline: {deadline_date}\n" if deadline_date else "")
            + "\nKindly reply in Vendor Mail with your quoted price (INR), delivery lead time (days), "
            "and full specification compliance confirmation.\n\n"
            "Regards,\nAmber Computer — Project Alpha Procurement"
        )
        idem = hashlib.sha256(f"rfq|{batch_id}|{vid}".encode("utf-8")).hexdigest()[:12].upper()
        email_id = f"RFQ-{idem}"
        thread_id = f"THR-{batch_id}-{vid}"
        eml_record = {
            "email_id": email_id,
            "thread_id": thread_id,
            "job_id": job_id,
            "rfq_batch_id": batch_id,
            "message_type": "OUTBOUND_RFQ",
            "simulated_day": sim_day,
            "date": as_of_date,
            "sent_at": utc_now_iso(),
            "from": "procurement@ambercomputer.in",
            "to": to_email,
            "vendor_id": vid,
            "vendor_name": vname,
            "related_entities": [package_or_item, batch_id],
            "subject": subj,
            "body": body,
        }
        ws_write_file(data_dir, f"emails/outbox/{email_id}.json", text_content=json.dumps(eml_record, indent=2))
        saved = store.upsert_project_email(
            email_id=email_id,
            folder="outbox",
            vendor_id=vid,
            subject=subj,
            email_date=as_of_date,
            rel_path=f"emails/outbox/{email_id}.json",
            data=eml_record,
            thread_id=thread_id,
            job_id=job_id,
            message_type="OUTBOUND_RFQ",
            read_status="SENT",
        )
        sent_emails.append(saved)

    return {"barrier": barrier, "sent_emails": sent_emails, "rfq_batch_id": batch_id}


def parse_quotation_fields_from_text(body: str) -> dict[str, Any]:
    """Extract rupee price, delivery days, ISO date, and spec flags from plain-text Vendor Mail."""
    low = (body or "").lower()
    amt_inr: Optional[int] = None
    m_cr = re.search(r"(?:₹|rs\.?|inr)\s*(\d+(?:\.\d+)?)\s*(?:cr|crore)", low)
    m_l = re.search(r"(?:₹|rs\.?|inr)\s*(\d+(?:\.\d+)?)\s*(?:l\b|lac|lakh|lakhs)", low)
    m_raw = re.search(r"(?:₹|rs\.?|inr)\s*([\d,]{4,})", low)
    if m_cr:
        amt_inr = int(float(m_cr.group(1)) * 10_000_000)
    elif m_l:
        amt_inr = int(float(m_l.group(1)) * 100_000)
    elif m_raw:
        amt_inr = int(m_raw.group(1).replace(",", ""))

    m_days = re.search(r"(\d+)\s*(?:days|day|d\b)", low)
    ddays = int(m_days.group(1)) if m_days else None

    m_date = re.search(r"\b(20\d{2}-\d{2}-\d{2})\b", body or "")
    pdate = m_date.group(1) if m_date else None

    spec_ok = not any(
        bad in low
        for bad in ("does not meet", "non-compliant", "deviation", "fails spec", "excluded seismic", "missing arc")
    )
    return {
        "quoted_amount_inr": amt_inr,
        "delivery_days": ddays,
        "proposed_delivery_date": pdate,
        "spec_compliant": spec_ok,
    }


def ingest_vendor_quotation_reply(
    store: StateStore,
    data_dir: Path | str,
    *,
    vendor_id: str,
    subject: str,
    body: str,
    quoted_amount_inr: Optional[int] = None,
    delivery_days: Optional[int] = None,
    proposed_delivery_date: Optional[str] = None,
    specs_summary: str = "",
    spec_compliant: Optional[bool] = None,
    rfq_batch_id: Optional[str] = None,
    job_id: Optional[str] = None,
    sim_day: Optional[int] = None,
    as_of_date: Optional[str] = None,
) -> dict[str, Any]:
    """Persist an inbound Vendor Mail quotation/revision into PostgreSQL, update RFQ barrier, and wake/replan if ready."""
    vmap = _load_vendor_map(data_dir)
    vid = vendor_id.strip().upper()
    vendor = vmap.get(vid) or {"vendor_id": vid, "vendor_name": vid, "email": f"sales@{vid.lower()}.in"}
    vname = str(vendor["vendor_name"])

    # Resolve target RFQ barrier & job automatically if omitted
    barriers = store.list_rfq_barriers(job_id=job_id)
    target_barrier: Optional[dict[str, Any]] = None
    if rfq_batch_id:
        target_barrier = next((b for b in barriers if b["rfq_batch_id"] == rfq_batch_id), None)
    if target_barrier is None:
        target_barrier = next(
            (b for b in barriers if vid in [str(x).upper() for x in b.get("expected_vendor_ids", [])]),
            barriers[0] if barriers else None,
        )

    eff_batch_id = rfq_batch_id or (target_barrier["rfq_batch_id"] if target_barrier else "RFQ-DIRECT")
    eff_job_id = job_id or (target_barrier["job_id"] if target_barrier else "CHAT-ALPHA-MAIN")
    job = store.get_job(eff_job_id) or store.create_job(
        job_id=eff_job_id,
        objective="Vendor quotation procurement tracking",
        as_of_date=as_of_date or "2026-08-10",
        sim_day=sim_day or 1,
    )
    eff_day = int(sim_day if sim_day is not None else job["current_sim_day"])
    eff_date = as_of_date or str(job["as_of_date"])

    parsed = parse_quotation_fields_from_text(body)
    amt = quoted_amount_inr if quoted_amount_inr is not None else (parsed["quoted_amount_inr"] or 0)
    ddays = delivery_days if delivery_days is not None else parsed["delivery_days"]
    pdate = proposed_delivery_date or parsed["proposed_delivery_date"]
    if not pdate and ddays is not None:
        try:
            pdate = (date.fromisoformat(eff_date[:10]) + timedelta(days=int(ddays))).isoformat()
        except ValueError:
            pdate = None
    spec_ok = parsed["spec_compliant"] if spec_compliant is None else bool(spec_compliant)

    # Check if this vendor already had an active quote so we classify price revisions cleanly
    existing_quotes = [
        q
        for q in store.list_vendor_quotations(rfq_batch_id=eff_batch_id, vendor_id=vid, active_only=True)
    ]
    is_revision = len(existing_quotes) > 0
    email_id = f"IN-{uuid.uuid4().hex[:8].upper()}"
    thread_id = f"THR-{eff_batch_id}-{vid}"
    msg_type = "INBOUND_PRICE_REVISION" if is_revision else "INBOUND_QUOTATION"

    eml_record = {
        "email_id": email_id,
        "thread_id": thread_id,
        "job_id": eff_job_id,
        "rfq_batch_id": eff_batch_id,
        "message_type": msg_type,
        "simulated_day": eff_day,
        "date": eff_date,
        "from": str(vendor.get("email") or ""),
        "to": "procurement@ambercomputer.in",
        "vendor_id": vid,
        "vendor_name": vname,
        "related_entities": [eff_batch_id, target_barrier["package_or_item"] if target_barrier else "Procurement"],
        "subject": subject,
        "body": body,
    }
    ws_write_file(data_dir, f"emails/inbox/{email_id}.json", text_content=json.dumps(eml_record, indent=2))
    saved_email = store.upsert_project_email(
        email_id=email_id,
        folder="inbox",
        vendor_id=vid,
        subject=subject,
        email_date=eff_date,
        rel_path=f"emails/inbox/{email_id}.json",
        data=eml_record,
        thread_id=thread_id,
        job_id=eff_job_id,
        message_type=msg_type,
        read_status="UNREAD",
        parsed={
            "quoted_amount_inr": amt,
            "delivery_days": ddays,
            "proposed_delivery_date": pdate,
            "spec_compliant": spec_ok,
        },
    )

    pkg_item = target_barrier["package_or_item"] if target_barrier else subject
    quote = store.upsert_vendor_quotation(
        job_id=eff_job_id,
        rfq_batch_id=eff_batch_id,
        package_or_item=pkg_item,
        vendor_id=vid,
        vendor_name=vname,
        quoted_amount_inr=amt,
        delivery_days=ddays,
        proposed_delivery_date=pdate,
        specs_summary=specs_summary or ("Meets specifications" if spec_ok else "Specification deviation flagged"),
        spec_compliant=1 if spec_ok else 0,
        email_id=email_id,
        received_sim_day=eff_day,
        raw_payload={"subject": subject, "body": body},
    )

    # Record price-hike budget alert when vendor raises price
    pct = float(quote.get("price_change_pct") or 0.0)
    if pct > 0.0 and existing_quotes:
        old_amt = int(existing_quotes[0]["quoted_amount_inr"] or 0)
        store.upsert_vendor_budget_alert(
            alert_id=f"BGA-{email_id}",
            session_id=eff_job_id,
            vendor_name=vname,
            vendor_id=vid,
            product_or_scope=pkg_item,
            sent_budget_inr=old_amt,
            revised_budget_inr=amt,
            increase_inr=max(0, amt - old_amt),
            increase_pct=pct,
            reason=f"Vendor Mail quote revision: {subject}",
            source_channel="vendor_mail",
            source_ref=email_id,
            status="PENDING_REMINDER",
        )

    updated_barrier = store.record_vendor_quote_arrival(eff_batch_id, vid) if target_barrier else None

    # Record event in PostgreSQL so 1.3 Event Engine knows a vendor reply / price hike arrived
    evt_type = "price_revision" if pct > 0 else "vendor_quotation"
    store.record_event_if_new(
        event_id=f"EVT-{email_id}",
        job_id=eff_job_id,
        simulated_day=eff_day,
        event_type=evt_type,
        description=f"{vname} submitted {msg_type.lower()} at {format_inr(amt)} ({ddays or '?'}d delivery)",
        payload={
            "email_id": email_id,
            "vendor_id": vid,
            "vendor_name": vname,
            "rfq_batch_id": eff_batch_id,
            "quoted_amount_inr": amt,
            "delivery_days": ddays,
            "price_change_pct": pct,
        },
    )

    # Evaluate if barrier is ready (all invited vendors replied OR replanning after price revision)
    barrier_evaluation: Optional[dict[str, Any]] = None
    approval_created: Optional[dict[str, Any]] = None
    if updated_barrier and updated_barrier["status"] in ("READY_FOR_EVALUATION", "REPLANNING"):
        active_quotes = store.list_vendor_quotations(rfq_batch_id=eff_batch_id, active_only=True)
        barrier_evaluation = resolve_vendor_quotes_conflict(
            active_quotes,
            budget_limit_inr=updated_barrier.get("budget_limit_inr"),
            deadline_date=updated_barrier.get("deadline_date"),
        )
        winner = barrier_evaluation.get("winner")
        if winner:
            po_preview = f"PO-{eff_batch_id.replace('RFQ-', '')}-{winner['vendor_id']}"
            apr_id = f"APR-PO-{eff_batch_id}-{winner['vendor_id']}"
            cit = SourceCitation(
                source_type="email",
                document=f"emails/inbox/{winner.get('email_id') or email_id}.json",
                locator=f"vendor_id={winner['vendor_id']}",
                excerpt=barrier_evaluation["rationale"][:360],
                verified=True,
            )
            req = ApprovalRequest(
                approval_id=apr_id,
                job_id=eff_job_id,
                step_id=f"PO_{eff_batch_id}",
                reason="irreversible_action",
                summary=(
                    f"Approve Purchase Order & Payment Confirmation for {winner['vendor_name']} "
                    f"at {format_inr(winner['quoted_amount_inr'])} ({pkg_item})"
                ),
                proposed_action={
                    "type": "po_and_payment_approval",
                    "rfq_batch_id": eff_batch_id,
                    "po_number": po_preview,
                    "package_or_item": pkg_item,
                    "vendor_id": winner["vendor_id"],
                    "vendor_name": winner["vendor_name"],
                    "amount_inr": winner["quoted_amount_inr"],
                    "delivery_days": winner.get("delivery_days"),
                    "proposed_delivery_date": winner.get("proposed_delivery_date"),
                    "rationale": barrier_evaluation["rationale"],
                },
                idempotency_key=f"po_pay:{eff_job_id}:{eff_batch_id}:{winner['vendor_id']}:v{quote['revision_no']}",
                confidence=0.92,
                citations=[cit],
                status="PENDING",
            )
            try:
                store.create_approval(req)
                approval_created = req.model_dump()
            except Exception:
                existing_ap = store.get_approval(apr_id)
                approval_created = existing_ap.model_dump() if existing_ap else None

            store.update_rfq_barrier_status(eff_batch_id, "AWAITING_HUMAN_APPROVAL")
            updated_barrier["status"] = "AWAITING_HUMAN_APPROVAL"

    return {
        "email": saved_email,
        "quotation": quote,
        "barrier": updated_barrier,
        "evaluation": barrier_evaluation,
        "approval_request": approval_created,
    }


def fetch_vendor_mailbox(
    store: StateStore,
    data_dir: Path | str,
    *,
    vendor_id: Optional[str] = None,
    folder: Optional[str] = None,
    job_id: Optional[str] = None,
    limit: int = 200,
) -> dict[str, Any]:
    """Return synchronized Vendor Mail inbox/outbox, RFQs, active quotes, and payment approvals."""
    vendors = ws_read_json(data_dir, "vendors.json", []) or []
    emails = store.list_project_emails(folder=folder, vendor_id=vendor_id, job_id=job_id, limit=limit)
    quotations = store.list_vendor_quotations(vendor_id=vendor_id, job_id=job_id)
    barriers = store.list_rfq_barriers(job_id=job_id)
    payments = store.list_payment_approvals(job_id=job_id)
    pending_approvals = [a.model_dump() for a in store.list_approvals(job_id, status="PENDING")] if job_id else []

    unread_count = sum(1 for e in emails if e.get("folder") == "inbox" and e.get("read_status") == "UNREAD")
    return {
        "vendors": vendors,
        "emails": emails,
        "quotations": quotations,
        "barriers": barriers,
        "payment_approvals": payments,
        "pending_approvals": pending_approvals,
        "unread_inbox_count": unread_count,
    }


def issue_po_and_payment_approval_email(
    store: StateStore,
    data_dir: Path | str,
    *,
    job_id: str,
    vendor_id: str,
    amount_inr: int,
    package_or_item: str,
    po_number: Optional[str] = None,
    rfq_batch_id: Optional[str] = None,
    approval_id: Optional[str] = None,
    approved_by: str = "Project Manager",
    note: str = "",
    sim_day: int = 1,
    as_of_date: str = "2026-08-10",
) -> dict[str, Any]:
    """After human sign-off, record PO + Payment Approval in PostgreSQL and send confirmation mail back to vendor."""
    vmap = _load_vendor_map(data_dir)
    vid = vendor_id.strip().upper()
    v = vmap.get(vid) or {"vendor_id": vid, "vendor_name": vid, "email": f"sales@{vid.lower()}.in"}
    vname = str(v["vendor_name"])
    to_email = str(v.get("email") or f"sales@{vid.lower()}.in")

    po_id = po_number or f"PO-{uuid.uuid4().hex[:6].upper()}"
    pay = store.create_payment_approval(
        job_id=job_id,
        po_number=po_id,
        vendor_id=vid,
        vendor_name=vname,
        amount_inr=int(amount_inr),
        approval_id=approval_id,
        status="PENDING_HUMAN",
    )

    email_id = f"PAYMAIL-{hashlib.sha256(f'{job_id}|{po_id}|{vid}'.encode('utf-8')).hexdigest()[:8].upper()}"
    subj = f"PURCHASE ORDER & PAYMENT APPROVED [{po_id}]: {package_or_item} — {format_inr(amount_inr)}"
    body = (
        f"Dear {v.get('contact_name') or vname} Team,\n\n"
        f"Your quotation for '{package_or_item}' has been APPROVED by {approved_by}.\n\n"
        f"Purchase Order & Payment Authorization Details:\n"
        f"  - Purchase Order No: {po_id}\n"
        f"  - Approved Amount: {format_inr(amount_inr)} (excl. GST)\n"
        f"  - Payment Authorization Ref: {pay['payment_id']}\n"
        f"  - Authorization Status: PAYMENT APPROVED — proceed immediately with manufacturing & dispatch\n"
        + (f"  - PM Note: {note}\n" if note else "")
        + "\nKindly confirm dispatch schedule and tax invoice against PO reference above.\n\n"
        "Regards,\nAmber Computer — Project Alpha Procurement"
    )
    thread_id = f"THR-{rfq_batch_id}-{vid}" if rfq_batch_id else f"THR-{po_id}"
    eml_record = {
        "email_id": email_id,
        "thread_id": thread_id,
        "job_id": job_id,
        "rfq_batch_id": rfq_batch_id,
        "po_number": po_id,
        "payment_id": pay["payment_id"],
        "message_type": "OUTBOUND_PAYMENT_APPROVAL",
        "simulated_day": sim_day,
        "date": as_of_date,
        "sent_at": utc_now_iso(),
        "from": "procurement@ambercomputer.in",
        "to": to_email,
        "vendor_id": vid,
        "vendor_name": vname,
        "related_entities": [po_id, pay["payment_id"], package_or_item],
        "subject": subj,
        "body": body,
    }
    ws_write_file(data_dir, f"emails/outbox/{email_id}.json", text_content=json.dumps(eml_record, indent=2))
    saved_email = store.upsert_project_email(
        email_id=email_id,
        folder="outbox",
        vendor_id=vid,
        subject=subj,
        email_date=as_of_date,
        rel_path=f"emails/outbox/{email_id}.json",
        data=eml_record,
        thread_id=thread_id,
        job_id=job_id,
        message_type="OUTBOUND_PAYMENT_APPROVAL",
        read_status="SENT",
    )
    pay_done = store.mark_payment_approval_sent(pay["payment_id"], reply_email_id=email_id, approved_by=approved_by)

    # Also upsert PO into PostgreSQL `purchase_orders` with full ledger schema fields
    inferred_pkg = (
        "PKG-SWG-480V"
        if any(k in package_or_item.upper() for k in ("SWG", "SWITCHGEAR", "480V"))
        else "PKG-ELEC-DIST"
    )
    po_data = {
        "po_number": po_id,
        "vendor_id": vid,
        "vendor_name": vname,
        "package_id": inferred_pkg,
        "material_id": package_or_item,
        "value_inr": int(amount_inr),
        "invoiced_inr": 0,
        "paid_inr": 0,
        "issue_date": as_of_date,
        "expected_delivery_date": as_of_date,
        "status": "ISSUED_PAYMENT_APPROVED",
        "payment_id": pay["payment_id"],
        "issued_at": utc_now_iso(),
    }
    with store.transaction() as conn:
        conn.execute(
            """
            INSERT INTO purchase_orders (po_number, vendor_id, material_id, value_inr, status, data_json)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(po_number) DO UPDATE SET
                vendor_id = excluded.vendor_id,
                value_inr = excluded.value_inr,
                status = excluded.status,
                data_json = excluded.data_json
            """,
            (po_id, vid, package_or_item, int(amount_inr), "ISSUED_PAYMENT_APPROVED", json.dumps(po_data)),
        )

    if rfq_batch_id:
        store.update_rfq_barrier_status(rfq_batch_id, "COMPLETED")
    if approval_id:
        ap = store.get_approval(approval_id)
        if ap and ap.status == "PENDING":
            store.decide_approval(approval_id, status="APPROVED", human_note=note or f"PO {po_id} + Payment Approval sent.")

    return {
        "po_number": po_id,
        "payment_approval": pay_done,
        "email": saved_email,
        "rfq_batch_id": rfq_batch_id,
    }


def check_overdue_rfq_vendors(
    store: Any,
    data_dir: Path | str,
    *,
    job_id: Optional[str] = None,
    rfq_batch_id: Optional[str] = None,
    force_flag_pending: bool = False,
) -> dict[str, Any]:
    """Detect invited vendors who have not replied yet on active WAITING_ALL_QUOTES barriers and draft approval-gated chase mails."""
    vmap = _load_vendor_map(data_dir)
    barriers = store.list_rfq_barriers(job_id=job_id, status="WAITING_ALL_QUOTES")
    if rfq_batch_id:
        barriers = [b for b in barriers if b["rfq_batch_id"] == rfq_batch_id]

    created_drafts: list[dict[str, Any]] = []
    waiting_summary: list[dict[str, Any]] = []

    for b in barriers:
        bid = b["rfq_batch_id"]
        b_job_id = b["job_id"]
        job = store.get_job(b_job_id)
        cur_day = int(job["current_sim_day"]) if job else 1
        as_of = str(job["as_of_date"]) if job else "2026-08-10"
        due_day = b.get("due_sim_day")

        expected = [str(v).upper() for v in b.get("expected_vendor_ids") or []]
        received = {str(v).upper() for v in b.get("received_vendor_ids") or []}
        missing_vids = [v for v in expected if v not in received]

        is_overdue = bool(force_flag_pending or (due_day is not None and cur_day >= int(due_day)))
        waiting_summary.append(
            {
                "rfq_batch_id": bid,
                "package_or_item": b["package_or_item"],
                "received_count": len(received),
                "expected_count": len(expected),
                "missing_vendors": missing_vids,
                "overdue": is_overdue,
            }
        )
        if not missing_vids or not is_overdue:
            continue

        for vid in missing_vids:
            v = vmap.get(vid) or {"vendor_id": vid, "vendor_name": vid, "email": ""}
            vname = str(v["vendor_name"])
            to_email = str(v.get("email") or "").strip()
            apr_id = f"APR-RFQ-CHASE-{bid}-{vid}"
            existing_chase = store.get_approval(apr_id)
            if existing_chase:
                if existing_chase.status == "PENDING":
                    pa_draft = (existing_chase.proposed_action or {}).get("draft")
                    if pa_draft:
                        created_drafts.append(pa_draft)
                continue
            subj = f"FOLLOW-UP REQUIRED [{bid}]: Pending Quotation for {b['package_or_item']}"
            body = (
                f"Dear {v.get('contact_name') or vname} Team,\n\n"
                f"We are still awaiting your quotation for RFQ {bid} ({b['package_or_item']}), "
                f"which is now overdue as of {as_of} (Day {cur_day}).\n"
                f"We are holding commercial evaluation until all invited vendors submit. "
                f"Please reply in Vendor Mail immediately with your price (INR), delivery lead time, and spec compliance.\n\n"
                "Regards,\nAmber Computer — Project Alpha Procurement"
            )
            idem_key = f"rfq_chase:{bid}:{vid}"
            cit = SourceCitation(
                source_type="postgres",
                document="postgres:rfq_barriers",
                locator=f"rfq_batch_id={bid}",
                excerpt=f"RFQ {bid} still waiting on {vname} ({vid}): {len(received)}/{len(expected)} received.",
                verified=True,
            )
            draft_obj = {
                "approval_id": apr_id,
                "material_id": bid,
                "material_name": b["package_or_item"],
                "quantity_display": "RFQ Follow-Up",
                "po_number": bid,
                "vendor_id": vid,
                "vendor_name": vname,
                "to_email": to_email or None,
                "subject": subj,
                "body": body,
                "why": f"{vname} ({vid}) has not submitted their quotation for {b['package_or_item']} — follow-up ready to chase.",
                "response_deadline": as_of,
                "idempotency_key": idem_key,
                "confidence": 0.90,
                "status": "PENDING",
            }
            store.create_approval(
                ApprovalRequest(
                    approval_id=apr_id,
                    job_id=b_job_id,
                    step_id=f"CHASE_{bid}_{vid}",
                    reason="irreversible_action",
                    summary=f"Follow up with {vname} ({vid}) on overdue quotation [{bid}]",
                    proposed_action={
                        "action_type": "send_email",
                        "vendor_id": vid,
                        "vendor_name": vname,
                        "to_email": to_email,
                        "material_id": bid,
                        "material_name": b["package_or_item"],
                        "draft": draft_obj,
                    },
                    idempotency_key=idem_key,
                    confidence=0.90,
                    citations=[cit],
                    status="PENDING",
                )
            )
            created_drafts.append(draft_obj)

        # Record event so returning user sees clear proactive reminder
        store.record_event_if_new(
            event_id=f"EVT-LATE-{bid}-D{cur_day}",
            job_id=b_job_id,
            simulated_day=cur_day,
            event_type="vendor_reply",
            description=(
                f"RFQ {bid} still waiting on {', '.join(missing_vids)} ({len(received)}/{len(expected)} received) "
                "— prepared follow-up email drafts for human approval."
            ),
            payload={"rfq_batch_id": bid, "missing_vendors": missing_vids},
        )

    return {
        "waiting_barriers": waiting_summary,
        "created_followup_drafts": created_drafts,
        "drafts_created_count": len(created_drafts),
    }


def build_briefing_reminders(
    store: StateStore,
    data_dir: Path | str,
    session_id: str,
) -> dict[str, Any]:
    """Collect active RFQ status reminders, budget alerts, waiting replies, and PO approvals with full vendor context."""
    barriers = store.list_rfq_barriers(job_id=session_id)
    pending_aps = [a.model_dump() for a in store.list_approvals(session_id, status="PENDING")]
    alerts = [a for a in store.list_vendor_budget_alerts(session_id) if a.get("status") == "PENDING_REMINDER"]
    waiting = store.list_waiting_replies(job_id=session_id, status="WAITING")
    vendor_map = _load_vendor_map(data_dir)

    reminders: list[str] = []
    for b in barriers:
        expected = [str(v).upper() for v in (b.get("expected_vendor_ids") or [])]
        received_ids = [str(v).upper() for v in (b.get("received_vendor_ids") or [])]
        received_set = set(received_ids)
        got = len(received_ids)
        exp = len(expected)
        pkg = str(b.get("package_or_item") or "").strip()
        if b["status"] == "AWAITING_HUMAN_APPROVAL":
            reminders.append(
                f"All {got}/{exp} vendor quotations received for `{pkg or b['rfq_batch_id']}` — PO & Payment Approval ready."
            )
        elif b["status"] == "WAITING_ALL_QUOTES":
            missing_names = [
                (
                    vendor_map.get(vid, {}).get("vendor_name")
                    or vendor_map.get(vid, {}).get("name")
                    or vid
                )
                for vid in expected
                if vid not in received_set
            ]
            ctx = f" for {pkg}" if pkg else ""
            awaiting = f" — awaiting {', '.join(missing_names)}" if missing_names else ""
            due = f" (deadline {b['deadline_date']})" if b.get("deadline_date") else ""
            reminders.append(
                f"RFQ `{b['rfq_batch_id']}`{ctx}: {got}/{exp} quotes received{awaiting}{due}."
            )
    for al in alerts:
        reminders.append(
            f"{al['vendor_name']} raised pricing by +{al.get('increase_pct', 0)}% — recommendation recalculated."
        )
    po_aps = [a for a in pending_aps if (a.get("proposed_action") or {}).get("type") == "po_and_payment_approval"]
    if po_aps:
        reminders.append(f"{len(po_aps)} PO & Payment Approval waiting for your sign-off in Vendor Mail / Chat.")

    return {
        "reminders": reminders,
        "barriers": barriers,
        "pending_approvals": pending_aps,
        "alerts": alerts,
        "waiting": waiting,
        "po_approvals": po_aps,
    }
