"""REST endpoints for Intelligent Product Sourcing, Client Procurement Dashboard,
Vendor Portal (Catalog/Quotes/Orders), and Ecosystem Data Quality Validation."""
from __future__ import annotations

from typing import Any, Optional

from pydantic import BaseModel, Field

from src.api.starlette_router import APIRouter, Header, HTTPException, Query
from src.config import Settings
from src.data.ecosystem_validator import validate_ecosystem_bundle
from src.sourcing.decision_engine import evaluate_sourcing_request, format_sourcing_markdown
from src.sourcing.requirement_parser import PurchaseRequirement, parse_purchase_requirement
from src.storage.ecosystem_store import EcosystemStore


class SourcingEvaluateRequest(BaseModel):
    query: str = ""
    requirement: Optional[dict[str, Any]] = None
    rfq_id: Optional[str] = None
    weights: Optional[dict[str, float]] = None
    user_id: Optional[str] = None
    conversation_id: Optional[str] = None


class CreateRfqFromSourcingRequest(BaseModel):
    material_id: str
    quantity: int = Field(..., ge=1)
    budget_limit_inr: Optional[int] = None
    deadline_date: Optional[str] = None
    vendor_ids: list[str] = Field(..., min_length=1)
    requirements: dict[str, Any] = Field(default_factory=dict)
    user_id: Optional[str] = None


class CreatePoFromSourcingRequest(BaseModel):
    vendor_id: str
    material_id: str
    sku_id: str
    quantity: int = Field(..., ge=1)
    unit_price_inr: int = Field(..., ge=1)
    tax_rate_pct: float = 18.0
    freight_inr: int = 0
    promised_delivery_date: str
    idempotency_key: str = Field(..., min_length=4)
    rfq_id: Optional[str] = None
    quote_id: Optional[str] = None
    confirmed: bool = True
    user_id: Optional[str] = None


class VendorCatalogUpsertRequest(BaseModel):
    sku_id: Optional[str] = None
    vendor_id: str
    material_id: str
    product_name: str
    category: str
    manufacturer: Optional[str] = None
    model_number: Optional[str] = None
    specifications: dict[str, Any] = Field(default_factory=dict)
    material_grade: str = ""
    dimensions: str = ""
    certifications: list[str] = Field(default_factory=list)
    quality_standards: list[str] = Field(default_factory=list)
    available_stock: int = Field(..., ge=0)
    reserved_stock: int = 0
    moq: int = 1
    max_supply_capacity: int = 100
    unit_price_inr: int = Field(..., ge=1)
    discount_tiers: list[dict[str, Any]] = Field(default_factory=list)
    tax_rate_pct: float = 18.0
    transportation_charge_inr: int = 0
    installation_charge_inr: int = 0
    lead_time_days: int = 14
    expedited_available: bool = False
    expedited_lead_time_days: Optional[int] = None
    expedited_surcharge_inr: int = 0
    estimated_delivery_date: str = "2026-09-01"
    warranty_months: int = 12
    payment_terms: str = "Net 30"
    quotation_valid_until: str = "2026-12-31"
    partial_delivery_allowed: bool = True


class VendorQuoteSubmitRequest(BaseModel):
    rfq_id: str
    vendor_id: str
    material_id: str
    sku_id: str
    unit_price_inr: int = Field(..., ge=1)
    quantity: int = Field(..., ge=1)
    discount_pct: float = 0.0
    tax_rate_pct: float = 18.0
    transportation_charge_inr: int = 0
    installation_charge_inr: int = 0
    lead_time_days: int = 14
    promised_delivery_date: str
    valid_until: str = "2026-12-31"
    warranty_months: int = 24
    is_alternative: bool = False
    notes: str = ""


class VendorPoActionRequest(BaseModel):
    vendor_id: str
    action: str
    revised_delivery_date: Optional[str] = None


class ChatSourcingActionRequest(BaseModel):
    vendor_id: str
    sku_id: str
    material_id: str
    quantity: Optional[int] = None
    max_budget_inr: Optional[int] = None
    required_delivery_date: Optional[str] = None
    conversation_id: Optional[str] = None
    session_id: str = "CHAT-ALPHA-MAIN"
    rfq_id: Optional[str] = None
    quote_id: Optional[str] = None
    idempotency_key: Optional[str] = None
    confirmed: bool = False


def build_sourcing_and_ecosystem_router(runtime: Any, cfg: Settings) -> APIRouter:
    router = APIRouter(tags=["sourcing-ecosystem"])

    def _eco() -> EcosystemStore:
        return EcosystemStore(runtime.orchestrator.store, cfg.data_dir)

    def _chat_svc() -> Any:
        from src.chat.query_service import QueryDrivenChatService

        return QueryDrivenChatService(
            data_dir=cfg.data_dir,
            store=runtime.orchestrator.store,
            action_logger=runtime.orchestrator.logger,
            llm_client=runtime.orchestrator.llm,
            confidence_threshold=cfg.confidence_threshold,
            usd_inr_rate=cfg.usd_inr_rate,
            orchestrator=runtime.orchestrator,
        )

    def _resolve_uid(authorization: Optional[str], x_user_id: Optional[str], explicit: Optional[str] = None) -> str:
        if authorization and authorization.lower().startswith("bearer "):
            tok = authorization.split(" ", 1)[1].strip()
            usr = runtime.orchestrator.store.get_user_by_token(tok)
            if usr and usr.get("user_id"):
                return str(usr["user_id"])
        if x_user_id and x_user_id.strip():
            return x_user_id.strip()
        if explicit and explicit.strip():
            return explicit.strip()
        return "guest"

    @router.get("/api/ecosystem/client-dashboard")
    def get_client_dashboard() -> dict[str, Any]:
        with runtime._lock:
            return _eco().get_client_dashboard_metrics()

    @router.get("/api/ecosystem/materials")
    def list_eco_materials(
        category: Optional[str] = Query(default=None),
        search: Optional[str] = Query(default=None),
    ) -> dict[str, Any]:
        items = _eco().list_materials(category=category, search=search)
        return {"count": len(items), "materials": items}

    @router.get("/api/ecosystem/catalog")
    def list_eco_catalog(
        category: Optional[str] = Query(default=None),
        material_id: Optional[str] = Query(default=None),
        vendor_id: Optional[str] = Query(default=None),
        query: Optional[str] = Query(default=None),
    ) -> dict[str, Any]:
        items = _eco().list_catalog(category=category, material_id=material_id, vendor_id=vendor_id, query=query)
        return {"count": len(items), "catalog": items}

    @router.get("/api/ecosystem/validation")
    def get_ecosystem_validation() -> dict[str, Any]:
        import json

        eco = _eco()
        eco.ensure_seeded()
        seed_path = cfg.data_dir / "ecosystem_seed.json"
        if not seed_path.exists():
            raise HTTPException(status_code=404, detail="ecosystem_seed.json not generated yet.")
        bundle = json.loads(seed_path.read_text(encoding="utf-8"))
        return validate_ecosystem_bundle(bundle)

    @router.post("/api/sourcing/evaluate")
    def evaluate_sourcing(
        req: SourcingEvaluateRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_uid(authorization, x_user_id, req.user_id)
        if req.requirement:
            parsed = PurchaseRequirement.model_validate(req.requirement)
            if req.query:
                parsed = parse_purchase_requirement(req.query, existing=parsed)
        else:
            parsed = parse_purchase_requirement(req.query)
        with runtime._lock:
            res = evaluate_sourcing_request(_eco(), parsed, weights=req.weights, rfq_id=req.rfq_id)
            rec = res.get("recommended")
            _eco().save_sourcing_request(
                req_id=f"SREQ-API-{parsed.category or 'GEN'}-{uid[:6]}",
                conversation_id=req.conversation_id,
                user_id=uid,
                raw_query=req.query or parsed.product_name,
                requirements=parsed.model_dump(),
                recommended_vendor_id=(rec["vendor_id"] if rec else None),
                recommended_sku_id=(rec["sku_id"] if rec else None),
                summary={"feasible_count": res["feasible_count"]},
            )
            res["summary_markdown"] = format_sourcing_markdown(res)
            return res

    @router.post("/api/sourcing/rfq")
    def create_rfq(
        req: CreateRfqFromSourcingRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        uid = _resolve_uid(authorization, x_user_id, req.user_id)
        with runtime._lock:
            return _eco().create_sourcing_rfq(
                material_id=req.material_id,
                user_id=uid,
                quantity=req.quantity,
                budget_limit_inr=req.budget_limit_inr,
                deadline_date=req.deadline_date,
                vendor_ids=req.vendor_ids,
                requirements=req.requirements,
            )

    @router.post("/api/sourcing/purchase-order")
    def create_po(
        req: CreatePoFromSourcingRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        if not req.confirmed:
            raise HTTPException(status_code=400, detail="Explicit user confirmation (`confirmed=true`) is required before creating a Purchase Order.")
        uid = _resolve_uid(authorization, x_user_id, req.user_id)
        with runtime._lock:
            return _eco().create_idempotent_po(
                user_id=uid,
                vendor_id=req.vendor_id,
                material_id=req.material_id,
                sku_id=req.sku_id,
                quantity=req.quantity,
                unit_price_inr=req.unit_price_inr,
                tax_rate_pct=req.tax_rate_pct,
                freight_inr=req.freight_inr,
                promised_delivery_date=req.promised_delivery_date,
                idempotency_key=req.idempotency_key,
                rfq_id=req.rfq_id,
                quote_id=req.quote_id,
            )

    @router.get("/api/ecosystem/vendor-dashboard")
    def get_vendor_dashboard(
        vendor_id: str = Query(...),
        x_vendor_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        # Prevent one vendor from reading another vendor's private dashboard when X-Vendor-Id header scopes identity
        if x_vendor_id and x_vendor_id.strip().upper() != vendor_id.strip().upper():
            raise HTTPException(status_code=403, detail="Unauthorized: cannot access another vendor's dashboard or quotes.")
        try:
            with runtime._lock:
                return _eco().get_vendor_dashboard_metrics(vendor_id)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))

    @router.post("/api/vendor-portal/catalog")
    @router.patch("/api/vendor-portal/catalog")
    def upsert_vendor_catalog(
        req: VendorCatalogUpsertRequest,
        x_vendor_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        if x_vendor_id and x_vendor_id.strip().upper() != req.vendor_id.strip().upper():
            raise HTTPException(status_code=403, detail="Unauthorized: cannot modify another vendor's catalog.")
        with runtime._lock:
            return _eco().upsert_catalog_item(req.model_dump())

    @router.post("/api/vendor-portal/quotes")
    def submit_quote(
        req: VendorQuoteSubmitRequest,
        x_vendor_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        if x_vendor_id and x_vendor_id.strip().upper() != req.vendor_id.strip().upper():
            raise HTTPException(status_code=403, detail="Unauthorized: cannot submit quotes for another vendor.")
        with runtime._lock:
            return _eco().submit_vendor_quote(req.model_dump())

    @router.post("/api/vendor-portal/orders/{po_id}/action")
    def update_vendor_order(
        po_id: str,
        req: VendorPoActionRequest,
        x_vendor_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        if x_vendor_id and x_vendor_id.strip().upper() != req.vendor_id.strip().upper():
            raise HTTPException(status_code=403, detail="Unauthorized vendor header mismatch.")
        try:
            with runtime._lock:
                return _eco().update_vendor_po_status(
                    po_id=po_id,
                    vendor_id=req.vendor_id,
                    action=req.action,
                    revised_delivery_date=req.revised_delivery_date,
                )
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        except KeyError as exc:
            raise HTTPException(status_code=404, detail=str(exc))
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    def _verify_client_conv(uid: str, conv_id: Optional[str], x_vendor_id: Optional[str]) -> Optional[dict[str, Any]]:
        if x_vendor_id and x_vendor_id.strip():
            raise HTTPException(status_code=403, detail="Unauthorized: vendor role cannot initiate confidential client sourcing actions.")
        if not conv_id:
            return None
        conv = runtime.orchestrator.store.get_conversation(conv_id, user_id=uid)
        if conv is None:
            raise HTTPException(status_code=403, detail="Conversation not found or belongs to another user.")
        return runtime.orchestrator.store.get_conversation_memory(conv_id, user_id=uid)

    @router.post("/api/chat/sourcing/prepare-rfq")
    def prepare_chat_rfq(
        req: ChatSourcingActionRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
        x_vendor_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        import uuid
        from src.chat.handlers import stable_id as _stable_id
        from src.project.service import confidence_word
        from src.schemas.chat import ChatQueryResponse
        from src.schemas.common import ConfidenceAssessment, SourceCitation
        from src.sourcing.chat_handler import _effective_sourcing_date, build_rfq_approval_draft
        from src.utils.formatting import format_indian_date

        uid = _resolve_uid(authorization, x_user_id)
        mem = _verify_client_conv(uid, req.conversation_id, x_vendor_id)
        with runtime._lock:
            eco = _eco()
            skus = eco.list_catalog(vendor_id=req.vendor_id, material_id=req.material_id)
            cand_sku = next((s for s in skus if s["sku_id"] == req.sku_id), None)
            if not cand_sku:
                raise HTTPException(status_code=404, detail=f"Catalog SKU '{req.sku_id}' for vendor '{req.vendor_id}' not found.")
            active_sr = (mem or {}).get("active_sourcing_req") or {}
            req_obj = PurchaseRequirement.model_validate(active_sr) if active_sr else PurchaseRequirement(product_name=cand_sku["product_name"], category=cand_sku["category"], material_id=req.material_id)
            if req.quantity:
                req_obj.quantity = req.quantity
            if not req_obj.quantity:
                req_obj.quantity = max(1, int(cand_sku.get("moq") or 1))
            if req.required_delivery_date:
                req_obj.required_delivery_date = req.required_delivery_date
            if req.max_budget_inr is not None:
                req_obj.max_budget_inr = req.max_budget_inr

            eff_dt = _effective_sourcing_date("2026-08-10")
            cand = {
                **cand_sku,
                "vendor_name": cand_sku.get("vendor_name") or cand_sku["vendor_id"],
            }
            chat_svc = _chat_svc()
            draft, rfq_rec = build_rfq_approval_draft(
                chat_svc,
                session_id=req.session_id,
                conversation_id=req.conversation_id,
                user_id=uid,
                cand=cand,
                req_obj=req_obj,
                as_of_date=eff_dt,
            )
            if req.conversation_id:
                mem_state = dict(mem) if isinstance(mem, dict) else {
                    "conversation_id": req.conversation_id,
                    "user_id": uid,
                    "session_id": req.session_id,
                }
                pending_ids = list(mem_state.get("pending_approval_ids") or [])
                if draft.approval_id not in pending_ids:
                    pending_ids.insert(0, draft.approval_id)
                mem_state["pending_approval_ids"] = pending_ids[:6]
                rfq_ids = list(mem_state.get("last_rfq_ids") or [])
                if rfq_rec["rfq_id"] not in rfq_ids:
                    rfq_ids.insert(0, rfq_rec["rfq_id"])
                mem_state["last_rfq_ids"] = rfq_ids[:6]
                mem_state["selected_offer"] = {
                    "vendor_id": cand["vendor_id"],
                    "vendor_name": cand["vendor_name"],
                    "material_id": cand["material_id"],
                    "sku_id": cand["sku_id"],
                    "product_name": cand["product_name"],
                    "quantity": req_obj.quantity,
                    "unit": req_obj.unit,
                    "rfq_id": rfq_rec["rfq_id"],
                    "approval_id": draft.approval_id,
                }
                lse = dict(mem_state.get("last_sourcing_evaluation") or {})
                lse["selected_vendor_id"] = cand["vendor_id"]
                mem_state["last_sourcing_evaluation"] = lse
                runtime.orchestrator.store.upsert_conversation_memory(req.conversation_id, user_id=uid, session_id=req.session_id, state=mem_state)

            dl_txt = format_indian_date(req_obj.required_delivery_date) if req_obj.required_delivery_date else "Earliest possible"
            resp = ChatQueryResponse(
                currency="INR",
                query_id=f"RFQ-{uuid.uuid4().hex[:8].upper()}",
                session_id=req.session_id,
                conversation_id=req.conversation_id,
                intent="vendor_followup_email",
                intent_confidence=0.98,
                scope_note=f"in_chat_rfq_preview|{rfq_rec['rfq_id']}",
                answer_text=(
                    f"Prepared a confidential-budget-safe **RFQ Preview (`{rfq_rec['rfq_id']}`)** for **{cand['vendor_name']}** "
                    f"(`{cand['sku_id']}`, **{req_obj.quantity} {req_obj.unit}(s)**, target delivery **{dl_txt}**). "
                    f"Click **Approve & Send** below or reply **\"Send it.\"** to dispatch."
                ),
                email_drafts=[draft],
                pending_count=chat_svc.get_pending(req.session_id).count,
                citations=[SourceCitation(source_type="postgres", document="eco_rfqs", locator=f"rfq_id={rfq_rec['rfq_id']}", excerpt=f"RFQ staged for {cand['vendor_name']} ({cand['sku_id']})", verified=True)],
                confidence=ConfidenceAssessment(score=0.96, rationale="Validated vendor catalog SKU and staged confidential-budget-free RFQ preview.", missing_data=[], requires_human_handoff=False),
                confidence_label=confidence_word(0.96),
            )
            payload = resp.model_dump()
            if req.conversation_id:
                mem_state = dict(mem) if isinstance(mem, dict) else {
                    "conversation_id": req.conversation_id,
                    "user_id": uid,
                    "session_id": req.session_id,
                }
                mem_state["last_po_preview"] = po_preview
                mem_state["selected_offer"] = po_preview
                vids = [str(req.vendor_id).upper()] + [v for v in (mem_state.get("active_vendor_ids") or []) if v != str(req.vendor_id).upper()]
                vnames = [str(po_preview["vendor_name"])] + [vn for vn in (mem_state.get("active_vendor_names") or []) if vn != str(po_preview["vendor_name"])]
                mids = [str(req.material_id).upper()] + [m for m in (mem_state.get("active_material_ids") or []) if m != str(req.material_id).upper()]
                mem_state["active_vendor_ids"] = vids[:6]
                mem_state["active_vendor_names"] = vnames[:6]
                mem_state["active_material_ids"] = mids[:6]
                lse = dict(mem_state.get("last_sourcing_evaluation") or {})
                lse["selected_vendor_id"] = req.vendor_id
                mem_state["last_sourcing_evaluation"] = lse
                pending_ids = list(mem_state.get("pending_approval_ids") or [])
                if ap_id not in pending_ids:
                    pending_ids.insert(0, ap_id)
                mem_state["pending_approval_ids"] = pending_ids[:6]
                runtime.orchestrator.store.upsert_conversation_memory(
                    req.conversation_id,
                    user_id=uid,
                    session_id=req.session_id,
                    state=mem_state,
                )
                runtime.orchestrator.store.append_message(
                    f"MSG-{uuid.uuid4().hex[:10].upper()}",
                    req.conversation_id,
                    role="assistant",
                    content=resp.answer_text,
                    payload=payload,
                )
            return payload

    @router.post("/api/chat/sourcing/prepare-po")
    def prepare_chat_po(
        req: ChatSourcingActionRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
        x_vendor_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        import uuid
        from src.chat.handlers import stable_id as _stable_id
        from src.project.service import confidence_word
        from src.schemas.chat import ChatQueryResponse
        from src.schemas.common import ConfidenceAssessment, SourceCitation
        from src.schemas.governance import ApprovalRequest
        from src.sourcing.chat_handler import _effective_sourcing_date
        from src.sourcing.cost_and_delivery import evaluate_delivery_and_stock, evaluate_landed_cost
        from src.sourcing.spec_matcher import match_sku_specifications
        from src.utils.formatting import format_indian_date, format_inr

        uid = _resolve_uid(authorization, x_user_id)
        mem = _verify_client_conv(uid, req.conversation_id, x_vendor_id)
        with runtime._lock:
            eco = _eco()
            skus = eco.list_catalog(vendor_id=req.vendor_id, material_id=req.material_id)
            cand_sku = next((s for s in skus if s["sku_id"] == req.sku_id), None)
            if not cand_sku:
                raise HTTPException(status_code=404, detail=f"Catalog SKU '{req.sku_id}' not found.")
            active_sr = (mem or {}).get("active_sourcing_req") or {}
            req_obj = PurchaseRequirement.model_validate(active_sr) if active_sr else PurchaseRequirement(product_name=cand_sku["product_name"], category=cand_sku["category"], material_id=req.material_id)
            qty = int(req.quantity or req_obj.quantity or cand_sku.get("moq") or 1)
            budget = req.max_budget_inr if req.max_budget_inr is not None else req_obj.max_budget_inr
            deadline = req.required_delivery_date or req_obj.required_delivery_date
            eff_dt = _effective_sourcing_date("2026-08-10")

            spec_res = match_sku_specifications(req_obj, cand_sku)
            cost_res = evaluate_landed_cost(cand_sku, qty, max_budget_inr=budget, as_of_date=eff_dt)
            del_res = evaluate_delivery_and_stock(cand_sku, qty, required_delivery_date=deadline, allow_partial=req_obj.allow_partial_delivery, as_of_date=eff_dt)

            blockers: list[str] = []
            if spec_res.classification == "INCOMPATIBLE":
                blockers.extend(spec_res.failed_mandatory_specs)
            if cost_res["quotation_expired"]:
                blockers.append(f"Quotation/pricing expired on {format_indian_date(cost_res['quotation_valid_until'])} — request fresh quote before PO approval.")
            if cost_res["within_budget"] is False:
                blockers.append(f"Total landed cost {format_inr(cost_res['total_landed_cost_inr'])} exceeds remaining budget {format_inr(budget)}.")
            if not del_res["moq_met"] or not del_res["capacity_met"] or (not del_res["full_stock_available"] and not del_res["partial_delivery_feasible"]):
                blockers.append(f"Insufficient available stock/capacity ({del_res['net_free_stock']} free vs {qty} needed).")
            if del_res.get("past_delivery_date_rejected"):
                blockers.append("Promised delivery date is already in the past.")
            if blockers:
                raise HTTPException(status_code=400, detail="Purchase Order validation failed: " + " ".join(blockers))

            idem = req.idempotency_key or f"po_preview|{req.conversation_id or req.session_id}|{req.vendor_id}|{req.sku_id}|{qty}"
            ap_id = _stable_id("APPO", idem)
            if not runtime.orchestrator.store.get_approval(ap_id):
                runtime.orchestrator.store.create_approval(
                    ApprovalRequest(
                        approval_id=ap_id,
                        job_id=req.session_id,
                        step_id=req.material_id,
                        reason="irreversible_action",
                        idempotency_key=idem,
                        summary=f"Authorize PO: {cand_sku['vendor_name']} — {qty} x {cand_sku['product_name']} ({format_inr(cost_res['total_landed_cost_inr'])})",
                        proposed_action={"action_type": "create_purchase_order", "vendor_id": req.vendor_id, "sku_id": req.sku_id, "quantity": qty},
                        citations=[],
                        confidence=0.95,
                        status="PENDING",
                    )
                )

            po_preview = {
                "approval_id": ap_id,
                "idempotency_key": idem,
                "status": "PENDING_APPROVAL",
                "vendor_id": req.vendor_id,
                "vendor_name": cand_sku.get("vendor_name") or req.vendor_id,
                "material_id": req.material_id,
                "sku_id": req.sku_id,
                "product_name": cand_sku["product_name"],
                "quantity": qty,
                "unit": req_obj.unit,
                "unit_price_inr": cost_res["unit_price_inr"],
                "tax_rate_pct": cost_res["tax_rate_pct"],
                "freight_inr": cost_res["transportation_charge_inr"],
                "total_landed_cost_inr": cost_res["total_landed_cost_inr"],
                "remaining_budget_inr": cost_res.get("remaining_budget_inr"),
                "promised_delivery_date": del_res["estimated_delivery_date"],
                "delivery_date_source": del_res["delivery_date_source"],
                "spec_classification_label": spec_res.classification_label,
                "net_free_stock": del_res["net_free_stock"],
                "rfq_id": req.rfq_id,
                "quote_id": req.quote_id,
            }
            resp = ChatQueryResponse(
                currency="INR",
                query_id=f"POPRV-{uuid.uuid4().hex[:8].upper()}",
                session_id=req.session_id,
                conversation_id=req.conversation_id,
                intent="product_sourcing",
                intent_confidence=0.98,
                scope_note=f"in_chat_po_preview|{ap_id}",
                answer_text=(
                    f"Revalidated live specs (**{spec_res.classification_label}**), free stock (**{del_res['net_free_stock']} available**), "
                    f"valid pricing, and budget compliance for **{po_preview['vendor_name']} (`{req.sku_id}`)**.\n\n"
                    f"Review the **Purchase Order Approval Preview** below (**{qty} {req_obj.unit}(s)**, Total Landed Cost **{format_inr(cost_res['total_landed_cost_inr'])}**, "
                    f"Delivery **{format_indian_date(del_res['estimated_delivery_date'])}**) and click **Confirm & Issue PO** to finalize."
                ),
                po_preview=po_preview,
                needs_human_review=True,
                pending_count=_chat_svc().get_pending(req.session_id).count,
                citations=[SourceCitation(source_type="postgres", document="eco_vendor_catalog", locator=f"sku_id={req.sku_id}", excerpt=f"Revalidated stock={del_res['net_free_stock']}, landed={format_inr(cost_res['total_landed_cost_inr'])}", verified=True)],
                confidence=ConfidenceAssessment(score=0.96, rationale="All PO prerequisites revalidated against live PostgreSQL catalog before approval.", missing_data=[], requires_human_handoff=True),
                confidence_label=confidence_word(0.96),
            )
            payload = resp.model_dump()
            if req.conversation_id:
                mem_state = dict(mem) if isinstance(mem, dict) else {
                    "conversation_id": req.conversation_id,
                    "user_id": uid,
                    "session_id": req.session_id,
                }
                mem_state["last_po_preview"] = po_preview
                mem_state["selected_offer"] = po_preview
                vids = [str(req.vendor_id).upper()] + [v for v in (mem_state.get("active_vendor_ids") or []) if v != str(req.vendor_id).upper()]
                vnames = [str(po_preview["vendor_name"])] + [vn for vn in (mem_state.get("active_vendor_names") or []) if vn != str(po_preview["vendor_name"])]
                mids = [str(req.material_id).upper()] + [m for m in (mem_state.get("active_material_ids") or []) if m != str(req.material_id).upper()]
                mem_state["active_vendor_ids"] = vids[:6]
                mem_state["active_vendor_names"] = vnames[:6]
                mem_state["active_material_ids"] = mids[:6]
                lse = dict(mem_state.get("last_sourcing_evaluation") or {})
                lse["selected_vendor_id"] = req.vendor_id
                mem_state["last_sourcing_evaluation"] = lse
                pending_ids = list(mem_state.get("pending_approval_ids") or [])
                if ap_id not in pending_ids:
                    pending_ids.insert(0, ap_id)
                mem_state["pending_approval_ids"] = pending_ids[:6]
                runtime.orchestrator.store.upsert_conversation_memory(
                    req.conversation_id,
                    user_id=uid,
                    session_id=req.session_id,
                    state=mem_state,
                )
                runtime.orchestrator.store.append_message(
                    f"MSG-{uuid.uuid4().hex[:10].upper()}",
                    req.conversation_id,
                    role="assistant",
                    content=resp.answer_text,
                    payload=payload,
                )
            return payload

    @router.post("/api/chat/sourcing/confirm-po")
    def confirm_chat_po(
        req: ChatSourcingActionRequest,
        authorization: Optional[str] = Header(default=None),
        x_user_id: Optional[str] = Header(default=None),
        x_vendor_id: Optional[str] = Header(default=None),
    ) -> dict[str, Any]:
        import uuid
        from src.chat.handlers import stable_id as _stable_id
        from src.project.service import confidence_word
        from src.schemas.chat import ChatQueryResponse
        from src.schemas.common import ConfidenceAssessment, SourceCitation
        from src.sourcing.chat_handler import _effective_sourcing_date
        from src.sourcing.cost_and_delivery import evaluate_delivery_and_stock, evaluate_landed_cost
        from src.utils.formatting import format_indian_date, format_inr

        if not req.confirmed:
            raise HTTPException(status_code=400, detail="Explicit user approval (`confirmed=true`) is required to issue a Purchase Order.")
        uid = _resolve_uid(authorization, x_user_id)
        mem = _verify_client_conv(uid, req.conversation_id, x_vendor_id)
        with runtime._lock:
            eco = _eco()
            skus = eco.list_catalog(vendor_id=req.vendor_id, material_id=req.material_id)
            cand_sku = next((s for s in skus if s["sku_id"] == req.sku_id), None)
            if not cand_sku:
                raise HTTPException(status_code=404, detail=f"Catalog SKU '{req.sku_id}' not found.")
            active_sr = (mem or {}).get("active_sourcing_req") or {}
            qty = int(req.quantity or active_sr.get("quantity") or cand_sku.get("moq") or 1)
            eff_dt = _effective_sourcing_date("2026-08-10")
            cost_res = evaluate_landed_cost(cand_sku, qty, max_budget_inr=(req.max_budget_inr or active_sr.get("max_budget_inr")), as_of_date=eff_dt)
            del_res = evaluate_delivery_and_stock(cand_sku, qty, required_delivery_date=(req.required_delivery_date or active_sr.get("required_delivery_date")), as_of_date=eff_dt)
            if cost_res["quotation_expired"] or del_res.get("past_delivery_date_rejected"):
                raise HTTPException(status_code=400, detail="Cannot confirm PO: pricing or delivery commitment expired; refresh quotation first.")
            idem = req.idempotency_key or f"po_confirm|{req.conversation_id or req.session_id}|{req.vendor_id}|{req.sku_id}|{qty}"
            ap_id = _stable_id("APPO", f"po_preview|{req.conversation_id or req.session_id}|{req.vendor_id}|{req.sku_id}|{qty}")
            po_res = eco.create_idempotent_po(
                user_id=uid,
                vendor_id=req.vendor_id,
                material_id=req.material_id,
                sku_id=req.sku_id,
                quantity=qty,
                unit_price_inr=cost_res["unit_price_inr"],
                tax_rate_pct=cost_res["tax_rate_pct"],
                freight_inr=cost_res["transportation_charge_inr"],
                promised_delivery_date=del_res["estimated_delivery_date"],
                idempotency_key=idem,
                rfq_id=req.rfq_id,
                quote_id=req.quote_id,
            )
            if runtime.orchestrator.store.get_approval(ap_id):
                runtime.orchestrator.store.decide_approval(ap_id, status="APPROVED", human_note=f"Confirmed PO {po_res['po_id']} by user")

            msg_txt = (
                f"Existing Purchase Order **`{po_res['po_id']}`** preserved (duplicate suppressed)."
                if po_res["duplicate_suppressed"]
                else f"**Confirmed & Issued Purchase Order `{po_res['po_id']}`** to **{cand_sku.get('vendor_name') or req.vendor_id}** (`{req.sku_id}`) for **{qty} unit(s)** totaling **{format_inr(po_res['total_amount_inr'])}**, target delivery **{format_indian_date(del_res['estimated_delivery_date'])}**."
            )
            resp = ChatQueryResponse(
                currency="INR",
                query_id=f"POCNF-{uuid.uuid4().hex[:8].upper()}",
                session_id=req.session_id,
                conversation_id=req.conversation_id,
                intent="product_sourcing",
                intent_confidence=0.99,
                scope_note=f"po_confirmed|{po_res['po_id']}",
                answer_text=msg_txt,
                po_preview={
                    "po_id": po_res["po_id"],
                    "status": po_res["status"],
                    "duplicate_suppressed": po_res["duplicate_suppressed"],
                    "vendor_id": req.vendor_id,
                    "vendor_name": cand_sku.get("vendor_name") or req.vendor_id,
                    "material_id": req.material_id,
                    "sku_id": req.sku_id,
                    "quantity": qty,
                    "total_landed_cost_inr": po_res["total_amount_inr"],
                    "promised_delivery_date": del_res["estimated_delivery_date"],
                },
                pending_count=_chat_svc().get_pending(req.session_id).count,
                citations=[SourceCitation(source_type="postgres", document="eco_purchase_orders", locator=f"po_id={po_res['po_id']}", excerpt=msg_txt, verified=True)],
                confidence=ConfidenceAssessment(score=0.98, rationale="Idempotent PO persisted to Supabase eco_purchase_orders with explicit user confirmation.", missing_data=[], requires_human_handoff=False),
                confidence_label=confidence_word(0.98),
            )
            payload = resp.model_dump()
            if req.conversation_id:
                mem_state = dict(mem) if isinstance(mem, dict) else {
                    "conversation_id": req.conversation_id,
                    "user_id": uid,
                    "session_id": req.session_id,
                }
                mem_state["last_po_preview"] = po_preview
                mem_state["selected_offer"] = po_preview
                vids = [str(req.vendor_id).upper()] + [v for v in (mem_state.get("active_vendor_ids") or []) if v != str(req.vendor_id).upper()]
                vnames = [str(po_preview["vendor_name"])] + [vn for vn in (mem_state.get("active_vendor_names") or []) if vn != str(po_preview["vendor_name"])]
                mids = [str(req.material_id).upper()] + [m for m in (mem_state.get("active_material_ids") or []) if m != str(req.material_id).upper()]
                mem_state["active_vendor_ids"] = vids[:6]
                mem_state["active_vendor_names"] = vnames[:6]
                mem_state["active_material_ids"] = mids[:6]
                lse = dict(mem_state.get("last_sourcing_evaluation") or {})
                lse["selected_vendor_id"] = req.vendor_id
                mem_state["last_sourcing_evaluation"] = lse
                pending_ids = list(mem_state.get("pending_approval_ids") or [])
                if ap_id not in pending_ids:
                    pending_ids.insert(0, ap_id)
                mem_state["pending_approval_ids"] = pending_ids[:6]
                runtime.orchestrator.store.upsert_conversation_memory(
                    req.conversation_id,
                    user_id=uid,
                    session_id=req.session_id,
                    state=mem_state,
                )
                runtime.orchestrator.store.append_message(
                    f"MSG-{uuid.uuid4().hex[:10].upper()}",
                    req.conversation_id,
                    role="assistant",
                    content=resp.answer_text,
                    payload=payload,
                )
            return {**po_res, "chat_response": payload}

    return router
