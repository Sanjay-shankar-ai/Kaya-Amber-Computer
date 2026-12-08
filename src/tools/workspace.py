"""Read-only workspace tools operating strictly on real project files with exact locators."""
from __future__ import annotations

import io
import json
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

try:
    import pymupdf as fitz  # PyMuPDF
except ImportError:
    fitz = None  # type: ignore[assignment]
import openpyxl
import pandas as pd
import pdfplumber

from src.schemas.common import SourceCitation
from src.storage.pg_workspace import (
    get_workspace_pg_adapter,
    ws_exists,
    ws_list_rel,
    ws_read_bytes,
    ws_read_json,
    ws_read_text,
)
from src.tools.fault_injector import maybe_raise_fault
from src.utils.formatting import format_inr


def _parse_date(val: str) -> Optional[date]:
    if not val or not str(val).strip():
        return None
    try:
        return datetime.strptime(str(val).strip()[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def list_workspace_files(data_dir: Path | str) -> dict[str, Any]:
    """Discover all files available in the project workspace (Postgres-backed or local disk)."""
    return {
        "vendors_file": "vendors.json" if ws_exists(data_dir, "vendors.json") else None,
        "submittal_log": "submittal_log.csv" if ws_exists(data_dir, "submittal_log.csv") else None,
        "schedule_json": "schedule.json" if ws_exists(data_dir, "schedule.json") else None,
        "schedule_csv": "schedule.csv" if ws_exists(data_dir, "schedule.csv") else None,
        "bids_index": "bids/bids_index.json" if ws_exists(data_dir, "bids/bids_index.json") else None,
        "specs": ws_list_rel(data_dir, "specs", ".pdf"),
        "submittals": ws_list_rel(data_dir, "submittals", ".pdf"),
        "bids": ws_list_rel(data_dir, "bids", ".pdf"),
        "inbox_emails": ws_list_rel(data_dir, "emails/inbox", ".json"),
        "outbox_emails": ws_list_rel(data_dir, "emails/outbox", ".json"),
        "orders": ws_list_rel(data_dir, "orders", ".json"),
    }


def read_vendors(data_dir: Path | str) -> dict[str, Any]:
    maybe_raise_fault(data_dir, "read_vendors")
    vendors = ws_read_json(data_dir, "vendors.json", [])
    citations = [
        SourceCitation(
            source_type="vendor_registry",
            document="vendors.json",
            locator=f"vendor_id={v['vendor_id']}",
            excerpt=f"{v['vendor_id']} {v['vendor_name']} ({v['trade']}) email={v['email']}",
            verified=True,
        ).model_dump()
        for v in vendors
    ]
    return {"vendors": vendors, "count": len(vendors), "citations": citations}


def read_submittal_log(
    data_dir: Path | str,
    *,
    as_of_date: str = "2026-08-10",
    status_filter: Optional[str] = None,
    overdue_gt_days: Optional[int] = None,
    package_id: Optional[str] = None,
    spec_section_prefix: Optional[str] = None,
) -> dict[str, Any]:
    """Read submittal_log.csv via pandas with exact 1-based CSV row numbers and overdue math."""
    maybe_raise_fault(data_dir, "read_submittal_log")
    df = pd.read_csv(io.StringIO(ws_read_text(data_dir, "submittal_log.csv")), dtype=str).fillna("")
    ref_date = _parse_date(as_of_date) or date(2026, 8, 10)

    records: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []

    for idx, row in df.iterrows():
        csv_row_num = int(idx) + 2  # Header is row 1
        rec = {k: str(v) for k, v in row.to_dict().items()}
        due = _parse_date(rec.get("due_date", ""))
        submitted = _parse_date(rec.get("submitted_date", ""))
        status = rec.get("status", "").upper()

        days_overdue = 0
        if due and not submitted and status not in ("APPROVED", "SUBMITTED", "UNDER_REVIEW"):
            delta = (ref_date - due).days
            days_overdue = max(0, delta)
        rec["days_overdue"] = days_overdue
        rec["csv_row"] = csv_row_num

        if status_filter and status != status_filter.upper():
            continue
        if overdue_gt_days is not None and days_overdue <= int(overdue_gt_days):
            continue
        if package_id and rec.get("package_id", "").upper() != package_id.upper():
            continue
        if spec_section_prefix and not rec.get("spec_section", "").startswith(spec_section_prefix):
            continue

        records.append(rec)
        citations.append(
            SourceCitation(
                source_type="csv",
                document="submittal_log.csv",
                locator=f"row={csv_row_num}",
                excerpt=(
                    f"{rec['submittal_id']} | {rec['title']} | vendor={rec['vendor_name']} ({rec['vendor_id']}) "
                    f"| status={rec['status']} | due={rec['due_date']} | overdue={days_overdue}d"
                )[:380],
                verified=True,
            ).model_dump()
        )

    return {
        "as_of_date": as_of_date,
        "total_matched": len(records),
        "submittals": records,
        "citations": citations,
    }


def read_schedule(
    data_dir: Path | str,
    *,
    package_id: Optional[str] = None,
    critical_only: bool = False,
    activity_id: Optional[str] = None,
) -> dict[str, Any]:
    """Read CPM schedule.json with critical path, float, predecessors, and milestone targets."""
    maybe_raise_fault(data_dir, "read_schedule")
    sched = ws_read_json(data_dir, "schedule.json", {"activities": []})
    activities = sched.get("activities", [])
    matched = []
    citations = []
    for act in activities:
        if package_id and act.get("package_id", "").upper() != package_id.upper():
            continue
        if critical_only and not act.get("is_critical_path", False):
            continue
        if activity_id and act.get("activity_id", "").upper() != activity_id.upper():
            continue
        matched.append(act)
        citations.append(
            SourceCitation(
                source_type="schedule",
                document="schedule.json",
                locator=f"activity_id={act['activity_id']}",
                excerpt=(
                    f"{act['activity_id']} {act['name']} | finish={act['finish_date']} | "
                    f"float={act['total_float_days']}d | critical={act['is_critical_path']} | "
                    f"milestone={act['milestone_target']}"
                )[:380],
                verified=True,
            ).model_dump()
        )
    return {
        "project_name": sched.get("project_name"),
        "baseline_date": sched.get("baseline_date"),
        "critical_milestone": sched.get("critical_milestone"),
        "activities": matched,
        "count": len(matched),
        "citations": citations,
    }


def read_inbox(
    data_dir: Path | str,
    *,
    related_entity: Optional[str] = None,
    vendor_id: Optional[str] = None,
    email_id: Optional[str] = None,
) -> dict[str, Any]:
    """Read vendor and project emails from PostgreSQL `project_emails` / workspace inbox."""
    maybe_raise_fault(data_dir, "read_inbox")
    emails: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    pg = get_workspace_pg_adapter(data_dir)
    if pg is not None:
        conn = pg.connect()
        try:
            rows = conn.execute(
                "SELECT email_id, folder, rel_path, data_json, thread_id, job_id, message_type FROM project_emails ORDER BY email_date ASC, email_id ASC"
            ).fetchall()
            for r in rows:
                if str(r.get("folder") or "") != "inbox":
                    continue
                eml = json.loads(r["data_json"] or "{}")
                if not eml:
                    continue
                if r.get("thread_id"):
                    eml.setdefault("thread_id", r["thread_id"])
                if r.get("job_id"):
                    eml.setdefault("job_id", r["job_id"])
                if r.get("message_type"):
                    eml.setdefault("message_type", r["message_type"])
                seen_ids.add(str(eml.get("email_id") or r["email_id"]))
                _append_matched_email(
                    emails,
                    citations,
                    eml,
                    str(r["rel_path"]),
                    related_entity=related_entity,
                    vendor_id=vendor_id,
                    email_id=email_id,
                )
        finally:
            conn.close()

    for rel_path in ws_list_rel(data_dir, "emails/inbox", ".json"):
        eml = ws_read_json(data_dir, rel_path, {}) or {}
        if not eml:
            continue
        eid = str(eml.get("email_id") or "")
        if eid and eid in seen_ids:
            continue
        _append_matched_email(
            emails,
            citations,
            eml,
            rel_path,
            related_entity=related_entity,
            vendor_id=vendor_id,
            email_id=email_id,
        )

    emails.sort(key=lambda e: (e.get("date", ""), e.get("email_id", "")))
    return {"emails": emails, "count": len(emails), "citations": citations}


def _append_matched_email(
    emails: list[dict[str, Any]],
    citations: list[dict[str, Any]],
    eml: dict[str, Any],
    rel_path: str,
    *,
    related_entity: Optional[str],
    vendor_id: Optional[str],
    email_id: Optional[str],
) -> None:
    if email_id and str(eml.get("email_id", "")).upper() != email_id.upper():
        return
    if vendor_id and str(eml.get("vendor_id") or "").upper() != vendor_id.upper():
        return
    if related_entity:
        rel = [str(x).upper() for x in eml.get("related_entities", [])]
        haystack = f"{eml.get('subject', '')} {eml.get('body', '')}".upper()
        if related_entity.upper() not in rel and related_entity.upper() not in haystack:
            return
    emails.append(eml)
    citations.append(
        SourceCitation(
            source_type="email",
            document=rel_path,
            locator=f"email_id={eml.get('email_id', '')}",
            excerpt=f"[{eml.get('date', '')}] From {eml.get('from', '')} — {eml.get('subject', '')}: {str(eml.get('body', ''))[:200]}"[:380],
            verified=True,
        ).model_dump()
    )


def read_pdf(
    data_dir: Path | str,
    rel_path: str,
    *,
    page: Optional[int] = None,
    llm_client: Optional[Any] = None,
    job_id: str = "pdf-read",
) -> dict[str, Any]:
    """Extract page-by-page text via PyMuPDF (fitz) + tables via pdfplumber; use Gemini multimodal fallback ONLY on failed pages."""
    maybe_raise_fault(data_dir, "read_pdf")
    norm_rel = rel_path.replace("\\", "/").lstrip("/")
    if not ws_exists(data_dir, norm_rel):
        raise FileNotFoundError(f"PDF document not found in workspace: {norm_rel}")

    pages_out: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    multimodal_pages: list[int] = []

    pdf_bytes = ws_read_bytes(data_dir, norm_rel)
    doc = fitz.open(stream=pdf_bytes, filetype="pdf") if fitz is not None else None
    try:
        with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
            total_pages = doc.page_count if doc is not None else len(pdf.pages)
            for idx in range(1, total_pages + 1):
                if page is not None and idx != int(page):
                    continue
                extraction_method = "pymupdf_fitz" if doc is not None else "pdfplumber_local"
                text = ""
                if doc is not None:
                    try:
                        fitz_page = doc.load_page(idx - 1)
                        text = (fitz_page.get_text("text") or "").strip()
                    except Exception:
                        text = ""
                try:
                    plumber_page = pdf.pages[idx - 1]
                    if len(text) < 20:
                        text = (plumber_page.extract_text() or "").strip()
                        extraction_method = "pdfplumber_local"
                    tables = plumber_page.extract_tables() or []
                except Exception:
                    tables = []

                if len(text) < 25 and not tables and llm_client is not None:
                    if doc is not None:
                        try:
                            pix = doc.load_page(idx - 1).get_pixmap(dpi=150)
                            mm_text = llm_client.extract_pdf_page_multimodal(
                                image_bytes=pix.tobytes("png"),
                                document=norm_rel,
                                page_num=idx,
                                job_id=job_id,
                            )
                            if mm_text:
                                text = mm_text
                                extraction_method = "gemini_multimodal_fallback"
                                multimodal_pages.append(idx)
                        except Exception:
                            extraction_method = "pymupdf_empty"
                    else:
                        extraction_method = "pdfplumber_empty"

                pages_out.append(
                    {
                        "page": idx,
                        "text": text,
                        "tables": tables,
                        "extraction_method": extraction_method,
                    }
                )
                first_snippet = text.replace("\n", " ")[:280]
                citations.append(
                    SourceCitation(
                        source_type="bid" if norm_rel.startswith("bids/") else "pdf",
                        document=norm_rel,
                        locator=f"page={idx}",
                        excerpt=first_snippet or f"Page {idx} of {norm_rel}",
                        verified=True,
                    ).model_dump()
                )
    finally:
        if doc is not None:
            doc.close()

    return {
        "document": norm_rel,
        "total_pages": total_pages,
        "multimodal_fallback_pages": multimodal_pages,
        "pages": pages_out,
        "citations": citations,
    }


def read_excel(
    data_dir: Path | str,
    rel_path: str,
    *,
    sheet_name: Optional[str] = None,
    filter_column: Optional[str] = None,
    filter_value: Optional[str] = None,
    limit: int = 100,
) -> dict[str, Any]:
    """Read Excel (.xlsx/.xlsm) or CSV files using OpenPyXL & pandas with exact sheet & row citations."""
    maybe_raise_fault(data_dir, "read_excel")
    norm_rel = rel_path.replace("\\", "/").lstrip("/")
    if not ws_exists(data_dir, norm_rel):
        raise FileNotFoundError(f"Spreadsheet not found in workspace: {norm_rel}")

    rows: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    sheets: list[str] = []
    active_sheet = sheet_name or "csv"

    if norm_rel.lower().endswith(".csv"):
        df = pd.read_csv(io.StringIO(ws_read_text(data_dir, norm_rel)), dtype=str).fillna("")
        sheets = ["csv"]
        for idx, row in df.iterrows():
            rec = {str(k): str(v) for k, v in row.to_dict().items()}
            rec["_row"] = int(idx) + 2
            rows.append(rec)
    else:
        raw_bytes = ws_read_bytes(data_dir, norm_rel)
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        try:
            sheets = list(wb.sheetnames)
            active_sheet = sheet_name if sheet_name in sheets else (sheets[0] if sheets else "")
            if active_sheet:
                ws = wb[active_sheet]
                it = ws.iter_rows(values_only=True)
                headers = [str(h or f"col_{i+1}").strip() for i, h in enumerate(next(it, ()))]
                for r_idx, vals in enumerate(it, start=2):
                    if not any(v is not None and str(v).strip() != "" for v in vals):
                        continue
                    rec = {
                        headers[i] if i < len(headers) else f"col_{i+1}": ("" if vals[i] is None else str(vals[i]))
                        for i in range(len(vals))
                    }
                    rec["_row"] = r_idx
                    rows.append(rec)
        finally:
            wb.close()

    if filter_column and filter_value is not None:
        fv = str(filter_value).strip().lower()
        rows = [r for r in rows if fv in str(r.get(filter_column, "")).lower()]

    rows = rows[: int(limit)]
    for r in rows[:25]:
        row_no = r.get("_row", "?")
        citations.append(
            SourceCitation(
                source_type="csv" if norm_rel.lower().endswith(".csv") else "excel",
                document=norm_rel,
                locator=f"sheet={active_sheet},row={row_no}",
                excerpt=json.dumps({k: v for k, v in r.items() if k != "_row"}, ensure_ascii=False)[:360],
                verified=True,
            ).model_dump()
        )
    return {
        "document": norm_rel,
        "sheets": sheets,
        "sheet": active_sheet,
        "total_matched": len(rows),
        "rows": rows,
        "citations": citations,
    }


ALLOWED_PROJECT_TABLES = {
    "materials_bom",
    "vendors",
    "purchase_orders",
    "schedule_activities",
    "delay_events",
    "submittal_log",
    "bid_documents",
    "project_emails",
    "project_floors",
    "vendor_quotations",
    "rfq_barriers",
    "payment_approvals",
    "uploaded_documents",
    "vendor_contacts_memory",
    "vendor_budget_alerts",
    "approvals",
    "jobs",
    "action_log",
    "disagreements",
}


def query_project_postgres(
    store: Any,
    data_dir: Path | str,
    *,
    table_name: str,
    where_filters: Optional[dict[str, Any]] = None,
    min_filters: Optional[dict[str, float]] = None,
    max_filters: Optional[dict[str, float]] = None,
    text_search: Optional[str] = None,
    limit: int = 50,
) -> dict[str, Any]:
    """Safe parameterized PostgreSQL query over Project Alpha / Vendor Mail tables for arbitrary jobs."""
    tbl = table_name.strip().lower()
    if tbl not in ALLOWED_PROJECT_TABLES:
        raise ValueError(f"Unsupported or disallowed table '{table_name}'. Allowed: {sorted(ALLOWED_PROJECT_TABLES)}")

    conn = store._connect()
    try:
        cols_info = conn.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = ? ORDER BY ordinal_position",
            (tbl,),
        ).fetchall()
        valid_cols = {str(r["column_name"]) for r in cols_info}
        clauses: list[str] = []
        params: list[Any] = []

        for col, val in (where_filters or {}).items():
            if col not in valid_cols:
                continue
            clauses.append(f"LOWER(CAST({col} AS TEXT)) = ?")
            params.append(str(val).strip().lower())

        for col, min_val in (min_filters or {}).items():
            if col not in valid_cols:
                continue
            clauses.append(f"{col} > ?")
            params.append(min_val)

        for col, max_val in (max_filters or {}).items():
            if col not in valid_cols:
                continue
            clauses.append(f"{col} <= ?")
            params.append(max_val)

        if text_search and text_search.strip():
            term = f"%{text_search.strip().lower()}%"
            search_col = "data_json" if "data_json" in valid_cols else next(iter(valid_cols), None)
            if search_col:
                clauses.append(f"LOWER(CAST({search_col} AS TEXT)) LIKE ?")
                params.append(term)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(max(1, min(int(limit), 200)))
        raw_rows = conn.execute(f"SELECT * FROM {tbl} {where_sql} LIMIT ?", tuple(params)).fetchall()
    finally:
        conn.close()

    rows_out: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    pk_col = next((c for c in ("material_id", "vendor_id", "po_number", "activity_id", "delay_id", "submittal_id", "bid_id", "email_id", "floor_id", "quote_id", "rfq_batch_id", "payment_id", "doc_id", "alert_id", "approval_id") if raw_rows and c in raw_rows[0]), "row")

    for idx, r in enumerate(raw_rows):
        d = dict(r)
        if isinstance(d.get("data_json"), str):
            try:
                parsed = json.loads(d.pop("data_json"))
                d = {**parsed, **d}
            except Exception:
                pass
        rows_out.append(d)
        if idx < 25:
            pk_val = d.get(pk_col, idx + 1)
            citations.append(
                SourceCitation(
                    source_type="json",
                    document=f"postgres:{tbl}",
                    locator=f"{pk_col}={pk_val}",
                    excerpt=json.dumps(d, ensure_ascii=False, default=str)[:340],
                    verified=True,
                ).model_dump()
            )

    return {
        "table_name": tbl,
        "total_matched": len(rows_out),
        "rows": rows_out,
        "citations": citations,
    }


def search_workspace_rag(
    store: Any,
    data_dir: Path | str,
    *,
    query: str,
    limit: int = 6,
    source_table: Optional[str] = None,
) -> dict[str, Any]:
    """Search Project Alpha & uploaded documents via Supabase pgvector hybrid RAG."""
    from src.tools.rag_store import search_knowledge_base

    return search_knowledge_base(store, data_dir, query=query, limit=limit, source_table=source_table)


def _select_package_entry(idx: dict[str, Any], package_id: Optional[str]) -> Optional[dict[str, Any]]:
    """Resolve either single-package root or multi-package `packages` dict/list in bids_index.json."""
    packages = idx.get("packages")
    if isinstance(packages, dict):
        if package_id:
            for k, v in packages.items():
                if k.upper() == package_id.upper() or str(v.get("package_id", "")).upper() == package_id.upper():
                    return {"package_id": v.get("package_id", k), **v}
            return None
        first_k, first_v = next(iter(packages.items()), (None, None))
        return {"package_id": first_v.get("package_id", first_k), **first_v} if first_v else None
    if isinstance(packages, list):
        if package_id:
            for item in packages:
                if str(item.get("package_id", "")).upper() == package_id.upper():
                    return item
            return None
        return packages[0] if packages else None
    if package_id and idx.get("package_id", "").upper() != package_id.upper():
        return None
    return idx


def read_bids_index(data_dir: Path | str, package_id: Optional[str] = None) -> dict[str, Any]:
    """Read bids/bids_index.json (single or multi-package) and page texts of all bid PDFs."""
    maybe_raise_fault(data_dir, "read_bids_index")
    raw_idx = ws_read_json(data_dir, "bids/bids_index.json", {})
    idx = _select_package_entry(raw_idx, package_id)
    if idx is None:
        return {"package_id": package_id, "bids": [], "citations": [], "missing_data": [f"No bids found for {package_id}"]}

    pkg_id = str(idx.get("package_id") or package_id or "PKG-MAIN")
    budget_inr = int(idx["budget_limit_inr"])
    enriched = []
    citations = [
        SourceCitation(
            source_type="json",
            document="bids/bids_index.json",
            locator=f"package_id={pkg_id}",
            excerpt=f"Package {pkg_id} budget={format_inr(budget_inr)} (excl. GST) target={idx['target_delivery_date']}",
            verified=True,
        ).model_dump()
    ]
    for b in idx.get("bids", []):
        pdf_data = read_pdf(data_dir, b["document"])
        enriched.append({**b, "pages": pdf_data["pages"]})
        citations.extend(pdf_data["citations"])

    return {
        "currency": "INR",
        "package_id": pkg_id,
        "spec_document": idx["spec_document"],
        "budget_limit_inr": budget_inr,
        "target_delivery_date": idx["target_delivery_date"],
        "standard_allowances_inr": {k: int(v) for k, v in idx.get("standard_allowances_inr", {}).items()},
        "bids": enriched,
        "citations": citations,
    }


def read_project_overview(
    store: Any,
    data_dir: Path | str,
    *,
    session_id: str = "CHAT-ALPHA-MAIN",
) -> dict[str, Any]:
    """Read comprehensive live Project Alpha status: floor construction, budget/spent, finish timeline & recovery options."""
    from src.project.service import ProjectViewService
    from src.reports.metrics_engine import build_executive_report_skeleton

    pv = ProjectViewService(
        data_dir=data_dir,
        store=store,
        confidence_threshold=0.75,
        default_session_id=session_id,
    )
    summary = pv.get_summary(session_id).model_dump()
    floors = [f.model_dump() for f in pv.list_floors(session_id)]
    job = store.get_job(session_id) or {"job_id": session_id, "current_sim_day": 1, "as_of_date": "2026-08-10"}
    exec_data = build_executive_report_skeleton(
        data_dir=data_dir,
        job_snapshot={"job": job, "latest_steps": [], "citations": []},
        confidence_threshold=0.75,
        usd_inr_rate=84.0,
    )
    cb = exec_data.cost_and_budget
    wk = exec_data.work_completed
    c = exec_data.cover
    remaining_days = max(0, (datetime.strptime(c.forecast_finish_range.likely[:10], "%Y-%m-%d").date() - datetime.strptime(exec_data.meta.report_date[:10], "%Y-%m-%d").date()).days)

    cits = [
        SourceCitation(
            source_type="json",
            document="project.json",
            locator=f"project_id={exec_data.meta.project_id}",
            excerpt=f"{exec_data.meta.project_name}: Total Budget {format_inr(cb.total_budget_inr)}, Contract Finish {c.contract_finish_date}",
            verified=True,
        ).model_dump(),
        SourceCitation(
            source_type="json",
            document="floors.json",
            locator="floors_summary=all",
            excerpt=f"Building completion: {wk.overall_actual_pct:.1f}% actual vs {wk.overall_planned_pct:.1f}% planned ({wk.floors_built} of {wk.floors_total} floors built)",
            verified=True,
        ).model_dump(),
        SourceCitation(
            source_type="json",
            document="purchase_orders.json",
            locator="po_totals=committed_and_spent",
            excerpt=f"Committed POs {format_inr(cb.committed_inr)} | Paid/Spent {format_inr(cb.spent_to_date_inr)} | Remaining {format_inr(cb.remaining_budget_inr)}",
            verified=True,
        ).model_dump(),
    ]
    return {
        "project_name": exec_data.meta.project_name,
        "as_of_date": exec_data.meta.report_date,
        "verdict": c.verdict,
        "building_progress": {
            "overall_actual_pct": round(wk.overall_actual_pct, 1),
            "overall_planned_pct": round(wk.overall_planned_pct, 1),
            "variance_pct": round(wk.variance_pct, 1),
            "floors_built": wk.floors_built,
            "floors_in_progress": wk.floors_in_progress,
            "floors_remaining": max(0, wk.floors_total - wk.floors_built - wk.floors_in_progress),
            "floors_total": wk.floors_total,
            "floors": [
                {"floor_id": f["floor_id"], "name": f["name"], "status": f["plain_status"], "pct_complete": f["pct_complete"]}
                for f in floors
            ],
        },
        "budget_and_spend": {
            "total_budget_inr": cb.total_budget_inr,
            "committed_po_inr": cb.committed_inr,
            "spent_to_date_inr": cb.spent_to_date_inr,
            "remaining_budget_inr": cb.remaining_budget_inr,
            "forecast_at_completion_inr": cb.forecast_at_completion_inr,
            "overrun_or_underrun_inr": cb.variance_inr,
        },
        "timeline": {
            "contract_finish_date": c.contract_finish_date,
            "forecast_finish_earliest": c.forecast_finish_range.earliest,
            "forecast_finish_likely": c.forecast_finish_range.likely,
            "forecast_finish_latest": c.forecast_finish_range.latest,
            "delay_days": max(0, (datetime.strptime(c.forecast_finish_range.likely[:10], "%Y-%m-%d").date() - datetime.strptime(c.contract_finish_date[:10], "%Y-%m-%d").date()).days),
            "remaining_calendar_days_to_finish": remaining_days,
        },
        "summary": summary,
        "citations": cits,
    }


def read_delayed_deliveries(
    store: Any,
    data_dir: Path | str,
    *,
    gt_days: Optional[int] = None,
    as_of_date: str = "2026-08-10",
) -> dict[str, Any]:
    """Read delayed material deliveries + vendor inbox root causes strictly filtered by days_late > gt_days."""
    mats = ws_read_json(data_dir, "materials_bom.json", []) or []
    delays = ws_read_json(data_dir, "delay_events.json", []) or []
    vendors = {v["vendor_id"]: v for v in (ws_read_json(data_dir, "vendors.json", []) or [])}
    sched = read_schedule(data_dir)
    act_by_id = {a["activity_id"]: a for a in sched["activities"]}
    inbox = read_inbox(data_dir)["emails"]

    delay_by_mat = {d.get("material_id"): d for d in delays if d.get("material_id")}
    matched: list[dict[str, Any]] = []
    citations: list[dict[str, Any]] = []
    seen_c: set[tuple[str, str]] = set()

    for m in mats:
        mid = m["material_id"]
        d = delay_by_mat.get(mid)
        days_late = int(d.get("days_late") or 0) if d else int(m.get("days_past_safe_order") or 0)
        if days_late <= 0:
            continue
        if gt_days is not None and days_late <= int(gt_days):
            continue
        vid = str(d.get("vendor_id") if d and d.get("vendor_id") else m.get("vendor_id") or "").strip()
        vrec = vendors.get(vid, {})
        aid = str((d.get("activity_id") if d else None) or m.get("activity_id") or "")
        act = act_by_id.get(aid)
        flt = int(act.get("total_float_days", m.get("float_days", 0))) if act else int(m.get("float_days", 0))
        impact = max(0, days_late - max(0, flt)) if d is None else int(d.get("impact_on_finish_days") or max(0, days_late - max(0, flt)))
        vendor_emails = [
            {"email_id": e.get("email_id"), "subject": e.get("subject"), "date": e.get("date"), "excerpt": str(e.get("body", ""))[:180]}
            for e in inbox
            if (e.get("vendor_id") == vid and vid) or mid in str(e.get("body", ""))
        ]
        reason = (d.get("cause_summary") if d else None) or m.get("delay_reason") or f"Delayed by {days_late} days against required date {m.get('required_on_site_date')}"
        matched.append(
            {
                "material_id": mid,
                "material_name": m["item"],
                "vendor_id": vid or "UNKNOWN",
                "vendor_name": vrec.get("vendor_name") or m.get("vendor_name") or "No vendor linked",
                "vendor_email": vrec.get("email") or "",
                "po_number": m.get("po_number") or "Not issued",
                "days_late": days_late,
                "float_days": flt,
                "impact_on_finish_days": impact,
                "is_critical_path": bool((act and act.get("is_critical_path")) or flt <= 0),
                "reason": reason,
                "email_history": vendor_emails[:3],
                "required_on_site_date": m.get("required_on_site_date"),
                "cost_inr": m.get("total_cost_inr", 0),
            }
        )
        for c in (
            SourceCitation(
                source_type="json",
                document="materials_bom.json",
                locator=f"material_id={mid}",
                excerpt=f"{m['item']} ({mid}) | vendor={vrec.get('vendor_name') or vid} | days_late={days_late}d | float={flt}d",
                verified=True,
            ),
            SourceCitation(
                source_type="json",
                document="delay_events.json" if d else "materials_bom.json",
                locator=f"delay_id={d['delay_id']}" if d else f"material_id={mid}",
                excerpt=str(reason)[:320],
                verified=True,
            ),
        ):
            k = (c.document, c.locator)
            if k not in seen_c:
                seen_c.add(k)
                citations.append(c.model_dump())

    matched.sort(key=lambda x: (-x["impact_on_finish_days"], -x["days_late"]))
    return {
        "as_of_date": as_of_date,
        "filter_gt_days": gt_days,
        "count": len(matched),
        "delayed_deliveries": matched,
        "citations": citations,
    }


def evaluate_vendor_quotations_and_bids(
    store: Any,
    data_dir: Path | str,
    *,
    budget_limit_inr: Optional[int] = None,
    target_date: Optional[str] = None,
    job_id: Optional[str] = None,
) -> dict[str, Any]:
    """Evaluate active Vendor Mail quotations and workspace package bids by exact specs, budget, and nearest delivery."""
    from src.orchestrator.conflict_resolver import resolve_vendor_quotes_conflict
    from src.specialists.bid_leveling_server import level_bids_for_package

    active_quotes = store.list_vendor_quotations(job_id=job_id, active_only=True) if store else []
    barriers = store.list_rfq_barriers(job_id=job_id) if store else []
    waiting_barriers = [b for b in barriers if b.get("status") == "WAITING_ALL_QUOTES"]

    # If live Vendor Mail quotations exist, prioritize resolving them cleanly
    if active_quotes:
        cap = budget_limit_inr or (barriers[0].get("budget_limit_inr") if barriers else None)
        tdate = target_date or (barriers[0].get("deadline_date") if barriers else "2027-03-15")
        resolved = resolve_vendor_quotes_conflict(
            active_quotes,
            budget_limit_inr=cap,
            deadline_date=tdate,
        )
        cits = [
            SourceCitation(
                source_type="postgres",
                document="postgres:vendor_quotations",
                locator=f"quote_id={q['quote_id']}",
                excerpt=f"{q['vendor_name']} quoted {format_inr(q['quoted_amount_inr'])} | spec_ok={q.get('spec_compliant')} | delivery={q.get('delivery_days')}d",
                verified=True,
            ).model_dump()
            for q in active_quotes[:10]
        ]
        return {
            "source": "vendor_mail_quotations",
            "waiting_rfq_barriers": waiting_barriers,
            "resolution": resolved,
            "citations": cits,
            "confidence": {"score": 0.92, "rationale": "Evaluated submitted Vendor Mail quotations against specs, budget, and delivery.", "missing_data": []},
        }

    # Otherwise evaluate seeded Project Alpha Switchgear package bids
    bid_rep = level_bids_for_package("PKG-SWG-480V", budget_limit_inr=budget_limit_inr, target_date=target_date, data_dir=data_dir)
    bids = [b.model_dump() for b in bid_rep.leveled_bids]
    cap = int(budget_limit_inr or bid_rep.budget_limit_inr)
    tdate = str(target_date or bid_rep.target_date)

    # Check spec compliance from bids_index / spec_flags: reject incomplete specs & over-budget & late delivery
    qualifying: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for b in bids:
        reasons: list[str] = []
        if b.get("missing_fields"):
            reasons.append(f"Incomplete specifications ({len(b['missing_fields'])} missing)")
        if b.get("spec_flags"):
            reasons.append("; ".join(b["spec_flags"]))
        if not b.get("within_budget"):
            reasons.append(f"Over budget ({format_inr(b.get('leveled_price_inr') or b.get('base_price_inr') or 0)} > {format_inr(cap)})")
        if b.get("meets_target_date") is False:
            reasons.append(f"Delivery {b.get('quoted_delivery_date')} misses target {tdate}")
        if reasons:
            rejected.append({**b, "rejection_reasons": reasons})
        else:
            qualifying.append(b)

    # Sort qualifying by nearest delivery date + leveled price balance (or leveled cost, zero exclusions)
    qualifying.sort(key=lambda x: (len(x.get("hidden_exclusions") or []), str(x.get("quoted_delivery_date") or "9999-12-31"), int(x.get("leveled_price_inr") or 999999999)))
    winner = qualifying[0] if qualifying else None
    cits = [c.model_dump() for c in bid_rep.citations[:12]]
    return {
        "source": "bid_documents",
        "package_id": bid_rep.package_id,
        "budget_limit_inr": cap,
        "target_date": tdate,
        "waiting_rfq_barriers": waiting_barriers,
        "winner": winner,
        "qualifying_bids": qualifying,
        "rejected_bids": rejected,
        "bid_leveling_rationale": bid_rep.recommendation_rationale,
        "citations": cits,
        "confidence": {"score": 0.90 if winner else 0.72, "rationale": "Evaluated package bids across exact spec conformance, leveled cost within budget, and earliest qualifying delivery.", "missing_data": []},
    }
