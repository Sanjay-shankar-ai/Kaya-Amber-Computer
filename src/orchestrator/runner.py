"""High-level AmberOrchestrator service managing job lifecycle, interrupts, and crash recovery."""
from __future__ import annotations

import json
import threading
import uuid
from pathlib import Path
from typing import Any, Optional

from langchain_core.messages import HumanMessage
from langgraph.types import Command

from src.config import Settings, get_settings
from src.llm.client import BaseLLMClient, LLMRouter
from src.orchestrator.graph import build_amber_graph
from src.orchestrator.state import OrchestratorDeps
from src.schemas.governance import HumanDecision
from src.specialists.manifest_loader import SpecialistRegistry
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.storage.idempotency import IdempotencyGuard
from src.tools.ground_truth import GroundTruthVerifier


class AmberOrchestrator:
    """Unified controller for starting, pausing/approving, resuming, and crash-recovering jobs."""

    def __init__(
        self,
        settings: Optional[Settings] = None,
        llm_client: Optional[BaseLLMClient] = None,
        registry: Optional[SpecialistRegistry] = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.store = StateStore(
            self.settings.state_db_path,
            database_url=self.settings.database_url,
            data_dir=self.settings.data_dir,
            pg_schema=self.settings.pg_schema,
        )
        self.logger = ActionLogger(self.store, self.settings.action_log_jsonl_path)
        self.idempotency = IdempotencyGuard(self.store, self.logger)
        self.verifier = GroundTruthVerifier(self.settings.data_dir)
        self.registry = registry or SpecialistRegistry(
            manifests_dir=self.settings.manifests_dir,
            data_dir=self.settings.data_dir,
            transport_mode=self.settings.mcp_transport,
        )
        self.llm = llm_client or LLMRouter(
            self.settings, store=self.store, action_logger=self.logger
        )
        # Validate configured provider models asynchronously so cold boot doesn't stall 10-15s (#5C)
        if (
            llm_client is None
            and isinstance(self.llm, LLMRouter)
            and self.settings.llm_validate_models_on_startup
            and (
                (self.settings.llm_provider == "google" and self.settings.google_api_key)
                or (self.settings.llm_provider == "groq" and self.settings.groq_api_key)
            )
        ):
            threading.Thread(
                target=self.llm.validate_configured_models,
                name="amber-model-validate",
                daemon=True,
            ).start()

        self.deps = OrchestratorDeps(
            settings=self.settings,
            data_dir=self.settings.data_dir,
            store=self.store,
            logger=self.logger,
            idempotency=self.idempotency,
            verifier=self.verifier,
            registry=self.registry,
            llm=self.llm,
        )
        self.graph, self._ckpt_conn = build_amber_graph(
            self.deps,
            self.settings.checkpoint_db_path,
            database_url=self.settings.database_url,
            pg_schema=self.settings.pg_schema,
        )

    def close(self) -> None:
        try:
            self._ckpt_conn.close()
        except Exception:
            pass
        try:
            self.store.close()
        except Exception:
            pass

    def _config(self, job_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": job_id}, "recursion_limit": 90}

    def start_job(
        self,
        objective: str,
        *,
        job_id: Optional[str] = None,
        confidence_threshold: Optional[float] = None,
    ) -> dict[str, Any]:
        jid = job_id or f"JOB-{uuid.uuid4().hex[:8].upper()}"
        thresh = (
            confidence_threshold
            if confidence_threshold is not None
            else self.settings.confidence_threshold
        )
        self.store.create_job(
            job_id=jid,
            objective=objective,
            as_of_date=self.settings.project_start_date,
            confidence_threshold=thresh,
            sim_day=1,
        )
        self.graph.invoke(
            {
                "job_id": jid,
                "objective": objective,
                "current_sim_day": 1,
                "as_of_date": self.settings.project_start_date,
                "messages": [HumanMessage(content=objective)],
                "needs_replan": False,
                "pending_event_ids": [],
                "active_conflict_ids": [],
            },
            config=self._config(jid),
        )
        return self.get_job_snapshot(jid)

    def resolve_approval(
        self,
        job_id: str,
        approval_id: str,
        decision: HumanDecision,
    ) -> dict[str, Any]:
        ap = self.store.get_approval(approval_id)
        if not ap or ap.job_id != job_id:
            raise ValueError(f"Approval {approval_id} not found for job {job_id}")
        if ap.status != "PENDING":
            raise ValueError(f"Approval {approval_id} already decided ({ap.status})")

        self.graph.invoke(
            Command(resume=decision.model_dump()),
            config=self._config(job_id),
        )
        return self.get_job_snapshot(job_id)

    def resume_job(self, job_id: str) -> dict[str, Any]:
        """Resume a job cleanly after forced process restart, crash, or new simulated-day events."""
        job = self.store.get_job(job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found in SQLite.")

        # If paused on a pending LangGraph interrupt (human approval), keep waiting safely without repeating
        pending = self.store.list_approvals(job_id, status="PENDING")
        if pending:
            return self.get_job_snapshot(job_id)

        # Reset any step stuck in RUNNING before a crash back to PENDING so it cleanly re-runs
        plan_ver = int(job["plan_version"])
        for step in self.store.get_latest_steps(job_id):
            if step["status"] == "RUNNING":
                self.store.update_step(job_id, step["step_id"], plan_ver, status="PENDING")

        self.store.update_job_status(job_id, "RUNNING")
        self.graph.invoke(
            {
                "job_id": job_id,
                "objective": job["objective"],
                "current_sim_day": int(job["current_sim_day"]),
                "as_of_date": job["as_of_date"],
            },
            config=self._config(job_id),
        )
        return self.get_job_snapshot(job_id)

    def get_job_snapshot(self, job_id: str) -> dict[str, Any]:
        job = self.store.get_job(job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found.")
        report = json.loads(job["final_report_json"]) if job.get("final_report_json") else None
        return {
            "job": {k: v for k, v in job.items() if k != "final_report_json"},
            "latest_steps": self.store.get_latest_steps(job_id),
            "plan_versions": [p.model_dump() for p in self.store.get_all_plan_versions(job_id)],
            "approvals": [a.model_dump() for a in self.store.list_approvals(job_id)],
            "pending_approvals": [a.model_dump() for a in self.store.list_approvals(job_id, status="PENDING")],
            "disagreements": [d.model_dump() for d in self.store.get_disagreements(job_id)],
            "events": self.store.get_events(job_id),
            "action_logs": self.store.get_action_logs(job_id),
            "citations": [c.model_dump() for c in self.store.get_citations(job_id)],
            "telemetry": self.store.get_run_telemetry(job_id).model_dump(),
            "cost_meter": self.store.get_cost_meter_summary(job_id, usd_inr_rate=self.settings.usd_inr_rate),
            "vendor_quotations": self.store.list_vendor_quotations(job_id=job_id),
            "rfq_barriers": self.store.list_rfq_barriers(job_id=job_id),
            "payment_approvals": self.store.list_payment_approvals(job_id=job_id),
            "vendor_notes": self.store.get_vendor_notes(),
            "floor_updates": self.store.list_floor_progress_updates(job_id),
            "report": report,
        }
