"""Programmatic anti-hallucination & source citation verifier (runs IN CODE)."""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any

import pdfplumber

from src.schemas.common import SourceCitation
from src.storage.pg_workspace import ws_exists, ws_list_rel, ws_read_bytes, ws_read_json, ws_read_text


class GroundTruthVerifier:
    """Verifies every cited file, locator (page/row/email/activity), vendor, and model against disk."""

    def __init__(self, data_dir: Path | str) -> None:
        self.root = Path(data_dir).resolve()
        self._pdf_page_counts: dict[str, int] = {}
        self._reg_cache: dict[str, Any] | None = None
        self._reg_cache_ts: float = 0.0

    def _load_registries(self, *, force_refresh: bool = False) -> dict[str, Any]:
        import time

        now = time.monotonic()
        if not force_refresh and self._reg_cache is not None and (now - self._reg_cache_ts) < 120.0:
            return self._reg_cache
        vendors: dict[str, dict[str, Any]] = {}
        vendor_names: set[str] = set()
        models: set[str] = set()
        if ws_exists(self.root, "vendors.json"):
            for v in (ws_read_json(self.root, "vendors.json", []) or []):
                vendors[v["vendor_id"].upper()] = v
                vendor_names.add(v["vendor_name"].strip().lower())
                for m in v.get("approved_models", []):
                    models.add(m.strip().upper())

        submittal_ids: set[str] = set()
        csv_row_count = 0
        if ws_exists(self.root, "submittal_log.csv"):
            rows = list(csv.DictReader(io.StringIO(ws_read_text(self.root, "submittal_log.csv"))))
            csv_row_count = len(rows) + 1  # including header
            for r in rows:
                submittal_ids.add(r["submittal_id"].strip().upper())

        activity_ids: set[str] = set()
        if ws_exists(self.root, "schedule.json"):
            sch = ws_read_json(self.root, "schedule.json", {}) or {}
            for a in sch.get("activities", []):
                activity_ids.add(a["activity_id"].strip().upper())

        email_ids: set[str] = set()
        for sub in ("emails/inbox", "emails/outbox"):
            for rel_fp in ws_list_rel(self.root, sub, ".json"):
                try:
                    eml = ws_read_json(self.root, rel_fp, {}) or {}
                    if eml.get("email_id"):
                        email_ids.add(str(eml["email_id"]).strip().upper())
                except Exception:
                    pass

        bid_ids: set[str] = set()
        if ws_exists(self.root, "bids/bids_index.json"):
            bidx = ws_read_json(self.root, "bids/bids_index.json", {}) or {}
            for b in bidx.get("bids", []):
                bid_ids.add(b["bid_id"].strip().upper())

        reg = {
            "vendors": vendors,
            "vendor_names": vendor_names,
            "models": models,
            "submittal_ids": submittal_ids,
            "csv_row_count": csv_row_count,
            "activity_ids": activity_ids,
            "email_ids": email_ids,
            "bid_ids": bid_ids,
        }
        self._reg_cache = reg
        self._reg_cache_ts = now
        return reg

    def _pdf_pages(self, rel_path: str) -> int:
        if rel_path in self._pdf_page_counts:
            return self._pdf_page_counts[rel_path]
        raw_bytes = ws_read_bytes(self.root, rel_path)
        with pdfplumber.open(io.BytesIO(raw_bytes)) as pdf:
            cnt = len(pdf.pages)
        self._pdf_page_counts[rel_path] = cnt
        return cnt

    def verify_citation(self, citation: SourceCitation, *, reg: dict[str, Any] | None = None) -> tuple[bool, str]:
        reg = reg if reg is not None else self._load_registries()
        doc = citation.document.replace("\\", "/").lstrip("/")
        loc = citation.locator.strip()

        # Uploaded document citations use virtual key uploads/<DOC-ID> backed by uploads/<DOC-ID>_*
        if doc.startswith("uploads/"):
            upload_key = doc.split("/", 1)[1].strip()
            uploads_dir = (self.root / "uploads").resolve()
            if not upload_key or not uploads_dir.exists():
                return False, f"Cited uploaded document does not exist: {doc}"
            matches = [
                p for p in uploads_dir.iterdir()
                if p.is_file() and (p.name == upload_key or p.name.startswith(f"{upload_key}_"))
            ]
            if not matches:
                return False, f"Cited uploaded document does not exist: {doc}"
            if loc:
                return True, "ok"
            return False, f"Missing locator for uploaded document: {doc}"

        # PostgreSQL table citations (safe allowlist)
        if doc.startswith("postgres:"):
            tbl = doc.split(":", 1)[1].strip().lower()
            allowed = {
                "materials_bom", "vendors", "purchase_orders", "schedule_activities", "delay_events",
                "submittal_log", "bid_documents", "project_emails", "project_floors", "vendor_quotations",
                "rfq_barriers", "payment_approvals", "uploaded_documents", "vendor_contacts_memory",
                "vendor_budget_alerts", "approvals", "jobs", "action_log", "disagreements",
            }
            if tbl in allowed and loc:
                return True, "ok"
            return False, f"Unrecognized or disallowed PostgreSQL table citation: {doc}"

        if ".." in doc.split("/") or not ws_exists(self.root, doc):
            return False, f"Cited document does not exist: {doc}"
        # Page check for PDFs
        m_page = re.search(r"page\s*=\s*(\d+)", loc, re.IGNORECASE)
        if m_page:
            if Path(doc).suffix.lower() != ".pdf":
                return False, f"Page locator used on non-PDF document: {doc}"
            pnum = int(m_page.group(1))
            max_pages = self._pdf_pages(doc)
            if pnum < 1 or pnum > max_pages:
                return False, f"Cited page={pnum} out of bounds for {doc} (1..{max_pages})"
            return True, "ok"

        # CSV row check
        m_row = re.search(r"row\s*=\s*(\d+)", loc, re.IGNORECASE)
        if m_row:
            rnum = int(m_row.group(1))
            if doc == "submittal_log.csv" and (rnum < 2 or rnum > reg["csv_row_count"]):
                return False, f"Cited row={rnum} out of bounds for submittal_log.csv (2..{reg['csv_row_count']})"
            return True, "ok"

        # Email ID check
        m_eml = re.search(r"email_id\s*=\s*([A-Za-z0-9_-]+)", loc, re.IGNORECASE)
        if m_eml:
            eid = m_eml.group(1).upper()
            if eid not in reg["email_ids"]:
                return False, f"Cited email_id={eid} does not exist in workspace emails"
            return True, "ok"

        # Activity ID check
        m_act = re.search(r"activity_id\s*=\s*([A-Za-z0-9_-]+)", loc, re.IGNORECASE)
        if m_act:
            aid = m_act.group(1).upper()
            if aid not in reg["activity_ids"]:
                return False, f"Cited activity_id={aid} does not exist in schedule.json"
            return True, "ok"

        # Vendor ID check
        m_vnd = re.search(r"vendor_id\s*=\s*([A-Za-z0-9_-]+)", loc, re.IGNORECASE)
        if m_vnd:
            vid = m_vnd.group(1).upper()
            if vid not in reg["vendors"]:
                return False, f"Cited vendor_id={vid} does not exist in vendors.json"
            return True, "ok"

        # Submittal ID check
        m_sub = re.search(r"submittal_id\s*=\s*([A-Za-z0-9_-]+)", loc, re.IGNORECASE)
        if m_sub:
            sid = m_sub.group(1).upper()
            if sid not in reg["submittal_ids"]:
                return False, f"Cited submittal_id={sid} does not exist in submittal_log.csv"
            return True, "ok"

        # Package, Excel, RAG chunk, or generic JSON/CSV locator on existing file
        if Path(doc).suffix.lower() in (".json", ".csv", ".xlsx", ".xlsm") and loc:
            return True, "ok"
        if loc.startswith("chunk="):
            return True, "ok"

        return False, f"Unrecognized or unverifiable locator '{loc}' for {doc}"

    def verify_citations(self, citations: list[SourceCitation]) -> tuple[list[SourceCitation], list[str]]:
        reg = self._load_registries(force_refresh=True)
        verified_list: list[SourceCitation] = []
        failures: list[str] = []
        for c in citations:
            ok, reason = self.verify_citation(c, reg=reg)
            updated = c.model_copy(update={"verified": ok})
            verified_list.append(updated)
            if not ok:
                failures.append(f"{c.document}@{c.locator}: {reason}")
        return verified_list, failures

    def audit_entities(self, payload: Any) -> list[str]:
        """Recursively check structured payloads for fabricated vendors, models, or IDs."""
        reg = self._load_registries()
        violations: list[str] = []

        def _walk(obj: Any, path: str = "") -> None:
            if isinstance(obj, dict):
                for k, v in obj.items():
                    kl = k.lower()
                    if isinstance(v, str) and v.strip():
                        val = v.strip()
                        if kl == "vendor_id" and val.upper() not in reg["vendors"]:
                            violations.append(f"Fabricated vendor_id '{val}' at {path}.{k}")
                        elif kl == "vendor_name" and val.lower() not in reg["vendor_names"]:
                            violations.append(f"Fabricated vendor_name '{val}' at {path}.{k}")
                        elif kl == "model_number" and val.upper() not in reg["models"]:
                            violations.append(f"Fabricated model_number '{val}' at {path}.{k}")
                        elif kl == "submittal_id" and val.upper() not in reg["submittal_ids"]:
                            violations.append(f"Fabricated submittal_id '{val}' at {path}.{k}")
                        elif kl == "activity_id" and val.upper() not in reg["activity_ids"]:
                            violations.append(f"Fabricated activity_id '{val}' at {path}.{k}")
                        elif kl == "bid_id" and val.upper() not in reg["bid_ids"]:
                            violations.append(f"Fabricated bid_id '{val}' at {path}.{k}")
                    elif isinstance(v, (dict, list)):
                        _walk(v, f"{path}.{k}")
            elif isinstance(obj, list):
                for i, item in enumerate(obj):
                    _walk(item, f"{path}[{i}]")

        _walk(payload, "root")
        return violations
