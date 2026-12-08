"""Append-only JSONL + SQLite action logger."""
from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import utc_now_iso
from src.storage.db import StateStore


class ActionLogger:
    """Logs every agent action, tool call, specialist call, and side effect to SQLite + JSONL."""

    def __init__(self, store: StateStore, jsonl_path: Path | str) -> None:
        self.store = store
        self.jsonl_path = Path(jsonl_path)
        try:
            self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
        except OSError:
            self.jsonl_path = Path("/tmp/amber/logs") / self.jsonl_path.name
            try:
                self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
            except OSError:
                pass
        self.audit_doc_path = self.jsonl_path.parent / "audit_log.md"
        self._file_lock = threading.Lock()

    def log(
        self,
        *,
        job_id: str,
        simulated_day: int,
        actor: str,
        action_type: str,
        status: str,
        request: dict[str, Any],
        response: Optional[dict[str, Any]] = None,
        step_id: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        approval_id: Optional[str] = None,
        latency_ms: int = 0,
        cost_usd: float = 0.0,
    ) -> int:
        now = utc_now_iso()
        with self.store.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO action_log (
                    job_id, step_id, simulated_day, actor, action_type,
                    idempotency_key, status, request_json, response_json,
                    approval_id, latency_ms, cost_usd, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    job_id,
                    step_id,
                    simulated_day,
                    actor,
                    action_type,
                    idempotency_key,
                    status,
                    json.dumps(request, default=str),
                    json.dumps(response, default=str) if response is not None else None,
                    approval_id,
                    latency_ms,
                    cost_usd,
                    now,
                ),
            )
            log_id = int(cur.lastrowid)

        record = {
            "log_id": log_id,
            "job_id": job_id,
            "step_id": step_id,
            "simulated_day": simulated_day,
            "actor": actor,
            "action_type": action_type,
            "idempotency_key": idempotency_key,
            "status": status,
            "request": request,
            "response": response,
            "approval_id": approval_id,
            "latency_ms": latency_ms,
            "cost_usd": cost_usd,
            "created_at": now,
        }
        with self._file_lock:
            try:
                self.jsonl_path.parent.mkdir(parents=True, exist_ok=True)
                with self.jsonl_path.open("a", encoding="utf-8") as fh:
                    fh.write(json.dumps(record, default=str) + "\n")
                    fh.flush()
                self._append_audit_markdown(record)
            except OSError:
                pass
        return log_id

    def _append_audit_markdown(self, record: dict[str, Any]) -> None:
        from src.storage.audit_log import format_audit_markdown_line

        needs_header = not self.audit_doc_path.exists() or self.audit_doc_path.stat().st_size == 0
        line = format_audit_markdown_line(record)
        db_kind = "PostgreSQL 17 (Supabase)" if getattr(self.store, "is_postgres", False) else "SQLite"
        db_target = getattr(self.store, "display_target", str(self.store.db_path))
        with self.audit_doc_path.open("a", encoding="utf-8") as afh:
            if needs_header:
                afh.write(
                    "# Amber Computer — Persistent Audit Log\n\n"
                    f"- **Primary Database ({db_kind}):** `{db_target}`\n"
                    f"- **Append-Only JSONL:** `{self.jsonl_path}`\n\n"
                    "| Log ID | Timestamp (UTC) | Day | Session / Job | Actor | Action Type | Status | Cost (INR) | Summary |\n"
                    "| ---: | --- | --- | --- | --- | --- | --- | ---: | --- |\n"
                )
            afh.write(line + "\n")
            afh.flush()
