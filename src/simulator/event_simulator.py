"""Simulated multi-day event simulator for Challenge 1.3 (Days, Not Minutes)."""
from __future__ import annotations

import json
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Optional

from src.orchestrator.runner import AmberOrchestrator
from src.schemas.events import DayAdvanceResult, SimulatedEvent
from src.tools.fault_injector import inject_fault


class MultiDayEventSimulator:
    """Advances simulated project days and injects late replies, slips, missing docs, outages, and forced restarts."""

    def __init__(
        self,
        orchestrator_factory: Callable[[], AmberOrchestrator],
        data_dir: Path | str,
    ) -> None:
        self._orchestrator_factory = orchestrator_factory
        self.data_dir = Path(data_dir).resolve()

    def load_scripted_events(self) -> list[SimulatedEvent]:
        path = self.data_dir / "scenarios/multiday_events.json"
        if not path.exists():
            return []
        raw = json.loads(path.read_text(encoding="utf-8"))
        return [SimulatedEvent.model_validate(e) for e in raw]

    def _apply_event_to_workspace(self, evt: SimulatedEvent) -> None:
        """Materialize simulated-day world changes into real workspace files (emails, schedule, fault queue)."""
        payload = evt.payload or {}
        if "email" in payload and isinstance(payload["email"], dict):
            eml = payload["email"]
            inbox_dir = self.data_dir / "emails/inbox"
            inbox_dir.mkdir(parents=True, exist_ok=True)
            out_path = inbox_dir / f"{eml['email_id']}.json"
            out_path.write_text(json.dumps(eml, indent=2), encoding="utf-8")

        if evt.event_type == "date_slip" and payload.get("activity_id"):
            sched_path = self.data_dir / "schedule.json"
            if sched_path.exists():
                sched = json.loads(sched_path.read_text(encoding="utf-8"))
                for act in sched.get("activities", []):
                    if act["activity_id"] == payload["activity_id"]:
                        if "new_total_float_days" in payload:
                            act["total_float_days"] = int(payload["new_total_float_days"])
                        act["is_critical_path"] = True
                        act["notes"] = (
                            f"{act.get('notes', '')}; Day {evt.simulated_day} slip +{payload.get('slip_days', 0)}d"
                        ).strip("; ")
                sched_path.write_text(json.dumps(sched, indent=2), encoding="utf-8")

        if evt.event_type == "tool_outage":
            inject_fault(
                self.data_dir,
                target_tool=str(payload.get("target_tool", "read_inbox")),
                fail_times=int(payload.get("fail_times", 1)),
                error_message=str(payload.get("error_message", "Simulated transient outage")),
            )

    def advance_day(
        self,
        orchestrator: AmberOrchestrator,
        job_id: str,
        *,
        custom_events: Optional[list[SimulatedEvent]] = None,
        auto_resume: bool = True,
    ) -> tuple[AmberOrchestrator, DayAdvanceResult]:
        """Advance job's simulated day by +1, inject world events, handle forced restarts, and resume."""
        job = orchestrator.store.get_job(job_id)
        if not job:
            raise ValueError(f"Job {job_id} not found.")

        prev_day = int(job["current_sim_day"])
        next_day = prev_day + 1
        prev_date = datetime.strptime(job["as_of_date"][:10], "%Y-%m-%d").date()
        next_date = (prev_date + timedelta(days=1)).isoformat()

        orchestrator.store.update_job_sim_day(job_id, next_day, next_date)

        day_events = [e for e in self.load_scripted_events() if e.simulated_day == next_day]
        if custom_events:
            day_events.extend(custom_events)

        injected: list[SimulatedEvent] = []
        forced_restart = False

        for evt in day_events:
            is_new = orchestrator.store.record_event_if_new(
                event_id=f"{job_id}:{evt.event_id}",
                job_id=job_id,
                simulated_day=next_day,
                event_type=evt.event_type,
                description=evt.description,
                payload=evt.payload,
            )
            if not is_new:
                continue
            self._apply_event_to_workspace(evt)
            injected.append(evt)
            if evt.event_type == "forced_restart":
                forced_restart = True

        active_orch = orchestrator
        if forced_restart:
            # Truly tear down orchestrator + SQLite checkpoint connection and cold-boot a brand new instance
            orchestrator.logger.log(
                job_id=job_id,
                simulated_day=next_day,
                actor="simulator",
                action_type="forced_restart",
                status="EXECUTED",
                request={"simulated_day": next_day},
                response={"message": "Orchestrator process destroyed and cold-restarted from SQLite"},
            )
            orchestrator.close()
            active_orch = self._orchestrator_factory()

        replan_triggered = False
        if auto_resume and injected:
            before_ver = int((active_orch.store.get_job(job_id) or {}).get("plan_version", 0))
            active_orch.resume_job(job_id)
            after_ver = int((active_orch.store.get_job(job_id) or {}).get("plan_version", 0))
            replan_triggered = after_ver > before_ver

        snap = active_orch.get_job_snapshot(job_id)
        result = DayAdvanceResult(
            job_id=job_id,
            previous_day=prev_day,
            current_day=next_day,
            as_of_date=next_date,
            injected_events=injected,
            replan_triggered=replan_triggered,
            forced_restart_simulated=forced_restart,
            job_status=snap["job"]["status"],
            pending_approvals=len(snap["pending_approvals"]),
            summary=(
                f"Advanced {job_id} from Day {prev_day} to Day {next_day} ({next_date}): "
                f"{len(injected)} event(s) injected"
                + (" [FORCED COLD RESTART]" if forced_restart else "")
                + (f"; status={snap['job']['status']}, pending_approvals={len(snap['pending_approvals'])}." )
            ),
        )
        return active_orch, result
