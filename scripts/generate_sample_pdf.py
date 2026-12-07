"""Generate a sample print-quality Executive PDF & JSON report from Project Alpha and render page PNGs."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pypdfium2 as pdfium

from scripts.generate_data import generate_dataset
from src.config import get_settings
from src.llm.client import LLMRouter
from src.reports.service import ExecutiveReportService
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore


def render_pdf_pages_to_png(pdf_path: Path, out_dir: Path, scale: float = 1.65) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    doc = pdfium.PdfDocument(str(pdf_path))
    saved: list[Path] = []
    for idx in range(len(doc)):
        page = doc[idx]
        bitmap = page.render(scale=scale)
        pil_img = bitmap.to_pil()
        out_file = out_dir / f"report_page_{idx + 1:02d}.png"
        pil_img.save(out_file, format="PNG")
        saved.append(out_file)
    doc.close()
    return saved


def main() -> None:
    cfg = get_settings()
    if not (cfg.data_dir / "project.json").exists():
        generate_dataset(cfg.data_dir, clean=True)

    store = StateStore(cfg.state_db_path)
    action_logger = ActionLogger(store, cfg.action_log_jsonl_path)
    llm = LLMRouter(cfg, store=store, action_logger=action_logger) if cfg.google_api_key else None

    # Rich realistic Project Alpha snapshot demonstrating completed approvals, pending gates, restart & disagreement
    sample_snapshot = {
        "job": {
            "job_id": "JOB-ALPHA-EXEC",
            "objective": "Full Project Alpha procurement status, critical-path delay audit, switchgear package leveling, and executive PDF brief.",
            "status": "WAITING_HUMAN",
            "current_sim_day": 3,
            "as_of_date": "2026-08-10",
            "plan_version": 2,
            "confidence_threshold": cfg.confidence_threshold,
        },
        "latest_steps": [
            {"step_id": "S1", "title": "Inspect submittal log, BOM, POs & CPM schedule", "status": "VERIFIED"},
            {"step_id": "S2", "title": "Run schedule-risk-scorer MCP specialist", "status": "VERIFIED"},
            {"step_id": "S3", "title": "Run bid-leveling & spec-compliance MCP specialists on PKG-SWG-480V", "status": "VERIFIED"},
            {"step_id": "S4", "title": "Catch specialist conflict & gate Meridian expedite approval", "status": "WAITING_HUMAN"},
        ],
        "approvals": [
            {
                "approval_id": "APR-001",
                "action_type": "update_submittal_log",
                "summary": "Reconcile SUB-011 status to SUBMITTED using EML-004 (Vanguard)",
                "status": "APPROVED",
                "irreversible": True,
                "decided_by": "Site PM",
                "human_note": "Verified Vanguard email attachment dated 08-08-2026",
            },
            {
                "approval_id": "APR-002",
                "action_type": "send_email",
                "summary": "Send overdue critical submittal chase notices for SUB-004, SUB-009, SUB-014, SUB-019",
                "status": "APPROVED",
                "irreversible": True,
                "decided_by": "Site PM",
                "human_note": "Approved — do not chase SUB-011 or SUB-021",
            },
            {
                "approval_id": "APR-003",
                "action_type": "place_order",
                "summary": "Authorize Meridian +₹29,50,000 expedite (total ₹12,14,50,000 excl. GST -> 10-03-2027) OR Northstar CO",
                "status": "PENDING",
                "irreversible": True,
                "decided_by": "",
                "human_note": "",
            },
            {
                "approval_id": "APR-004",
                "action_type": "place_order",
                "summary": "Issue Purchase Order for MAT-018 (6x 400kVA PDUs, ₹7,32,00,000 excl. GST) — 24d past safe order date",
                "status": "PENDING",
                "irreversible": True,
                "decided_by": "",
                "human_note": "",
            },
        ],
        "disagreements": [
            {
                "conflict_id": "CONF-SWG-01",
                "entity_id": "PKG-SWG-480V",
                "specialist_a": "bid-leveling-specialist",
                "specialist_b": "schedule-risk-scorer",
                "claim_a": "Meridian BID-002 (₹11,85,00,000 excl. GST) is compliant and lowest within ₹12,20,00,000 CapEx cap.",
                "claim_b": "EML-008 shows Meridian delivery slips to 28-04-2027 (+44 days past 15-03-2027 milestone).",
                "status": "ESCALATED_TO_HUMAN",
                "resolution": "Escalated to PM: request Meridian +₹29,50,000 expedite or approve Northstar +₹56,50,000 CO.",
            }
        ],
        "action_logs": [
            {"action_type": "specialist_call", "actor": "schedule-risk-scorer", "status": "EXECUTED", "latency_ms": 412, "simulated_day": 1},
            {"action_type": "specialist_call", "actor": "bid-leveling-specialist", "status": "EXECUTED", "latency_ms": 388, "simulated_day": 1},
            {"action_type": "specialist_call", "actor": "spec-compliance-checker", "status": "EXECUTED", "latency_ms": 521, "simulated_day": 1},
            {"action_type": "specialist_call", "actor": "vendor-comms-drafter", "status": "EXECUTED", "latency_ms": 310, "simulated_day": 1},
            {"action_type": "forced_restart", "actor": "operator", "status": "EXECUTED", "latency_ms": 15, "simulated_day": 3},
            {"action_type": "send_email", "actor": "side_effect_executor", "status": "SKIPPED_DUPLICATE", "idempotency_key": "chase_SUB-004_VND-002", "simulated_day": 3},
        ],
        "telemetry": {
            "models_used": [cfg.strong_model, cfg.cheap_model],
            "total_llm_calls": 4,
            "total_prompt_tokens": 16240,
            "total_completion_tokens": 4120,
            "total_cost_usd": 0.0091,
            "total_latency_ms": 21800,
        },
    }

    service = ExecutiveReportService(
        data_dir=cfg.data_dir,
        store=store,
        action_logger=action_logger,
        llm_client=llm,
        confidence_threshold=cfg.confidence_threshold,
        usd_inr_rate=cfg.usd_inr_rate,
    )
    use_llm = llm is not None and "--no-llm" not in sys.argv
    res = service.generate(
        job_snapshot=sample_snapshot,
        fmt="pdf",
        use_llm=use_llm,
        force_regenerate=True,
    )

    out_dir = cfg.data_dir / "reports"
    out_dir.mkdir(parents=True, exist_ok=True)
    pdf_out = out_dir / "Project-Alpha-Executive-Report.pdf"
    json_out = out_dir / "Project-Alpha-Executive-Report.json"
    assert res.pdf_bytes is not None
    pdf_out.write_bytes(res.pdf_bytes)
    json_out.write_text(res.report.model_dump_json(indent=2), encoding="utf-8")

    # Render PNG previews if --pages-dir passed
    pages_dir = out_dir / "page_images"
    for arg in sys.argv[1:]:
        if arg.startswith("--pages-dir="):
            pages_dir = Path(arg.split("=", 1)[1])

    pngs = render_pdf_pages_to_png(pdf_out, pages_dir)
    print(
        json.dumps(
            {
                "report_id": res.report.meta.report_id,
                "state_hash": res.report.meta.state_hash,
                "verdict": res.report.cover.verdict,
                "used_llm": use_llm,
                "page_count": res.page_count,
                "pdf_size_kb": round(len(res.pdf_bytes) / 1024, 1),
                "pdf_path": str(pdf_out),
                "json_path": str(json_out),
                "toc": [t.model_dump() for t in res.report.cover.toc],
                "page_images": [str(p) for p in pngs],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
