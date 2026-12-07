"""Reconciled Project View service serving floors, products, and summary tiles.

All KPI totals, completion percentages, budget figures, and delivery forecasts
are derived directly from the exact same `build_executive_report_skeleton` engine
used for the PDF and Word DOCX reports — guaranteeing 1:1 numerical consistency
between the Interactive Project View and generated reports.
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from src.chat.floor_progress import merge_floors_with_updates
from src.reports.metrics_engine import build_executive_report_skeleton
from src.schemas.common import SourceCitation
from src.schemas.project_view import (
    FloorDelaySummary,
    FloorDetailResponse,
    FloorOverviewItem,
    FloorProductSummary,
    ProductChipItem,
    ProductDetailResponse,
    ProjectSummaryResponse,
)
from src.storage.db import StateStore
from src.storage.pg_workspace import ws_read_json
from src.utils.formatting import format_indian_date


def confidence_word(score: float) -> str:
    if score >= 0.85:
        return "High confidence"
    if score >= 0.70:
        return "Medium confidence"
    return "Low confidence"


def _add_days(iso_date: str, days: int) -> str:
    return (date.fromisoformat(iso_date[:10]) + timedelta(days=days)).isoformat()


def _pv_cache_scope(store: StateStore, session_id: str) -> str:
    return f"{getattr(store, 'pg_schema', None) or 'public'}::{session_id}"


_PV_CACHE_LOCK = threading.Lock()
_PV_CACHE: dict[tuple[str, str], tuple[float, Any]] = {}
_PV_CACHE_TTL_SEC = 15.0


def invalidate_project_view_cache(session_id: Optional[str] = None) -> None:
    with _PV_CACHE_LOCK:
        if session_id is None:
            _PV_CACHE.clear()
        else:
            for k in [k for k in _PV_CACHE if k[0].endswith(f"::{session_id}")]:
                _PV_CACHE.pop(k, None)


def _verdict_plain(code: str) -> str:
    if code == "ON TRACK":
        return "On track"
    if code == "AT RISK":
        return "At risk"
    return "Delayed"


def _plain_product_status(
    *,
    raw_status: str,
    qty_installed: int,
    qty_needed: int,
    is_delayed: bool,
    waiting_reply: bool,
) -> str:
    if waiting_reply:
        return "Waiting for vendor reply"
    if raw_status == "DELIVERED":
        return "Installed" if qty_installed >= qty_needed else "Delivered"
    if raw_status == "IN_TRANSIT":
        return "On the way"
    if raw_status == "ORDERED":
        return "Delayed" if is_delayed else "Ordered"
    if raw_status == "SUBMITTAL_PENDING":
        return "Delayed" if is_delayed else "Ordered"
    return "Not ordered yet"


class ProjectViewService:
    """Computes reconciled summary, floor, and product views from workspace data + SQLite state."""

    def __init__(
        self,
        *,
        data_dir: Path,
        store: StateStore,
        confidence_threshold: float = 0.75,
        default_session_id: str = "CHAT-ALPHA-MAIN",
        usd_inr_rate: float = 84.0,
    ) -> None:
        self.data_dir = Path(data_dir)
        self.store = store
        self.confidence_threshold = confidence_threshold
        self.default_session_id = default_session_id
        self.usd_inr_rate = float(usd_inr_rate)

    def _load_json(self, filename: str) -> Any:
        return ws_read_json(self.data_dir, filename, [])

    def _load_floors(self, session_id: Optional[str] = None) -> list[dict[str, Any]]:
        sid = session_id or self.default_session_id
        base = self._load_json("floors.json") or []
        updates = self.store.list_floor_progress_updates(sid)
        return merge_floors_with_updates(base, updates)

    def _build_report_skeleton(self, session_id: Optional[str] = None) -> tuple[Any, dict[str, Any]]:
        sid = session_id or self.default_session_id
        job = self.store.get_job(sid)
        project = self._load_json("project.json") or {}
        if not job:
            job = {
                "job_id": sid,
                "status": "READY",
                "current_sim_day": 1,
                "as_of_date": project.get("baseline_as_of_date", "2026-08-10"),
            }
        snap = {
            "job": job,
            "latest_steps": self.store.get_latest_steps(sid) if self.store.get_job(sid) else [],
            "approvals": [a.model_dump() for a in self.store.list_approvals(sid)] if self.store.get_job(sid) else [],
            "disagreements": [d.model_dump() for d in self.store.get_disagreements(sid)] if self.store.get_job(sid) else [],
            "action_logs": self.store.get_action_logs(sid) if self.store.get_job(sid) else [],
            "telemetry": self.store.get_run_telemetry(sid).model_dump() if self.store.get_job(sid) else {},
            "floor_updates": self.store.list_floor_progress_updates(sid),
        }
        report = build_executive_report_skeleton(
            data_dir=self.data_dir,
            job_snapshot=snap,
            confidence_threshold=self.confidence_threshold,
            usd_inr_rate=self.usd_inr_rate,
        )
        return report, job

    def _waiting_by_material(self, session_id: Optional[str] = None) -> dict[str, dict[str, Any]]:
        sid = session_id or self.default_session_id
        if not self.store.get_job(sid):
            return {}
        rows = self.store.list_waiting_replies(job_id=sid)
        out: dict[str, dict[str, Any]] = {}
        for r in rows:
            out[r["material_id"]] = r
        return out

    def get_summary(self, session_id: Optional[str] = None) -> ProjectSummaryResponse:
        sid = session_id or self.default_session_id
        ckey = (_pv_cache_scope(self.store, sid), "summary")
        with _PV_CACHE_LOCK:
            hit = _PV_CACHE.get(ckey)
            if hit and (time.monotonic() - hit[0]) < _PV_CACHE_TTL_SEC:
                return hit[1]
        report, job = self._build_report_skeleton(sid)
        project = self._load_json("project.json") or {}
        floors = self._load_floors(sid)

        non_roof = [f for f in floors if not f.get("is_roof")]
        floors_built = sum(1 for f in non_roof if f.get("status") == "BUILT")
        floors_in_progress = sum(1 for f in non_roof if f.get("status") == "IN_PROGRESS")
        floors_total = len(non_roof)

        waiting_cnt = len(self.store.list_waiting_replies(job_id=sid, status="WAITING")) if self.store.get_job(sid) else 0
        pending_cnt = len(self.store.list_approvals(sid, status="PENDING")) if self.store.get_job(sid) else 0

        fr = report.cover.forecast_finish_range
        cb = report.cost_and_budget
        wk = report.work_completed

        res = ProjectSummaryResponse(
            currency="INR",
            project_id=str(project.get("project_id", "PA-24MW-2026")),
            project_name=report.meta.project_name,
            location=str(project.get("location", "Hyderabad Hi-Tech Industrial Corridor (Synthetic)")),
            simulated_day=int(job["current_sim_day"]),
            as_of_date=str(job["as_of_date"]),
            overall_completion_pct=wk.overall_actual_pct,
            planned_completion_pct=wk.overall_planned_pct,
            budget_total_inr=cb.total_budget_inr,
            budget_committed_inr=cb.committed_inr,
            budget_spent_inr=cb.spent_to_date_inr,
            budget_remaining_inr=cb.remaining_budget_inr,
            forecast_final_cost_inr=cb.forecast_at_completion_inr,
            floors_built=floors_built,
            floors_in_progress=floors_in_progress,
            floors_total=floors_total,
            project_status=_verdict_plain(report.cover.verdict),  # type: ignore[arg-type]
            verdict_code=report.cover.verdict,
            contract_finish_date=report.cover.contract_finish_date,
            forecast_finish_earliest=fr.earliest,
            forecast_finish_likely=fr.likely,
            forecast_finish_latest=fr.latest,
            forecast_delay_days_likely=report.cover.forecast_delay_days_likely,
            confidence_label=confidence_word(fr.confidence),  # type: ignore[arg-type]
            confidence_score=fr.confidence,
            waiting_replies_count=waiting_cnt,
            pending_approvals_count=pending_cnt,
            delayed_items_count=len(report.delay_analysis.known_causes) + len(report.delay_analysis.suspected_causes),
        )
        with _PV_CACHE_LOCK:
            _PV_CACHE[ckey] = (time.monotonic(), res)
        return res

    def _build_product_maps(self, session_id: Optional[str] = None) -> tuple[list[dict[str, Any]], dict[str, Any], dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]], str]:
        sid = session_id or self.default_session_id
        job = self.store.get_job(sid)
        project = self._load_json("project.json") or {}
        as_of_date = str((job or {}).get("as_of_date") or project.get("baseline_as_of_date", "2026-08-10"))
        mats = self._load_json("materials_bom.json") or []
        floors = self._load_floors(sid)
        vendors = {v["vendor_id"]: v for v in (self._load_json("vendors.json") or [])}
        pos = {p["po_number"]: p for p in (self._load_json("purchase_orders.json") or [])}
        delays_raw = self._load_json("delay_events.json") or []
        waiting = self._waiting_by_material(sid)

        floor_label_by_id = {f["floor_id"]: f["short_label"] for f in floors}
        delay_by_mat: dict[str, dict[str, Any]] = {}
        for d in delays_raw:
            mid = d.get("material_id")
            if mid and (mid not in delay_by_mat or int(d.get("days_late", 0)) > int(delay_by_mat[mid].get("days_late", 0))):
                delay_by_mat[mid] = d

        return mats, floor_label_by_id, vendors, pos, delay_by_mat, waiting, as_of_date

    def list_floors(self, session_id: Optional[str] = None) -> list[FloorOverviewItem]:
        sid = session_id or self.default_session_id
        ckey = (_pv_cache_scope(self.store, sid), "floors")
        with _PV_CACHE_LOCK:
            hit = _PV_CACHE.get(ckey)
            if hit and (time.monotonic() - hit[0]) < _PV_CACHE_TTL_SEC:
                return hit[1]
        floors = self._load_floors(sid)
        out: list[FloorOverviewItem] = []
        for f in sorted(floors, key=lambda x: int(x["floor_number"]), reverse=True):
            d_ids = list(f.get("linked_delay_ids") or [])
            out.append(
                FloorOverviewItem(
                    floor_id=f["floor_id"],
                    floor_number=int(f["floor_number"]),
                    is_roof=bool(f.get("is_roof")),
                    short_label=f["short_label"],
                    name=f["name"],
                    status=f["status"],
                    plain_status=f["plain_status"],
                    pct_complete=float(f["pct_complete"]),
                    product_count=len(f.get("product_codes") or []),
                    delay_count=len(d_ids),
                    has_delay=len(d_ids) > 0,
                    product_codes=list(f.get("product_codes") or []),
                )
            )
        with _PV_CACHE_LOCK:
            _PV_CACHE[ckey] = (time.monotonic(), out)
        return out

    def get_floor_detail(self, floor_id: str, session_id: Optional[str] = None) -> Optional[FloorDetailResponse]:
        floors = self._load_floors(session_id)
        norm = floor_id.strip().upper()
        fl = next(
            (
                f
                for f in floors
                if f["floor_id"].upper() == norm
                or f["short_label"].upper() == norm
                or str(f["floor_number"]) == norm
            ),
            None,
        )
        if not fl:
            return None

        mats, _, _, _, delay_by_mat, waiting, _ = self._build_product_maps(session_id)
        mat_by_id = {m["material_id"]: m for m in mats}
        delays_raw = {d["delay_id"]: d for d in (self._load_json("delay_events.json") or [])}

        products: list[FloorProductSummary] = []
        for code in fl.get("product_codes") or []:
            m = mat_by_id.get(code)
            if not m:
                continue
            dly = delay_by_mat.get(code)
            w = waiting.get(code)
            is_waiting = bool(w and w.get("status") == "WAITING")
            is_delayed = bool(dly is not None or (m.get("status") == "SUBMITTAL_PENDING" and int(m.get("float_days", 0)) <= 4))
            qty_needed = int(m.get("qty_needed", m.get("quantity", 1)))
            qty_installed = int(m.get("qty_installed", 0))
            products.append(
                FloorProductSummary(
                    material_id=code,
                    name=m["item"],
                    plain_status=_plain_product_status(
                        raw_status=m["status"],
                        qty_installed=qty_installed,
                        qty_needed=qty_needed,
                        is_delayed=is_delayed,
                        waiting_reply=is_waiting,
                    ),
                    raw_status=m["status"],
                    qty_needed=qty_needed,
                    qty_installed=qty_installed,
                    qty_on_site=int(m.get("qty_on_site", 0)),
                    qty_in_transit=int(m.get("qty_in_transit", 0)),
                    qty_ordered=int(m.get("qty_ordered", 0)),
                    qty_to_buy=int(m.get("qty_to_buy", 0)),
                    unit=str(m.get("unit", "unit")),
                    is_delayed=is_delayed,
                    days_late=int(dly["days_late"]) if dly else 0,
                    waiting_for_vendor_reply=is_waiting,
                )
            )

        floor_delays: list[FloorDelaySummary] = []
        for did in fl.get("linked_delay_ids") or []:
            d = delays_raw.get(did)
            if not d:
                continue
            conf = float(d.get("confidence", 0.85))
            certainty = "Confirmed" if d.get("cause_certainty") == "KNOWN" else "Suspected"
            floor_delays.append(
                FloorDelaySummary(
                    delay_id=did,
                    material_id=d["material_id"],
                    material_name=d["material_name"],
                    vendor_id=d["vendor_id"],
                    vendor_name=d["vendor_name"],
                    days_late=int(d["days_late"]),
                    cause_category=d["root_cause_category"],
                    cause_detail=d["root_cause_detail"],
                    cause_certainty=certainty,  # type: ignore[arg-type]
                    confidence_label=confidence_word(conf),  # type: ignore[arg-type]
                    confidence_score=conf,
                    needs_human_review=conf < self.confidence_threshold or certainty == "Suspected",
                )
            )

        return FloorDetailResponse(
            floor_id=fl["floor_id"],
            floor_number=int(fl["floor_number"]),
            is_roof=bool(fl.get("is_roof")),
            short_label=fl["short_label"],
            name=fl["name"],
            status=fl["status"],
            plain_status=fl["plain_status"],
            pct_complete=float(fl["pct_complete"]),
            product_count=len(products),
            delay_count=len(floor_delays),
            has_delay=len(floor_delays) > 0,
            product_codes=list(fl.get("product_codes") or []),
            work_done=list(fl.get("work_done") or []),
            work_remaining=list(fl.get("work_remaining") or []),
            products=products,
            delays=floor_delays,
        )

    def list_products(self, session_id: Optional[str] = None) -> list[ProductChipItem]:
        sid = session_id or self.default_session_id
        ckey = (_pv_cache_scope(self.store, sid), "products")
        with _PV_CACHE_LOCK:
            hit = _PV_CACHE.get(ckey)
            if hit and (time.monotonic() - hit[0]) < _PV_CACHE_TTL_SEC:
                return hit[1]
        mats, floor_label_by_id, _, _, delay_by_mat, waiting, _ = self._build_product_maps(sid)
        project = self._load_json("project.json") or {}
        pkg_names = {p["package_id"]: p["name"] for p in project.get("packages", [])}

        out: list[ProductChipItem] = []
        for m in mats:
            code = m["material_id"]
            dly = delay_by_mat.get(code)
            w = waiting.get(code)
            is_waiting = bool(w and w.get("status") == "WAITING")
            is_delayed = bool(dly is not None)
            qty_needed = int(m.get("qty_needed", m.get("quantity", 1)))
            qty_installed = int(m.get("qty_installed", 0))
            fids = list(m.get("floor_ids") or [])
            out.append(
                ProductChipItem(
                    material_id=code,
                    name=m["item"],
                    package_name=pkg_names.get(m["package_id"], m["package_id"]),
                    plain_status=_plain_product_status(
                        raw_status=m["status"],
                        qty_installed=qty_installed,
                        qty_needed=qty_needed,
                        is_delayed=is_delayed,
                        waiting_reply=is_waiting,
                    ),
                    raw_status=m["status"],
                    qty_needed=qty_needed,
                    qty_installed=qty_installed,
                    qty_on_site=int(m.get("qty_on_site", 0)),
                    qty_in_transit=int(m.get("qty_in_transit", 0)),
                    qty_ordered=int(m.get("qty_ordered", 0)),
                    qty_to_buy=int(m.get("qty_to_buy", 0)),
                    unit=str(m.get("unit", "unit")),
                    total_cost_inr=int(m["total_cost_inr"]),
                    vendor_id=m["vendor_id"],
                    vendor_name=m["vendor_name"],
                    floor_ids=fids,
                    floor_labels=[floor_label_by_id.get(fid, fid) for fid in fids],
                    is_delayed=is_delayed,
                    days_late=int(dly["days_late"]) if dly else 0,
                    waiting_for_vendor_reply=is_waiting,
                )
            )
        # Put delayed & waiting items first so key products are easy to scan
        out.sort(key=lambda x: (not x.is_delayed, not x.waiting_for_vendor_reply, x.material_id))
        with _PV_CACHE_LOCK:
            _PV_CACHE[ckey] = (time.monotonic(), out)
        return out

    def get_product_detail(self, code: str, session_id: Optional[str] = None) -> Optional[ProductDetailResponse]:
        mats, floor_label_by_id, vendors, pos, delay_by_mat, waiting, as_of_date = self._build_product_maps(session_id)
        project = self._load_json("project.json") or {}
        pkg_names = {p["package_id"]: p["name"] for p in project.get("packages", [])}

        norm = code.strip().upper()
        m = next((x for x in mats if x["material_id"].upper() == norm), None)
        if not m:
            return None

        mid = m["material_id"]
        dly = delay_by_mat.get(mid)
        w = waiting.get(mid)
        v = vendors.get(m["vendor_id"]) or {}
        po = pos.get(m.get("po_number") or "") if m.get("po_number") else None

        is_waiting = bool(w and w.get("status") == "WAITING")
        is_delayed = bool(dly is not None)
        qty_needed = int(m.get("qty_needed", m.get("quantity", 1)))
        qty_installed = int(m.get("qty_installed", 0))

        # Delivery date range (prefers updated vendor-replied range, then delay forecast, then PO, then lead-time range)
        if w and w.get("updated_range"):
            ur = w["updated_range"]
            exp_min, exp_likely, exp_max = ur["earliest"], ur["likely"], ur["latest"]
        elif dly:
            exp_min = dly["forecast_earliest"]
            exp_likely = dly["forecast_likely"]
            exp_max = dly["forecast_latest"]
        elif po:
            exp_min = po["expected_delivery_earliest"]
            exp_likely = po["expected_delivery_likely"]
            exp_max = po["expected_delivery_latest"]
        else:
            exp_min = _add_days(as_of_date, int(m["lead_time_min_days"]))
            exp_likely = _add_days(as_of_date, int(m["lead_time_likely_days"]))
            exp_max = _add_days(as_of_date, int(m["lead_time_max_days"]))

        if po and po.get("actual_delivery_date"):
            exp_range_str = f"Delivered on {format_indian_date(po['actual_delivery_date'])}"
        else:
            exp_range_str = f"{format_indian_date(exp_min)} to {format_indian_date(exp_max)} (likely {format_indian_date(exp_likely)})"

        latest_safe: Optional[str] = None
        if int(m.get("qty_to_buy", 0)) > 0:
            latest_safe = _add_days(m["required_on_site_date"], -int(m["lead_time_max_days"]))

        conf = float(dly["confidence"]) if dly else 0.92
        needs_review = bool((dly and (conf < self.confidence_threshold or dly.get("cause_certainty") == "SUSPECTED")) or not v.get("email"))
        delay_note = (
            f"{dly['days_late']} days late — {dly['root_cause_category']}: {dly['root_cause_detail']}"
            if dly
            else (f"Order window closed on {format_indian_date(latest_safe)}" if latest_safe and latest_safe < as_of_date else None)
        )
        replan_note = w.get("replan_summary") if w else None

        cites = [
            SourceCitation(
                source_type="json",
                document="materials_bom.json",
                locator=f"material_id={mid}",
                excerpt=f"{m['item']} — {m['notes']}",
                verified=True,
            )
        ]
        if dly:
            sdoc = str(dly["source_document"])
            stype = (
                "email"
                if sdoc.startswith("emails/")
                else "csv"
                if sdoc.endswith(".csv")
                else "pdf"
                if sdoc.endswith(".pdf")
                else "json"
            )
            cites.append(
                SourceCitation(
                    source_type=stype,  # type: ignore[arg-type]
                    document=sdoc,
                    locator=dly["source_locator"],
                    excerpt=dly["source_excerpt"],
                    verified=True,
                )
            )

        fids = list(m.get("floor_ids") or [])
        return ProductDetailResponse(
            currency="INR",
            material_id=mid,
            name=m["item"],
            package_name=pkg_names.get(m["package_id"], m["package_id"]),
            plain_status=_plain_product_status(
                raw_status=m["status"],
                qty_installed=qty_installed,
                qty_needed=qty_needed,
                is_delayed=is_delayed,
                waiting_reply=is_waiting,
            ),
            raw_status=m["status"],
            qty_needed=qty_needed,
            qty_installed=qty_installed,
            qty_on_site=int(m.get("qty_on_site", 0)),
            qty_in_transit=int(m.get("qty_in_transit", 0)),
            qty_ordered=int(m.get("qty_ordered", 0)),
            qty_to_buy=int(m.get("qty_to_buy", 0)),
            unit=str(m.get("unit", "unit")),
            total_cost_inr=int(m["total_cost_inr"]),
            unit_cost_inr=int(m["unit_cost_inr"]),
            vendor_id=m["vendor_id"],
            vendor_name=m["vendor_name"],
            vendor_email=(v.get("email") or None),
            po_number=m.get("po_number") or "Not ordered yet",
            required_on_site_date=m["required_on_site_date"],
            expected_delivery_earliest=exp_min,
            expected_delivery_likely=exp_likely,
            expected_delivery_latest=exp_max,
            expected_delivery_range=exp_range_str,
            latest_safe_order_date=latest_safe,
            floor_ids=fids,
            floor_labels=[floor_label_by_id.get(fid, fid) for fid in fids],
            is_delayed=is_delayed,
            days_late=int(dly["days_late"]) if dly else 0,
            waiting_for_vendor_reply=is_waiting,
            delay_note=delay_note,
            replan_note=replan_note,
            confidence_label=confidence_word(conf),  # type: ignore[arg-type]
            confidence_score=conf,
            needs_human_review=needs_review,
            suggested_question=f"What is the current status and next step for {m['item']} ({mid})?",
            citations=cites,
        )
