"""Live End-to-End Runner & Cost/Latency Benchmark Script for Scenarios 1.1, 1.2, 1.3, and Unseen Job.

Runs all scenarios against the real configured LLM (e.g. Google Gemini) and real MCP specialist
servers, auto-resolving human approvals with realistic PM notes, and outputs measured cost & latency.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scripts.generate_data import generate_dataset
from src.config import Settings, get_settings
from src.orchestrator.runner import AmberOrchestrator
from src.schemas.governance import HumanDecision
from src.simulator.event_simulator import MultiDayEventSimulator


def _run_scenario(name: str, objective: str, advance_days: int = 0) -> dict:
    live = get_settings()
    with tempfile.TemporaryDirectory(prefix=f"amber_{name}_") as td:
        tmp = Path(td)
        data_dir = tmp / "data"
        generate_dataset(data_dir, clean=True)
        cfg = Settings(
            LLM_PROVIDER=live.llm_provider,
            STRONG_MODEL=live.strong_model,
            CHEAP_MODEL=live.cheap_model,
            GOOGLE_API_KEY=live.google_api_key,
            OPENAI_API_KEY=live.openai_api_key,
            ANTHROPIC_API_KEY=live.anthropic_api_key,
            OPENROUTER_API_KEY=live.openrouter_api_key,
            CONFIDENCE_THRESHOLD=0.75,
            DATA_DIR=data_dir,
            STATE_DB_PATH=tmp / "amber_state.db",
            CHECKPOINT_DB_PATH=tmp / "langgraph_checkpoints.db",
            ACTION_LOG_JSONL_PATH=tmp / "logs" / "actions.jsonl",
            MANIFESTS_DIR=Path("manifests").resolve(),
            MCP_TRANSPORT="stdio",
            PROJECT_START_DATE="2026-08-10",
        )
        orch = AmberOrchestrator(settings=cfg)
        job_id = f"BENCH-{name.upper()}"
        snap = orch.start_job(objective, job_id=job_id)

        approvals_resolved = 0
        while snap["pending_approvals"] and approvals_resolved < 12:
            ap = snap["pending_approvals"][0]
            approvals_resolved += 1
            snap = orch.resolve_approval(
                job_id,
                ap["approval_id"],
                HumanDecision(decision="approve", note=f"PM approved {ap['reason']} ({ap['step_id']})"),
            )

        restarts = 0
        if advance_days > 0:
            sim = MultiDayEventSimulator(
                orchestrator_factory=lambda: AmberOrchestrator(settings=cfg),
                data_dir=data_dir,
            )
            for _ in range(advance_days):
                orch, res = sim.advance_day(orch, job_id, auto_resume=True)
                if res.forced_restart_simulated:
                    restarts += 1
                snap = orch.get_job_snapshot(job_id)
                while snap["pending_approvals"] and approvals_resolved < 20:
                    ap = snap["pending_approvals"][0]
                    approvals_resolved += 1
                    snap = orch.resolve_approval(
                        job_id,
                        ap["approval_id"],
                        HumanDecision(decision="approve", note=f"PM approved Day {res.current_day} action"),
                    )

        snap = orch.get_job_snapshot(job_id)
        tel = snap["telemetry"]
        report = snap["report"] or {}
        orch.close()
        return {
            "scenario": name,
            "status": snap["job"]["status"],
            "sim_days": snap["job"]["current_sim_day"],
            "plan_versions": snap["job"]["plan_version"],
            "steps_latest": len(snap["latest_steps"]),
            "approvals_resolved": approvals_resolved,
            "disagreements_caught": len(snap["disagreements"]),
            "verified_citations": sum(1 for c in snap["citations"] if c["verified"]),
            "executed_side_effects": len(report.get("executed_actions", [])),
            "skipped_duplicates": len(report.get("skipped_duplicate_actions", [])),
            "forced_restarts_survived": restarts,
            "models_used": tel["models_used"],
            "llm_calls": tel["total_llm_calls"],
            "cache_hits": tel.get("cache_hits", 0),
            "degraded_calls": tel.get("degraded_calls", 0),
            "prompt_tokens": tel["total_prompt_tokens"],
            "completion_tokens": tel["total_completion_tokens"],
            "total_cost_usd": tel["total_cost_usd"],
            "total_latency_ms": tel["total_latency_ms"],
        }


def main() -> None:
    scenarios = [
        (
            "1.1_submittal_chase",
            "Chase every submittal more than a week late as of 2026-08-10, check the inbox first so you update SUB-011's log instead of chasing it, draft and send chase emails for critical overdue items SUB-004 and SUB-009, and tell me which overdue submittals put the Project Alpha schedule at risk.",
            0,
        ),
        (
            "1.2_switchgear_conductor",
            "Evaluate the 480V switchgear package (PKG-SWG-480V) for Project Alpha to get it ordered by 2027-03-15 within the $1,450,000 budget. Run bid leveling (level_package_bids), check spec compliance on BID-002 (check_spec_compliance), and check delivery schedule risk (score_package_delivery_risk) so any disagreements between specialists are caught and escalated.",
            0,
        ),
        (
            "1.3_multiday_resilience",
            "Manage overdue critical submittals SUB-004, SUB-009, and SUB-014 on Project Alpha: score schedule risks, draft and send chase email for SUB-004, and adapt cleanly across simulated days without duplicating emails.",
            2,
        ),
    ]
    results = []
    for name, obj, days in scenarios:
        print(f"Running {name}...", flush=True)
        res = _run_scenario(name, obj, advance_days=days)
        results.append(res)
        print(json.dumps(res, indent=2), flush=True)

    out_path = Path("data/benchmark_results.json")
    out_path.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"\nSaved measured benchmarks to {out_path}")


if __name__ == "__main__":
    main()
