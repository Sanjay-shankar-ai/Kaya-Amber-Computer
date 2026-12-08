"""Persistent Audit Log serializer, Markdown document writer, and SQLite storage inspector."""
from __future__ import annotations

import csv
import io
import json
import re
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import utc_now_iso
from src.storage.db import StateStore
from src.utils.formatting import usd_to_inr

_CATEGORY_BY_ACTION = {
    "chat_query": "chat",
    "floor_progress_updated": "floor",
    "floor_progress_validation_error": "floor",
    "send_email": "approval",
    "email_sent": "approval",
    "approval_decided": "approval",
    "approval_rejected": "approval",
    "record_budget_event": "budget",
    "recall_budget_alerts": "budget",
    "report_pdf_generated": "report",
    "report_docx_generated": "report",
    "state_recovered": "system",
    "forced_restart": "system",
    "llm_fallback_degraded": "llm",
}


def classify_audit_category(action_type: str, actor: str = "") -> str:
    at = (action_type or "").lower()
    if at in _CATEGORY_BY_ACTION:
        return _CATEGORY_BY_ACTION[at]
    if "floor" in at:
        return "floor"
    if "email" in at or "approv" in at or "outbox" in actor.lower():
        return "approval"
    if "report" in at:
        return "report"
    if "budget" in at:
        return "budget"
    if "upload" in at or "doc" in at:
        return "document"
    if "llm" in at or actor.lower().startswith("llm:"):
        return "llm"
    return "system"


def _summarize_action(row: dict[str, Any]) -> str:
    at = str(row.get("action_type") or "")
    actor = str(row.get("actor") or "")
    req = row.get("request") or {}
    resp = row.get("response") or {}
    if not isinstance(req, dict):
        req = {}
    if not isinstance(resp, dict):
        resp = {}

    if at == "chat_query":
        q = str(req.get("query") or "").strip()
        intent = resp.get("intent") or "unknown"
        return f"Query ({intent}): {q[:120]}" if q else f"Query classified as {intent}"
    if at == "floor_progress_updated":
        return (
            f"Updated {req.get('floor_id') or 'floor'} "
            f"from {resp.get('previous_pct', '?')}% to {resp.get('updated_pct', req.get('pct_complete', '?'))}% "
            f"({resp.get('status', '')})"
        ).strip()
    if at in ("send_email", "email_sent"):
        return f"Dispatched email to {req.get('to') or req.get('vendor_name') or 'vendor'} (PO/Ref: {req.get('material_id') or req.get('po_number') or 'N/A'})"
    if at == "report_pdf_generated":
        return f"Generated report {resp.get('report_id') or ''} ({resp.get('report_type') or 'project'})".strip()
    if at == "record_budget_event":
        return f"Recorded budget event ({resp.get('status') or ''}): {str(req.get('query') or '')[:90]}".strip()
    if at == "state_recovered":
        rec = resp.get("recovered_sends", 0)
        dup = resp.get("duplicates_prevented", 0)
        return f"Checked/recovered SQLite state (recovered={rec}, duplicates_prevented={dup})"
    if at == "forced_restart":
        return str(resp.get("message") or "Forced restart resumed from SQLite")
    if at == "llm_fallback_degraded":
        return f"LLM fallback triggered by {actor}: {str(resp.get('reason') or resp.get('error') or 'degraded')}"
    if resp.get("message"):
        return str(resp["message"])[:140]
    if req:
        compact = ", ".join(f"{k}={v}" for k, v in list(req.items())[:3])
        return compact[:140]
    return f"{actor}: {at}"


def format_audit_markdown_line(record: dict[str, Any], usd_inr_rate: float = 84.0) -> str:
    """Format one ActionLogger event as a clean Markdown table row."""
    ts = str(record.get("created_at") or utc_now_iso())[:19].replace("T", " ")
    day = record.get("simulated_day", 1)
    log_id = record.get("log_id", "-")
    job_id = str(record.get("job_id") or "").replace("|", "/")
    actor = str(record.get("actor") or "").replace("|", "/")
    action_type = str(record.get("action_type") or "").replace("|", "/")
    status = str(record.get("status") or "").replace("|", "/")
    cost_inr = usd_to_inr(float(record.get("cost_usd") or 0.0), usd_inr_rate)
    summary = _summarize_action(record).replace("|", "/").replace("\n", " ")
    return f"| {log_id} | {ts}Z | Day {day} | `{job_id}` | `{actor}` | `{action_type}` | {status} | ₹{cost_inr:.2f} | {summary} |"


def query_action_logs(
    store: StateStore,
    *,
    session_id: Optional[str] = None,
    limit: int = 300,
    newest_first: bool = True,
) -> list[dict[str, Any]]:
    """Query structured audit rows directly from SQLite `action_log`."""
    conn = store._connect()
    try:
        order = "DESC" if newest_first else "ASC"
        if session_id:
            rows = conn.execute(
                f"SELECT * FROM action_log WHERE job_id = ? ORDER BY log_id {order} LIMIT ?",
                (session_id, int(limit)),
            ).fetchall()
        else:
            rows = conn.execute(
                f"SELECT * FROM action_log ORDER BY log_id {order} LIMIT ?",
                (int(limit),),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in rows:
            d = dict(r)
            d["request"] = json.loads(d.pop("request_json") or "{}")
            d["response"] = json.loads(d.pop("response_json") or "null") if d.get("response_json") is not None else None
            out.append(d)
        return out
    finally:
        conn.close()


def _row_val(row: Any, key: str, idx: int = 0) -> Any:
    if isinstance(row, dict):
        return row[key]
    return row[idx]


def inspect_storage_inventory(
    *,
    store: StateStore,
    checkpoint_db_path: Path,
    jsonl_path: Path,
    audit_doc_path: Path,
) -> dict[str, Any]:
    """Inspect active PostgreSQL database tables, row counts, and persistent document logs."""
    conn = store._connect()
    try:
        table_names = [
            _row_val(r, "table_name")
            for r in conn.execute(
                "SELECT table_name FROM information_schema.tables "
                "WHERE table_schema = current_schema() AND table_type = 'BASE TABLE' ORDER BY table_name"
            ).fetchall()
        ]
        tables = []
        total_rows = 0
        for t in table_names:
            cnt_row = conn.execute(f"SELECT COUNT(*) AS cnt FROM {t}").fetchone()
            cnt = int(_row_val(cnt_row, "cnt"))
            tables.append({"name": t, "rows": cnt})
            total_rows += cnt
    finally:
        conn.close()

    jsonl_lines = 0
    if jsonl_path.exists():
        with jsonl_path.open("r", encoding="utf-8") as fh:
            jsonl_lines = sum(1 for _ in fh)

    masked_dsn = getattr(store, "display_target", "postgresql://***")
    return {
        "database": {
            "engine": "PostgreSQL 17 (Supabase)",
            "state_db_path": masked_dsn,
            "state_db_exists": True,
            "state_db_size_bytes": 0,
            "checkpoint_db_path": f"PostgresSaver ({masked_dsn})",
            "checkpoint_db_exists": True,
            "total_tables": len(tables),
            "total_rows": total_rows,
            "tables": tables,
        },
        "documents": {
            "jsonl_path": str(jsonl_path),
            "jsonl_exists": jsonl_path.exists(),
            "jsonl_entries": jsonl_lines,
            "audit_markdown_path": str(audit_doc_path),
            "audit_markdown_exists": audit_doc_path.exists(),
        },
    }


def build_audit_log_payload(
    *,
    store: StateStore,
    checkpoint_db_path: Path,
    jsonl_path: Path,
    audit_doc_path: Path,
    session_id: Optional[str] = "CHAT-ALPHA-MAIN",
    scope: str = "all",
    limit: int = 300,
    usd_inr_rate: float = 84.0,
) -> dict[str, Any]:
    """Assemble full audit log entries, storage metadata, and INR telemetry."""
    filter_sid = None if scope == "all" else session_id
    raw_rows = query_action_logs(store, session_id=filter_sid, limit=limit, newest_first=True)
    storage = inspect_storage_inventory(
        store=store,
        checkpoint_db_path=checkpoint_db_path,
        jsonl_path=jsonl_path,
        audit_doc_path=audit_doc_path,
    )
    tel_sid = session_id or "CHAT-ALPHA-MAIN"
    tel = store.get_run_telemetry(tel_sid) if store.get_job(tel_sid) else None

    entries: list[dict[str, Any]] = []
    for row in raw_rows:
        entries.append(
            {
                "log_id": int(row["log_id"]),
                "job_id": str(row.get("job_id") or ""),
                "timestamp": str(row.get("created_at") or ""),
                "simulated_day": int(row.get("simulated_day") or 1),
                "actor": str(row.get("actor") or ""),
                "action_type": str(row.get("action_type") or ""),
                "category": classify_audit_category(str(row.get("action_type") or ""), str(row.get("actor") or "")),
                "status": str(row.get("status") or ""),
                "summary": _summarize_action(row),
                "idempotency_key": row.get("idempotency_key"),
                "approval_id": row.get("approval_id"),
                "latency_ms": int(row.get("latency_ms") or 0),
                "cost_inr": round(usd_to_inr(float(row.get("cost_usd") or 0.0), usd_inr_rate), 4),
                "request": row.get("request") or {},
                "response": row.get("response"),
            }
        )

    return {
        "scope": scope,
        "session_id": session_id,
        "currency": "INR",
        "total_returned": len(entries),
        "storage": storage,
        "telemetry": {
            "total_llm_calls": tel.total_llm_calls if tel else 0,
            "total_cost_inr": usd_to_inr(tel.total_cost_usd, usd_inr_rate) if tel else 0.0,
            "total_latency_ms": tel.total_latency_ms if tel else 0,
            "models_used": tel.models_used if tel else [],
        },
        "entries": entries,
    }


def render_audit_markdown(
    *,
    store: StateStore,
    checkpoint_db_path: Path,
    jsonl_path: Path,
    audit_doc_path: Path,
    session_id: Optional[str] = "CHAT-ALPHA-MAIN",
    scope: str = "all",
    limit: int = 1000,
    usd_inr_rate: float = 84.0,
) -> str:
    """Render a complete human-readable Markdown audit log document."""
    filter_sid = None if scope == "all" else session_id
    rows = query_action_logs(store, session_id=filter_sid, limit=limit, newest_first=False)
    storage = inspect_storage_inventory(
        store=store,
        checkpoint_db_path=checkpoint_db_path,
        jsonl_path=jsonl_path,
        audit_doc_path=audit_doc_path,
    )
    db = storage["database"]
    docs = storage["documents"]

    lines = [
        "# Amber Computer — Persistent Audit Log & Storage Record",
        "",
        f"- **Generated at (UTC):** {utc_now_iso()}",
        f"- **Primary Database Engine:** {db['engine']} (`{db['state_db_path']}`)",
        f"- **Workflow Checkpointer:** `{db['checkpoint_db_path']}`",
        f"- **Append-Only JSONL File:** `{docs['jsonl_path']}` ({docs['jsonl_entries']} lines)",
        f"- **Human-Readable Audit Document:** `{docs['audit_markdown_path']}`",
        "",
        f"## {db['engine']} Tables & Row Counts",
        "",
        "| Table | Rows |",
        "| --- | ---: |",
    ]
    for tbl in db["tables"]:
        lines.append(f"| `{tbl['name']}` | {tbl['rows']} |")

    lines.extend(
        [
            "",
            f"## Chronological Audit Trail ({len(rows)} entries)",
            "",
            "| Log ID | Timestamp (UTC) | Day | Session / Job | Actor | Action Type | Status | Cost (INR) | Summary |",
            "| ---: | --- | --- | --- | --- | --- | --- | ---: | --- |",
        ]
    )
    for row in rows:
        lines.append(format_audit_markdown_line(row, usd_inr_rate=usd_inr_rate))
    lines.append("")
    return "\n".join(lines)


def render_audit_csv(payload: dict[str, Any]) -> str:
    """Render audit entries as UTF-8 CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "log_id",
            "timestamp",
            "simulated_day",
            "session_or_job_id",
            "category",
            "actor",
            "action_type",
            "status",
            "cost_inr",
            "idempotency_key",
            "approval_id",
            "summary",
        ]
    )
    for e in payload.get("entries", []):
        writer.writerow(
            [
                e["log_id"],
                e["timestamp"],
                e["simulated_day"],
                e["job_id"],
                e["category"],
                e["actor"],
                e["action_type"],
                e["status"],
                e["cost_inr"],
                e.get("idempotency_key") or "",
                e.get("approval_id") or "",
                e["summary"],
            ]
        )
    return buf.getvalue()


def sync_audit_markdown_document(
    *,
    store: StateStore,
    checkpoint_db_path: Path,
    jsonl_path: Path,
    audit_doc_path: Path,
    usd_inr_rate: float = 84.0,
) -> Path:
    """Write/refresh the Markdown audit document safely from SQLite `action_log`."""
    md = render_audit_markdown(
        store=store,
        checkpoint_db_path=checkpoint_db_path,
        jsonl_path=jsonl_path,
        audit_doc_path=audit_doc_path,
        scope="all",
        limit=2000,
        usd_inr_rate=usd_inr_rate,
    )
    try:
        audit_doc_path.parent.mkdir(parents=True, exist_ok=True)
        audit_doc_path.write_text(md, encoding="utf-8")
        return audit_doc_path
    except OSError:
        tmp_doc = Path("/tmp/amber/logs") / audit_doc_path.name
        tmp_doc.parent.mkdir(parents=True, exist_ok=True)
        tmp_doc.write_text(md, encoding="utf-8")
        return tmp_doc


def is_audit_log_question(text: str) -> bool:
    """Return True when the user asks for the audit log, DB engine, or past event document."""
    q = (text or "").strip().lower()
    if not q:
        return False
    if any(k in q for k in ("audit log", "audit trail", "action log", "activity log")):
        return True
    if re.search(r"\b(which|what)\s+(db|database)\b", q):
        return True
    if re.search(r"\b(past|history|happened|events|actions|everything)\b.{0,45}\b(document|db|database|stored|store|log)\b", q):
        if not any(k in q for k in ("upload", "uploaded", "vendor", "bid", "quote", "floor", "switchgear")):
            return True
    if re.search(r"\b(stored|store)\b.{0,30}\b(db|database|sqlite|jsonl)\b", q):
        return True
    return False
