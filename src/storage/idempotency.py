"""Code-enforced deterministic idempotency guard for side-effecting actions (PostgreSQL)."""
from __future__ import annotations

import hashlib
import json
from typing import Any, Callable, Optional

import psycopg

from src.schemas.common import utc_now_iso
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore


def make_idempotency_key(
    action_type: str,
    job_id: str,
    canonical_target: dict[str, Any] | str,
    scope: str = "default",
) -> str:
    """Build a deterministic, restart-safe idempotency key from canonical action semantics."""
    if isinstance(canonical_target, str):
        payload = {"target": canonical_target.strip().lower(), "scope": scope.strip().lower()}
    else:
        normalized = {
            str(k).strip().lower(): (v.strip().lower() if isinstance(v, str) else v)
            for k, v in sorted(canonical_target.items())
            if v is not None
        }
        normalized["_scope"] = scope.strip().lower()
        payload = normalized
    digest = hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode("utf-8")).hexdigest()[:16]
    return f"{action_type}:{job_id}:{digest}"


class IdempotencyGuard:
    """Checks PostgreSQL action_log IN CODE under an exclusive advisory transaction lock before any side effect runs."""

    def __init__(self, store: StateStore, logger: ActionLogger) -> None:
        self.store = store
        self.logger = logger

    def get_executed_receipt(self, idempotency_key: str) -> Optional[dict[str, Any]]:
        conn = self.store._connect()
        try:
            row = conn.execute(
                """
                SELECT log_id, response_json, approval_id, simulated_day, created_at
                FROM action_log
                WHERE idempotency_key = ? AND status = 'EXECUTED'
                LIMIT 1
                """,
                (idempotency_key,),
            ).fetchone()
            if not row:
                return None
            return {
                "log_id": row["log_id"],
                "approval_id": row["approval_id"],
                "simulated_day": row["simulated_day"],
                "created_at": row["created_at"],
                "response": json.loads(row["response_json"]) if row["response_json"] else {},
            }
        finally:
            conn.close()

    def execute_once(
        self,
        *,
        job_id: str,
        step_id: str,
        simulated_day: int,
        actor: str,
        action_type: str,
        idempotency_key: str,
        request: dict[str, Any],
        approval_id: Optional[str],
        effect_fn: Callable[[], dict[str, Any]],
    ) -> tuple[bool, dict[str, Any]]:
        """
        Atomically guard side-effect execution.

        Returns (was_executed, response_dict).
        If already EXECUTED earlier (even before a hard process crash/restart),
        logs SKIPPED_DUPLICATE and returns (False, cached_response) WITHOUT calling effect_fn.
        """
        existing = self.get_executed_receipt(idempotency_key)
        if existing is not None:
            self.logger.log(
                job_id=job_id,
                step_id=step_id,
                simulated_day=simulated_day,
                actor=actor,
                action_type=action_type,
                idempotency_key=idempotency_key,
                status="SKIPPED_DUPLICATE",
                request=request,
                response={
                    "skipped_reason": "Already executed under idempotency key",
                    "original_log_id": existing["log_id"],
                    "original_response": existing["response"],
                },
                approval_id=approval_id,
            )
            return False, existing["response"]

        # Acquire PostgreSQL advisory lock before triggering the external side effect
        now = utc_now_iso()
        with self.store.transaction(immediate=True) as conn:
            row = conn.execute(
                "SELECT log_id, response_json FROM action_log WHERE idempotency_key = ? AND status = 'EXECUTED'",
                (idempotency_key,),
            ).fetchone()
            if row is not None:
                cached = json.loads(row["response_json"]) if row["response_json"] else {}
                conn.execute(
                    """
                    INSERT INTO action_log (
                        job_id, step_id, simulated_day, actor, action_type,
                        idempotency_key, status, request_json, response_json,
                        approval_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'SKIPPED_DUPLICATE', ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        step_id,
                        simulated_day,
                        actor,
                        action_type,
                        idempotency_key,
                        json.dumps(request, default=str),
                        json.dumps({"original_log_id": row["log_id"], "original_response": cached}, default=str),
                        approval_id,
                        now,
                    ),
                )
                return False, cached

            # Execute real side effect while holding DB lock so concurrent calls cannot race
            result = effect_fn()
            try:
                cur = conn.execute(
                    """
                    INSERT INTO action_log (
                        job_id, step_id, simulated_day, actor, action_type,
                        idempotency_key, status, request_json, response_json,
                        approval_id, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, 'EXECUTED', ?, ?, ?, ?)
                    """,
                    (
                        job_id,
                        step_id,
                        simulated_day,
                        actor,
                        action_type,
                        idempotency_key,
                        json.dumps(request, default=str),
                        json.dumps(result, default=str),
                        approval_id,
                        now,
                    ),
                )
                log_id = int(cur.lastrowid)
            except psycopg.IntegrityError:
                return False, result

        # Mirror to append-only JSONL
        with self.logger._file_lock:
            with self.logger.jsonl_path.open("a", encoding="utf-8") as fh:
                fh.write(
                    json.dumps(
                        {
                            "log_id": log_id,
                            "job_id": job_id,
                            "step_id": step_id,
                            "simulated_day": simulated_day,
                            "actor": actor,
                            "action_type": action_type,
                            "idempotency_key": idempotency_key,
                            "status": "EXECUTED",
                            "request": request,
                            "response": result,
                            "approval_id": approval_id,
                            "created_at": now,
                        },
                        default=str,
                    )
                    + "\n"
                )
                fh.flush()

        return True, result
