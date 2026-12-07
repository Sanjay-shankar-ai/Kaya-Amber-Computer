"""Source inspection route (/api/sources) for PDFs, tables, emails, and uploaded docs."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from src.api.starlette_router import APIRouter, HTTPException, Query

from src.config import Settings
from src.storage.pg_workspace import ws_read_json
from src.tools.workspace import read_inbox, read_pdf, read_schedule, read_submittal_log
from src.utils.formatting import format_indian_date, format_inr


def inspect_source_document(
    cfg: Settings,
    runtime: Any,
    doc: str,
    locator: str = "",
) -> dict[str, Any]:
    """Serve verified workspace PDF page, CSV row, schedule activity, email JSON, or memorized upload."""
    norm = doc.replace("\\", "/").lstrip("/")
    if norm.endswith(".pdf"):
        m = re.search(r"page\s*=\s*(\d+)", locator, re.IGNORECASE)
        pnum = int(m.group(1)) if m else 1
        pdf = read_pdf(cfg.data_dir, norm, page=pnum)
        page_obj = pdf["pages"][0] if pdf["pages"] else {"page": pnum, "text": ""}
        lines = [
            {
                "lineNo": i + 1,
                "text": ln,
                "highlight": any(
                    k in ln.lower()
                    for k in ("exclusion", "65 kaic", "copper", "missing", "42 kaic", "unstamped")
                ),
            }
            for i, ln in enumerate(page_obj["text"].splitlines())
            if ln.strip()
        ]
        return {
            "document": norm,
            "title": norm.split("/")[-1],
            "source_type": "bid" if norm.startswith("bids/") else "pdf",
            "locator": locator or f"page={pnum}",
            "page": pnum,
            "total_pages": pdf["total_pages"],
            "pdf_lines": lines,
            "cited_by": ["Live Project Alpha Workspace"],
        }

    if norm.endswith("submittal_log.csv"):
        m = re.search(r"row\s*=\s*(\d+)", locator, re.IGNORECASE)
        target_row = int(m.group(1)) if m else -1
        subs = read_submittal_log(cfg.data_dir)["submittals"]
        return {
            "document": norm,
            "title": "SUBMITTAL LOG — PROJECT ALPHA",
            "source_type": "csv",
            "locator": locator,
            "csv_headers": ["Row", "ID", "Title", "Vendor", "Due", "Status", "Overdue", "Activity"],
            "csv_rows": [
                {
                    "rowNum": s["csv_row"],
                    "highlight": s["csv_row"] == target_row,
                    "cells": [
                        str(s["csv_row"]),
                        s["submittal_id"],
                        s["title"],
                        s["vendor_name"],
                        s["due_date"],
                        s["status"],
                        f"{s['days_overdue']}d",
                        s["linked_activity_id"],
                    ],
                }
                for s in subs
            ],
            "cited_by": ["Live Project Alpha Submittal Log"],
        }

    if norm.endswith("schedule.json"):
        m = re.search(r"activity_id\s*=\s*([A-Za-z0-9_-]+)", locator, re.IGNORECASE)
        target_act = m.group(1).upper() if m else ""
        sched = read_schedule(cfg.data_dir)["activities"]
        return {
            "document": norm,
            "title": "CPM MASTER SCHEDULE — PROJECT ALPHA",
            "source_type": "schedule",
            "locator": locator,
            "csv_headers": ["Activity", "Description", "Critical", "Float", "Milestone", "Package"],
            "csv_rows": [
                {
                    "rowNum": i + 1,
                    "highlight": a["activity_id"].upper() == target_act,
                    "cells": [
                        a["activity_id"],
                        a["name"],
                        "YES" if a["is_critical_path"] else "No",
                        f"{a['total_float_days']}d",
                        a["milestone_target"],
                        a["package_id"],
                    ],
                }
                for i, a in enumerate(sched)
            ],
            "cited_by": ["Live Project Alpha Schedule"],
        }

    if norm.endswith("materials_bom.json"):
        items = ws_read_json(cfg.data_dir, "materials_bom.json", []) or []
        m_mid = re.search(r"material_id\s*=\s*([A-Za-z0-9_-]+)", locator, re.IGNORECASE)
        m_pkg = re.search(r"package_id\s*=\s*([A-Za-z0-9_-]+)", locator, re.IGNORECASE)
        t_mid = m_mid.group(1).upper() if m_mid else ""
        t_pkg = m_pkg.group(1).upper() if m_pkg else ""
        return {
            "document": norm,
            "title": "MATERIALS BILL OF QUANTITIES — PROJECT ALPHA",
            "source_type": "csv",
            "locator": locator,
            "csv_headers": ["ID", "Material", "Vendor", "Status", "Required", "PO #", "Total (INR, excl. GST)"],
            "csv_rows": [
                {
                    "rowNum": i + 1,
                    "highlight": (bool(t_mid) and str(r.get("material_id", "")).upper() == t_mid)
                    or (bool(t_pkg) and str(r.get("package_id", "")).upper() == t_pkg),
                    "cells": [
                        str(r.get("material_id", "")),
                        str(r.get("item", "")),
                        str(r.get("vendor_name", "")),
                        str(r.get("status", "")),
                        format_indian_date(str(r.get("required_on_site_date", ""))),
                        str(r.get("po_number") or "Not issued"),
                        format_inr(int(r.get("total_cost_inr", 0))),
                    ],
                }
                for i, r in enumerate(items)
            ],
            "cited_by": ["Live Project Alpha Materials BOM"],
        }

    if norm.endswith("purchase_orders.json"):
        pos = ws_read_json(cfg.data_dir, "purchase_orders.json", []) or []
        m_po = re.search(r"po_number\s*=\s*([A-Za-z0-9_-]+)", locator, re.IGNORECASE)
        m_mid = re.search(r"material_id\s*=\s*([A-Za-z0-9_-]+)", locator, re.IGNORECASE)
        t_po = m_po.group(1).upper() if m_po else ""
        t_mid = m_mid.group(1).upper() if m_mid else ""
        return {
            "document": norm,
            "title": "PURCHASE ORDER LEDGER — PROJECT ALPHA",
            "source_type": "csv",
            "locator": locator,
            "csv_headers": ["PO #", "Material", "Vendor", "Order Date", "Committed (INR)", "Invoiced", "Paid", "Status"],
            "csv_rows": [
                {
                    "rowNum": i + 1,
                    "highlight": (bool(t_po) and str(p.get("po_number", "")).upper() == t_po)
                    or (bool(t_mid) and str(p.get("material_id", "")).upper() == t_mid),
                    "cells": [
                        str(p.get("po_number", "")),
                        str(p.get("material_id", "")),
                        str(p.get("vendor_name", "")),
                        format_indian_date(str(p.get("order_date", ""))),
                        format_inr(int(p.get("value_inr", 0))),
                        format_inr(int(p.get("invoiced_inr", 0))),
                        format_inr(int(p.get("paid_inr", 0))),
                        str(p.get("status", "")),
                    ],
                }
                for i, p in enumerate(pos)
            ],
            "cited_by": ["Live Project Alpha PO Ledger"],
        }

    if norm.endswith("vendors.json"):
        vdata = ws_read_json(cfg.data_dir, "vendors.json", []) or []
        vlist = vdata.get("vendors", []) if isinstance(vdata, dict) else vdata
        m_vid = re.search(r"vendor_id\s*=\s*([A-Za-z0-9_-]+)", locator, re.IGNORECASE)
        t_vid = m_vid.group(1).upper() if m_vid else ""
        return {
            "document": norm,
            "title": "VENDOR REGISTRY — PROJECT ALPHA",
            "source_type": "csv",
            "locator": locator,
            "csv_headers": ["ID", "Vendor", "Category", "Contact", "Email", "On-Time"],
            "csv_rows": [
                {
                    "rowNum": i + 1,
                    "highlight": bool(t_vid) and str(v.get("vendor_id", "")).upper() == t_vid,
                    "cells": [
                        str(v.get("vendor_id", "")),
                        str(v.get("vendor_name", "")),
                        str(v.get("category") or v.get("trade") or ""),
                        str(v.get("contact_name", "")),
                        str(v.get("email") or "MISSING — Needs human review"),
                        f"{round(float(v['on_time_delivery_rate']) * 100)}%"
                        if v.get("on_time_delivery_rate") is not None
                        else "Data not available",
                    ],
                }
                for i, v in enumerate(vlist)
            ],
            "cited_by": ["Live Project Alpha Vendor Registry"],
        }

    if norm.endswith("delay_events.json"):
        dlist = ws_read_json(cfg.data_dir, "delay_events.json", []) or []
        m_did = re.search(r"delay_id\s*=\s*([A-Za-z0-9_-]+)", locator, re.IGNORECASE)
        t_did = m_did.group(1).upper() if m_did else ""
        return {
            "document": norm,
            "title": "DELAY EVENTS REGISTER — PROJECT ALPHA",
            "source_type": "csv",
            "locator": locator,
            "csv_headers": ["Delay ID", "Material", "Vendor", "Days Late", "Certainty", "Confidence"],
            "csv_rows": [
                {
                    "rowNum": i + 1,
                    "highlight": bool(t_did) and str(d.get("delay_id", "")).upper() == t_did,
                    "cells": [
                        str(d.get("delay_id", "")),
                        str(d.get("material_name", "")),
                        str(d.get("vendor_name", "")),
                        f"+{d.get('days_late', 0)}d",
                        str(d.get("cause_certainty", "")),
                        f"{float(d.get('confidence', 0)) * 100:.0f}%",
                    ],
                }
                for i, d in enumerate(dlist)
            ],
            "cited_by": ["Live Project Alpha Delay Register"],
        }

    if norm.endswith("project.json"):
        proj = ws_read_json(cfg.data_dir, "project.json", {}) or {}
        m_key = re.search(r"key\s*=\s*([A-Za-z0-9_-]+)", locator, re.IGNORECASE)
        t_key = m_key.group(1) if m_key else ""
        scalar_items = [(k, v) for k, v in proj.items() if not isinstance(v, (list, dict))]
        return {
            "document": norm,
            "title": "PROJECT BASELINE METADATA — PROJECT ALPHA",
            "source_type": "csv",
            "locator": locator,
            "csv_headers": ["Field", "Verified Value"],
            "csv_rows": [
                {"rowNum": i + 1, "highlight": bool(t_key) and k == t_key, "cells": [k, str(v)]}
                for i, (k, v) in enumerate(scalar_items)
            ],
            "cited_by": ["Live Project Alpha Baseline"],
        }

    if norm.startswith("emails/"):
        m = re.search(r"email_id\s*=\s*([A-Za-z0-9_-]+)", locator, re.IGNORECASE)
        eid = m.group(1) if m else Path(norm).stem
        res = read_inbox(cfg.data_dir, email_id=eid)
        if not res["emails"]:
            raise FileNotFoundError(f"Email {eid} not found")
        eml = res["emails"][0]
        return {
            "document": norm,
            "title": f"INBOX THREAD — {eml['email_id']}",
            "source_type": "email",
            "locator": f"email_id={eml['email_id']}",
            "email": {
                "email_id": eml["email_id"],
                "date": eml["date"],
                "from": eml["from"],
                "to": eml["to"],
                "subject": eml["subject"],
                "attachments": eml.get("attachments", []),
                "body_lines": [
                    {"text": ln, "highlight": True} for ln in eml["body"].splitlines() if ln.strip()
                ],
            },
            "cited_by": ["Live Project Alpha Inbox"],
        }

    if norm.startswith("uploads/"):
        doc_id = Path(norm).name
        udoc = runtime.orchestrator.store.get_uploaded_document(doc_id)
        if not udoc:
            raise FileNotFoundError(f"Uploaded document {doc_id} not found")
        lines = [ln for ln in (udoc.get("raw_text") or "").splitlines() if ln.strip()]
        return {
            "document": norm,
            "title": f"MEMORIZED DOCUMENT — {udoc['filename']}",
            "source_type": "pdf",
            "locator": locator or f"doc={udoc['filename']}",
            "page": 1,
            "total_pages": udoc.get("page_count", 1),
            "pdf_lines": [
                {"lineNo": i + 1, "text": ln, "highlight": True} for i, ln in enumerate(lines[:140])
            ],
            "cited_by": ["Uploaded Document & Vendor Contact Memory"],
        }

    raise FileNotFoundError(f"Unsupported source document: {norm}")


def build_sources_router(runtime: Any, cfg: Settings) -> APIRouter:
    router = APIRouter()

    @router.get("/api/sources")
    def inspect_source(
        doc: str = Query(..., description="Relative path inside data_dir"),
        locator: str = Query(default=""),
    ) -> dict[str, Any]:
        """Serve verified workspace PDF page, CSV row, schedule activity, or email JSON for the Source Viewer."""
        try:
            return inspect_source_document(cfg, runtime, doc, locator)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    return router
