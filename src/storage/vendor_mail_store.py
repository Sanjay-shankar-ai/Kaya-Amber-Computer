"""PostgreSQL mixin for Vendor Mail threads, Multi-Vendor Quotations, RFQ Barriers, and Payment Approvals."""
from __future__ import annotations

import json
import uuid
from typing import Any, Optional

from src.schemas.common import utc_now_iso


class VendorMailStoreMixin:
    """Mixin inherited by StateStore providing Vendor Mail, RFQ, Quotation, and Payment Approval persistence."""

    def upsert_project_email(
        self,
        *,
        email_id: str,
        folder: str,
        vendor_id: Optional[str],
        subject: str,
        email_date: str,
        rel_path: str,
        data: dict[str, Any],
        thread_id: Optional[str] = None,
        job_id: Optional[str] = None,
        message_type: Optional[str] = None,
        read_status: str = "UNREAD",
        parsed: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        merged = dict(data)
        merged.setdefault("email_id", email_id)
        merged.setdefault("vendor_id", vendor_id)
        merged.setdefault("subject", subject)
        if thread_id:
            merged["thread_id"] = thread_id
        if job_id:
            merged["job_id"] = job_id
        if message_type:
            merged["message_type"] = message_type

        with self.transaction() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                INSERT INTO project_emails (
                    email_id, folder, vendor_id, subject, email_date, rel_path, data_json,
                    thread_id, job_id, message_type, read_status, parsed_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(email_id) DO UPDATE SET
                    folder = excluded.folder,
                    vendor_id = excluded.vendor_id,
                    subject = excluded.subject,
                    email_date = excluded.email_date,
                    rel_path = excluded.rel_path,
                    data_json = excluded.data_json,
                    thread_id = COALESCE(excluded.thread_id, project_emails.thread_id),
                    job_id = COALESCE(excluded.job_id, project_emails.job_id),
                    message_type = COALESCE(excluded.message_type, project_emails.message_type),
                    read_status = excluded.read_status,
                    parsed_json = COALESCE(excluded.parsed_json, project_emails.parsed_json)
                """,
                (
                    email_id,
                    folder,
                    vendor_id,
                    subject,
                    email_date,
                    rel_path,
                    json.dumps(merged, ensure_ascii=False, default=str),
                    thread_id or merged.get("thread_id"),
                    job_id or merged.get("job_id"),
                    message_type or merged.get("message_type"),
                    read_status,
                    json.dumps(parsed, ensure_ascii=False, default=str) if parsed is not None else None,
                ),
            )
            row = conn.execute("SELECT * FROM project_emails WHERE email_id = ?", (email_id,)).fetchone()
            out = self._row_to_email(row) if row else merged
        from src.storage.pg_workspace import invalidate_workspace_cache

        invalidate_workspace_cache()
        return out

    @staticmethod
    def _row_to_email(row: Any) -> dict[str, Any]:
        d = dict(row)
        payload = json.loads(d.pop("data_json", "{}") or "{}")
        parsed = json.loads(d.pop("parsed_json", "null") or "null") if d.get("parsed_json") else None
        return {
            **payload,
            "email_id": d["email_id"],
            "folder": d["folder"],
            "vendor_id": d.get("vendor_id") or payload.get("vendor_id"),
            "subject": d.get("subject") or payload.get("subject") or "",
            "email_date": d.get("email_date") or payload.get("date") or payload.get("sent_at") or "",
            "rel_path": d["rel_path"],
            "thread_id": d.get("thread_id") or payload.get("thread_id"),
            "job_id": d.get("job_id") or payload.get("job_id"),
            "message_type": d.get("message_type") or payload.get("message_type"),
            "read_status": d.get("read_status") or "UNREAD",
            "parsed": parsed,
        }

    def list_project_emails(
        self,
        *,
        folder: Optional[str] = None,
        vendor_id: Optional[str] = None,
        job_id: Optional[str] = None,
        thread_id: Optional[str] = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        conn = self._connect()  # type: ignore[attr-defined]
        try:
            clauses: list[str] = []
            params: list[Any] = []
            if folder:
                clauses.append("folder = ?")
                params.append(folder)
            if vendor_id:
                clauses.append("UPPER(COALESCE(vendor_id, '')) = ?")
                params.append(vendor_id.strip().upper())
            if job_id:
                clauses.append("job_id = ?")
                params.append(job_id)
            if thread_id:
                clauses.append("thread_id = ?")
                params.append(thread_id)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            params.append(int(limit))
            rows = conn.execute(
                f"SELECT * FROM project_emails {where} ORDER BY COALESCE(email_date, '') DESC, email_id DESC LIMIT ?",
                tuple(params),
            ).fetchall()
            return [self._row_to_email(r) for r in rows]
        finally:
            conn.close()

    def get_project_email(self, email_id: str) -> Optional[dict[str, Any]]:
        conn = self._connect()  # type: ignore[attr-defined]
        try:
            row = conn.execute("SELECT * FROM project_emails WHERE email_id = ?", (email_id,)).fetchone()
            return self._row_to_email(row) if row else None
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Multi-Vendor Quotations & Price Revision Detection
    # ------------------------------------------------------------------
    def upsert_vendor_quotation(
        self,
        *,
        job_id: str,
        rfq_batch_id: str,
        package_or_item: str,
        vendor_id: str,
        vendor_name: str,
        quoted_amount_inr: int,
        delivery_days: Optional[int] = None,
        proposed_delivery_date: Optional[str] = None,
        specs_summary: str = "",
        spec_compliant: Optional[int] = 1,
        email_id: Optional[str] = None,
        received_sim_day: int = 1,
        status: str = "RECEIVED",
        raw_payload: Optional[dict[str, Any]] = None,
        quote_id: Optional[str] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        qid = quote_id or f"QT-{uuid.uuid4().hex[:8].upper()}"
        with self.transaction() as conn:  # type: ignore[attr-defined]
            prev = conn.execute(
                """
                SELECT quote_id, quoted_amount_inr, revision_no
                FROM vendor_quotations
                WHERE rfq_batch_id = ? AND vendor_id = ?
                ORDER BY revision_no DESC LIMIT 1
                """,
                (rfq_batch_id, vendor_id),
            ).fetchone()
            rev_no = 1
            pct_change = 0.0
            if prev and int(prev["quoted_amount_inr"] or 0) > 0:
                rev_no = int(prev["revision_no"]) + 1
                old_amt = float(prev["quoted_amount_inr"])
                pct_change = round(((float(quoted_amount_inr) - old_amt) / old_amt) * 100.0, 2)
                conn.execute(
                    "UPDATE vendor_quotations SET status = 'SUPERSEDED', updated_at = ? WHERE quote_id = ?",
                    (now, prev["quote_id"]),
                )
                if status == "RECEIVED":
                    status = "REVISED"

            conn.execute(
                """
                INSERT INTO vendor_quotations (
                    quote_id, job_id, rfq_batch_id, package_or_item, vendor_id, vendor_name,
                    quoted_amount_inr, delivery_days, proposed_delivery_date, specs_summary,
                    spec_compliant, revision_no, price_change_pct, email_id, received_sim_day,
                    status, raw_payload_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    qid,
                    job_id,
                    rfq_batch_id,
                    package_or_item,
                    vendor_id,
                    vendor_name,
                    int(quoted_amount_inr),
                    int(delivery_days) if delivery_days is not None else None,
                    proposed_delivery_date,
                    specs_summary,
                    spec_compliant,
                    rev_no,
                    pct_change,
                    email_id,
                    int(received_sim_day),
                    status,
                    json.dumps(raw_payload or {}, ensure_ascii=False, default=str),
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM vendor_quotations WHERE quote_id = ?", (qid,)).fetchone()
            return self._row_to_quotation(row)

    @staticmethod
    def _row_to_quotation(row: Any) -> dict[str, Any]:
        d = dict(row)
        d["raw_payload"] = json.loads(d.pop("raw_payload_json", "{}") or "{}")
        d["spec_compliant"] = None if d.get("spec_compliant") is None else bool(int(d["spec_compliant"]))
        return d

    def list_vendor_quotations(
        self,
        *,
        job_id: Optional[str] = None,
        rfq_batch_id: Optional[str] = None,
        vendor_id: Optional[str] = None,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        conn = self._connect()  # type: ignore[attr-defined]
        try:
            clauses: list[str] = []
            params: list[Any] = []
            if job_id:
                clauses.append("job_id = ?")
                params.append(job_id)
            if rfq_batch_id:
                clauses.append("rfq_batch_id = ?")
                params.append(rfq_batch_id)
            if vendor_id:
                clauses.append("vendor_id = ?")
                params.append(vendor_id)
            if active_only:
                clauses.append("status != 'SUPERSEDED'")
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"SELECT * FROM vendor_quotations {where} ORDER BY created_at DESC",
                tuple(params),
            ).fetchall()
            return [self._row_to_quotation(r) for r in rows]
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Multi-Vendor RFQ Barriers (Wait until all invited vendors reply)
    # ------------------------------------------------------------------
    def upsert_rfq_barrier(
        self,
        *,
        rfq_batch_id: str,
        job_id: str,
        session_id: str,
        package_or_item: str,
        expected_vendor_ids: list[str],
        budget_limit_inr: Optional[int] = None,
        deadline_date: Optional[str] = None,
        due_sim_day: Optional[int] = None,
        status: str = "WAITING_ALL_QUOTES",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.transaction() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                INSERT INTO rfq_barriers (
                    rfq_batch_id, job_id, session_id, package_or_item, expected_vendor_ids_json,
                    received_vendor_ids_json, budget_limit_inr, deadline_date, due_sim_day,
                    status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, '[]', ?, ?, ?, ?, ?, ?)
                ON CONFLICT(rfq_batch_id) DO UPDATE SET
                    expected_vendor_ids_json = excluded.expected_vendor_ids_json,
                    budget_limit_inr = COALESCE(excluded.budget_limit_inr, rfq_barriers.budget_limit_inr),
                    deadline_date = COALESCE(excluded.deadline_date, rfq_barriers.deadline_date),
                    due_sim_day = COALESCE(excluded.due_sim_day, rfq_barriers.due_sim_day),
                    status = excluded.status,
                    updated_at = excluded.updated_at
                """,
                (
                    rfq_batch_id,
                    job_id,
                    session_id,
                    package_or_item,
                    json.dumps(expected_vendor_ids),
                    int(budget_limit_inr) if budget_limit_inr is not None else None,
                    deadline_date,
                    int(due_sim_day) if due_sim_day is not None else None,
                    status,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM rfq_barriers WHERE rfq_batch_id = ?", (rfq_batch_id,)).fetchone()
            return self._row_to_barrier(row)

    @staticmethod
    def _row_to_barrier(row: Any) -> dict[str, Any]:
        d = dict(row)
        d["expected_vendor_ids"] = json.loads(d.pop("expected_vendor_ids_json", "[]") or "[]")
        d["received_vendor_ids"] = json.loads(d.pop("received_vendor_ids_json", "[]") or "[]")
        return d

    def record_vendor_quote_arrival(self, rfq_batch_id: str, vendor_id: str) -> Optional[dict[str, Any]]:
        now = utc_now_iso()
        with self.transaction(immediate=True) as conn:  # type: ignore[attr-defined]
            row = conn.execute("SELECT * FROM rfq_barriers WHERE rfq_batch_id = ?", (rfq_batch_id,)).fetchone()
            if not row:
                return None
            b = self._row_to_barrier(row)
            expected = [str(v).upper() for v in b["expected_vendor_ids"]]
            rec = [str(v).upper() for v in b["received_vendor_ids"]]
            vid_u = vendor_id.strip().upper()
            if vid_u not in rec:
                rec.append(vid_u)
            all_arrived = bool(expected) and all(v in rec for v in expected)
            new_status = "REPLANNING" if b["status"] in ("READY_FOR_EVALUATION", "AWAITING_HUMAN_APPROVAL") else (
                "READY_FOR_EVALUATION" if all_arrived else "WAITING_ALL_QUOTES"
            )
            conn.execute(
                """
                UPDATE rfq_barriers
                SET received_vendor_ids_json = ?, status = ?, updated_at = ?
                WHERE rfq_batch_id = ?
                """,
                (json.dumps(rec), new_status, now, rfq_batch_id),
            )
            updated = conn.execute("SELECT * FROM rfq_barriers WHERE rfq_batch_id = ?", (rfq_batch_id,)).fetchone()
            return self._row_to_barrier(updated)

    def update_rfq_barrier_status(self, rfq_batch_id: str, status: str) -> None:
        with self.transaction() as conn:  # type: ignore[attr-defined]
            conn.execute(
                "UPDATE rfq_barriers SET status = ?, updated_at = ? WHERE rfq_batch_id = ?",
                (status, utc_now_iso(), rfq_batch_id),
            )

    def list_rfq_barriers(
        self,
        *,
        job_id: Optional[str] = None,
        status: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        conn = self._connect()  # type: ignore[attr-defined]
        try:
            clauses: list[str] = []
            params: list[Any] = []
            if job_id:
                clauses.append("job_id = ?")
                params.append(job_id)
            if status:
                clauses.append("status = ?")
                params.append(status)
            where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
            rows = conn.execute(
                f"SELECT * FROM rfq_barriers {where} ORDER BY updated_at DESC",
                tuple(params),
            ).fetchall()
            return [self._row_to_barrier(r) for r in rows]
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Payment Approvals
    # ------------------------------------------------------------------
    def create_payment_approval(
        self,
        *,
        job_id: str,
        po_number: str,
        vendor_id: str,
        vendor_name: str,
        amount_inr: int,
        approval_id: Optional[str] = None,
        status: str = "PENDING_HUMAN",
    ) -> dict[str, Any]:
        pid = f"PAY-{uuid.uuid4().hex[:8].upper()}"
        now = utc_now_iso()
        with self.transaction() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                INSERT INTO payment_approvals (
                    payment_id, job_id, po_number, vendor_id, vendor_name, amount_inr,
                    approval_id, reply_email_id, status, approved_by, approved_at, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL, NULL, ?)
                """,
                (pid, job_id, po_number, vendor_id, vendor_name, int(amount_inr), approval_id, status, now),
            )
            row = conn.execute("SELECT * FROM payment_approvals WHERE payment_id = ?", (pid,)).fetchone()
            return dict(row)

    def mark_payment_approval_sent(
        self,
        payment_id: str,
        *,
        reply_email_id: str,
        approved_by: str = "Project Manager",
    ) -> Optional[dict[str, Any]]:
        now = utc_now_iso()
        with self.transaction() as conn:  # type: ignore[attr-defined]
            conn.execute(
                """
                UPDATE payment_approvals
                SET status = 'APPROVED_SENT', reply_email_id = ?, approved_by = ?, approved_at = ?
                WHERE payment_id = ?
                """,
                (reply_email_id, approved_by, now, payment_id),
            )
            row = conn.execute("SELECT * FROM payment_approvals WHERE payment_id = ?", (payment_id,)).fetchone()
            return dict(row) if row else None

    def list_payment_approvals(self, *, job_id: Optional[str] = None) -> list[dict[str, Any]]:
        conn = self._connect()  # type: ignore[attr-defined]
        try:
            if job_id:
                rows = conn.execute(
                    "SELECT * FROM payment_approvals WHERE job_id = ? ORDER BY created_at DESC",
                    (job_id,),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM payment_approvals ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()
