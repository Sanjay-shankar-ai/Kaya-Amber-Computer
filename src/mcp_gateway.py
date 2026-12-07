"""Unified Amber Computer FastMCP Server (1 Single MCP Server hosting 1.1+1.2+1.3 Orchestrator + all 6 Specialists).

Exposes Amber Computer's unified orchestrator, Vendor Mail / RFQ workflow tools, AND all 6 specialist
agent tools on a single FastMCP server over stdio or Streamable HTTP (default port 8100).

Run standalone:
  python -m src.mcp_gateway                    # stdio
  python -m src.mcp_gateway --transport http --host 0.0.0.0 --port 8100
"""
from __future__ import annotations

import argparse
import json
import os
from typing import Annotated, Literal, Optional

from mcp.server.fastmcp import FastMCP
from pydantic import Field

from src.config import get_settings
from src.orchestrator.runner import AmberOrchestrator
from src.schemas.governance import HumanDecision
from src.simulator.event_simulator import MultiDayEventSimulator
from src.utils.mcp_runtime import (
    build_optional_auth,
    build_transport_security,
    register_health_route,
    run_mcp_server,
)

_token_verifier, _auth_settings = build_optional_auth()

mcp = FastMCP(
    "amber-computer-gateway",
    host="0.0.0.0",
    port=8100,
    transport_security=build_transport_security(),
    token_verifier=_token_verifier,
    auth=_auth_settings,
)
register_health_route(mcp, "amber-computer-gateway")

_orchestrator: Optional[AmberOrchestrator] = None
_simulator: Optional[MultiDayEventSimulator] = None


def bind_runtime(runtime: Any) -> None:
    """Share live AppRuntime orchestrator + simulator so Starlette web routes and MCP tools use identical state."""
    global _orchestrator, _simulator
    _orchestrator = runtime.orchestrator
    _simulator = runtime.simulator


def _get_runtime() -> tuple[AmberOrchestrator, MultiDayEventSimulator]:
    global _orchestrator, _simulator
    cfg = get_settings()
    if _orchestrator is None:
        _orchestrator = AmberOrchestrator(settings=cfg)
    if _simulator is None:
        _simulator = MultiDayEventSimulator(
            orchestrator_factory=lambda: AmberOrchestrator(settings=cfg),
            data_dir=cfg.data_dir,
        )
    return _orchestrator, _simulator


@mcp.tool()
def submit_procurement_job(objective: str, confidence_threshold: float = 0.75) -> str:
    """Submit any plain-English construction procurement job to Amber Computer and return structured JSON state."""
    orch, _ = _get_runtime()
    snap = orch.start_job(objective, confidence_threshold=confidence_threshold)
    return json.dumps(snap, default=str)


@mcp.tool()
def get_job_report(job_id: str) -> str:
    """Fetch the full verified JSON snapshot, citations, disagreements, telemetry, and report for a job."""
    orch, _ = _get_runtime()
    return json.dumps(orch.get_job_snapshot(job_id), default=str)


@mcp.tool()
def resolve_human_approval(
    job_id: str,
    approval_id: str,
    decision: str,
    note: str = "",
) -> str:
    """Resolve a pending human approval or conflict escalation ('approve', 'reject', or 'override') and resume."""
    orch, _ = _get_runtime()
    snap = orch.resolve_approval(
        job_id,
        approval_id,
        HumanDecision(decision=decision, note=note),  # type: ignore[arg-type]
    )
    return json.dumps(snap, default=str)


@mcp.tool()
def advance_simulated_day(job_id: str) -> str:
    """Advance simulated project day by +1, inject multi-day events (slips, replies, faults, restart), and replan."""
    global _orchestrator
    orch, sim = _get_runtime()
    new_orch, res = sim.advance_day(orch, job_id)
    _orchestrator = new_orch
    return json.dumps({"advance_result": res.model_dump(), "snapshot": new_orch.get_job_snapshot(job_id)}, default=str)


@mcp.tool()
def list_specialist_manifests() -> str:
    """List all dynamically discovered specialist MCP servers available to Amber Computer."""
    orch, _ = _get_runtime()
    orch.registry.reload()
    return json.dumps([m.model_dump() for m in orch.registry.list_manifests()], default=str)


@mcp.tool()
def send_rfq_batch_mcp(
    job_id: str,
    package_or_item: str,
    vendor_ids_csv: str,
    budget_limit_inr: Optional[int] = None,
    deadline_date: Optional[str] = None,
) -> str:
    """Send RFQs to multiple vendors via Vendor Mail & open an RFQ barrier in PostgreSQL."""
    from src.tools.vendor_mail import send_rfq_batch

    orch, _ = _get_runtime()
    vids = [v.strip() for v in vendor_ids_csv.split(",") if v.strip()]
    res = send_rfq_batch(
        orch.store,
        orch.settings.data_dir,
        job_id=job_id,
        session_id=job_id,
        package_or_item=package_or_item,
        vendor_ids=vids,
        budget_limit_inr=budget_limit_inr,
        deadline_date=deadline_date,
    )
    return json.dumps(res, default=str)


@mcp.tool()
def fetch_vendor_mailbox_mcp(
    vendor_id: Optional[str] = None,
    folder: Optional[str] = None,
    job_id: Optional[str] = None,
) -> str:
    """Read synchronized Vendor Mail inbox/outbox, quotations, RFQ barriers, and payment approvals from PostgreSQL."""
    from src.tools.vendor_mail import fetch_vendor_mailbox

    orch, _ = _get_runtime()
    return json.dumps(
        fetch_vendor_mailbox(orch.store, orch.settings.data_dir, vendor_id=vendor_id, folder=folder, job_id=job_id),
        default=str,
    )


@mcp.tool()
def ingest_vendor_quotation_reply_mcp(
    vendor_id: str,
    subject: str,
    body: str,
    quoted_amount_inr: Optional[int] = None,
    delivery_days: Optional[int] = None,
    spec_compliant: Optional[bool] = None,
    rfq_batch_id: Optional[str] = None,
    job_id: Optional[str] = None,
    sim_day: Optional[int] = None,
) -> str:
    """Record a Vendor Mail quotation or price revision in PostgreSQL, update RFQ barrier, and run conflict resolution when all vendors reply."""
    from src.tools.vendor_mail import ingest_vendor_quotation_reply

    orch, _ = _get_runtime()
    res = ingest_vendor_quotation_reply(
        orch.store,
        orch.settings.data_dir,
        vendor_id=vendor_id,
        subject=subject,
        body=body,
        quoted_amount_inr=quoted_amount_inr,
        delivery_days=delivery_days,
        spec_compliant=spec_compliant,
        rfq_batch_id=rfq_batch_id,
        job_id=job_id,
        sim_day=sim_day,
    )
    return json.dumps(res, default=str)


@mcp.tool()
def check_rfq_barrier_status_mcp(job_id: Optional[str] = None) -> str:
    """Check status of Multi-Vendor RFQ waiting barriers (WAITING_ALL_QUOTES vs READY_FOR_EVALUATION)."""
    orch, _ = _get_runtime()
    return json.dumps(orch.store.list_rfq_barriers(job_id=job_id), default=str)


@mcp.tool()
def issue_po_and_payment_approval_email_mcp(
    job_id: str,
    vendor_id: str,
    amount_inr: int,
    package_or_item: str,
    po_number: Optional[str] = None,
    rfq_batch_id: Optional[str] = None,
    approval_id: Optional[str] = None,
    note: str = "",
) -> str:
    """Record PO + Payment Approval in Supabase PostgreSQL and send confirmation mail back to Vendor Mail."""
    from src.tools.vendor_mail import issue_po_and_payment_approval_email

    orch, _ = _get_runtime()
    res = issue_po_and_payment_approval_email(
        orch.store,
        orch.settings.data_dir,
        job_id=job_id,
        vendor_id=vendor_id,
        amount_inr=amount_inr,
        package_or_item=package_or_item,
        po_number=po_number,
        rfq_batch_id=rfq_batch_id,
        approval_id=approval_id,
        note=note,
    )
    return json.dumps(res, default=str)


@mcp.tool()
def get_job_cost_meter_mcp(job_id: str) -> str:
    """Inspect LLM token usage, latency, INR/USD Cost Meter, and cache hits for a job."""
    orch, _ = _get_runtime()
    return json.dumps(
        orch.store.get_cost_meter_summary(job_id, usd_inr_rate=orch.settings.usd_inr_rate),
        default=str,
    )


# ---------------------------------------------------------------------------
# Unified 6 Specialist Agent MCP Tools (hosted directly on this single server)
# ---------------------------------------------------------------------------


@mcp.tool()
def check_spec_compliance(
    entity_id: str,
    spec_doc_path: str,
    submittal_doc_path: str,
) -> str:
    """[Specialist 1: Spec Compliance Checker] Compare a project spec PDF against a submittal or bid PDF."""
    from src.specialists.compliance_server import evaluate_compliance

    orch, _ = _get_runtime()
    os.environ["DATA_DIR"] = str(orch.settings.data_dir)
    return evaluate_compliance(entity_id, spec_doc_path, submittal_doc_path).model_dump_json()


@mcp.tool()
def score_submittal_schedule_risk(as_of_date: str, overdue_gt_days: int = 7) -> str:
    """[Specialist 2: Schedule Risk Scorer] Rank overdue submittals by CPM critical-path impact."""
    from src.specialists.risk_scorer_server import compute_submittal_schedule_risk

    orch, _ = _get_runtime()
    os.environ["DATA_DIR"] = str(orch.settings.data_dir)
    return compute_submittal_schedule_risk(as_of_date, overdue_gt_days).model_dump_json()


@mcp.tool()
def score_package_delivery_risk(package_id: str, target_date: str) -> str:
    """[Specialist 2: Schedule Risk Scorer] Evaluate delivery schedule risk for all bids in a package."""
    from src.specialists.risk_scorer_server import compute_package_delivery_risk

    orch, _ = _get_runtime()
    os.environ["DATA_DIR"] = str(orch.settings.data_dir)
    return compute_package_delivery_risk(package_id, target_date).model_dump_json()


@mcp.tool()
def level_package_bids(
    package_id: str,
    budget_limit_inr: Optional[int] = None,
    target_date: Optional[str] = None,
) -> str:
    """[Specialist 3: Bid Leveling Specialist] Level all bids for a package in INR, exposing hidden exclusions."""
    from src.specialists.bid_leveling_server import level_bids_for_package

    orch, _ = _get_runtime()
    os.environ["DATA_DIR"] = str(orch.settings.data_dir)
    return level_bids_for_package(package_id, budget_limit_inr, target_date).model_dump_json()


@mcp.tool()
def draft_vendor_followup(
    entity_id: Annotated[str, Field(description="Submittal ID (e.g. SUB-004) or Bid ID (e.g. BID-004)")],
    purpose: Annotated[
        Literal["chase_overdue_submittal", "request_missing_doc", "clarify_bid", "expedite_request"],
        Field(description="Reason category for vendor outreach"),
    ],
    as_of_date: Annotated[str, Field(description="Current simulated project date in YYYY-MM-DD format")],
) -> str:
    """[Specialist 4: Vendor Comms Drafter] Draft a source-grounded vendor follow-up email for human approval."""
    from src.specialists.comms_drafter_server import draft_followup_email

    orch, _ = _get_runtime()
    os.environ["DATA_DIR"] = str(orch.settings.data_dir)
    return draft_followup_email(entity_id, purpose, as_of_date).model_dump_json()


@mcp.tool()
def assess_project_risks(
    scope_query: str,
    as_of_date: str = "2026-08-10",
    delay_gt_days: Optional[int] = None,
    budget_limit_inr: Optional[int] = None,
    package_id: Optional[str] = None,
) -> str:
    """[Specialist 5: Risk Assessment Agent] Score construction schedule cascade, budget overrun, and price-hike risks."""
    from src.specialists.risk_assessment_server import compute_project_risks

    orch, _ = _get_runtime()
    return compute_project_risks(
        scope_query=scope_query,
        as_of_date=as_of_date,
        delay_gt_days=delay_gt_days,
        budget_limit_inr=budget_limit_inr,
        package_id=package_id,
        data_dir=orch.settings.data_dir,
        store=orch.store,
    ).model_dump_json()


@mcp.tool()
def inspect_project_documents(
    query: str,
    as_of_date: str = "2026-08-10",
    rel_path: Optional[str] = None,
    category: Optional[str] = None,
) -> str:
    """[Specialist 6: Document Intelligence Agent] Search PDFs, Excel trackers, submittals, and pgvector RAG chunks."""
    from src.specialists.document_intelligence_server import inspect_documents_and_knowledge

    orch, _ = _get_runtime()
    return inspect_documents_and_knowledge(
        query=query,
        as_of_date=as_of_date,
        rel_path=rel_path,
        category=category,
        data_dir=orch.settings.data_dir,
        store=orch.store,
    ).model_dump_json()


@mcp.tool()
def check_overdue_rfq_vendors_mcp(
    job_id: Optional[str] = None,
    rfq_batch_id: Optional[str] = None,
    force: bool = True,
) -> str:
    """Detect overdue RFQ vendors on active barriers and stage human-approved chase email drafts in PostgreSQL."""
    from src.tools.vendor_mail import check_overdue_rfq_vendors

    orch, _ = _get_runtime()
    return json.dumps(
        check_overdue_rfq_vendors(
            orch.store,
            orch.settings.data_dir,
            job_id=job_id,
            rfq_batch_id=rfq_batch_id,
            force_flag_pending=force,
        ),
        default=str,
    )


@mcp.tool()
def investigate_delivery_delay_mcp(
    material_id: Optional[str] = None,
    vendor_id: Optional[str] = None,
    po_number: Optional[str] = None,
    query: str = "",
    session_id: str = "CHAT-ALPHA-MAIN",
) -> str:
    """Investigate promised vs forecast delivery dates, PO status, inbox comms, vendor reliability, inventory & root cause (CONFIRMED vs PROBABLE vs UNKNOWN)."""
    from src.chat.procurement_intelligence import investigate_delivery_delay

    orch, _ = _get_runtime()
    return json.dumps(
        investigate_delivery_delay(
            orch.store,
            orch.settings.data_dir,
            material_id=material_id,
            vendor_id=vendor_id,
            po_number=po_number,
            query=query,
            session_id=session_id,
        ),
        default=str,
    )


@mcp.tool()
def compare_vendors_and_mitigations_mcp(
    material_id: Optional[str] = None,
    vendor_id: Optional[str] = None,
    query: str = "",
    budget_limit_inr: Optional[int] = None,
    target_delivery_date: Optional[str] = None,
    required_quantity: Optional[int] = None,
    session_id: str = "CHAT-ALPHA-MAIN",
) -> str:
    """Compare compatible vendors (Mandatory spec/budget/deadline gates vs Weighted scoring) and generate Option A/B/C mitigations."""
    from src.chat.procurement_intelligence import (
        build_mitigation_options,
        compare_compatible_vendors,
        investigate_delivery_delay,
    )

    orch, _ = _get_runtime()
    delay_info = investigate_delivery_delay(
        orch.store,
        orch.settings.data_dir,
        material_id=material_id,
        vendor_id=vendor_id,
        query=query,
        session_id=session_id,
    )
    comp = compare_compatible_vendors(
        orch.store,
        orch.settings.data_dir,
        material_id=material_id,
        vendor_id=vendor_id,
        query=query,
        budget_limit_inr=budget_limit_inr,
        target_delivery_date=target_delivery_date,
        required_quantity=required_quantity,
        session_id=session_id,
    )
    options = build_mitigation_options(delay_info, comp) if delay_info.get("found") else []
    return json.dumps({"comparison": comp, "mitigation_options": options}, default=str)


@mcp.tool()
def search_vendor_catalog_mcp(
    category: Optional[str] = None,
    material_id: Optional[str] = None,
    vendor_id: Optional[str] = None,
    query: Optional[str] = None,
) -> str:
    """Search Supabase vendor product catalog SKUs with specs, stock, MOQ, pricing, discounts, lead time & warranty."""
    from src.storage.ecosystem_store import EcosystemStore

    orch, _ = _get_runtime()
    eco = EcosystemStore(orch.store, orch.settings.data_dir)
    items = eco.list_catalog(category=category, material_id=material_id, vendor_id=vendor_id, query=query)
    return json.dumps({"count": len(items), "catalog": items[:30]}, default=str)


@mcp.tool()
def evaluate_product_sourcing_mcp(
    query: str,
    rfq_id: Optional[str] = None,
) -> str:
    """Parse purchase requirements, match unit-normalized specs, calculate landed cost & delivery dates, and rank 3 options."""
    from src.sourcing.decision_engine import evaluate_sourcing_request
    from src.sourcing.requirement_parser import parse_purchase_requirement
    from src.storage.ecosystem_store import EcosystemStore

    orch, _ = _get_runtime()
    eco = EcosystemStore(orch.store, orch.settings.data_dir)
    req = parse_purchase_requirement(query)
    return json.dumps(evaluate_sourcing_request(eco, req, rfq_id=rfq_id), default=str)


@mcp.tool()
def create_sourcing_rfq_mcp(
    material_id: str,
    quantity: int,
    vendor_ids_json: str,
    budget_limit_inr: Optional[int] = None,
    deadline_date: Optional[str] = None,
    user_id: str = "guest",
) -> str:
    """Create a sourcing RFQ in Supabase and log vendor RFQ communication threads."""
    from src.storage.ecosystem_store import EcosystemStore

    orch, _ = _get_runtime()
    eco = EcosystemStore(orch.store, orch.settings.data_dir)
    vids = json.loads(vendor_ids_json) if isinstance(vendor_ids_json, str) else list(vendor_ids_json)
    return json.dumps(
        eco.create_sourcing_rfq(
            material_id=material_id,
            user_id=user_id,
            quantity=quantity,
            budget_limit_inr=budget_limit_inr,
            deadline_date=deadline_date,
            vendor_ids=vids,
            requirements={"material_id": material_id, "quantity": quantity},
        ),
        default=str,
    )


@mcp.tool()
def create_purchase_order_mcp(
    vendor_id: str,
    material_id: str,
    sku_id: str,
    quantity: int,
    unit_price_inr: int,
    promised_delivery_date: str,
    idempotency_key: str,
    tax_rate_pct: float = 18.0,
    freight_inr: int = 0,
    confirmed: bool = False,
    user_id: str = "guest",
) -> str:
    """Create an idempotent Purchase Order only when explicitly confirmed (`confirmed=True`)."""
    if not confirmed:
        return json.dumps({"error": "Explicit authorization (`confirmed=True`) is required before PO creation."})
    from src.storage.ecosystem_store import EcosystemStore

    orch, _ = _get_runtime()
    eco = EcosystemStore(orch.store, orch.settings.data_dir)
    return json.dumps(
        eco.create_idempotent_po(
            user_id=user_id,
            vendor_id=vendor_id,
            material_id=material_id,
            sku_id=sku_id,
            quantity=quantity,
            unit_price_inr=unit_price_inr,
            tax_rate_pct=tax_rate_pct,
            freight_inr=freight_inr,
            promised_delivery_date=promised_delivery_date,
            idempotency_key=idempotency_key,
        ),
        default=str,
    )


@mcp.tool()
def get_ecosystem_dashboard_mcp(role: str = "client", vendor_id: Optional[str] = None) -> str:
    """Retrieve reconciled client-side or strictly isolated vendor-side procurement KPIs from Supabase."""
    from src.storage.ecosystem_store import EcosystemStore

    orch, _ = _get_runtime()
    eco = EcosystemStore(orch.store, orch.settings.data_dir)
    if role.lower() == "vendor":
        if not vendor_id:
            return json.dumps({"error": "vendor_id is required when role='vendor'"})
        return json.dumps(eco.get_vendor_dashboard_metrics(vendor_id), default=str)
    return json.dumps(eco.get_client_dashboard_metrics(), default=str)


@mcp.tool()
def get_daily_project_report_context_mcp(
    project_id: str = "PRJ-ALPHA-DC",
    query: str = "What happened yesterday?",
    explicit_date: Optional[str] = None,
    timezone_name: str = "Asia/Kolkata",
) -> str:
    """Retrieve strict date-bounded daily project status, planned vs actual progress, procurement, financials, workforce, issues & recommendations."""
    from src.reports.daily_analytics import build_daily_project_report_data
    from src.storage.daily_report_store import DailyReportStore
    from src.storage.ecosystem_store import EcosystemStore

    orch, _ = _get_runtime()
    data = build_daily_project_report_data(
        DailyReportStore(orch.store, orch.settings.data_dir),
        EcosystemStore(orch.store, orch.settings.data_dir),
        project_id=project_id,
        timezone_name=timezone_name,
        query=query,
        explicit_date=explicit_date,
    )
    return json.dumps(data, default=str)


@mcp.tool()
def generate_daily_project_pdf_mcp(
    project_id: str = "PRJ-ALPHA-DC",
    explicit_date: Optional[str] = None,
    timezone_name: str = "Asia/Kolkata",
    user_id: str = "guest",
) -> str:
    """Generate and validate a downloadable Amber_Project_Daily_Report_YYYY-MM-DD.pdf report & persist metadata in Supabase."""
    from src.reports.daily_service import generate_daily_project_report

    orch, _ = _get_runtime()
    res = generate_daily_project_report(
        orch.store,
        orch.settings.data_dir,
        project_id=project_id,
        user_id=user_id,
        timezone_name=timezone_name,
        explicit_date=explicit_date,
        llm_client=orch.llm,
        use_llm=False,
    )
    return json.dumps(
        {
            "report_id": res["report_id"],
            "filename": res["filename"],
            "file_size_bytes": res["file_size_bytes"],
            "page_count": res["page_count"],
            "download_url": res["download_url"],
            "signed_download_url": res["signed_download_url"],
            "reporting_date": res["data"]["window"]["reporting_date"],
            "overall_completion_pct": res["data"]["overall_status"]["overall_completion_pct"],
            "yesterday_contribution_pct": res["data"]["overall_status"]["yesterday_contribution_pct"],
        },
        default=str,
    )


@mcp.tool()
def get_daily_report_download_mcp(report_id: str, user_id: str = "guest") -> str:
    """Retrieve authorized download metadata and signed URL for a previously generated daily project report."""
    from src.reports.daily_service import authorize_report_access
    from src.storage.daily_report_store import DailyReportStore, sign_report_token
    from datetime import datetime, timezone

    orch, _ = _get_runtime()
    meta = DailyReportStore(orch.store, orch.settings.data_dir).get_generated_report(report_id)
    if not meta:
        return json.dumps({"error": f"Daily report '{report_id}' not found."})
    try:
        authorize_report_access(meta, user_id=user_id)
    except PermissionError as exc:
        return json.dumps({"error": str(exc)})
    exp = int(datetime.now(timezone.utc).timestamp()) + 3600
    sig = sign_report_token(report_id, user_id, exp)
    return json.dumps(
        {
            "report_id": report_id,
            "filename": meta["filename"],
            "file_size_bytes": meta["file_size_bytes"],
            "signed_download_url": f"/api/reports/daily/{report_id}/download?exp={exp}&sig={sig}&uid={user_id}",
        },
        default=str,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Amber Computer Unified FastMCP + Starlette Server")
    parser.add_argument("--transport", choices=["stdio", "http"], default="stdio")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=8100)
    parser.add_argument(
        "--stateless",
        action="store_true",
        help="Run Streamable HTTP in stateless mode for horizontal proxies/serverless clients",
    )
    args = parser.parse_args()
    if args.transport == "http":
        import uvicorn

        from src.api.app import create_app

        mcp.settings.host = args.host
        mcp.settings.port = args.port
        mcp.settings.transport_security = build_transport_security()
        env_stateless = os.getenv("MCP_STATELESS_HTTP", "").strip().lower() in ("1", "true", "yes")
        if args.stateless or env_stateless:
            mcp.settings.stateless_http = True
        asgi_app = create_app(get_settings())
        uvicorn.run(asgi_app, host=args.host, port=args.port)
    else:
        run_mcp_server(
            mcp,
            transport="stdio",
            host=args.host,
            port=args.port,
        )


if __name__ == "__main__":
    main()
