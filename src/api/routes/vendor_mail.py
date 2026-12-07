"""Unified REST endpoints for Vendor Mail, Multi-Vendor RFQ Barriers, Quotations & Payment Approvals."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from src.api.starlette_router import APIRouter, HTTPException, Query

from src.config import Settings
from src.tools.vendor_mail import (
    check_overdue_rfq_vendors,
    fetch_vendor_mailbox,
    ingest_vendor_quotation_reply,
    issue_po_and_payment_approval_email,
    send_rfq_batch,
)


class SendRfqRequest(BaseModel):
    job_id: str = Field(default="CHAT-ALPHA-MAIN")
    session_id: str = Field(default="CHAT-ALPHA-MAIN")
    package_or_item: str = Field(..., min_length=2)
    vendor_ids: list[str] = Field(..., min_length=1)
    budget_limit_inr: Optional[int] = None
    deadline_date: Optional[str] = None
    due_sim_day: Optional[int] = None


class VendorReplyRequest(BaseModel):
    vendor_id: str
    subject: str
    body: str
    quoted_amount_inr: Optional[int] = None
    delivery_days: Optional[int] = None
    proposed_delivery_date: Optional[str] = None
    specs_summary: str = ""
    spec_compliant: Optional[bool] = True
    rfq_batch_id: Optional[str] = None
    job_id: Optional[str] = None
    sim_day: Optional[int] = None


class ApprovePaymentRequest(BaseModel):
    job_id: str = Field(default="CHAT-ALPHA-MAIN")
    vendor_id: str
    amount_inr: int
    package_or_item: str
    po_number: Optional[str] = None
    rfq_batch_id: Optional[str] = None
    approval_id: Optional[str] = None
    approved_by: str = "Project Manager"
    note: str = ""


def build_vendor_mail_router(runtime: Any, cfg: Settings) -> APIRouter:
    router = APIRouter(prefix="/api/vendor-mail", tags=["vendor-mail"])

    @router.get("/mailbox")
    def get_mailbox(
        vendor_id: Optional[str] = Query(default=None),
        folder: Optional[str] = Query(default=None),
        job_id: Optional[str] = Query(default=None),
    ) -> dict[str, Any]:
        return fetch_vendor_mailbox(
            runtime.orchestrator.store,
            cfg.data_dir,
            vendor_id=vendor_id,
            folder=folder,
            job_id=job_id,
        )

    @router.post("/rfq")
    def dispatch_rfq_batch(req: SendRfqRequest) -> dict[str, Any]:
        try:
            with runtime._lock:
                job = runtime.orchestrator.store.get_job(req.job_id) or runtime.orchestrator.store.create_job(
                    job_id=req.job_id,
                    objective=f"Procure {req.package_or_item}",
                    as_of_date=cfg.project_start_date,
                    sim_day=1,
                )
                return send_rfq_batch(
                    runtime.orchestrator.store,
                    cfg.data_dir,
                    job_id=req.job_id,
                    session_id=req.session_id,
                    package_or_item=req.package_or_item,
                    vendor_ids=req.vendor_ids,
                    budget_limit_inr=req.budget_limit_inr,
                    deadline_date=req.deadline_date,
                    due_sim_day=req.due_sim_day,
                    sim_day=int(job["current_sim_day"]),
                    as_of_date=str(job["as_of_date"]),
                )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/reply")
    def submit_vendor_reply(req: VendorReplyRequest) -> dict[str, Any]:
        try:
            with runtime._lock:
                res = ingest_vendor_quotation_reply(
                    runtime.orchestrator.store,
                    cfg.data_dir,
                    vendor_id=req.vendor_id,
                    subject=req.subject,
                    body=req.body,
                    quoted_amount_inr=req.quoted_amount_inr,
                    delivery_days=req.delivery_days,
                    proposed_delivery_date=req.proposed_delivery_date,
                    specs_summary=req.specs_summary,
                    spec_compliant=req.spec_compliant,
                    rfq_batch_id=req.rfq_batch_id,
                    job_id=req.job_id,
                    sim_day=req.sim_day,
                )
                # Wake LangGraph job if an active orchestrated job exists
                eff_job = (res.get("quotation") or {}).get("job_id")
                if eff_job and eff_job != "CHAT-ALPHA-MAIN":
                    try:
                        job_row = runtime.orchestrator.store.get_job(eff_job)
                        if job_row and int(job_row.get("plan_version") or 0) > 0:
                            runtime.orchestrator.resume_job(eff_job)
                    except Exception:
                        pass
                return res
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/approve-payment")
    def approve_po_and_send_payment(req: ApprovePaymentRequest) -> dict[str, Any]:
        try:
            with runtime._lock:
                job = runtime.orchestrator.store.get_job(req.job_id)
                sim_day = int(job["current_sim_day"]) if job else 1
                as_of = str(job["as_of_date"]) if job else cfg.project_start_date
                return issue_po_and_payment_approval_email(
                    runtime.orchestrator.store,
                    cfg.data_dir,
                    job_id=req.job_id,
                    vendor_id=req.vendor_id,
                    amount_inr=req.amount_inr,
                    package_or_item=req.package_or_item,
                    po_number=req.po_number,
                    rfq_batch_id=req.rfq_batch_id,
                    approval_id=req.approval_id,
                    approved_by=req.approved_by,
                    note=req.note,
                    sim_day=sim_day,
                    as_of_date=as_of,
                )
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @router.post("/check-overdue")
    def trigger_overdue_rfq_check(
        job_id: str = Query(default="CHAT-ALPHA-MAIN"),
        rfq_batch_id: Optional[str] = Query(default=None),
        force: bool = Query(default=True),
    ) -> dict[str, Any]:
        with runtime._lock:
            return check_overdue_rfq_vendors(
                runtime.orchestrator.store,
                cfg.data_dir,
                job_id=job_id,
                rfq_batch_id=rfq_batch_id,
                force_flag_pending=force,
            )

    return router
