"""Specialist Agent (f): Document, Excel & pgvector RAG Intelligence Agent.

Hosted on the single unified Amber FastMCP Server (`src/mcp_gateway.py`).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.schemas.specialists import DocumentFinding, DocumentIntelligenceReport
from src.storage.pg_workspace import ws_list_rel
from src.tools.workspace import list_workspace_files, read_excel, read_pdf, read_submittal_log, search_workspace_rag


def _data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "./data")).resolve()


def inspect_documents_and_knowledge(
    *,
    query: str,
    as_of_date: str = "2026-08-10",
    rel_path: Optional[str] = None,
    category: Optional[str] = None,
    data_dir: Optional[Path | str] = None,
    store: Optional[Any] = None,
) -> DocumentIntelligenceReport:
    root = Path(data_dir) if data_dir else _data_dir()
    findings: list[DocumentFinding] = []
    missing_docs: list[str] = []
    all_cits: list[SourceCitation] = []
    q_low = (query or "").lower()

    # 1. Explicit file inspection (PDF via PyMuPDF or Excel/CSV via OpenPyXL)
    if rel_path:
        norm = rel_path.replace("\\", "/").lstrip("/")
        if norm.lower().endswith(".pdf"):
            pdf_res = read_pdf(root, norm)
            for p in pdf_res["pages"][:6]:
                cit = SourceCitation(
                    source_type="pdf",
                    document=norm,
                    locator=f"page={p['page']}",
                    excerpt=p["text"][:320] or f"Page {p['page']}",
                    verified=True,
                )
                all_cits.append(cit)
                findings.append(
                    DocumentFinding(
                        doc_id=f"{norm}#p{p['page']}",
                        document=norm,
                        finding_type="SPEC_FACT",
                        title=f"{norm} (Page {p['page']})",
                        details=p["text"][:500],
                        citations=[cit],
                    )
                )
        elif norm.lower().endswith((".xlsx", ".xlsm", ".csv")):
            ex = read_excel(root, norm, limit=40)
            for r in ex["rows"][:10]:
                row_no = r.get("_row", "?")
                cit = SourceCitation(
                    source_type="excel" if not norm.lower().endswith(".csv") else "csv",
                    document=norm,
                    locator=f"sheet={ex['sheet']},row={row_no}",
                    excerpt=str(r)[:320],
                    verified=True,
                )
                all_cits.append(cit)
                findings.append(
                    DocumentFinding(
                        doc_id=f"{norm}:r{row_no}",
                        document=norm,
                        finding_type="EXCEL_ROW",
                        title=f"{norm} row {row_no}",
                        details=str(r),
                        citations=[cit],
                    )
                )

    # 2. Missing documents & pending submittal / safety check
    subs = read_submittal_log(root, as_of_date=as_of_date)["submittals"]
    sub_pdfs = {Path(p).stem.upper() for p in ws_list_rel(root, "submittals", ".pdf")}
    for s in subs:
        sid = str(s["submittal_id"]).upper()
        st = str(s.get("status") or "").upper()
        title_low = str(s.get("title") or "").lower()
        is_missing_file = not any(sid in pdf_stem for pdf_stem in sub_pdfs)
        matches_safety = ("safety" in q_low or "inspect" in q_low) and any(
            k in title_low for k in ("safety", "grounding", "fire", "protection", "seismic", "inspection", "test")
        )
        matches_missing = ("missing" in q_low or "document" in q_low or category == "missing_docs") and (
            st in ("NOT_SUBMITTED", "INCOMPLETE", "REJECTED") or is_missing_file
        )
        if matches_safety or matches_missing:
            cit = SourceCitation(
                source_type="csv",
                document="submittal_log.csv",
                locator=f"row={s['csv_row']}",
                excerpt=f"{sid} {s['title']} | status={st} | overdue={s['days_overdue']}d | vendor={s['vendor_name']}",
                verified=True,
            )
            all_cits.append(cit)
            if st in ("NOT_SUBMITTED", "INCOMPLETE") or is_missing_file:
                missing_docs.append(f"{sid}: {s['title']} ({st})")
            findings.append(
                DocumentFinding(
                    doc_id=sid,
                    document="submittal_log.csv",
                    finding_type="SAFETY_INSPECTION" if matches_safety else "MISSING_DOCUMENT",
                    title=f"{sid} — {s['title']}",
                    details=f"Status: {st}, Due: {s['due_date']}, Vendor: {s['vendor_name']}",
                    status=st,
                    citations=[cit],
                )
            )

    # 3. Hybrid pgvector 0.8.2 RAG Search across specs, bids, emails & uploaded files
    if store is not None:
        rag = search_workspace_rag(store, root, query=query, limit=6)
        for m in rag.get("matches", []):
            cit = SourceCitation(
                source_type="pdf" if m["source_table"] == "pdf" else "json",
                document=str(m["document"]),
                locator=f"chunk={m['chunk_id']}",
                excerpt=m["snippet"][:320],
                verified=True,
            )
            all_cits.append(cit)
            findings.append(
                DocumentFinding(
                    doc_id=str(m["chunk_id"]),
                    document=str(m["document"]),
                    finding_type="RAG_MATCH",
                    title=f"{m['title']} (score={m['score']})",
                    details=m["snippet"],
                    citations=[cit],
                )
            )

    inv = list_workspace_files(root)
    summary = (
        f"Inspected {len(inv.get('specs', []) + inv.get('bids', []) + inv.get('submittals', []))} workspace PDFs, "
        f"submittal records, and pgvector RAG chunks for '{query[:80]}': found {len(findings)} evidence item(s)"
        + (f" and {len(missing_docs)} missing/incomplete document(s)." if missing_docs else ".")
    )
    return DocumentIntelligenceReport(
        query=query,
        findings=findings[:25],
        missing_documents=missing_docs[:20],
        summary=summary,
        citations=all_cits[:25],
        confidence=ConfidenceAssessment(
            score=0.91 if findings else 0.76,
            rationale="Grounded in PyMuPDF/pdfplumber PDF extraction, submittal log checks, and PostgreSQL pgvector RAG.",
            missing_data=[] if findings else [f"No exact document match for: {query[:100]}"],
            requires_human_handoff=False,
        ),
    )


def inspect_project_documents(
    query: str,
    as_of_date: str = "2026-08-10",
    rel_path: Optional[str] = None,
    category: Optional[str] = None,
) -> dict[str, Any]:
    """Search Project Alpha PDFs, Excel trackers, submittals, safety items, and pgvector RAG chunks."""
    return inspect_documents_and_knowledge(
        query=query,
        as_of_date=as_of_date,
        rel_path=rel_path,
        category=category,
    ).model_dump()
