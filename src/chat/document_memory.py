"""Document Upload Ingestion & Persistent Vendor Contact Memory Service.

Supports PDF (pdfplumber + Gemini multimodal fallback on empty/scanned pages),
Word (.docx via python-docx paragraphs & tables), CSV, JSON, Markdown, and plain text.
Extracts plain-English understanding, key facts, and every vendor's name, contact person,
email address, phone/mobile number, and role/trade — storing everything permanently in SQLite.
"""
from __future__ import annotations

import json
import re
import uuid
from pathlib import Path
from typing import Any, Optional

import docx
import pdfplumber

from src.llm.client import BaseLLMClient
from src.llm.prompt_templates import (
    DOCUMENT_MEMORY_SYSTEM_PROMPT,
    render_document_memory_user_prompt,
)
from src.schemas.chat import (
    DocumentMemoryExtraction,
    ExtractedVendorContact,
    UploadedDocumentRecord,
    VendorContactMemoryItem,
)
from src.schemas.common import SourceCitation
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore

_MEDIA_MIME_TYPES: dict[str, str] = {
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
    "mp3": "audio/mpeg",
    "wav": "audio/wav",
    "m4a": "audio/mp4",
    "webm": "audio/webm",
}
IMAGE_EXTS = ("png", "jpg", "jpeg", "webp")
AUDIO_EXTS = ("mp3", "wav", "m4a", "webm")
ALLOWED_UPLOAD_EXTS = ("pdf", "docx", "txt", "md", "csv", "json", "vtt", "srt") + IMAGE_EXTS + AUDIO_EXTS

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d{1,3}[\s.-]?)?(?:\(?\d{2,5}\)?[\s.-]?)?\d{4,5}[\s.-]?\d{4,5}(?!\d)")
_VENDOR_ID_RE = re.compile(r"\b(VND-\d{3})\b", re.IGNORECASE)
_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")
_PRICE_UNIT_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac|k|thousand)?\b",
    re.IGNORECASE,
)
_BARE_NUM_UNIT_RE = re.compile(
    r"\b([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac)\b",
    re.IGNORECASE,
)
_LEAD_RE = re.compile(
    r"\b(\d{1,3})\s*(weeks?|wks?|days?|months?|mos?)\b",
    re.IGNORECASE,
)


def _extract_price_inr(text: str) -> Optional[int]:
    """Parse Indian Rupee pricing strings (₹10,80,00,000, Rs. 95 lakh, 11.2 Cr) into integer INR."""
    for pat in (_PRICE_UNIT_RE, _BARE_NUM_UNIT_RE):
        for m in pat.finditer(text):
            raw_num = m.group(1).replace(",", "")
            unit = (m.group(2) or "").lower()
            try:
                val = float(raw_num)
            except ValueError:
                continue
            if unit.startswith("cr"):
                val *= 10_000_000
            elif unit.startswith("l"):
                val *= 100_000
            elif unit in ("k", "thousand"):
                val *= 1_000
            if val >= 100:
                return int(round(val))
    return None


def _extract_lead_time_days(text: str) -> Optional[int]:
    """Parse delivery lead times (e.g. 12 weeks -> 84 days, 45 days -> 45) into integer days."""
    m = _LEAD_RE.search(text)
    if not m:
        return None
    qty = int(m.group(1))
    unit = m.group(2).lower()
    if unit.startswith("w"):
        return qty * 7
    if unit.startswith("m"):
        return qty * 30
    return qty


def _clean_phone_candidate(raw: str) -> Optional[str]:
    digits = re.sub(r"\D", "", raw)
    # Require realistic telephone digit length (8-15 digits) so years/PO numbers/amounts aren't mistaken for phones
    if len(digits) < 8 or len(digits) > 15:
        return None
    s = raw.strip()
    # Reject ISO/Indian dates (2026-08-10 or 10-08-2026) or decimal numbers
    if re.fullmatch(r"\d{4}[-/]\d{2}[-/]\d{2}", s) or re.fullmatch(r"\d{2}[-/]\d{2}[-/]\d{4}", s):
        return None
    return s


def _extract_contacts_deterministic(text: str, known_vendors: list[dict[str, Any]]) -> list[ExtractedVendorContact]:
    """Extract vendor names, contact persons, email IDs, and phone numbers line-by-line without requiring an LLM."""
    contacts: list[ExtractedVendorContact] = []
    seen_keys: set[tuple[str, str, str]] = set()
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    for i, ln in enumerate(lines):
        emails = _EMAIL_RE.findall(ln)
        raw_phones = _PHONE_RE.findall(ln)
        phones = [p for p in (_clean_phone_candidate(rp) for rp in raw_phones) if p]
        if not emails and not phones and not re.search(r"\b(vendor|supplier|contractor|company)\s*:", ln, re.IGNORECASE):
            continue

        # Use current line first for delimited table rows ("Col1 | Col2 | ..."); only fall back to adjacent lines for vertical contact blocks
        is_table_row = "|" in ln
        ctx_lines = [ln] if is_table_row else lines[max(0, i - 1) : min(len(lines), i + 2)]
        ctx_blob = " | ".join(ctx_lines)

        vendor_name = ""
        contact_person: Optional[str] = None
        role: Optional[str] = None

        # Parse delimited pipe table row directly when structured as: Vendor | Contact | Email | Phone ...
        if is_table_row:
            parts = [p.strip() for p in ln.split("|") if p.strip()]
            text_parts = [
                p
                for p in parts
                if "@" not in p
                and not _clean_phone_candidate(p)
                and not re.match(r"^(?:email|e-mail|phone|mobile|tel|contact)\b", p, re.IGNORECASE)
            ]
            if text_parts:
                vendor_name = re.sub(r"^(?:vendor|supplier|company)\s*[:\-]\s*", "", text_parts[0], flags=re.IGNORECASE).strip()
            if len(text_parts) >= 2:
                contact_person = re.sub(r"^(?:contact(?:\s+person)?|name|attn|rep)\s*[:\-]\s*", "", text_parts[1], flags=re.IGNORECASE).strip()
            if len(text_parts) >= 3:
                role = text_parts[2]

        # Match against known vendors on current line (or vertical context)
        if not vendor_name:
            for kv in known_vendors:
                if kv["vendor_name"].lower() in ctx_blob.lower() or kv["vendor_id"].lower() in ctx_blob.lower():
                    vendor_name = kv["vendor_name"]
                    break

        # Extract labeled fields if present
        m_v = re.search(r"(?:vendor|supplier|company|firm|organization)\s*[:\-]\s*([^|;\n]+)", ctx_blob, re.IGNORECASE)
        if m_v and not vendor_name:
            vendor_name = re.split(r"\s*[,;]\s*(?:contact|email|phone|mobile|tel)\b", m_v.group(1), flags=re.IGNORECASE)[0].strip()

        m_p = re.search(r"(?:contact(?:\s+person)?|name|attn|rep)\s*[:\-]\s*([^|;\n,]+)", ctx_blob, re.IGNORECASE)
        if m_p and not contact_person:
            contact_person = m_p.group(1).strip()

        m_r = re.search(r"(?:trade|role|category|scope|package)\s*[:\-]\s*([^|;\n]+)", ctx_blob, re.IGNORECASE)
        if m_r and not role:
            role = m_r.group(1).strip()

        # Comma/dash separated inline row fallback
        if not vendor_name:
            parts = [p.strip() for p in re.split(r"\s+-\s+|\s*,\s*", ln) if p.strip()]
            for part in parts:
                if "@" in part or _clean_phone_candidate(part):
                    continue
                if re.match(r"^(?:email|e-mail|phone|mobile|tel|contact)\b", part, re.IGNORECASE):
                    continue
                vendor_name = re.sub(r"^(?:vendor|supplier|company)\s*[:\-]\s*", "", part, flags=re.IGNORECASE).strip()
                break

        if not vendor_name and i > 0:
            prev = re.sub(r"^(?:vendor|supplier|company)\s*[:\-]\s*", "", lines[i - 1], flags=re.IGNORECASE).strip()
            if prev and "@" not in prev and not _clean_phone_candidate(prev) and len(prev) <= 80:
                vendor_name = prev.split("|")[0].split(",")[0].strip()

        if not vendor_name:
            if emails:
                dom = emails[0].split("@")[1].split(".")[0]
                vendor_name = dom.replace("-", " ").title()
            else:
                vendor_name = "Vendor Contact"

        email_val = emails[0] if emails else None
        phone_val = phones[0] if phones else None
        if not email_val and not phone_val and not contact_person:
            continue

        k = (vendor_name.lower(), (email_val or "").lower(), (phone_val or "").lower())
        if k in seen_keys:
            continue
        seen_keys.add(k)
        price_val = _extract_price_inr(ln) or _extract_price_inr(ctx_blob)
        lead_val = _extract_lead_time_days(ln) or _extract_lead_time_days(ctx_blob)
        prod_m = re.search(
            r"(?:product|item|equipment|material|package|for)\s*[:\-]\s*([^|;\n,]+)",
            ctx_blob,
            re.IGNORECASE,
        )
        offered_prod = prod_m.group(1).strip()[:120] if prod_m else role
        contacts.append(
            ExtractedVendorContact(
                vendor_name=vendor_name[:120],
                contact_person=contact_person[:100] if contact_person else None,
                email=email_val,
                phone=phone_val,
                role_or_trade=role[:100] if role else None,
                offered_product=offered_prod[:120] if offered_prod else None,
                quoted_price_inr=price_val,
                lead_time_days=lead_val,
                notes=ln[:180],
            )
        )

    return contacts


class DocumentMemoryService:
    """Handles document upload parsing, LLM comprehension, vendor contact memory, and query retrieval."""

    def __init__(
        self,
        *,
        data_dir: Path,
        store: StateStore,
        action_logger: ActionLogger,
        llm_client: Optional[BaseLLMClient] = None,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.store = store
        self.logger = action_logger
        self.llm = llm_client

    def _load_known_vendors(self) -> list[dict[str, Any]]:
        from src.storage.pg_workspace import ws_read_json

        raw = ws_read_json(self.data_dir, "vendors.json", [])
        if not raw:
            return []
        return raw if isinstance(raw, list) else raw.get("vendors", [])

    def _match_vendor_id(self, vendor_name: str, known_vendors: list[dict[str, Any]]) -> Optional[str]:
        vn = vendor_name.strip().lower()
        for kv in known_vendors:
            kname = str(kv.get("vendor_name", "")).lower()
            kid = str(kv.get("vendor_id", ""))
            if not kname:
                continue
            if kname == vn or kname in vn or (len(vn) >= 4 and vn in kname):
                return kid
        m = _VENDOR_ID_RE.search(vendor_name)
        return m.group(1).upper() if m else None

    def _extract_raw_text(
        self,
        *,
        file_path: Path,
        ext: str,
        use_llm: bool,
        session_id: str,
    ) -> tuple[str, int]:
        """Extract text + page count cleanly across PDF, DOCX, TXT, CSV, MD, and JSON."""
        if ext == "pdf":
            pages_txt: list[str] = []
            with pdfplumber.open(file_path) as pdf:
                total_pages = max(1, len(pdf.pages))
                for pno, p in enumerate(pdf.pages, start=1):
                    txt = (p.extract_text() or "").strip()
                    tables = p.extract_tables() or []
                    tbl_lines: list[str] = []
                    for tbl in tables:
                        for row in tbl:
                            cells = [str(c or "").replace("\n", " ").strip() for c in row]
                            if any(cells):
                                tbl_lines.append(" | ".join(cells))
                    combined = txt
                    if tbl_lines:
                        combined = (combined + "\n" + "\n".join(tbl_lines)).strip()
                    # Multimodal fallback for scanned PDF pages
                    if len(combined) < 25 and use_llm and self.llm is not None:
                        try:
                            img = p.to_image(resolution=150).original
                            import io
                            buf = io.BytesIO()
                            img.save(buf, format="PNG")
                            mm = self.llm.extract_pdf_page_multimodal(
                                image_bytes=buf.getvalue(),
                                prompt=(
                                    "Transcribe every line of text, table cell, vendor name, email address, "
                                    "and phone number visible on this construction document page verbatim."
                                ),
                                job_id=session_id,
                            )
                            if mm.strip():
                                combined = mm.strip()
                        except Exception:
                            pass
                    if combined:
                        pages_txt.append(f"[Page {pno}]\n{combined}")
            return "\n\n".join(pages_txt).strip(), total_pages

        if ext == "docx":
            doc = docx.Document(str(file_path))
            parts: list[str] = []
            for p in doc.paragraphs:
                if p.text.strip():
                    parts.append(p.text.strip())
            for tbl in doc.tables:
                for row in tbl.rows:
                    cells = [c.text.replace("\n", " ").strip() for c in row.cells]
                    if any(cells):
                        parts.append(" | ".join(cells))
            return "\n".join(parts).strip(), 1

        if ext in IMAGE_EXTS:
            if use_llm and self.llm is not None and hasattr(self.llm, "extract_media_multimodal"):
                try:
                    mm = self.llm.extract_media_multimodal(
                        media_bytes=file_path.read_bytes(),
                        mime_type=_MEDIA_MIME_TYPES[ext],
                        filename=file_path.name,
                        prompt=(
                            "Inspect this construction site photo. Extract verbatim every visible equipment nameplate, "
                            "model/serial number, PO or material tag (PO-*, MAT-*), room/floor label, delivery placard, "
                            "and physical condition or installation state. Never guess illegible text — mark '[ILLEGIBLE]'."
                        ),
                        job_id=session_id,
                    )
                    if mm.strip():
                        return mm.strip(), 1
                except Exception:
                    pass
            return "", 1

        if ext in AUDIO_EXTS:
            if use_llm and self.llm is not None and hasattr(self.llm, "extract_media_multimodal"):
                try:
                    mm = self.llm.extract_media_multimodal(
                        media_bytes=file_path.read_bytes(),
                        mime_type=_MEDIA_MIME_TYPES[ext],
                        filename=file_path.name,
                        prompt=(
                            "Transcribe this construction site-walk audio recording verbatim. Include speaker notes, "
                            "updated delivery dates, room/floor numbers, equipment tags, and action items clearly."
                        ),
                        job_id=session_id,
                    )
                    if mm.strip():
                        return mm.strip(), 1
                except Exception:
                    pass
            return "", 1

        if ext in ("vtt", "srt"):
            raw = file_path.read_text(encoding="utf-8", errors="replace")
            cleaned = [
                ln.strip()
                for ln in raw.splitlines()
                if ln.strip()
                and not ln.strip().upper().startswith("WEBVTT")
                and "-->" not in ln
                and not ln.strip().isdigit()
            ]
            return "\n".join(cleaned).strip(), 1

        # TXT / MD / CSV / JSON fallback
        raw = file_path.read_text(encoding="utf-8", errors="replace").strip()
        return raw, 1

    def cross_match_project_entities(self, *, text: str, filename: str = "", file_type: str = "") -> dict[str, Any]:
        """Match photo captions, transcripts, or docs deterministically against BOM, POs, floors, and schedule."""
        hay = f"{filename}\n{text}".lower()
        ext = (file_type or "").lower()
        is_binary_media = ext in (IMAGE_EXTS + AUDIO_EXTS)
        unparsed_media = is_binary_media and (not text.strip() or text.startswith("(Media saved") or text.startswith("(No readable"))

        def _load_json(rel: str) -> Any:
            from src.storage.pg_workspace import ws_read_json

            try:
                return ws_read_json(self.data_dir, rel, None)
            except Exception:
                return None

        bom = _load_json("materials_bom.json") or {}
        pos = _load_json("purchase_orders.json") or {}
        floors = _load_json("floors.json") or {}
        sched = _load_json("schedule.json") or {}

        mat_list = bom.get("materials", []) if isinstance(bom, dict) else (bom if isinstance(bom, list) else [])
        po_list = pos.get("purchase_orders", []) if isinstance(pos, dict) else (pos if isinstance(pos, list) else [])
        floor_list = floors.get("floors", []) if isinstance(floors, dict) else (floors if isinstance(floors, list) else [])
        act_list = sched.get("activities", []) if isinstance(sched, dict) else (sched if isinstance(sched, list) else [])

        po_by_mat = {str(p.get("material_id", "")): p for p in po_list if isinstance(p, dict)}
        matched_materials: list[dict[str, Any]] = []
        for m in mat_list:
            if not isinstance(m, dict):
                continue
            mid = str(m.get("material_id") or "")
            mname = str(m.get("name") or "")
            m_po = str(m.get("po_number") or (po_by_mat.get(mid, {}) or {}).get("po_number") or "")
            name_toks = [t for t in re.findall(r"[a-z0-9]{4,}", mname.lower()) if t not in ("unit", "system", "panel", "main")]
            tok_hits = sum(1 for t in name_toks if t in hay)
            if (mid and mid.lower() in hay) or (m_po and m_po.lower() in hay) or tok_hits >= 2 or (len(name_toks) == 1 and tok_hits == 1):
                matched_materials.append(
                    {
                        "material_id": mid,
                        "name": mname,
                        "po_number": m_po or None,
                        "floor_id": m.get("target_floor") or m.get("floor_id"),
                        "laydown_area": m.get("laydown_area") or m.get("staging_area"),
                        "activity_ids": m.get("dependent_activities") or [],
                    }
                )

        matched_floors: list[dict[str, Any]] = []
        for fl in floor_list:
            if not isinstance(fl, dict):
                continue
            fid = str(fl.get("floor_id") or "")
            fname = str(fl.get("name") or "")
            ftoks = [t for t in re.findall(r"[a-z0-9]{4,}", fname.lower()) if t not in ("floor", "level")]
            if (fid and fid.lower() in hay) or (fname and fname.lower() in hay) or any(t in hay for t in ftoks):
                matched_floors.append({"floor_id": fid, "name": fname, "status": fl.get("status")})

        linked_act_ids = {aid for mm in matched_materials for aid in mm.get("activity_ids", [])}
        matched_activities: list[dict[str, Any]] = []
        for a in act_list:
            if not isinstance(a, dict):
                continue
            aid = str(a.get("activity_id") or "")
            if aid in linked_act_ids or (aid and aid.lower() in hay):
                matched_activities.append(
                    {
                        "activity_id": aid,
                        "name": a.get("name"),
                        "floor_id": a.get("floor_id"),
                        "finish_date": a.get("forecast_finish") or a.get("planned_finish"),
                    }
                )

        extracted_dates = list(
            dict.fromkeys(
                [f"{y}-{m}-{d}" for y, m, d in re.findall(r"\b(\d{4})-(\d{2})-(\d{2})\b", text)]
                + [f"{y}-{m}-{d}" for d, m, y in re.findall(r"\b(\d{2})-(\d{2})-(\d{4})\b", text)]
            )
        )
        action_items: list[str] = []
        for ln in text.splitlines():
            clean = ln.strip()
            ll = clean.lower()
            if clean and any(k in ll for k in ("action", "need to", "must ", "slip", "delay", "eta", "re-route", "laydown", "install", "follow up")):
                action_items.append(clean[:220])

        return {
            "is_binary_media": is_binary_media,
            "unparsed_media": unparsed_media,
            "matched_materials": matched_materials[:8],
            "matched_floors": matched_floors[:6],
            "matched_activities": matched_activities[:8],
            "extracted_dates": extracted_dates[:10],
            "action_items": action_items[:8],
            "needs_human_review": bool(unparsed_media or (is_binary_media and not matched_materials and not matched_floors)),
        }

    def ingest_upload(
        self,
        *,
        filename: str,
        content_bytes: bytes,
        session_id: str = "CHAT-ALPHA-MAIN",
        use_llm: bool = True,
    ) -> UploadedDocumentRecord:
        if not content_bytes:
            raise ValueError("Uploaded file is empty.")
        if len(content_bytes) > 15 * 1024 * 1024:
            raise ValueError("Uploaded file exceeds 15 MB limit.")

        orig_name = Path(filename or "document.txt").name
        ext = Path(orig_name).suffix.lower().lstrip(".") or "txt"
        if ext not in ALLOWED_UPLOAD_EXTS:
            raise ValueError(
                f"Unsupported file type '.{ext}'. Supported: PDF, Word (.docx), TXT, CSV, MD, JSON, images (PNG/JPG/WEBP), audio (MP3/WAV/M4A/WEBM), and transcripts (VTT/SRT)."
            )

        doc_id = f"DOC-{uuid.uuid4().hex[:8].upper()}"
        safe_base = _SAFE_NAME_RE.sub("_", orig_name)
        uploads_dir = self.data_dir / "uploads"
        try:
            uploads_dir.mkdir(parents=True, exist_ok=True)
            saved_path = uploads_dir / f"{doc_id}_{safe_base}"
            saved_path.write_bytes(content_bytes)
        except OSError:
            uploads_dir = Path("/tmp/amber/uploads")
            uploads_dir.mkdir(parents=True, exist_ok=True)
            saved_path = uploads_dir / f"{doc_id}_{safe_base}"
            saved_path.write_bytes(content_bytes)

        raw_text, page_count = self._extract_raw_text(
            file_path=saved_path,
            ext=ext,
            use_llm=use_llm,
            session_id=session_id,
        )
        if not raw_text:
            if ext in IMAGE_EXTS:
                raw_text = f"(Media saved: {orig_name} — multimodal vision unavailable or offline; requires human review to match nameplate/room.)"
            elif ext in AUDIO_EXTS:
                raw_text = f"(Media saved: {orig_name} — audio transcription unavailable or offline; requires human review for site-walk actions.)"
            else:
                raw_text = f"(No readable text could be extracted from {orig_name}.)"

        known_vendors = self._load_known_vendors()
        regex_contacts = _extract_contacts_deterministic(raw_text, known_vendors)

        extraction: Optional[DocumentMemoryExtraction] = None
        if use_llm and self.llm is not None and len(raw_text) >= 15:
            try:
                extraction = self.llm.call_structured(
                    schema=DocumentMemoryExtraction,
                    system_prompt=DOCUMENT_MEMORY_SYSTEM_PROMPT,
                    user_prompt=render_document_memory_user_prompt(
                        filename=orig_name,
                        file_type=ext.upper(),
                        document_text=raw_text,
                    ),
                    tier="cheap",
                    job_id=session_id,
                    node_name="document_memory_extractor",
                    temperature=0.0,
                )
            except Exception:
                extraction = None

        if extraction:
            summary = extraction.executive_summary.strip()
            key_facts = [f.strip() for f in extraction.key_facts if f.strip()][:12]
            merged_contacts = list(extraction.extracted_vendors)
            regex_by_email = {(rc.email or "").lower(): rc for rc in regex_contacts if rc.email}
            regex_by_name = {rc.vendor_name.lower(): rc for rc in regex_contacts}
            for mc in merged_contacts:
                fallback_rc = regex_by_email.get((mc.email or "").lower()) or regex_by_name.get(mc.vendor_name.lower())
                if fallback_rc:
                    if mc.quoted_price_inr is None:
                        mc.quoted_price_inr = fallback_rc.quoted_price_inr
                    if mc.lead_time_days is None:
                        mc.lead_time_days = fallback_rc.lead_time_days
                    if not mc.offered_product:
                        mc.offered_product = fallback_rc.offered_product
                    if not mc.phone:
                        mc.phone = fallback_rc.phone
            existing_emails = {(c.email or "").lower() for c in merged_contacts if c.email}
            existing_phones = {re.sub(r"\D", "", c.phone or "") for c in merged_contacts if c.phone}
            for rc in regex_contacts:
                r_em = (rc.email or "").lower()
                r_ph = re.sub(r"\D", "", rc.phone or "")
                if (r_em and r_em not in existing_emails) or (r_ph and r_ph not in existing_phones):
                    merged_contacts.append(rc)
        else:
            lines = [ln.strip() for ln in raw_text.splitlines() if ln.strip() and not ln.startswith("[Page ")]
            preview = " ".join(lines[:4])[:360]
            summary = (
                f"Memorized '{orig_name}' ({page_count} page{'s' if page_count != 1 else ''}). "
                f"Document excerpt: {preview}"
            )
            key_facts = [ln[:220] for ln in lines[:8]]
            merged_contacts = regex_contacts

        # Clean & normalize extracted vendor contacts + persist each to vendor_contacts_memory
        saved_contacts_dicts: list[dict[str, Any]] = []
        for idx, c in enumerate(merged_contacts, start=1):
            vname = (c.vendor_name or "").strip()
            if not vname:
                continue
            vid = self._match_vendor_id(vname, known_vendors)
            email_clean = (c.email or "").strip() or None
            phone_clean = (c.phone or "").strip() or None
            cp_clean = (c.contact_person or "").strip() or None
            role_clean = (c.role_or_trade or "").strip() or None
            prod_clean = (c.offered_product or "").strip() or role_clean
            price_clean = int(c.quoted_price_inr) if c.quoted_price_inr is not None else _extract_price_inr(c.notes or "")
            lead_clean = int(c.lead_time_days) if c.lead_time_days is not None else _extract_lead_time_days(c.notes or "")
            notes_clean = (c.notes or "").strip() or None

            cid = f"VCM-{doc_id[4:]}-{idx:02d}"
            self.store.upsert_vendor_contact_memory(
                contact_id=cid,
                session_id=session_id,
                vendor_name=vname,
                vendor_id=vid,
                contact_person=cp_clean,
                email=email_clean,
                phone=phone_clean,
                role_or_trade=role_clean,
                offered_product=prod_clean,
                quoted_price_inr=price_clean,
                lead_time_days=lead_clean,
                notes=notes_clean,
                source_doc_id=doc_id,
                source_doc_name=orig_name,
            )
            saved_contacts_dicts.append(
                ExtractedVendorContact(
                    vendor_name=vname,
                    contact_person=cp_clean,
                    email=email_clean,
                    phone=phone_clean,
                    role_or_trade=role_clean,
                    offered_product=prod_clean,
                    quoted_price_inr=price_clean,
                    lead_time_days=lead_clean,
                    notes=notes_clean,
                ).model_dump()
            )

        rec = self.store.save_uploaded_document(
            doc_id=doc_id,
            session_id=session_id,
            filename=orig_name,
            file_type=ext,
            file_size_bytes=len(content_bytes),
            page_count=page_count,
            summary=summary,
            raw_text=raw_text,
            structured_facts=key_facts,
            vendor_contacts=saved_contacts_dicts,
        )

        # Log ingestion in append-only audit trail
        job = self.store.get_job(session_id)
        sim_day = int(job["current_sim_day"]) if job else 1
        if job:
            self.logger.log(
                job_id=session_id,
                simulated_day=sim_day,
                actor="document_memory",
                action_type="upload_document",
                status="EXECUTED",
                request={"doc_id": doc_id, "filename": orig_name, "bytes": len(content_bytes)},
                response={"pages": page_count, "vendors_remembered": len(saved_contacts_dicts)},
            )

        return UploadedDocumentRecord(
            doc_id=rec["doc_id"],
            session_id=rec["session_id"],
            filename=rec["filename"],
            file_type=rec["file_type"],
            file_size_bytes=rec["file_size_bytes"],
            page_count=rec["page_count"],
            summary=rec["summary"],
            structured_facts=rec["structured_facts"],
            vendor_contacts=[ExtractedVendorContact.model_validate(vc) for vc in rec["vendor_contacts"]],
            created_at=rec["created_at"],
        )

    def list_memory(self, session_id: str) -> dict[str, Any]:
        docs_raw = self.store.list_uploaded_documents(session_id, include_text=False)
        contacts_raw = self.store.list_vendor_contacts_memory(session_id)
        docs = [
            UploadedDocumentRecord(
                doc_id=d["doc_id"],
                session_id=d["session_id"],
                filename=d["filename"],
                file_type=d["file_type"],
                file_size_bytes=d["file_size_bytes"],
                page_count=d["page_count"],
                summary=d["summary"],
                structured_facts=d["structured_facts"],
                vendor_contacts=[ExtractedVendorContact.model_validate(vc) for vc in d["vendor_contacts"]],
                created_at=d["created_at"],
            )
            for d in docs_raw
        ]
        contacts = [VendorContactMemoryItem.model_validate(c) for c in contacts_raw]
        return {
            "session_id": session_id,
            "documents_count": len(docs),
            "contacts_count": len(contacts),
            "documents": docs,
            "vendor_contacts": contacts,
        }

    def search_memory(self, query: str, session_id: str) -> dict[str, Any]:
        """Search memorized uploaded documents + vendor contacts for query relevance."""
        docs = self.store.list_uploaded_documents(session_id, include_text=True)
        contacts = self.store.list_vendor_contacts_memory(session_id)
        if not docs and not contacts:
            return {"has_memory": False, "matched_docs": [], "matched_contacts": [], "citations": []}

        q_low = query.lower()
        _GENERIC_QUERY_WORDS = {
            "what", "which", "where", "when", "who", "tell", "about", "from", "with", "that",
            "this", "have", "does", "uploaded", "upload", "document", "documents", "file", "files",
            "memory", "remember", "memorized", "pdf", "show", "give", "find", "please", "summarize",
            "summary", "points", "key", "details", "info", "list", "saved", "vendor", "vendors",
            "contact", "contacts", "phone", "mobile", "telephone", "email", "mail", "number",
            "brochure", "clauses", "clause", "say", "says", "said", "inside", "attached",
        }
        q_tokens = [
            w
            for w in re.findall(r"[a-z0-9@.+_-]+", q_low)
            if len(w) >= 3 and w not in _GENERIC_QUERY_WORDS
        ]

        is_broad_summary_query = not q_tokens or bool(
            re.search(r"\b(all docs|all documents|list.{0,12}doc|what did i upload|summarize key points|all saved contact)\b", q_low)
        )
        wants_all_docs = bool(
            is_broad_summary_query
            and re.search(r"\b(uploaded|all docs|all documents|list.{0,12}doc|what did i upload|saved contact|summarize|phone|mobile|email|contact)\b", q_low)
        )

        matched_docs: list[dict[str, Any]] = []
        citations: list[SourceCitation] = []
        for d in docs:
            hay = "\n".join(
                [
                    d["filename"],
                    d["summary"],
                    " ".join(d["structured_facts"]),
                    d.get("raw_text", ""),
                ]
            ).lower()
            hits = sum(1 for tok in q_tokens if tok in hay)
            if hits > 0 or (wants_all_docs and is_broad_summary_query) or (len(docs) == 1 and is_broad_summary_query):
                # Extract top relevant lines from raw_text
                snippets: list[str] = []
                for ln in (d.get("raw_text") or "").splitlines():
                    s_ln = ln.strip()
                    if not s_ln or s_ln.startswith("[Page "):
                        continue
                    if not q_tokens or any(tok in s_ln.lower() for tok in q_tokens):
                        snippets.append(s_ln[:240])
                    if len(snippets) >= 10:
                        break
                if not snippets:
                    snippets = [ln.strip()[:240] for ln in (d.get("raw_text") or "").splitlines() if ln.strip()][:6]

                matched_docs.append(
                    {
                        "doc_id": d["doc_id"],
                        "filename": d["filename"],
                        "file_type": d["file_type"],
                        "page_count": d["page_count"],
                        "summary": d["summary"],
                        "key_facts": d["structured_facts"],
                        "relevant_excerpts": snippets,
                        "relevance_score": hits,
                    }
                )
                citations.append(
                    SourceCitation(
                        source_type="pdf" if d["file_type"] == "pdf" else "json",
                        document=f"uploads/{d['doc_id']}",
                        locator=f"doc={d['filename']}",
                        excerpt=(snippets[0] if snippets else d["summary"])[:320],
                        verified=True,
                    )
                )

        matched_docs.sort(key=lambda x: -x["relevance_score"])

        matched_contacts: list[dict[str, Any]] = []
        for c in contacts:
            hay = " ".join(
                str(c.get(k) or "")
                for k in ("vendor_name", "vendor_id", "contact_person", "email", "phone", "role_or_trade", "notes", "source_doc_name")
            ).lower()
            hits = sum(1 for tok in q_tokens if tok in hay)
            if hits > 0 or (wants_all_docs and is_broad_summary_query):
                matched_contacts.append(c)

        if not matched_contacts and contacts and ((wants_all_docs and is_broad_summary_query) or bool(matched_docs)):
            matched_contacts = contacts

        return {
            "has_memory": True,
            "all_docs_count": len(docs),
            "all_contacts_count": len(contacts),
            "matched_docs": matched_docs,
            "matched_contacts": matched_contacts,
            "citations": citations,
        }
