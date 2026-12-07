"""Aggregate and print model cost, token, and latency telemetry across all jobs in SQLite."""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from src.config import get_settings
from src.storage.db import StateStore


def print_benchmark_summary(db_path: Path | None = None) -> dict:
    cfg = get_settings()
    store = StateStore(db_path or cfg.state_db_path)
    jobs = store.list_jobs()
    rows = []
    for j in jobs:
        tel = store.get_run_telemetry(j["job_id"])
        rows.append(
            {
                "job_id": j["job_id"],
                "status": j["status"],
                "sim_day": j["current_sim_day"],
                "plan_version": j["plan_version"],
                "models_used": tel.models_used,
                "llm_calls": tel.total_llm_calls,
                "prompt_tokens": tel.total_prompt_tokens,
                "completion_tokens": tel.total_completion_tokens,
                "cost_usd": tel.total_cost_usd,
                "latency_ms": tel.total_latency_ms,
                "breakdown_by_model": tel.breakdown_by_model,
            }
        )
    summary = {"db_path": str(db_path or cfg.state_db_path), "jobs_count": len(rows), "jobs": rows}
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    print_benchmark_summary()
