"""Service orchestrating date-bounded daily report generation, PDF validation, storage & authorization."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src.llm.client import BaseLLMClient
from src.reports.daily_analytics import build_daily_project_report_data
from src.reports.daily_pdf_renderer import render_daily_project_pdf
from src.storage.daily_report_store import DailyReportStore, sign_report_token, verify_report_token
from src.storage.db import StateStore
from src.storage.ecosystem_store import EcosystemStore


def generate_daily_project_report(
    store: StateStore,
    data_dir: Path | str,
    *,
    project_id: str = "PRJ-ALPHA-DC",
    user_id: str = "guest",
    timezone_name: str = "Asia/Kolkata",
    query: str = "",
    explicit_date: Optional[str] = None,
    reference_utc: Optional[datetime] = None,
    llm_client: Optional[BaseLLMClient] = None,
    use_llm: bool = False,
) -> dict[str, Any]:
    """Generate, validate & persist a dated daily project PDF report plus metadata & signed download link."""
    d_store = DailyReportStore(store, data_dir)
    eco_store = EcosystemStore(store, data_dir)
    data = build_daily_project_report_data(
        d_store,
        eco_store,
        project_id=project_id,
        reference_utc=reference_utc,
        timezone_name=timezone_name,
        query=query,
        explicit_date=explicit_date,
        llm_client=llm_client,
        use_llm=use_llm,
    )
    rep_date = data["window"]["reporting_date"]
    report_id = f"RPT-DAILY-{rep_date.replace('-', '')}-{uuid.uuid4().hex[:6].upper()}"
    filename = f"Amber_Project_Daily_Report_{rep_date}.pdf"
    storage_dir = Path(data_dir) / "reports" / "daily" / project_id
    out_path = storage_dir / f"{report_id}_{filename}"

    rendered = render_daily_project_pdf(data, output_path=out_path)
    meta = d_store.save_generated_report(
        report_id=report_id,
        project_id=project_id,
        org_id=data["overall_status"].get("org_id") or "ORG-ALPHA-DC",
        reporting_date=rep_date,
        timezone_name=data["window"]["timezone"],
        generated_by=user_id,
        generated_at=data["window"]["generated_at_utc"],
        data_snapshot_at=data["window"]["end_utc_iso"],
        storage_location=str(out_path),
        filename=filename,
        file_size_bytes=rendered["file_size_bytes"],
        summary={
            "overall_completion_pct": data["overall_status"]["overall_completion_pct"],
            "yesterday_contribution_pct": data["overall_status"]["yesterday_contribution_pct"],
            "has_recorded_activity": data["has_recorded_activity"],
            "workday_type": data["workday_type"],
            "issues_count": len(data["issues"]),
        },
    )
    exp = int(datetime.now(timezone.utc).timestamp()) + 3600
    sig = sign_report_token(report_id, user_id, exp)
    signed_download_url = f"/api/reports/daily/{report_id}/download?exp={exp}&sig={sig}&uid={user_id}"

    return {
        "report_id": report_id,
        "meta": meta,
        "filename": filename,
        "file_size_bytes": rendered["file_size_bytes"],
        "page_count": rendered["page_count"],
        "storage_location": str(out_path),
        "download_url": f"/api/reports/daily/{report_id}/download",
        "signed_download_url": signed_download_url,
        "json_url": f"/api/reports/daily/{report_id}",
        "data": data,
    }


def authorize_report_access(
    report_meta: dict[str, Any],
    *,
    user_id: Optional[str],
    vendor_header: Optional[str] = None,
    exp: Optional[int] = None,
    sig: Optional[str] = None,
    uid_param: Optional[str] = None,
) -> None:
    """Block unauthorized users and strictly forbid vendor accounts from confidential client project reports."""
    if vendor_header and vendor_header.strip():
        raise PermissionError("Unauthorized: vendors cannot access confidential client daily project reports.")
    owner = str(report_meta.get("generated_by") or "guest")
    if exp is not None and sig is not None:
        sig_uid = (uid_param or user_id or "guest").strip()
        if not verify_report_token(report_meta["report_id"], sig_uid, int(exp), sig):
            raise PermissionError("Invalid or expired signed report download link.")
        if owner != "guest" and sig_uid != owner:
            raise PermissionError("Signed report token does not match authorized report owner.")
        return
    eff_user = (user_id or "guest").strip()
    if owner != "guest" and eff_user != owner:
        raise PermissionError("Forbidden: report belongs to another authorized user or organization.")
