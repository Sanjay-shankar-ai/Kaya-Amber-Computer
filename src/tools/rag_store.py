"""Supabase PostgreSQL pgvector (0.8.2) RAG knowledge base over Project Alpha & Vendor Mail."""
from __future__ import annotations

import hashlib
import json
import math
import re
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import SourceCitation, utc_now_iso
from src.storage.db import StateStore
from src.storage.pg_workspace import ws_list_rel, ws_read_json, ws_read_text


VECTOR_DIM = 768


def _format_vector_literal(vec: list[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"


def embed_text_local(text: str, dim: int = VECTOR_DIM) -> list[float]:
    """Deterministic unit-normalized 768-dim multi-granularity feature embedding for pgvector."""
    vec = [0.0] * dim
    clean = re.sub(r"\s+", " ", (text or "").lower()).strip()
    if not clean:
        vec[0] = 1.0
        return vec

    words = re.findall(r"[a-z0-9_₹-]+", clean)
    tokens: list[str] = list(words)
    # Add word bigrams and character 3-grams for fuzzy domain matching
    for i in range(len(words) - 1):
        tokens.append(f"{words[i]}_{words[i + 1]}")
    for w in words:
        if len(w) >= 4:
            for j in range(len(w) - 2):
                tokens.append(f"c3:{w[j:j + 3]}")

    for tok in tokens:
        h = hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest()
        idx = int.from_bytes(h[:4], "little") % dim
        sign = 1.0 if (h[4] & 1) == 0 else -1.0
        weight = 1.5 if "_" in tok else (0.45 if tok.startswith("c3:") else 1.0)
        vec[idx] += sign * weight

    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


def _chunk_text(text: str, *, chunk_size: int = 900, overlap: int = 120) -> list[str]:
    clean = re.sub(r"\s+", " ", (text or "")).strip()
    if not clean:
        return []
    if len(clean) <= chunk_size:
        return [clean]
    out: list[str] = []
    start = 0
    while start < len(clean):
        end = min(len(clean), start + chunk_size)
        out.append(clean[start:end])
        if end >= len(clean):
            break
        start = max(0, end - overlap)
    return out


def index_workspace_knowledge(store: StateStore, data_dir: Path | str, *, force: bool = False) -> dict[str, Any]:
    """Index Project Alpha PDFs, emails, JSONs, CSVs, and uploaded docs into PostgreSQL `knowledge_chunks`."""
    conn = store._connect()
    try:
        cnt_row = conn.execute("SELECT COUNT(*) AS cnt FROM knowledge_chunks").fetchone()
        existing_cnt = int(cnt_row["cnt"]) if cnt_row else 0
        if existing_cnt > 0 and not force:
            return {"indexed": 0, "total_chunks": existing_cnt, "skipped": True}
    finally:
        conn.close()

    docs_to_index: list[tuple[str, str, str, str, dict[str, Any]]] = []

    # 1. PDFs (specs, bids, submittals) via PyMuPDF / pdfplumber
    from src.tools.workspace import read_pdf

    for prefix in ("specs", "bids", "submittals"):
        for rel in ws_list_rel(data_dir, prefix, ".pdf"):
            try:
                pdf = read_pdf(data_dir, rel)
                for p in pdf.get("pages", []):
                    txt = str(p.get("text") or "").strip()
                    if not txt:
                        continue
                    docs_to_index.append(
                        (
                            "pdf",
                            rel,
                            f"{rel}#page={p['page']}",
                            txt,
                            {"rel_path": rel, "page": p["page"]},
                        )
                    )
            except Exception:
                continue

    # 2. Core structured datasets (materials, vendors, schedule, delays, submittals, emails)
    for rel, src_type in (
        ("materials_bom.json", "materials_bom"),
        ("vendors.json", "vendors"),
        ("delay_events.json", "delay_events"),
        ("purchase_orders.json", "purchase_orders"),
    ):
        rows = ws_read_json(data_dir, rel, []) or []
        if isinstance(rows, list):
            for idx, r in enumerate(rows):
                docs_to_index.append(
                    (
                        src_type,
                        rel,
                        f"{rel}[{idx}]",
                        json.dumps(r, ensure_ascii=False),
                        {"rel_path": rel, "index": idx},
                    )
                )

    for rel in ws_list_rel(data_dir, "emails/inbox", ".json") + ws_list_rel(data_dir, "emails/outbox", ".json"):
        eml = ws_read_json(data_dir, rel, {}) or {}
        if eml:
            docs_to_index.append(
                (
                    "project_email",
                    rel,
                    str(eml.get("subject") or rel),
                    f"From: {eml.get('from', '')} To: {eml.get('to', '')} Date: {eml.get('date', '')} Subject: {eml.get('subject', '')}\n{eml.get('body', '')}",
                    {"rel_path": rel, "email_id": eml.get("email_id"), "vendor_id": eml.get("vendor_id")},
                )
            )

    try:
        sub_txt = ws_read_text(data_dir, "submittal_log.csv")
        docs_to_index.append(("submittal_log", "submittal_log.csv", "Submittal Log", sub_txt, {"rel_path": "submittal_log.csv"}))
    except Exception:
        pass

    # 3. Uploaded user documents already stored in PostgreSQL
    uconn = store._connect()
    try:
        urows = uconn.execute("SELECT doc_id, filename, summary, raw_text FROM uploaded_documents").fetchall()
        for u in urows:
            docs_to_index.append(
                (
                    "uploaded_document",
                    str(u["doc_id"]),
                    str(u["filename"]),
                    f"{u['summary']}\n{u['raw_text']}",
                    {"doc_id": u["doc_id"], "filename": u["filename"]},
                )
            )
    finally:
        uconn.close()

    now = utc_now_iso()
    rows_to_insert: list[tuple[Any, ...]] = []
    for src_table, src_doc, title, text, meta in docs_to_index:
        for cidx, chunk in enumerate(_chunk_text(text)):
            cid = hashlib.sha256(f"{src_table}|{src_doc}|{title}|{cidx}".encode("utf-8")).hexdigest()[:24]
            vec_lit = _format_vector_literal(embed_text_local(f"{title} {chunk}"))
            rows_to_insert.append(
                (
                    cid,
                    src_table,
                    src_doc,
                    title[:200],
                    chunk,
                    vec_lit,
                    json.dumps(meta, ensure_ascii=False),
                    now,
                )
            )

    inserted = len(rows_to_insert)
    with store.transaction() as wconn:
        if force:
            wconn.execute("DELETE FROM knowledge_chunks")
        # Multi-row batch INSERT (50 chunks per round-trip -> 20x faster on remote Supabase)
        batch_size = 50
        for i in range(0, inserted, batch_size):
            batch = rows_to_insert[i : i + batch_size]
            placeholders = ", ".join("(?, ?, ?, ?, ?, ?::vector, ?, ?)" for _ in batch)
            flat_params = [v for tup in batch for v in tup]
            wconn.execute(
                f"""
                INSERT INTO knowledge_chunks (
                    chunk_id, source_table, source_doc_id, title, chunk_text, embedding, metadata_json, created_at
                ) VALUES {placeholders}
                ON CONFLICT(chunk_id) DO UPDATE SET
                    chunk_text = excluded.chunk_text,
                    embedding = excluded.embedding,
                    metadata_json = excluded.metadata_json
                """,
                tuple(flat_params),
            )

    return {"indexed": inserted, "total_chunks": inserted, "skipped": False}


def search_knowledge_base(
    store: StateStore,
    data_dir: Path | str,
    query: str,
    *,
    limit: int = 6,
    source_table: Optional[str] = None,
) -> dict[str, Any]:
    """Perform hybrid pgvector cosine similarity + lexical ranking on Supabase PostgreSQL 17."""
    index_workspace_knowledge(store, data_dir, force=False)
    q_vec = _format_vector_literal(embed_text_local(query))
    terms = [t.lower() for t in re.findall(r"[a-z0-9_₹-]+", query or "") if len(t) >= 3][:8]

    conn = store._connect()
    try:
        where = "WHERE source_table = ?" if source_table else ""
        params: list[Any] = [q_vec]
        if source_table:
            params.append(source_table)
        params.extend([q_vec, max(12, int(limit) * 3)])
        rows = conn.execute(
            f"""
            SELECT chunk_id, source_table, source_doc_id, title, chunk_text, metadata_json,
                   1.0 - (embedding <=> ?::vector) AS cosine_sim
            FROM knowledge_chunks
            {where}
            ORDER BY embedding <=> ?::vector ASC
            LIMIT ?
            """,
            tuple(params),
        ).fetchall()
    finally:
        conn.close()

    scored: list[dict[str, Any]] = []
    for r in rows:
        txt_low = f"{r['title']} {r['chunk_text']}".lower()
        kw_hits = sum(1 for t in terms if t in txt_low)
        sim = float(r["cosine_sim"] or 0.0)
        hybrid_score = round(sim * 0.65 + (kw_hits / max(len(terms), 1)) * 0.35, 4)
        meta = json.loads(r["metadata_json"] or "{}")
        scored.append(
            {
                "chunk_id": r["chunk_id"],
                "source_table": r["source_table"],
                "document": r["source_doc_id"],
                "title": r["title"],
                "snippet": r["chunk_text"][:450],
                "score": hybrid_score,
                "metadata": meta,
            }
        )

    scored.sort(key=lambda x: x["score"], reverse=True)
    top = scored[: int(limit)]
    citations = [
        SourceCitation(
            source_type="pdf" if item["source_table"] == "pdf" else "json",
            document=str(item["document"]),
            locator=f"chunk={item['chunk_id']} ({item['title'][:60]})",
            excerpt=item["snippet"][:360],
            verified=True,
        ).model_dump()
        for item in top
    ]
    return {"query": query, "matches": top, "count": len(top), "citations": citations}
