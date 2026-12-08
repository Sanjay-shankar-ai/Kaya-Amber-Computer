"""Supabase PostgreSQL 17 source-of-truth state store for Amber Computer jobs."""
from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from src.schemas.common import LLMCallTelemetry, RunTelemetry, SourceCitation, utc_now_iso
from src.schemas.governance import ApprovalRequest, DisagreementRecord, VerificationRecord
from src.schemas.planning import PlanStep, TaskGraph
from src.storage.auth_store import AuthStoreMixin
from src.storage.pg_adapter import PostgresPoolAdapter, is_postgres_dsn
from src.storage.pg_workspace import register_pg_workspace
from src.storage.vendor_mail_store import VendorMailStoreMixin

class StateStore(AuthStoreMixin, VendorMailStoreMixin):
    """Thread-safe Supabase PostgreSQL 17 DAO serving as the durable source of truth."""

    def __init__(
        self,
        db_path: Path | str = "./data/postgres.remote",
        database_url: Optional[str] = None,
        data_dir: Optional[Path | str] = None,
        pg_schema: Optional[str] = None,
    ) -> None:
        raw_dsn = database_url if is_postgres_dsn(database_url) else (str(db_path) if is_postgres_dsn(db_path) else None)
        if not raw_dsn:
            from src.config import get_settings

            raw_dsn = get_settings().database_url
        if not is_postgres_dsn(raw_dsn):
            raise RuntimeError(
                "DATABASE_URL (Supabase PostgreSQL 17) is required; local SQLite persistence has been removed."
            )
        self.is_postgres: bool = True
        self.database_url: str = str(raw_dsn).strip()
        self.pg_schema: Optional[str] = pg_schema.strip() if pg_schema and pg_schema.strip() else None
        self.pg_adapter: PostgresPoolAdapter = PostgresPoolAdapter(self.database_url, schema_name=self.pg_schema)
        self.db_path = Path("./data/supabase_postgres.remote")
        self.display_target: str = (
            f"{self.pg_adapter.masked_dsn} [schema={self.pg_schema}]"
            if self.pg_schema
            else self.pg_adapter.masked_dsn
        )
        if data_dir is not None:
            register_pg_workspace(data_dir, self.pg_adapter)

    def _connect(self) -> Any:
        return self.pg_adapter.connect()

    @contextmanager
    def transaction(self, immediate: bool = False) -> Iterator[Any]:
        with self.pg_adapter.transaction(immediate=immediate) as pg_conn:
            yield pg_conn

    def close(self) -> None:
        self.pg_adapter.close()

    # ------------------------------------------------------------------
    # Jobs
    # ------------------------------------------------------------------
    def create_job(
        self,
        job_id: str,
        objective: str,
        as_of_date: str,
        confidence_threshold: float = 0.75,
        sim_day: int = 1,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO jobs (
                    job_id, thread_id, objective, status, current_sim_day,
                    as_of_date, confidence_threshold, plan_version, created_at, updated_at
                ) VALUES (?, ?, ?, 'RUNNING', ?, ?, ?, 0, ?, ?)
                """,
                (job_id, job_id, objective, sim_day, as_of_date, confidence_threshold, now, now),
            )
        return self.get_job(job_id)  # type: ignore[return-value]

    def get_job(self, job_id: str) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def list_jobs(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM jobs ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def update_job_status(self, job_id: str, status: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE jobs SET status = ?, updated_at = ? WHERE job_id = ?",
                (status, utc_now_iso(), job_id),
            )

    def update_job_sim_day(self, job_id: str, sim_day: int, as_of_date: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE jobs SET current_sim_day = ?, as_of_date = ?, updated_at = ? WHERE job_id = ?",
                (sim_day, as_of_date, utc_now_iso(), job_id),
            )

    def save_final_report(self, job_id: str, report_dict: dict[str, Any], status: str) -> None:
        with self.transaction() as conn:
            conn.execute(
                "UPDATE jobs SET final_report_json = ?, status = ?, updated_at = ? WHERE job_id = ?",
                (json.dumps(report_dict, default=str), status, utc_now_iso(), job_id),
            )

    # ------------------------------------------------------------------
    # Task Graph / Plans
    # ------------------------------------------------------------------
    def save_task_graph(self, job_id: str, graph: TaskGraph) -> int:
        now = utc_now_iso()
        with self.transaction(immediate=True) as conn:
            row = conn.execute("SELECT plan_version FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            next_ver = (row["plan_version"] if row else 0) + 1
            conn.execute(
                """
                INSERT INTO plan_headers (job_id, plan_version, goal_summary, replan_reason, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (job_id, next_ver, graph.goal_summary, graph.replan_reason, now),
            )
            if graph.steps:
                step_rows = [
                    (
                        job_id,
                        step.step_id,
                        next_ver,
                        step.title,
                        step.description,
                        step.step_kind,
                        step.target_name,
                        step.tool_name,
                        json.dumps(step.depends_on),
                        json.dumps(step.inputs, default=str),
                        step.status,
                        step.idempotency_key,
                        step.retry_count,
                        step.max_retries,
                        step.target_name if step.step_kind == "specialist" else None,
                        step.output_summary,
                        step.confidence,
                        now,
                        now,
                    )
                    for step in graph.steps
                ]
                conn.executemany(
                    """
                    INSERT INTO task_steps (
                        job_id, step_id, plan_version, title, description, step_kind,
                        target_name, tool_name, depends_on_json, inputs_json, status,
                        idempotency_key, retry_count, max_retries, assigned_specialist,
                        output_summary, confidence, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    step_rows,
                )
            conn.execute(
                "UPDATE jobs SET plan_version = ?, updated_at = ? WHERE job_id = ?",
                (next_ver, now, job_id),
            )
        return next_ver

    def get_latest_steps(self, job_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            job = conn.execute("SELECT plan_version FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not job or job["plan_version"] == 0:
                return []
            rows = conn.execute(
                """
                SELECT * FROM task_steps
                WHERE job_id = ? AND plan_version = ?
                ORDER BY created_at ASC, step_id ASC
                """,
                (job_id, job["plan_version"]),
            ).fetchall()
            return [self._deserialize_step(dict(r)) for r in rows]
        finally:
            conn.close()

    def get_step(self, job_id: str, step_id: str, plan_version: Optional[int] = None) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            if plan_version is None:
                job = conn.execute("SELECT plan_version FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
                if not job:
                    return None
                plan_version = job["plan_version"]
            row = conn.execute(
                "SELECT * FROM task_steps WHERE job_id = ? AND step_id = ? AND plan_version = ?",
                (job_id, step_id, plan_version),
            ).fetchone()
            return self._deserialize_step(dict(row)) if row else None
        finally:
            conn.close()

    def get_all_plan_versions(self, job_id: str) -> list[TaskGraph]:
        conn = self._connect()
        try:
            headers = conn.execute(
                "SELECT * FROM plan_headers WHERE job_id = ? ORDER BY plan_version ASC", (job_id,)
            ).fetchall()
            graphs: list[TaskGraph] = []
            for h in headers:
                srows = conn.execute(
                    "SELECT * FROM task_steps WHERE job_id = ? AND plan_version = ? ORDER BY created_at ASC, step_id ASC",
                    (job_id, h["plan_version"]),
                ).fetchall()
                steps: list[PlanStep] = []
                for r in srows:
                    d = self._deserialize_step(dict(r))
                    steps.append(
                        PlanStep(
                            step_id=d["step_id"],
                            title=d["title"],
                            description=d["description"],
                            step_kind=d["step_kind"],
                            target_name=d["target_name"],
                            tool_name=d["tool_name"],
                            depends_on=d["depends_on"],
                            inputs=d["inputs"],
                            status=d["status"],
                            idempotency_key=d["idempotency_key"],
                            retry_count=d["retry_count"],
                            max_retries=d["max_retries"],
                            confidence=d["confidence"],
                            output_summary=d["output_summary"],
                        )
                    )
                graphs.append(
                    TaskGraph(
                        plan_version=h["plan_version"],
                        goal_summary=h["goal_summary"],
                        replan_reason=h["replan_reason"],
                        steps=steps,
                    )
                )
            return graphs
        finally:
            conn.close()

    def update_step(
        self,
        job_id: str,
        step_id: str,
        plan_version: int,
        *,
        status: Optional[str] = None,
        idempotency_key: Optional[str] = None,
        retry_count: Optional[int] = None,
        output: Optional[Any] = None,
        output_summary: Optional[str] = None,
        verification: Optional[dict[str, Any]] = None,
        confidence: Optional[float] = None,
        inputs: Optional[dict[str, Any]] = None,
    ) -> None:
        sets: list[str] = ["updated_at = ?"]
        vals: list[Any] = [utc_now_iso()]
        if status is not None:
            sets.append("status = ?")
            vals.append(status)
        if idempotency_key is not None:
            sets.append("idempotency_key = ?")
            vals.append(idempotency_key)
        if retry_count is not None:
            sets.append("retry_count = ?")
            vals.append(retry_count)
        if output is not None:
            sets.append("output_json = ?")
            vals.append(json.dumps(output, default=str))
        if output_summary is not None:
            sets.append("output_summary = ?")
            vals.append(output_summary)
        if verification is not None:
            sets.append("verification_json = ?")
            vals.append(json.dumps(verification, default=str))
        if confidence is not None:
            sets.append("confidence = ?")
            vals.append(confidence)
        if inputs is not None:
            sets.append("inputs_json = ?")
            vals.append(json.dumps(inputs, default=str))

        vals.extend([job_id, step_id, plan_version])
        with self.transaction() as conn:
            conn.execute(
                f"UPDATE task_steps SET {', '.join(sets)} WHERE job_id = ? AND step_id = ? AND plan_version = ?",
                vals,
            )

    def _deserialize_step(self, row: dict[str, Any]) -> dict[str, Any]:
        row["depends_on"] = json.loads(row.pop("depends_on_json") or "[]")
        row["inputs"] = json.loads(row.pop("inputs_json") or "{}")
        row["output"] = json.loads(row["output_json"]) if row.get("output_json") else None
        row["verification"] = (
            json.loads(row["verification_json"]) if row.get("verification_json") else None
        )
        return row

    # ------------------------------------------------------------------
    # Approvals
    # ------------------------------------------------------------------
    def create_approval(self, req: ApprovalRequest) -> ApprovalRequest:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO approvals (
                    approval_id, job_id, step_id, reason, idempotency_key,
                    summary, proposed_action_json, sources_json, confidence,
                    status, human_note, created_at, decided_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(approval_id) DO UPDATE SET
                    job_id = excluded.job_id,
                    step_id = excluded.step_id,
                    reason = excluded.reason,
                    idempotency_key = excluded.idempotency_key,
                    summary = excluded.summary,
                    proposed_action_json = excluded.proposed_action_json,
                    sources_json = excluded.sources_json,
                    confidence = excluded.confidence,
                    status = excluded.status,
                    human_note = excluded.human_note,
                    created_at = excluded.created_at,
                    decided_at = excluded.decided_at
                """,
                (
                    req.approval_id,
                    req.job_id,
                    req.step_id,
                    req.reason,
                    req.idempotency_key,
                    req.summary,
                    json.dumps(req.proposed_action, default=str),
                    json.dumps([c.model_dump() for c in req.citations], default=str),
                    req.confidence,
                    req.status,
                    req.human_note,
                    req.created_at,
                    req.decided_at,
                ),
            )
        return req

    def get_approval(self, approval_id: str) -> Optional[ApprovalRequest]:
        conn = self._connect()
        try:
            row = conn.execute("SELECT * FROM approvals WHERE approval_id = ?", (approval_id,)).fetchone()
            return self._row_to_approval(row) if row else None
        finally:
            conn.close()

    def list_approvals(self, job_id: Optional[str] = None, status: Optional[str] = None) -> list[ApprovalRequest]:
        conn = self._connect()
        try:
            q = "SELECT * FROM approvals WHERE 1=1"
            params: list[Any] = []
            if job_id:
                q += " AND job_id = ?"
                params.append(job_id)
            if status:
                q += " AND status = ?"
                params.append(status)
            q += " ORDER BY created_at ASC"
            rows = conn.execute(q, params).fetchall()
            return [self._row_to_approval(r) for r in rows]
        finally:
            conn.close()

    def decide_approval(
        self,
        approval_id: str,
        status: str,
        human_note: str = "",
        override_payload: Optional[dict[str, Any]] = None,
    ) -> Optional[ApprovalRequest]:
        with self.transaction() as conn:
            conn.execute(
                """
                UPDATE approvals
                SET status = ?, human_note = ?, override_payload_json = ?, decided_at = ?
                WHERE approval_id = ?
                """,
                (
                    status,
                    human_note,
                    json.dumps(override_payload, default=str) if override_payload is not None else None,
                    utc_now_iso(),
                    approval_id,
                ),
            )
        return self.get_approval(approval_id)

    def get_approval_override(self, approval_id: str) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT override_payload_json FROM approvals WHERE approval_id = ?", (approval_id,)
            ).fetchone()
            if not row or not row["override_payload_json"]:
                return None
            return json.loads(row["override_payload_json"])
        finally:
            conn.close()

    def _row_to_approval(self, row: Any) -> ApprovalRequest:
        return ApprovalRequest(
            approval_id=row["approval_id"],
            job_id=row["job_id"],
            step_id=row["step_id"],
            reason=row["reason"],
            idempotency_key=row["idempotency_key"],
            summary=row["summary"],
            proposed_action=json.loads(row["proposed_action_json"] or "{}"),
            citations=[SourceCitation.model_validate(c) for c in json.loads(row["sources_json"] or "[]")],
            confidence=row["confidence"],
            status=row["status"],
            human_note=row["human_note"],
            created_at=row["created_at"],
            decided_at=row["decided_at"],
        )

    # ------------------------------------------------------------------
    # Citations
    # ------------------------------------------------------------------
    def save_citations(
        self, job_id: str, step_id: str, citations: list[SourceCitation], entity_id: Optional[str] = None
    ) -> None:
        if not citations:
            return
        now = utc_now_iso()
        rows = [
            (
                job_id,
                step_id,
                entity_id,
                c.source_type,
                c.document,
                c.locator,
                c.excerpt,
                1 if c.verified else 0,
                now,
            )
            for c in citations
        ]
        with self.transaction() as conn:
            conn.executemany(
                """
                INSERT INTO citations (
                    job_id, step_id, entity_id, source_type, document, locator, excerpt, verified, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )

    def get_citations(self, job_id: str) -> list[SourceCitation]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM citations WHERE job_id = ? ORDER BY citation_id ASC", (job_id,)
            ).fetchall()
            seen: set[tuple[str, str, str]] = set()
            result: list[SourceCitation] = []
            for r in rows:
                key = (r["document"], r["locator"], r["excerpt"][:80])
                if key in seen:
                    continue
                seen.add(key)
                result.append(
                    SourceCitation(
                        source_type=r["source_type"],
                        document=r["document"],
                        locator=r["locator"],
                        excerpt=r["excerpt"],
                        verified=bool(r["verified"]),
                    )
                )
            return result
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Disagreements
    # ------------------------------------------------------------------
    def save_disagreement(self, rec: DisagreementRecord) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO disagreements (
                    conflict_id, job_id, entity_id, specialist_a, claim_a, sources_a_json,
                    specialist_b, claim_b, sources_b_json, status, resolution_rationale,
                    approval_id, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(conflict_id) DO UPDATE SET
                    job_id = excluded.job_id,
                    entity_id = excluded.entity_id,
                    specialist_a = excluded.specialist_a,
                    claim_a = excluded.claim_a,
                    sources_a_json = excluded.sources_a_json,
                    specialist_b = excluded.specialist_b,
                    claim_b = excluded.claim_b,
                    sources_b_json = excluded.sources_b_json,
                    status = excluded.status,
                    resolution_rationale = excluded.resolution_rationale,
                    approval_id = excluded.approval_id,
                    created_at = excluded.created_at,
                    updated_at = excluded.updated_at
                """,
                (
                    rec.conflict_id,
                    rec.job_id,
                    rec.entity_id,
                    rec.specialist_a,
                    rec.claim_a,
                    json.dumps([c.model_dump() for c in rec.sources_a], default=str),
                    rec.specialist_b,
                    rec.claim_b,
                    json.dumps([c.model_dump() for c in rec.sources_b], default=str),
                    rec.status,
                    rec.resolution_rationale,
                    rec.approval_id,
                    rec.created_at,
                    rec.updated_at,
                ),
            )

    def update_disagreement(
        self,
        conflict_id: str,
        status: str,
        resolution_rationale: Optional[str] = None,
        approval_id: Optional[str] = None,
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                UPDATE disagreements
                SET status = ?, resolution_rationale = COALESCE(?, resolution_rationale),
                    approval_id = COALESCE(?, approval_id), updated_at = ?
                WHERE conflict_id = ?
                """,
                (status, resolution_rationale, approval_id, utc_now_iso(), conflict_id),
            )

    def get_disagreements(self, job_id: str) -> list[DisagreementRecord]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM disagreements WHERE job_id = ? ORDER BY created_at ASC", (job_id,)
            ).fetchall()
            out: list[DisagreementRecord] = []
            for r in rows:
                out.append(
                    DisagreementRecord(
                        conflict_id=r["conflict_id"],
                        job_id=r["job_id"],
                        entity_id=r["entity_id"],
                        specialist_a=r["specialist_a"],
                        claim_a=r["claim_a"],
                        sources_a=[
                            SourceCitation.model_validate(c)
                            for c in json.loads(r["sources_a_json"] or "[]")
                        ],
                        specialist_b=r["specialist_b"],
                        claim_b=r["claim_b"],
                        sources_b=[
                            SourceCitation.model_validate(c)
                            for c in json.loads(r["sources_b_json"] or "[]")
                        ],
                        status=r["status"],
                        resolution_rationale=r["resolution_rationale"],
                        approval_id=r["approval_id"],
                        created_at=r["created_at"],
                        updated_at=r["updated_at"],
                    )
                )
            return out
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Events (idempotent tracking)
    # ------------------------------------------------------------------
    def record_event_if_new(
        self,
        event_id: str,
        job_id: str,
        simulated_day: int,
        event_type: str,
        description: str,
        payload: dict[str, Any],
    ) -> bool:
        with self.transaction() as conn:
            cur = conn.execute(
                """
                INSERT INTO processed_events (
                    event_id, job_id, simulated_day, event_type, description,
                    payload_json, status, replan_triggered, processed_at
                ) VALUES (?, ?, ?, ?, ?, ?, 'RECEIVED', 0, ?)
                ON CONFLICT(event_id) DO NOTHING
                """,
                (
                    event_id,
                    job_id,
                    simulated_day,
                    event_type,
                    description,
                    json.dumps(payload, default=str),
                    utc_now_iso(),
                ),
            )
            return cur.rowcount > 0

    def mark_event_processed(self, event_id: str, replan_triggered: bool = False) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                UPDATE processed_events
                SET status = 'PROCESSED', replan_triggered = ?, processed_at = ?
                WHERE event_id = ?
                """,
                (1 if replan_triggered else 0, utc_now_iso(), event_id),
            )

    def get_events(self, job_id: str, status: Optional[str] = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            q = "SELECT * FROM processed_events WHERE job_id = ?"
            params: list[Any] = [job_id]
            if status:
                q += " AND status = ?"
                params.append(status)
            q += " ORDER BY simulated_day ASC, processed_at ASC, event_id ASC"
            rows = conn.execute(q, params).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["payload"] = json.loads(d.pop("payload_json") or "{}")
                out.append(d)
            return out
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Action Log queries
    # ------------------------------------------------------------------
    def get_action_logs(self, job_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM action_log WHERE job_id = ? ORDER BY log_id ASC", (job_id,)
            ).fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["request"] = json.loads(d.pop("request_json") or "{}")
                d["response"] = json.loads(d.pop("response_json")) if d.get("response_json") else None
                out.append(d)
            return out
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # LLM Telemetry
    # ------------------------------------------------------------------
    def record_llm_run(self, t: LLMCallTelemetry) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO llm_runs (
                    job_id, step_id, node_name, provider, model_name, tier,
                    prompt_tokens, completion_tokens, latency_ms, cost_usd,
                    cache_hit, degraded_from_model, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    t.job_id,
                    t.step_id,
                    t.node_name,
                    t.provider,
                    t.model_name,
                    t.tier,
                    t.prompt_tokens,
                    t.completion_tokens,
                    t.latency_ms,
                    t.cost_usd,
                    1 if t.cache_hit else 0,
                    t.degraded_from_model,
                    t.created_at,
                ),
            )

    def list_llm_runs(self, job_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM llm_runs WHERE job_id = ? ORDER BY run_id ASC", (job_id,)
            ).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_run_telemetry(self, job_id: str) -> RunTelemetry:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM llm_runs WHERE job_id = ?", (job_id,)).fetchall()
            models: set[str] = set()
            breakdown: dict[str, dict[str, Any]] = {}
            total_p = total_c = total_lat = cache_hits = degraded_calls = 0
            total_cost = 0.0
            for r in rows:
                m = r["model_name"]
                models.add(m)
                total_p += r["prompt_tokens"]
                total_c += r["completion_tokens"]
                total_lat += r["latency_ms"]
                total_cost += r["cost_usd"]
                if r["cache_hit"]:
                    cache_hits += 1
                if r["degraded_from_model"]:
                    degraded_calls += 1
                entry = breakdown.setdefault(
                    m,
                    {
                        "tier": r["tier"],
                        "calls": 0,
                        "cache_hits": 0,
                        "degraded_calls": 0,
                        "prompt_tokens": 0,
                        "completion_tokens": 0,
                        "latency_ms": 0,
                        "cost_usd": 0.0,
                    },
                )
                entry["calls"] += 1
                entry["cache_hits"] += 1 if r["cache_hit"] else 0
                entry["degraded_calls"] += 1 if r["degraded_from_model"] else 0
                entry["prompt_tokens"] += r["prompt_tokens"]
                entry["completion_tokens"] += r["completion_tokens"]
                entry["latency_ms"] += r["latency_ms"]
                entry["cost_usd"] = round(entry["cost_usd"] + r["cost_usd"], 6)
            return RunTelemetry(
                models_used=sorted(models),
                total_llm_calls=len(rows),
                cache_hits=cache_hits,
                degraded_calls=degraded_calls,
                total_prompt_tokens=total_p,
                total_completion_tokens=total_c,
                total_cost_usd=round(total_cost, 6),
                total_latency_ms=total_lat,
                breakdown_by_model=breakdown,
            )
        finally:
            conn.close()

    def get_cost_meter_summary(self, job_id: str, usd_inr_rate: float = 84.0) -> dict[str, Any]:
        """Return Cost Meter metrics (tokens, latency, USD & INR spend, cache hits, per-node breakdown)."""
        tel = self.get_run_telemetry(job_id)
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT node_name, step_id, model_name, tier, prompt_tokens, completion_tokens, latency_ms, cost_usd, cache_hit "
                "FROM llm_runs WHERE job_id = ? ORDER BY run_id ASC",
                (job_id,),
            ).fetchall()
            tool_rows = conn.execute(
                "SELECT COALESCE(SUM(latency_ms), 0) AS tool_lat_ms, COUNT(*) AS action_count "
                "FROM action_log WHERE job_id = ?",
                (job_id,),
            ).fetchone()
        finally:
            conn.close()

        by_node: dict[str, dict[str, Any]] = {}
        for r in rows:
            node = str(r["node_name"])
            b = by_node.setdefault(
                node,
                {"calls": 0, "tokens": 0, "latency_ms": 0, "cost_usd": 0.0, "cost_inr": 0.0},
            )
            b["calls"] += 1
            b["tokens"] += int(r["prompt_tokens"]) + int(r["completion_tokens"])
            b["latency_ms"] += int(r["latency_ms"])
            b["cost_usd"] = round(b["cost_usd"] + float(r["cost_usd"]), 6)
            b["cost_inr"] = round(b["cost_usd"] * float(usd_inr_rate), 4)

        total_cost_inr = round(tel.total_cost_usd * float(usd_inr_rate), 4)
        return {
            "job_id": job_id,
            "models_used": tel.models_used,
            "total_llm_calls": tel.total_llm_calls,
            "cache_hits": tel.cache_hits,
            "degraded_calls": tel.degraded_calls,
            "prompt_tokens": tel.total_prompt_tokens,
            "completion_tokens": tel.total_completion_tokens,
            "total_tokens": tel.total_prompt_tokens + tel.total_completion_tokens,
            "llm_latency_ms": tel.total_latency_ms,
            "tool_latency_ms": int((tool_rows or {}).get("tool_lat_ms") or 0),
            "action_count": int((tool_rows or {}).get("action_count") or 0),
            "total_cost_usd": tel.total_cost_usd,
            "total_cost_inr": total_cost_inr,
            "breakdown_by_model": tel.breakdown_by_model,
            "breakdown_by_node": by_node,
        }

    # ------------------------------------------------------------------
    # Long-term memory: vendor_notes
    # ------------------------------------------------------------------
    def upsert_vendor_note(
        self,
        vendor_id: str,
        vendor_name: str,
        note: str,
        sim_day: int,
        avg_reply_days: Optional[float] = None,
        reliability_score: Optional[float] = None,
    ) -> None:
        with self.transaction() as conn:
            row = conn.execute("SELECT * FROM vendor_notes WHERE vendor_id = ?", (vendor_id,)).fetchone()
            notes = json.loads(row["notes_json"]) if row else []
            notes.append({"day": sim_day, "note": note})
            notes = notes[-10:]
            conn.execute(
                """
                INSERT INTO vendor_notes (
                    vendor_id, vendor_name, avg_reply_days, reliability_score, notes_json, last_updated_day
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(vendor_id) DO UPDATE SET
                    vendor_name = excluded.vendor_name,
                    avg_reply_days = excluded.avg_reply_days,
                    reliability_score = excluded.reliability_score,
                    notes_json = excluded.notes_json,
                    last_updated_day = excluded.last_updated_day
                """,
                (
                    vendor_id,
                    vendor_name,
                    avg_reply_days if avg_reply_days is not None else (row["avg_reply_days"] if row else None),
                    reliability_score
                    if reliability_score is not None
                    else (row["reliability_score"] if row else None),
                    json.dumps(notes),
                    sim_day,
                ),
            )

    def get_vendor_notes(self) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute("SELECT * FROM vendor_notes ORDER BY vendor_id ASC").fetchall()
            out = []
            for r in rows:
                d = dict(r)
                d["notes"] = json.loads(d.pop("notes_json") or "[]")
                out.append(d)
            return out
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Compact State Digest (fed to LLM instead of raw chat history)
    # ------------------------------------------------------------------
    def build_state_digest(self, job_id: str) -> str:
        conn = self._connect()
        try:
            job_row = conn.execute("SELECT * FROM jobs WHERE job_id = ?", (job_id,)).fetchone()
            if not job_row:
                return f"Job {job_id} not found."
            job = dict(job_row)
            plan_ver = int(job["plan_version"])
            steps = (
                [
                    self._deserialize_step(dict(r))
                    for r in conn.execute(
                        "SELECT * FROM task_steps WHERE job_id = ? AND plan_version = ? ORDER BY created_at ASC, step_id ASC",
                        (job_id, plan_ver),
                    ).fetchall()
                ]
                if plan_ver > 0
                else []
            )
            approvals = conn.execute(
                "SELECT approval_id, step_id, reason, status, summary, human_note FROM approvals WHERE job_id = ? ORDER BY created_at ASC",
                (job_id,),
            ).fetchall()
            conflicts = conn.execute(
                "SELECT conflict_id, entity_id, specialist_a, specialist_b, status, resolution_rationale FROM disagreements WHERE job_id = ? ORDER BY created_at ASC",
                (job_id,),
            ).fetchall()
            events = conn.execute(
                "SELECT status, simulated_day, event_type, description FROM processed_events WHERE job_id = ? ORDER BY simulated_day ASC, processed_at ASC, event_id ASC",
                (job_id,),
            ).fetchall()
            executed = conn.execute(
                "SELECT simulated_day, action_type, idempotency_key, step_id FROM action_log WHERE job_id = ? AND status = 'EXECUTED' AND idempotency_key IS NOT NULL ORDER BY log_id ASC",
                (job_id,),
            ).fetchall()
            vnotes_rows = conn.execute("SELECT vendor_id, vendor_name, avg_reply_days, notes_json FROM vendor_notes ORDER BY vendor_id ASC").fetchall()
        finally:
            conn.close()

        lines = [
            f"JOB: {job['job_id']} | Status: {job['status']} | Sim Day: {job['current_sim_day']} ({job['as_of_date']})",
            f"OBJECTIVE: {job['objective']}",
            f"PLAN VERSION: {job['plan_version']} | CONFIDENCE THRESHOLD: {job['confidence_threshold']}",
        ]
        if steps:
            lines.append("\nSTEPS:")
            for s in steps:
                summary = f" -> {s['output_summary']}" if s.get("output_summary") else ""
                conf = f" (conf={s['confidence']:.2f})" if s.get("confidence") is not None else ""
                lines.append(
                    f"  - [{s['status']}] {s['step_id']} ({s['step_kind']}:{s['target_name']}): {s['title']}{conf}{summary}"
                )
        if executed:
            lines.append("\nALREADY EXECUTED SIDE-EFFECTS (DO NOT REPEAT):")
            for a in executed:
                lines.append(
                    f"  - Day {a['simulated_day']} | {a['action_type']} | key={a['idempotency_key']} | step={a['step_id']}"
                )
        if approvals:
            lines.append("\nHUMAN APPROVALS / HANDOFFS:")
            for ap in approvals:
                note = f" | note={ap['human_note']}" if ap.get("human_note") else ""
                lines.append(
                    f"  - [{ap['status']}] {ap['approval_id']} (step={ap['step_id']}, reason={ap['reason']}): {ap['summary']}{note}"
                )
        if conflicts:
            lines.append("\nSPECIALIST DISAGREEMENTS:")
            for c in conflicts:
                lines.append(
                    f"  - [{c['status']}] {c['conflict_id']} ({c['entity_id']}): {c['specialist_a']} vs {c['specialist_b']} -> {c.get('resolution_rationale') or 'unresolved'}"
                )
        if events:
            lines.append("\nSIMULATED-DAY EVENTS:")
            for e in events[-8:]:
                lines.append(
                    f"  - [{e['status']}] Day {e['simulated_day']} ({e['event_type']}): {e['description']}"
                )
        if vnotes_rows:
            lines.append("\nVENDOR MEMORY NOTES:")
            for vn in vnotes_rows[:6]:
                notes_arr = json.loads(vn.get("notes_json") or "[]")
                last_note = notes_arr[-1]["note"] if notes_arr else ""
                lines.append(
                    f"  - {vn['vendor_id']} ({vn['vendor_name']}): avg_reply={vn['avg_reply_days']}d | {last_note}"
                )
        return "\n".join(lines)

    # ------------------------------------------------------------------
    # Persistent Chat Conversations & Messages
    # ------------------------------------------------------------------
    def create_conversation(
        self,
        conversation_id: str,
        *,
        session_id: str = "CHAT-ALPHA-MAIN",
        title: str = "New conversation",
        user_id: Optional[str] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        uid = (user_id or "guest").strip() or "guest"
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO conversations (conversation_id, session_id, user_id, title, created_at, updated_at, deleted)
                VALUES (?, ?, ?, ?, ?, ?, 0)
                """,
                (conversation_id, session_id, uid, title.strip() or "New conversation", now, now),
            )
        return self.get_conversation(conversation_id)  # type: ignore[return-value]

    def get_conversation(
        self,
        conversation_id: str,
        *,
        user_id: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            q = "SELECT * FROM conversations WHERE conversation_id = ? AND deleted = 0"
            params: list[Any] = [conversation_id]
            if user_id is not None:
                uid = user_id.strip() or "guest"
                if uid == "guest":
                    q += " AND COALESCE(user_id, 'guest') = 'guest'"
                else:
                    q += " AND user_id = ?"
                    params.append(uid)
            row = conn.execute(q, params).fetchone()
            return dict(row) if row else None
        finally:
            conn.close()

    def list_conversations(
        self,
        session_id: Optional[str] = None,
        *,
        user_id: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            q = (
                "SELECT c.*, "
                "(SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.conversation_id) AS message_count "
                "FROM conversations c WHERE c.deleted = 0"
            )
            params: list[Any] = []
            if session_id:
                q += " AND c.session_id = ?"
                params.append(session_id)
            if user_id is not None:
                uid = user_id.strip() or "guest"
                if uid == "guest":
                    q += " AND COALESCE(c.user_id, 'guest') = 'guest'"
                else:
                    q += " AND c.user_id = ?"
                    params.append(uid)
            q += " ORDER BY c.updated_at DESC"
            rows = conn.execute(q, params).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def rename_conversation(
        self,
        conversation_id: str,
        title: str,
        *,
        user_id: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        clean = title.strip()[:120] or "Untitled conversation"
        with self.transaction() as conn:
            q = "UPDATE conversations SET title = ?, updated_at = ? WHERE conversation_id = ? AND deleted = 0"
            params: list[Any] = [clean, utc_now_iso(), conversation_id]
            if user_id is not None:
                uid = user_id.strip() or "guest"
                if uid == "guest":
                    q += " AND COALESCE(user_id, 'guest') = 'guest'"
                else:
                    q += " AND user_id = ?"
                    params.append(uid)
            conn.execute(q, params)
        return self.get_conversation(conversation_id, user_id=user_id)

    def delete_conversation(
        self,
        conversation_id: str,
        *,
        user_id: Optional[str] = None,
    ) -> bool:
        with self.transaction() as conn:
            q = "UPDATE conversations SET deleted = 1, updated_at = ? WHERE conversation_id = ? AND deleted = 0"
            params: list[Any] = [utc_now_iso(), conversation_id]
            if user_id is not None:
                uid = user_id.strip() or "guest"
                if uid == "guest":
                    q += " AND COALESCE(user_id, 'guest') = 'guest'"
                else:
                    q += " AND user_id = ?"
                    params.append(uid)
            cur = conn.execute(q, params)
            return cur.rowcount > 0

    def get_conversation_memory(
        self,
        conversation_id: str,
        *,
        user_id: Optional[str] = None,
    ) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            q = "SELECT * FROM conversation_memory WHERE conversation_id = ?"
            params: list[Any] = [conversation_id]
            if user_id is not None:
                uid = user_id.strip() or "guest"
                if uid == "guest":
                    q += " AND COALESCE(user_id, 'guest') = 'guest'"
                else:
                    q += " AND user_id = ?"
                    params.append(uid)
            row = conn.execute(q, params).fetchone()
            if not row:
                return None
            return json.loads(row["state_json"])
        finally:
            conn.close()

    def upsert_conversation_memory(
        self,
        conversation_id: str,
        *,
        user_id: str,
        session_id: str,
        state: dict[str, Any],
    ) -> dict[str, Any]:
        now = utc_now_iso()
        uid = (user_id or "guest").strip() or "guest"
        payload_str = json.dumps(state, default=str)
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO conversation_memory (conversation_id, user_id, session_id, state_json, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET
                    user_id = excluded.user_id,
                    session_id = excluded.session_id,
                    state_json = excluded.state_json,
                    updated_at = excluded.updated_at
                """,
                (conversation_id, uid, session_id, payload_str, now),
            )
        return state

    def append_message(
        self,
        message_id: str,
        conversation_id: str,
        *,
        role: str,
        content: str,
        payload: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        with self.transaction() as conn:
            last_row = conn.execute(
                "SELECT created_at FROM messages WHERE conversation_id = ? ORDER BY created_at DESC LIMIT 1",
                (conversation_id,),
            ).fetchone()
            base_dt = datetime.now(timezone.utc)
            if last_row and last_row["created_at"]:
                try:
                    prev_dt = datetime.fromisoformat(str(last_row["created_at"]).replace("Z", "+00:00"))
                    if base_dt <= prev_dt:
                        base_dt = prev_dt + timedelta(microseconds=1)
                except ValueError:
                    pass
            now = base_dt.isoformat()
            conn.execute(
                """
                INSERT INTO messages (message_id, conversation_id, role, content, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    conversation_id,
                    role,
                    content,
                    json.dumps(payload, default=str) if payload is not None else None,
                    now,
                ),
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (now, conversation_id),
            )
        return {
            "message_id": message_id,
            "conversation_id": conversation_id,
            "role": role,
            "content": content,
            "payload": payload,
            "created_at": now,
        }

    def append_messages_batch(
        self,
        conversation_id: str,
        messages: list[tuple[str, str, str, Optional[dict[str, Any]]]],
    ) -> None:
        if not messages:
            return
        base_dt = datetime.now(timezone.utc)
        rows = [
            (
                mid,
                conversation_id,
                role,
                content,
                json.dumps(payload, default=str) if payload is not None else None,
                (base_dt + timedelta(microseconds=idx)).isoformat(),
            )
            for idx, (mid, role, content, payload) in enumerate(messages)
        ]
        last_ts = rows[-1][5]
        with self.transaction() as conn:
            last_row = conn.execute(
                "SELECT created_at FROM messages WHERE conversation_id = ? ORDER BY created_at DESC LIMIT 1",
                (conversation_id,),
            ).fetchone()
            if last_row and last_row["created_at"]:
                try:
                    prev_dt = datetime.fromisoformat(str(last_row["created_at"]).replace("Z", "+00:00"))
                    if base_dt <= prev_dt:
                        base_dt = prev_dt + timedelta(microseconds=1)
                        rows = [
                            (
                                mid,
                                conversation_id,
                                role,
                                content,
                                json.dumps(payload, default=str) if payload is not None else None,
                                (base_dt + timedelta(microseconds=idx)).isoformat(),
                            )
                            for idx, (mid, role, content, payload) in enumerate(messages)
                        ]
                        last_ts = rows[-1][5]
                except ValueError:
                    pass
            conn.executemany(
                """
                INSERT INTO messages (message_id, conversation_id, role, content, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
            conn.execute(
                "UPDATE conversations SET updated_at = ? WHERE conversation_id = ?",
                (last_ts, conversation_id),
            )

    def list_messages(self, conversation_id: str) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            rows = conn.execute(
                "SELECT * FROM messages WHERE conversation_id = ? "
                "ORDER BY created_at ASC, CASE role WHEN 'user' THEN 0 WHEN 'assistant' THEN 1 ELSE 2 END, ctid ASC",
                (conversation_id,),
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["payload"] = json.loads(d.pop("payload_json")) if d.get("payload_json") else None
                out.append(d)
            return out
        finally:
            conn.close()

    def get_conversation_bundle(
        self,
        conversation_id: str,
        *,
        user_id: Optional[str] = None,
        include_memory: bool = True,
    ) -> tuple[Optional[dict[str, Any]], bool]:
        """Fetch conversation, ordered messages, and optional memory in a single SQL round-trip.

        Returns ``(bundle_dict_or_none, exists_for_other_user)``.
        """
        conn = self._connect()
        try:
            row = conn.execute(
                """
                SELECT
                    c.conversation_id, c.session_id, c.user_id, c.title,
                    c.created_at, c.updated_at, c.deleted,
                    COALESCE(
                        (
                            SELECT json_agg(
                                json_build_object(
                                    'message_id', m.message_id,
                                    'conversation_id', m.conversation_id,
                                    'role', m.role,
                                    'content', m.content,
                                    'payload_json', m.payload_json,
                                    'created_at', m.created_at
                                )
                                ORDER BY m.created_at ASC,
                                         CASE m.role WHEN 'user' THEN 0 WHEN 'assistant' THEN 1 ELSE 2 END,
                                         m.ctid ASC
                            )
                            FROM messages m
                            WHERE m.conversation_id = c.conversation_id
                        ),
                        '[]'::json
                    ) AS messages_agg,
                    CASE WHEN ? THEN (
                        SELECT cm.state_json
                        FROM conversation_memory cm
                        WHERE cm.conversation_id = c.conversation_id
                    ) ELSE NULL END AS memory_json
                FROM conversations c
                WHERE c.conversation_id = ? AND c.deleted = 0
                """,
                (bool(include_memory), conversation_id),
            ).fetchone()
            if not row:
                return None, False
            d = dict(row)
            owner = (str(d.get("user_id") or "guest").strip() or "guest")
            if user_id is not None:
                uid = user_id.strip() or "guest"
                if owner != uid:
                    return None, True
            raw_msgs = d.pop("messages_agg", None) or []
            if isinstance(raw_msgs, str):
                raw_msgs = json.loads(raw_msgs)
            msgs: list[dict[str, Any]] = []
            for m in raw_msgs:
                md = dict(m)
                pj = md.pop("payload_json", None)
                md["payload"] = json.loads(pj) if pj else None
                msgs.append(md)
            mem_raw = d.pop("memory_json", None)
            mem = json.loads(mem_raw) if (include_memory and mem_raw) else None
            d["message_count"] = len(msgs)
            return {"conversation": d, "messages": msgs, "memory": mem, "recovery_notice": None}, False
        finally:
            conn.close()

    def get_conversations_batch(
        self,
        conversation_ids: list[str],
        *,
        user_id: Optional[str] = None,
        include_memory: bool = False,
    ) -> dict[str, dict[str, Any]]:
        """Batch-fetch up to 10 conversations and their ordered messages in a single SQL query."""
        clean_ids: list[str] = []
        seen: set[str] = set()
        for cid in conversation_ids:
            s = str(cid or "").strip()
            if s and s not in seen:
                seen.add(s)
                clean_ids.append(s)
            if len(clean_ids) >= 10:
                break
        if not clean_ids:
            return {}
        uid = (user_id.strip() or "guest") if user_id is not None else None
        placeholders = ", ".join("?" for _ in clean_ids)
        params: list[Any] = [bool(include_memory), *clean_ids]
        owner_clause = ""
        if uid is not None:
            if uid == "guest":
                owner_clause = " AND COALESCE(c.user_id, 'guest') = 'guest'"
            else:
                owner_clause = " AND c.user_id = ?"
                params.append(uid)
        conn = self._connect()
        try:
            rows = conn.execute(
                f"""
                SELECT
                    c.conversation_id, c.session_id, c.user_id, c.title,
                    c.created_at, c.updated_at, c.deleted,
                    COALESCE(
                        (
                            SELECT json_agg(
                                json_build_object(
                                    'message_id', m.message_id,
                                    'conversation_id', m.conversation_id,
                                    'role', m.role,
                                    'content', m.content,
                                    'payload_json', m.payload_json,
                                    'created_at', m.created_at
                                )
                                ORDER BY m.created_at ASC,
                                         CASE m.role WHEN 'user' THEN 0 WHEN 'assistant' THEN 1 ELSE 2 END,
                                         m.ctid ASC
                            )
                            FROM messages m
                            WHERE m.conversation_id = c.conversation_id
                        ),
                        '[]'::json
                    ) AS messages_agg,
                    CASE WHEN ? THEN (
                        SELECT cm.state_json
                        FROM conversation_memory cm
                        WHERE cm.conversation_id = c.conversation_id
                    ) ELSE NULL END AS memory_json
                FROM conversations c
                WHERE c.conversation_id IN ({placeholders}) AND c.deleted = 0{owner_clause}
                """,
                params,
            ).fetchall()
            out: dict[str, dict[str, Any]] = {}
            for row in rows:
                d = dict(row)
                raw_msgs = d.pop("messages_agg", None) or []
                if isinstance(raw_msgs, str):
                    raw_msgs = json.loads(raw_msgs)
                msgs: list[dict[str, Any]] = []
                for m in raw_msgs:
                    md = dict(m)
                    pj = md.pop("payload_json", None)
                    md["payload"] = json.loads(pj) if pj else None
                    msgs.append(md)
                mem_raw = d.pop("memory_json", None)
                mem = json.loads(mem_raw) if (include_memory and mem_raw) else None
                d["message_count"] = len(msgs)
                cid_out = str(d["conversation_id"])
                out[cid_out] = {
                    "conversation": d,
                    "messages": msgs,
                    "memory": mem,
                    "recovery_notice": None,
                }
            return out
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Waiting for Vendor Replies & Replanning State
    # ------------------------------------------------------------------
    def create_waiting_reply(
        self,
        *,
        wait_id: str,
        job_id: str,
        approval_id: str,
        material_id: str,
        material_name: str,
        vendor_id: str,
        vendor_name: str,
        to_email: str,
        po_number: str,
        idempotency_key: str,
        sent_sim_day: int,
        sent_date: str,
        reply_by_date: str,
        dependent_step_ids: Optional[list[str]] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO waiting_vendor_replies (
                    wait_id, job_id, approval_id, material_id, material_name,
                    vendor_id, vendor_name, to_email, po_number, idempotency_key,
                    sent_sim_day, sent_date, reply_by_date, status,
                    dependent_step_ids_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'WAITING', ?, ?, ?)
                ON CONFLICT DO NOTHING
                """,
                (
                    wait_id,
                    job_id,
                    approval_id,
                    material_id,
                    material_name,
                    vendor_id,
                    vendor_name,
                    to_email,
                    po_number,
                    idempotency_key,
                    sent_sim_day,
                    sent_date,
                    reply_by_date,
                    json.dumps(dependent_step_ids or []),
                    now,
                    now,
                ),
            )
        return self.get_waiting_reply_by_idem(idempotency_key)  # type: ignore[return-value]

    def get_waiting_reply_by_idem(self, idempotency_key: str) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM waiting_vendor_replies WHERE idempotency_key = ?", (idempotency_key,)
            ).fetchone()
            return self._deserialize_wait(dict(row)) if row else None
        finally:
            conn.close()

    def list_waiting_replies(
        self, job_id: Optional[str] = None, status: Optional[str] = None
    ) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            q = "SELECT * FROM waiting_vendor_replies WHERE 1=1"
            params: list[Any] = []
            if job_id:
                q += " AND job_id = ?"
                params.append(job_id)
            if status:
                q += " AND status = ?"
                params.append(status)
            q += " ORDER BY created_at ASC"
            rows = conn.execute(q, params).fetchall()
            return [self._deserialize_wait(dict(r)) for r in rows]
        finally:
            conn.close()

    def update_waiting_reply(
        self,
        wait_id: str,
        *,
        status: str,
        reply_outcome: Optional[str] = None,
        vendor_reply: Optional[dict[str, Any]] = None,
        updated_range: Optional[dict[str, Any]] = None,
        replan_summary: Optional[str] = None,
    ) -> None:
        with self.transaction() as conn:
            conn.execute(
                """
                UPDATE waiting_vendor_replies
                SET status = ?,
                    reply_outcome = COALESCE(?, reply_outcome),
                    vendor_reply_json = COALESCE(?, vendor_reply_json),
                    updated_range_json = COALESCE(?, updated_range_json),
                    replan_summary = COALESCE(?, replan_summary),
                    updated_at = ?
                WHERE wait_id = ?
                """,
                (
                    status,
                    reply_outcome,
                    json.dumps(vendor_reply, default=str) if vendor_reply is not None else None,
                    json.dumps(updated_range, default=str) if updated_range is not None else None,
                    replan_summary,
                    utc_now_iso(),
                    wait_id,
                ),
            )

    def _deserialize_wait(self, row: dict[str, Any]) -> dict[str, Any]:
        row["dependent_step_ids"] = json.loads(row.pop("dependent_step_ids_json") or "[]")
        row["vendor_reply"] = json.loads(row.pop("vendor_reply_json")) if row.get("vendor_reply_json") else None
        row["updated_range"] = json.loads(row.pop("updated_range_json")) if row.get("updated_range_json") else None
        return row

    # ------------------------------------------------------------------
    # Persistent Uploaded Document Memory & Vendor Contact Memory
    # ------------------------------------------------------------------
    def save_uploaded_document(
        self,
        *,
        doc_id: str,
        session_id: str,
        filename: str,
        file_type: str,
        file_size_bytes: int,
        page_count: int,
        summary: str,
        raw_text: str,
        structured_facts: list[str],
        vendor_contacts: list[dict[str, Any]],
    ) -> dict[str, Any]:
        now = utc_now_iso()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO uploaded_documents (
                    doc_id, session_id, filename, file_type, file_size_bytes,
                    page_count, summary, raw_text, structured_facts_json,
                    vendor_contacts_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(doc_id) DO UPDATE SET
                    session_id = excluded.session_id,
                    filename = excluded.filename,
                    file_type = excluded.file_type,
                    file_size_bytes = excluded.file_size_bytes,
                    page_count = excluded.page_count,
                    summary = excluded.summary,
                    raw_text = excluded.raw_text,
                    structured_facts_json = excluded.structured_facts_json,
                    vendor_contacts_json = excluded.vendor_contacts_json,
                    created_at = excluded.created_at
                """,
                (
                    doc_id,
                    session_id,
                    filename,
                    file_type,
                    int(file_size_bytes),
                    int(page_count),
                    summary,
                    raw_text,
                    json.dumps(structured_facts, ensure_ascii=False),
                    json.dumps(vendor_contacts, ensure_ascii=False),
                    now,
                ),
            )
        return self.get_uploaded_document(doc_id)  # type: ignore[return-value]

    def get_uploaded_document(self, doc_id: str) -> Optional[dict[str, Any]]:
        conn = self._connect()
        try:
            row = conn.execute(
                "SELECT * FROM uploaded_documents WHERE doc_id = ?", (doc_id,)
            ).fetchone()
            if not row:
                return None
            d = dict(row)
            d["structured_facts"] = json.loads(d.pop("structured_facts_json") or "[]")
            d["vendor_contacts"] = json.loads(d.pop("vendor_contacts_json") or "[]")
            return d
        finally:
            conn.close()

    def list_uploaded_documents(
        self, session_id: Optional[str] = None, *, include_text: bool = False
    ) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            q = "SELECT * FROM uploaded_documents"
            params: list[Any] = []
            if session_id:
                q += " WHERE session_id = ?"
                params.append(session_id)
            q += " ORDER BY created_at DESC"
            rows = conn.execute(q, params).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                d = dict(r)
                d["structured_facts"] = json.loads(d.pop("structured_facts_json") or "[]")
                d["vendor_contacts"] = json.loads(d.pop("vendor_contacts_json") or "[]")
                if not include_text:
                    d.pop("raw_text", None)
                out.append(d)
            return out
        finally:
            conn.close()

    def delete_uploaded_document(self, doc_id: str) -> bool:
        with self.transaction() as conn:
            conn.execute(
                "DELETE FROM vendor_contacts_memory WHERE source_doc_id = ?", (doc_id,)
            )
            cur = conn.execute(
                "DELETE FROM uploaded_documents WHERE doc_id = ?", (doc_id,)
            )
            return cur.rowcount > 0

    def upsert_vendor_contact_memory(
        self,
        *,
        contact_id: str,
        session_id: str,
        vendor_name: str,
        vendor_id: Optional[str] = None,
        contact_person: Optional[str] = None,
        email: Optional[str] = None,
        phone: Optional[str] = None,
        role_or_trade: Optional[str] = None,
        offered_product: Optional[str] = None,
        quoted_price_inr: Optional[int] = None,
        lead_time_days: Optional[int] = None,
        notes: Optional[str] = None,
        source_doc_id: Optional[str] = None,
        source_doc_name: str = "Uploaded document",
    ) -> dict[str, Any]:
        now = utc_now_iso()
        clean_name = vendor_name.strip()
        clean_email = (email or "").strip() or None
        clean_phone = (phone or "").strip() or None
        clean_prod = (offered_product or "").strip() or None
        clean_price = int(quoted_price_inr) if quoted_price_inr is not None else None
        clean_lead = int(lead_time_days) if lead_time_days is not None else None
        with self.transaction() as conn:
            # Merge with an existing memory entry if vendor name matches case-insensitively
            existing = conn.execute(
                "SELECT * FROM vendor_contacts_memory WHERE session_id = ? AND lower(vendor_name) = lower(?)",
                (session_id, clean_name),
            ).fetchone()
            if existing:
                cid = str(existing["contact_id"])
                conn.execute(
                    """
                    UPDATE vendor_contacts_memory
                    SET vendor_id = COALESCE(?, vendor_id),
                        contact_person = COALESCE(?, contact_person),
                        email = COALESCE(?, email),
                        phone = COALESCE(?, phone),
                        role_or_trade = COALESCE(?, role_or_trade),
                        offered_product = COALESCE(?, offered_product),
                        quoted_price_inr = COALESCE(?, quoted_price_inr),
                        lead_time_days = COALESCE(?, lead_time_days),
                        notes = COALESCE(?, notes),
                        source_doc_id = COALESCE(?, source_doc_id),
                        source_doc_name = ?,
                        updated_at = ?
                    WHERE contact_id = ?
                    """,
                    (
                        vendor_id,
                        (contact_person or "").strip() or None,
                        clean_email,
                        clean_phone,
                        (role_or_trade or "").strip() or None,
                        clean_prod,
                        clean_price,
                        clean_lead,
                        (notes or "").strip() or None,
                        source_doc_id,
                        source_doc_name,
                        now,
                        cid,
                    ),
                )
            else:
                cid = contact_id
                conn.execute(
                    """
                    INSERT INTO vendor_contacts_memory (
                        contact_id, session_id, vendor_name, vendor_id, contact_person,
                        email, phone, role_or_trade, offered_product, quoted_price_inr,
                        lead_time_days, notes, source_doc_id,
                        source_doc_name, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        cid,
                        session_id,
                        clean_name,
                        vendor_id,
                        (contact_person or "").strip() or None,
                        clean_email,
                        clean_phone,
                        (role_or_trade or "").strip() or None,
                        clean_prod,
                        clean_price,
                        clean_lead,
                        (notes or "").strip() or None,
                        source_doc_id,
                        source_doc_name,
                        now,
                        now,
                    ),
                )
        row = self.list_vendor_contacts_memory(session_id)
        for item in row:
            if item["vendor_name"].lower() == clean_name.lower():
                return item
        return row[0] if row else {}

    def list_vendor_contacts_memory(self, session_id: Optional[str] = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            q = "SELECT * FROM vendor_contacts_memory"
            params: list[Any] = []
            if session_id:
                q += " WHERE session_id = ?"
                params.append(session_id)
            q += " ORDER BY updated_at DESC"
            return [dict(r) for r in conn.execute(q, params).fetchall()]
        finally:
            conn.close()

    # ------------------------------------------------------------------
    # Vendor Budget Tracker & Increase Return Reminders
    # ------------------------------------------------------------------
    def upsert_vendor_budget_alert(
        self,
        *,
        alert_id: str,
        session_id: str,
        vendor_name: str,
        vendor_id: Optional[str] = None,
        product_or_scope: str = "Equipment / Package",
        sent_budget_inr: Optional[int] = None,
        revised_budget_inr: Optional[int] = None,
        increase_inr: Optional[int] = None,
        increase_pct: Optional[float] = None,
        reason: Optional[str] = None,
        source_channel: str = "upload",
        source_ref: Optional[str] = None,
        status: Optional[str] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        clean_vendor = vendor_name.strip()
        clean_scope = (product_or_scope or "Equipment / Package").strip()
        with self.transaction() as conn:
            existing = conn.execute(
                """
                SELECT * FROM vendor_budget_alerts
                WHERE session_id = ? AND lower(vendor_name) = lower(?)
                ORDER BY updated_at DESC LIMIT 1
                """,
                (session_id, clean_vendor),
            ).fetchone()

            if existing:
                eid = str(existing["alert_id"])
                merged_sent = sent_budget_inr if sent_budget_inr is not None else existing["sent_budget_inr"]
                merged_rev = revised_budget_inr if revised_budget_inr is not None else existing["revised_budget_inr"]
                merged_inc = increase_inr
                if merged_inc is None and merged_sent is not None and merged_rev is not None:
                    merged_inc = int(merged_rev) - int(merged_sent)
                merged_pct = increase_pct
                if merged_pct is None and merged_inc is not None and merged_sent and int(merged_sent) > 0:
                    merged_pct = round((float(merged_inc) / float(merged_sent)) * 100.0, 1)
                next_status = status or (
                    "PENDING_REMINDER"
                    if (merged_rev is not None and (merged_inc is None or merged_inc > 0))
                    else str(existing["status"])
                )
                conn.execute(
                    """
                    UPDATE vendor_budget_alerts
                    SET vendor_id = COALESCE(?, vendor_id),
                        product_or_scope = COALESCE(?, product_or_scope),
                        sent_budget_inr = ?,
                        revised_budget_inr = ?,
                        increase_inr = ?,
                        increase_pct = ?,
                        reason = COALESCE(?, reason),
                        source_channel = ?,
                        source_ref = COALESCE(?, source_ref),
                        status = ?,
                        updated_at = ?
                    WHERE alert_id = ?
                    """,
                    (
                        vendor_id,
                        clean_scope or None,
                        merged_sent,
                        merged_rev,
                        merged_inc,
                        merged_pct,
                        reason,
                        source_channel,
                        source_ref,
                        next_status,
                        now,
                        eid,
                    ),
                )
                row = conn.execute("SELECT * FROM vendor_budget_alerts WHERE alert_id = ?", (eid,)).fetchone()
                return dict(row) if row else {}

            calc_inc = increase_inr
            if calc_inc is None and sent_budget_inr is not None and revised_budget_inr is not None:
                calc_inc = int(revised_budget_inr) - int(sent_budget_inr)
            calc_pct = increase_pct
            if calc_pct is None and calc_inc is not None and sent_budget_inr and int(sent_budget_inr) > 0:
                calc_pct = round((float(calc_inc) / float(sent_budget_inr)) * 100.0, 1)
            init_status = status or (
                "PENDING_REMINDER" if (revised_budget_inr is not None or (calc_inc is not None and calc_inc > 0)) else "SENT_BUDGET"
            )
            conn.execute(
                """
                INSERT INTO vendor_budget_alerts (
                    alert_id, session_id, vendor_name, vendor_id, product_or_scope,
                    sent_budget_inr, revised_budget_inr, increase_inr, increase_pct,
                    reason, source_channel, source_ref, status, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    alert_id,
                    session_id,
                    clean_vendor,
                    vendor_id,
                    clean_scope,
                    sent_budget_inr,
                    revised_budget_inr,
                    calc_inc,
                    calc_pct,
                    reason,
                    source_channel,
                    source_ref,
                    init_status,
                    now,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM vendor_budget_alerts WHERE alert_id = ?", (alert_id,)).fetchone()
            return dict(row) if row else {}

    def list_vendor_budget_alerts(
        self, session_id: Optional[str] = None, status: Optional[str] = None
    ) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            q = "SELECT * FROM vendor_budget_alerts WHERE 1=1"
            params: list[Any] = []
            if session_id:
                q += " AND session_id = ?"
                params.append(session_id)
            if status:
                q += " AND status = ?"
                params.append(status)
            q += " ORDER BY updated_at DESC"
            return [dict(r) for r in conn.execute(q, params).fetchall()]
        finally:
            conn.close()

    def acknowledge_vendor_budget_alert(self, alert_id: str) -> bool:
        now = utc_now_iso()
        with self.transaction() as conn:
            cur = conn.execute(
                """
                UPDATE vendor_budget_alerts
                SET status = 'ACKNOWLEDGED', updated_at = ?
                WHERE alert_id = ?
                """,
                (now, alert_id),
            )
            return cur.rowcount > 0

    def upsert_floor_progress_update(
        self,
        *,
        session_id: str,
        floor_id: str,
        pct_complete: float,
        status: str,
        plain_status: str,
        work_done: list[str],
        work_remaining: list[str],
        note: Optional[str] = None,
    ) -> dict[str, Any]:
        now = utc_now_iso()
        fid = floor_id.strip().upper()
        with self.transaction() as conn:
            conn.execute(
                """
                INSERT INTO floor_progress_updates (
                    session_id, floor_id, pct_complete, status, plain_status,
                    work_done_json, work_remaining_json, note, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(session_id, floor_id) DO UPDATE SET
                    pct_complete = excluded.pct_complete,
                    status = excluded.status,
                    plain_status = excluded.plain_status,
                    work_done_json = excluded.work_done_json,
                    work_remaining_json = excluded.work_remaining_json,
                    note = excluded.note,
                    updated_at = excluded.updated_at
                """,
                (
                    session_id,
                    fid,
                    float(pct_complete),
                    status,
                    plain_status,
                    json.dumps(work_done),
                    json.dumps(work_remaining),
                    note,
                    now,
                ),
            )
            row = conn.execute(
                "SELECT * FROM floor_progress_updates WHERE session_id = ? AND floor_id = ?",
                (session_id, fid),
            ).fetchone()
            return self._row_to_floor_update(row) if row else {}

    def _row_to_floor_update(self, row: Any) -> dict[str, Any]:
        d = dict(row)
        d["work_done"] = json.loads(d.pop("work_done_json", "[]") or "[]")
        d["work_remaining"] = json.loads(d.pop("work_remaining_json", "[]") or "[]")
        return d

    def list_floor_progress_updates(self, session_id: Optional[str] = None) -> list[dict[str, Any]]:
        conn = self._connect()
        try:
            if session_id:
                rows = conn.execute(
                    "SELECT * FROM floor_progress_updates WHERE session_id = ? ORDER BY floor_id ASC",
                    (session_id,),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM floor_progress_updates ORDER BY session_id ASC, floor_id ASC"
                ).fetchall()
            return [self._row_to_floor_update(r) for r in rows]
        finally:
            conn.close()

    def clear_floor_progress_updates(self, session_id: Optional[str] = None) -> int:
        with self.transaction() as conn:
            if session_id:
                cur = conn.execute(
                    "DELETE FROM floor_progress_updates WHERE session_id = ?",
                    (session_id,),
                )
            else:
                cur = conn.execute("DELETE FROM floor_progress_updates")
            return cur.rowcount
