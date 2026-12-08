"""Irreversible side-effect tools (ONLY executed after human approval + idempotency lock)."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import smtplib
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Optional

from src.config import get_settings
from src.schemas.common import utc_now_iso
from src.storage.pg_workspace import ws_read_json, ws_read_text, ws_write_file
from src.tools.fault_injector import maybe_raise_fault


def _load_vendor_registry(data_dir: Path | str) -> dict[str, dict[str, Any]]:
    vendors = ws_read_json(data_dir, "vendors.json", []) or []
    reg = {v["vendor_id"]: v for v in vendors}
    eco_seed = ws_read_json(data_dir, "ecosystem_seed.json", {}) or {}
    for ev in eco_seed.get("vendors") or []:
        if isinstance(ev, dict) and ev.get("vendor_id"):
            reg.setdefault(
                ev["vendor_id"],
                {
                    "vendor_id": ev["vendor_id"],
                    "vendor_name": ev.get("company_name") or ev.get("vendor_name"),
                    "email": ev.get("email"),
                },
            )
    return reg


def send_vendor_email(
    data_dir: Path | str,
    *,
    to_email: str,
    vendor_id: str,
    vendor_name: str,
    subject: str,
    body: str,
    related_entity: str,
    simulated_day: int,
    idempotency_key: str,
    enable_real_send: Optional[bool] = None,
    verified_memory_contacts: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Write a grounded outgoing email to data/emails/outbox/ and optionally deliver via SMTP when explicitly enabled."""
    maybe_raise_fault(data_dir, "send_email")
    vendors = _load_vendor_registry(data_dir)
    clean_to = to_email.strip().lower()
    v = vendors.get(vendor_id)
    target_vname = vendor_name
    target_email = ""
    if v and v.get("email"):
        if v["email"].lower() != clean_to:
            raise ValueError(
                f"Refusing to email unverified address {to_email}; expected {v['email']} for {vendor_id}"
            )
        target_vname = v["vendor_name"]
        target_email = v["email"]
    elif verified_memory_contacts:
        # Allow verified vendor contact memorized from an uploaded user document
        mem_match = next(
            (
                c
                for c in verified_memory_contacts
                if (c.get("email") or "").strip().lower() == clean_to
                and (
                    (c.get("contact_id") or "").upper() == vendor_id.upper()
                    or (c.get("vendor_id") or "").upper() == vendor_id.upper()
                    or (c.get("vendor_name") or "").strip().lower() == vendor_name.strip().lower()
                )
            ),
            None,
        )
        if not mem_match:
            raise ValueError(
                f"Refusing to email unverified address {to_email} for {vendor_name} ({vendor_id})"
            )
        target_vname = str(mem_match.get("vendor_name") or vendor_name)
        target_email = str(mem_match["email"]).strip()
    elif not v:
        raise ValueError(f"Refusing to email fabricated/unknown vendor_id: {vendor_id}")
    else:
        raise ValueError(
            f"Refusing to email unverified address {to_email}; no verified email on file for {vendor_id}"
        )

    settings = get_settings()
    use_smtp = settings.enable_real_email_send if enable_real_send is None else bool(enable_real_send)
    delivery_mode = "simulated_outbox"

    if use_smtp and settings.smtp_host:
        msg = EmailMessage()
        msg["From"] = settings.smtp_from_email
        msg["To"] = target_email
        msg["Subject"] = subject
        msg["X-Amber-Idempotency-Key"] = idempotency_key
        msg.set_content(body)
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=15) as smtp:
            smtp.ehlo()
            try:
                smtp.starttls()
                smtp.ehlo()
            except smtplib.SMTPException:
                pass
            if settings.smtp_user and settings.smtp_password:
                smtp.login(settings.smtp_user, settings.smtp_password)
            smtp.send_message(msg)
        delivery_mode = "smtp"

    short_hash = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:10]
    email_id = f"OUT-{short_hash.upper()}"

    record = {
        "email_id": email_id,
        "idempotency_key": idempotency_key,
        "simulated_day": simulated_day,
        "sent_at": utc_now_iso(),
        "delivery_mode": delivery_mode,
        "from": settings.smtp_from_email,
        "to": target_email,
        "vendor_id": vendor_id,
        "vendor_name": target_vname,
        "related_entity": related_entity,
        "subject": subject,
        "body": body,
    }
    ws_write_file(data_dir, f"emails/outbox/{email_id}.json", text_content=json.dumps(record, indent=2))
    # Sync outbound email directly into PostgreSQL `project_emails` for Vendor Mail portal
    from src.storage.pg_workspace import get_workspace_pg_adapter, invalidate_workspace_cache

    pg = get_workspace_pg_adapter(data_dir)
    if pg is not None:
        conn = pg.connect()
        try:
            conn.execute(
                """
                INSERT INTO project_emails (
                    email_id, folder, vendor_id, subject, email_date, rel_path, data_json,
                    message_type, read_status
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(email_id) DO UPDATE SET
                    subject = excluded.subject,
                    email_date = excluded.email_date,
                    data_json = excluded.data_json,
                    message_type = COALESCE(excluded.message_type, project_emails.message_type)
                """,
                (
                    email_id,
                    "outbox",
                    vendor_id,
                    subject,
                    record["sent_at"][:10],
                    f"emails/outbox/{email_id}.json",
                    json.dumps(record, ensure_ascii=False),
                    "OUTBOUND_FOLLOWUP",
                    "SENT",
                ),
            )
        finally:
            conn.close()
        invalidate_workspace_cache()
    return {
        "email_id": email_id,
        "delivery_mode": delivery_mode,
        "document": f"emails/outbox/{email_id}.json",
        "to": target_email,
        "vendor_id": vendor_id,
        "related_entity": related_entity,
        "subject": subject,
    }


def update_submittal_log(
    data_dir: Path | str,
    *,
    submittal_id: str,
    new_status: str,
    submitted_date: Optional[str] = None,
    note: str = "",
) -> dict[str, Any]:
    """Atomically update a row in data/submittal_log.csv."""
    maybe_raise_fault(data_dir, "update_submittal_log")
    reader = csv.DictReader(io.StringIO(ws_read_text(data_dir, "submittal_log.csv")))
    fieldnames = list(reader.fieldnames or [])
    rows = list(reader)

    matched_row_num: Optional[int] = None
    previous_status: Optional[str] = None
    for idx, r in enumerate(rows):
        if r["submittal_id"].strip().upper() == submittal_id.strip().upper():
            matched_row_num = idx + 2
            previous_status = r["status"]
            r["status"] = new_status.upper()
            if submitted_date:
                r["submitted_date"] = submitted_date
            if note:
                r["notes"] = f"{r['notes']}; {note}".strip("; ")
            break

    if matched_row_num is None:
        raise ValueError(f"Refusing to update non-existent submittal_id: {submittal_id}")

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=fieldnames)
    w.writeheader()
    w.writerows(rows)
    ws_write_file(data_dir, "submittal_log.csv", text_content=buf.getvalue())

    return {
        "submittal_id": submittal_id,
        "csv_row": matched_row_num,
        "previous_status": previous_status,
        "new_status": new_status.upper(),
        "submitted_date": submitted_date,
        "document": "submittal_log.csv",
    }


def place_purchase_order(
    data_dir: Path | str,
    *,
    package_id: str,
    vendor_id: str,
    vendor_name: str,
    model_number: str,
    amount_inr: int,
    target_delivery_date: str,
    terms_notes: str,
    simulated_day: int,
    idempotency_key: str,
) -> dict[str, Any]:
    """Create a grounded Purchase Order artifact in data/orders/ (INR, integer rupees). Blocks fabricated vendor/model."""
    maybe_raise_fault(data_dir, "place_order")
    vendors = _load_vendor_registry(data_dir)
    v = vendors.get(vendor_id)
    if not v:
        raise ValueError(f"Refusing PO for fabricated vendor_id: {vendor_id}")
    if model_number not in v.get("approved_models", []):
        raise ValueError(
            f"Refusing PO for unverified model_number {model_number} not in {vendor_id} catalog {v.get('approved_models')}"
        )

    short_hash = hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:8].upper()
    po_id = f"PO-{package_id}-{short_hash}"

    po = {
        "po_id": po_id,
        "currency": "INR",
        "gst_note": "excl. GST",
        "idempotency_key": idempotency_key,
        "package_id": package_id,
        "vendor_id": vendor_id,
        "vendor_name": v["vendor_name"],
        "model_number": model_number,
        "amount_inr": int(amount_inr),
        "target_delivery_date": target_delivery_date,
        "terms_notes": terms_notes,
        "simulated_day": simulated_day,
        "issued_at": utc_now_iso(),
        "status": "ISSUED",
    }
    ws_write_file(data_dir, f"orders/{po_id}.json", text_content=json.dumps(po, indent=2))
    return {
        "po_id": po_id,
        "currency": "INR",
        "document": f"orders/{po_id}.json",
        "vendor_id": vendor_id,
        "vendor_name": v["vendor_name"],
        "model_number": model_number,
        "amount_inr": po["amount_inr"],
        "target_delivery_date": target_delivery_date,
    }
