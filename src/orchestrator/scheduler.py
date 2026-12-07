"""1.3 Event Engine APScheduler Worker backed by Supabase PostgreSQL 17."""
from __future__ import annotations

import logging
from typing import Any, Optional

from apscheduler.schedulers.background import BackgroundScheduler

log = logging.getLogger("amber.scheduler")


class AmberEventScheduler:
    """Periodic APScheduler background worker driving durable 1.3 multi-day jobs."""

    def __init__(self, runtime: Any, interval_seconds: int = 20) -> None:
        self.runtime = runtime
        self.interval_seconds = interval_seconds
        self.scheduler = BackgroundScheduler(daemon=True)
        self._started = False

    def start(self) -> None:
        if self._started:
            return
        self.scheduler.add_job(
            self.tick,
            "interval",
            seconds=self.interval_seconds,
            id="amber_event_engine_tick",
            replace_existing=True,
            max_instances=1,
        )
        self.scheduler.start()
        self._started = True

    def stop(self) -> None:
        if not self._started:
            return
        try:
            self.scheduler.shutdown(wait=False)
        except Exception:
            pass
        self._started = False

    def tick(self) -> dict[str, Any]:
        """Scan PostgreSQL for newly arrived events or completed RFQ barriers and wake paused jobs."""
        woke_jobs: list[str] = []
        try:
            store = self.runtime.orchestrator.store
            jobs = store.list_jobs()
            for j in jobs:
                jid = str(j["job_id"])
                pending_events = store.get_events(jid, status="RECEIVED")
                if not pending_events:
                    continue
                # Skip synthetic chat root unless orchestrated steps exist
                if int(j.get("plan_version") or 0) <= 0:
                    continue
                try:
                    with self.runtime._lock:
                        self.runtime.orchestrator.resume_job(jid)
                    woke_jobs.append(jid)
                except Exception as exc:
                    log.debug("Scheduler tick could not resume job %s: %s", jid, exc)
            # Also scan active RFQ barriers for late/silent invited vendors and stage follow-up drafts
            try:
                from src.tools.vendor_mail import check_overdue_rfq_vendors

                check_overdue_rfq_vendors(store, self.runtime.settings.data_dir, force_flag_pending=False)
            except Exception as exc:
                log.debug("Scheduler overdue RFQ check skipped: %s", exc)
        except Exception as exc:
            log.debug("Scheduler tick error: %s", exc)
        return {"woke_jobs": woke_jobs}
