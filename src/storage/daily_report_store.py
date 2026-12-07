"""PostgreSQL store for dated Project Management logs, snapshots, issues, financials, and generated PDF metadata."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from src.data.daily_project_seed import generate_daily_project_bundle
from src.schemas.common import utc_now_iso
from src.storage.db import StateStore


def _signing_secret() -> bytes:
    secret = os.getenv("AMBER_REPORT_SIGNING_KEY") or os.getenv("JWT_SECRET") or "amber-daily-report-hmac-secret-v1"
    return secret.encode("utf-8")


def sign_report_token(report_id: str, user_id: str, expires_epoch: int) -> str:
    msg = f"{report_id}|{user_id}|{expires_epoch}".encode("utf-8")
    return hmac.new(_signing_secret(), msg, hashlib.sha256).hexdigest()


def verify_report_token(report_id: str, user_id: str, expires_epoch: int, sig: str) -> bool:
    if not sig or int(datetime.now(timezone.utc).timestamp()) > expires_epoch:
        return False
    expected = sign_report_token(report_id, user_id, expires_epoch)
    return hmac.compare_digest(expected, sig)


class DailyReportStore:
    """Authoritative PostgreSQL reader/writer for `pm_*` daily execution logs and generated report metadata."""

    def __init__(self, store: StateStore, data_dir: Path | str) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self._seeded_checked = False

    def ensure_seeded(self, force_reset: bool = False, anchor_today: str = "2026-12-05") -> dict[str, int]:
        if self._seeded_checked and not force_reset:
            return {}
        conn = self.store._connect()
        try:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM pm_projects").fetchone()
            existing = int(row["cnt"] if isinstance(row, dict) else row[0])
        finally:
            conn.close()

        if existing > 0 and not force_reset:
            self._seeded_checked = True
            return {"existing_projects": existing}

        seed_path = self.data_dir / "daily_project_seed.json"
        if seed_path.exists() and not force_reset:
            bundle = json.loads(seed_path.read_text(encoding="utf-8"))
        else:
            bundle = generate_daily_project_bundle(seed=42, anchor_today=anchor_today)
            seed_path.parent.mkdir(parents=True, exist_ok=True)
            seed_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")

        counts = self._bulk_insert(bundle, clear_existing=force_reset)
        self._seeded_checked = True
        return counts

    def _bulk_insert(self, bundle: dict[str, Any], *, clear_existing: bool = False) -> dict[str, int]:
        with self.store.transaction() as conn:
            if clear_existing:
                for tbl in (
                    "pm_daily_issues",
                    "pm_daily_financials",
                    "pm_daily_snapshots",
                    "pm_daily_work_logs",
                    "pm_tasks",
                    "pm_milestones",
                    "pm_projects",
                ):
                    conn.execute(f"DELETE FROM {tbl}")
            conn.executemany(
                "INSERT INTO pm_projects VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (project_id) DO NOTHING",
                [(p["project_id"], p["org_id"], p["project_name"], p["project_manager"], p["start_date"], p["planned_completion_date"], p["status"], p["timezone"], p["allocated_budget_inr"], p["spent_budget_inr"], p["methodology_note"], p["synthetic_tag"]) for p in bundle["projects"]],
            )
            conn.executemany(
                "INSERT INTO pm_milestones VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (milestone_id) DO NOTHING",
                [(m["milestone_id"], m["project_id"], m["title"], m["owner_team"], m["planned_date"], m["actual_date"], m["status"], m["weight_pct"], m["synthetic_tag"]) for m in bundle["milestones"]],
            )
            conn.executemany(
                "INSERT INTO pm_tasks VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (task_id) DO NOTHING",
                [(t["task_id"], t["project_id"], t["department"], t["responsible_team"], t["task_name"], t["weight"], t["planned_total_qty"], t["unit"], t["baseline_start"], t["baseline_end"], t["current_status"], t["synthetic_tag"]) for t in bundle["tasks"]],
            )
            conn.executemany(
                "INSERT INTO pm_daily_work_logs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (log_id) DO NOTHING",
                [(w["log_id"], w["project_id"], w["task_id"], w["work_date"], w["work_timestamp_utc"], w["department"], w["responsible_team"], w["planned_qty"], w["actual_qty"], w["completion_status"], w["progress_delta_pct"], w["material_id"], w["material_consumed_qty"], w["po_id"], w["vendor_id"], w["variance_reason"], w["evidence_ref"], w["quality_status"], w["workforce_planned"], w["workforce_actual"], w["notes"], w["synthetic_tag"]) for w in bundle["daily_work_logs"]],
            )
            conn.executemany(
                "INSERT INTO pm_daily_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (snapshot_id) DO NOTHING",
                [(s["snapshot_id"], s["project_id"], s["snapshot_date"], s["cumulative_completion_pct"], s["planned_completion_pct"], s["daily_contribution_pct"], s["completed_tasks"], s["in_progress_tasks"], s["pending_tasks"], s["blocked_tasks"], s["total_tasks"], s["actual_spent_inr"], s["workday_type"], s["synthetic_tag"]) for s in bundle["daily_snapshots"]],
            )
            conn.executemany(
                "INSERT INTO pm_daily_financials VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (fin_id) DO NOTHING",
                [(f["fin_id"], f["project_id"], f["txn_date"], f["txn_timestamp_utc"], f["category"], f["planned_amount_inr"], f["actual_amount_inr"], f["is_commitment"], f["is_payment"], f["reference_id"], f["description"], f["synthetic_tag"]) for f in bundle["daily_financials"]],
            )
            conn.executemany(
                "INSERT INTO pm_daily_issues VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (issue_id) DO NOTHING",
                [(i["issue_id"], i["project_id"], i["reported_date"], i["updated_date"], i["task_id"], i["material_id"], i["po_id"], i["vendor_id"], i["severity"], i["title"], i["root_cause_status"], i["root_cause_detail"], i["business_impact"], i["schedule_impact_days"], i["estimated_cost_inr"], i["responsible_team"], i["resolution_status"], i["evidence_ref"], i["synthetic_tag"]) for i in bundle["daily_issues"]],
            )
        return {k: len(bundle[k]) for k in ("projects", "milestones", "tasks", "daily_work_logs", "daily_snapshots", "daily_financials", "daily_issues")}

    def get_project_overview(self, project_id: str = "PRJ-ALPHA-DC") -> dict[str, Any]:
        self.ensure_seeded()
        conn = self.store._connect()
        try:
            proj = conn.execute("SELECT * FROM pm_projects WHERE project_id = ?", (project_id,)).fetchone()
            if not proj:
                raise KeyError(f"Project '{project_id}' not found.")
            milestones = [dict(r) for r in conn.execute("SELECT * FROM pm_milestones WHERE project_id = ? ORDER BY planned_date ASC", (project_id,)).fetchall()]
            tasks = [dict(r) for r in conn.execute("SELECT * FROM pm_tasks WHERE project_id = ? ORDER BY task_id ASC", (project_id,)).fetchall()]
            latest_snap = conn.execute("SELECT * FROM pm_daily_snapshots WHERE project_id = ? ORDER BY snapshot_date DESC LIMIT 1", (project_id,)).fetchone()
            open_issues = [dict(r) for r in conn.execute("SELECT * FROM pm_daily_issues WHERE project_id = ? AND resolution_status != 'RESOLVED' ORDER BY severity ASC, schedule_impact_days DESC", (project_id,)).fetchall()]
        finally:
            conn.close()
        return {
            "project": dict(proj),
            "milestones": milestones,
            "tasks": tasks,
            "latest_snapshot": dict(latest_snap) if latest_snap else None,
            "open_issues": open_issues,
        }

    def fetch_day_records(
        self,
        *,
        project_id: str,
        reporting_date: str,
        start_utc: str,
        end_utc: str,
    ) -> dict[str, Any]:
        """Retrieve records strictly matching the target calendar day (start/end UTC or reporting_date),
        NEVER returning today's or unrelated historical rows."""
        self.ensure_seeded()
        conn = self.store._connect()
        try:
            work_logs = [
                dict(r)
                for r in conn.execute(
                    """SELECT w.*, t.task_name, t.unit, t.planned_total_qty, t.weight
                       FROM pm_daily_work_logs w
                       JOIN pm_tasks t ON w.task_id = t.task_id
                       WHERE w.project_id = ? AND (w.work_date = ? OR (w.work_timestamp_utc >= ? AND w.work_timestamp_utc <= ?))
                       ORDER BY w.work_timestamp_utc ASC""",
                    (project_id, reporting_date, start_utc, end_utc),
                ).fetchall()
                # Strict guard: exclude rows whose local work_date != reporting_date if work_timestamp_utc fell across TZ boundary
                if str(r["work_date"]) == reporting_date or (start_utc <= str(r["work_timestamp_utc"]) <= end_utc)
            ]
            # Strict local-date filter when both work_date & timestamp exist
            work_logs = [w for w in work_logs if w["work_date"] == reporting_date]

            snap_row = conn.execute(
                "SELECT * FROM pm_daily_snapshots WHERE project_id = ? AND snapshot_date = ?",
                (project_id, reporting_date),
            ).fetchone()
            prev_snap_row = conn.execute(
                "SELECT * FROM pm_daily_snapshots WHERE project_id = ? AND snapshot_date < ? ORDER BY snapshot_date DESC LIMIT 1",
                (project_id, reporting_date),
            ).fetchone()
            recent_snaps = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM pm_daily_snapshots WHERE project_id = ? AND snapshot_date <= ? ORDER BY snapshot_date DESC LIMIT 7",
                    (project_id, reporting_date),
                ).fetchall()
            ]
            recent_snaps.reverse()

            fin_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM pm_daily_financials WHERE project_id = ? AND txn_date = ? ORDER BY txn_timestamp_utc ASC",
                    (project_id, reporting_date),
                ).fetchall()
            ]
            issue_rows = [
                dict(r)
                for r in conn.execute(
                    "SELECT * FROM pm_daily_issues WHERE project_id = ? AND (reported_date = ? OR updated_date = ?) ORDER BY schedule_impact_days DESC",
                    (project_id, reporting_date, reporting_date),
                ).fetchall()
            ]
            # Correlate eco_* POs, shipments, inspections & communications created/updated on reporting_date
            eco_pos = [
                dict(r)
                for r in conn.execute(
                    "SELECT p.*, v.company_name AS vendor_name, v.email AS vendor_email FROM eco_purchase_orders p JOIN eco_vendors v ON p.vendor_id = v.vendor_id WHERE p.order_date = ?",
                    (reporting_date,),
                ).fetchall()
            ]
            eco_shipments = [
                dict(r)
                for r in conn.execute(
                    "SELECT s.*, v.company_name AS vendor_name FROM eco_shipments s JOIN eco_vendors v ON s.vendor_id = v.vendor_id WHERE s.dispatch_date = ? OR s.actual_arrival_date = ? OR s.estimated_arrival_date = ?",
                    (reporting_date, reporting_date, reporting_date),
                ).fetchall()
            ]
            eco_inspections = [
                dict(r)
                for r in conn.execute(
                    "SELECT i.*, m.material_name, v.company_name AS vendor_name FROM eco_inspections i JOIN eco_materials m ON i.material_id = m.material_id JOIN eco_vendors v ON i.vendor_id = v.vendor_id WHERE i.inspected_at LIKE ?",
                    (f"{reporting_date}%",),
                ).fetchall()
            ]
            eco_comms = [
                dict(r)
                for r in conn.execute(
                    "SELECT c.*, v.company_name AS vendor_name FROM eco_communications c JOIN eco_vendors v ON c.vendor_id = v.vendor_id WHERE c.sent_at LIKE ?",
                    (f"{reporting_date}%",),
                ).fetchall()
            ]
        finally:
            conn.close()

        return {
            "work_logs": work_logs,
            "snapshot": dict(snap_row) if snap_row else None,
            "previous_snapshot": dict(prev_snap_row) if prev_snap_row else None,
            "recent_snapshots": recent_snaps,
            "financials": fin_rows,
            "issues": issue_rows,
            "eco_pos": eco_pos,
            "eco_shipments": eco_shipments,
            "eco_inspections": eco_inspections,
            "eco_communications": eco_comms,
        }

    def save_generated_report(
        self,
        *,
        report_id: str,
        project_id: str,
        org_id: str,
        reporting_date: str,
        timezone_name: str,
        generated_by: str,
        generated_at: str,
        data_snapshot_at: str,
        storage_location: str,
        filename: str,
        file_size_bytes: int,
        summary: dict[str, Any],
    ) -> dict[str, Any]:
        with self.store.transaction() as conn:
            conn.execute(
                """INSERT INTO pm_generated_reports (
                    report_id, project_id, org_id, reporting_date, timezone, generated_by,
                    generated_at, data_snapshot_at, storage_location, filename, file_size_bytes,
                    report_status, summary_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'READY', ?)
                ON CONFLICT (report_id) DO UPDATE SET
                    generated_at = EXCLUDED.generated_at,
                    data_snapshot_at = EXCLUDED.data_snapshot_at,
                    storage_location = EXCLUDED.storage_location,
                    filename = EXCLUDED.filename,
                    file_size_bytes = EXCLUDED.file_size_bytes,
                    report_status = 'READY',
                    summary_json = EXCLUDED.summary_json""",
                (
                    report_id,
                    project_id,
                    org_id,
                    reporting_date,
                    timezone_name,
                    generated_by,
                    generated_at,
                    data_snapshot_at,
                    storage_location,
                    filename,
                    int(file_size_bytes),
                    json.dumps(summary, default=str),
                ),
            )
        return self.get_generated_report(report_id) or {"report_id": report_id}

    def get_generated_report(self, report_id: str) -> Optional[dict[str, Any]]:
        conn = self.store._connect()
        try:
            row = conn.execute("SELECT * FROM pm_generated_reports WHERE report_id = ?", (report_id,)).fetchone()
            if not row:
                return None
            d = dict(row)
            try:
                d["summary"] = json.loads(d.pop("summary_json", "{}") or "{}")
            except Exception:
                d["summary"] = {}
            return d
        finally:
            conn.close()

    def list_generated_reports(self, *, project_id: Optional[str] = None, generated_by: Optional[str] = None) -> list[dict[str, Any]]:
        sql = "SELECT * FROM pm_generated_reports WHERE 1=1"
        params: list[Any] = []
        if project_id:
            sql += " AND project_id = ?"
            params.append(project_id)
        if generated_by:
            sql += " AND generated_by = ?"
            params.append(generated_by)
        sql += " ORDER BY generated_at DESC LIMIT 30"
        conn = self.store._connect()
        try:
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["summary"] = json.loads(d.pop("summary_json", "{}") or "{}")
            except Exception:
                d["summary"] = {}
            out.append(d)
        return out
