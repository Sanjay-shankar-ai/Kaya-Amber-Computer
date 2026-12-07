"""PostgreSQL storage operations for the interconnected client + vendor procurement ecosystem."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from typing import Any, Optional

from src.data.ecosystem_seed import generate_ecosystem_bundle
from src.schemas.common import utc_now_iso
from src.storage.db import StateStore


class EcosystemStore:
    """Authoritative PostgreSQL reader/writer for organizations, materials, vendor catalogs,
    RFQs, quotations, POs, shipments, inspections, invoices, payments, delays, and sourcing requests."""

    def __init__(self, store: StateStore, data_dir: Path | str) -> None:
        self.store = store
        self.data_dir = Path(data_dir)
        self._seeded_checked = False

    def ensure_seeded(self, force_reset: bool = False) -> dict[str, int]:
        """Seed eco_* tables deterministically if empty (or on explicit reset)."""
        if self._seeded_checked and not force_reset:
            return {}
        conn = self.store._connect()
        try:
            row = conn.execute("SELECT COUNT(*) AS cnt FROM eco_materials").fetchone()
            existing = int(row["cnt"] if isinstance(row, dict) else row[0])
        finally:
            conn.close()

        if existing > 0 and not force_reset:
            self._seeded_checked = True
            return {"existing_materials": existing}

        seed_path = self.data_dir / "ecosystem_seed.json"
        if seed_path.exists() and not force_reset:
            bundle = json.loads(seed_path.read_text(encoding="utf-8"))
        else:
            bundle = generate_ecosystem_bundle(seed=42)
            seed_path.parent.mkdir(parents=True, exist_ok=True)
            seed_path.write_text(json.dumps(bundle, indent=2), encoding="utf-8")

        counts = self._bulk_insert_bundle(bundle, clear_existing=force_reset)
        self._seeded_checked = True
        return counts

    def _bulk_insert_bundle(self, bundle: dict[str, Any], *, clear_existing: bool = False) -> dict[str, int]:
        counts: dict[str, int] = {}
        with self.store.transaction() as conn:
            if clear_existing:
                for tbl in (
                    "eco_communications",
                    "eco_delay_events",
                    "eco_payments",
                    "eco_invoices",
                    "eco_inspections",
                    "eco_shipments",
                    "eco_po_lines",
                    "eco_purchase_orders",
                    "eco_quotations",
                    "eco_rfqs",
                    "eco_purchase_requisitions",
                    "eco_vendor_catalog",
                    "eco_materials",
                    "eco_vendors",
                    "eco_warehouses",
                    "eco_departments",
                    "eco_organizations",
                ):
                    conn.execute(f"DELETE FROM {tbl}")

            conn.executemany(
                "INSERT INTO eco_organizations (org_id, org_name, industry, headquarters, currency, synthetic_tag) VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT (org_id) DO NOTHING",
                [(o["org_id"], o["org_name"], o["industry"], o["headquarters"], o["currency"], o["synthetic_tag"]) for o in bundle["organizations"]],
            )
            conn.executemany(
                "INSERT INTO eco_departments (dept_id, org_id, dept_name, manager_name, allocated_budget_inr, committed_budget_inr, spent_budget_inr, synthetic_tag) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (dept_id) DO NOTHING",
                [(d["dept_id"], d["org_id"], d["dept_name"], d["manager_name"], d["allocated_budget_inr"], d["committed_budget_inr"], d["spent_budget_inr"], d.get("synthetic_tag", "SYNTHETIC_DEMO")) for d in bundle["departments"]],
            )
            conn.executemany(
                "INSERT INTO eco_warehouses (warehouse_id, org_id, name, city, region, capacity_utilization_pct, manager_name, synthetic_tag) VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (warehouse_id) DO NOTHING",
                [(w["warehouse_id"], w["org_id"], w["name"], w["city"], w["region"], w["capacity_utilization_pct"], w["manager_name"], w.get("synthetic_tag", "SYNTHETIC_DEMO")) for w in bundle["warehouses"]],
            )
            conn.executemany(
                """INSERT INTO eco_vendors (
                    vendor_id, company_name, supplier_category, city, country, contact_name, email, phone,
                    approved_status, certifications_json, manufacturing_capabilities_json, service_regions_json,
                    payment_terms, contract_ref, risk_classification, response_time_hours, after_sales_score,
                    on_time_delivery_pct, avg_delay_days, quality_acceptance_pct, rejection_rate_pct,
                    order_fulfillment_pct, historical_order_count, complaints_count, synthetic_tag
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (vendor_id) DO NOTHING""",
                [(
                    v["vendor_id"], v["company_name"], v["supplier_category"], v["city"], v["country"],
                    v["contact_name"], v["email"], v["phone"], v["approved_status"],
                    json.dumps(v["certifications"]), json.dumps(v["manufacturing_capabilities"]), json.dumps(v["service_regions"]),
                    v["payment_terms"], v["contract_ref"], v["risk_classification"], v["response_time_hours"],
                    v["after_sales_score"], v["on_time_delivery_pct"], v["avg_delay_days"],
                    v["quality_acceptance_pct"], v["rejection_rate_pct"], v["order_fulfillment_pct"],
                    v["historical_order_count"], v["complaints_count"], v["synthetic_tag"],
                ) for v in bundle["vendors"]],
            )
            conn.executemany(
                """INSERT INTO eco_materials (
                    material_id, material_name, category, sub_category, unit, specifications_json,
                    material_grade, dimensions, standards_json, certifications_required_json,
                    required_quantity, required_delivery_date, current_inventory, safety_stock, reorder_level,
                    warehouse_id, dept_id, criticality, approved_substitutes_json, benchmark_unit_price_inr, synthetic_tag
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (material_id) DO NOTHING""",
                [(
                    m["material_id"], m["material_name"], m["category"], m["sub_category"], m["unit"],
                    json.dumps(m["specifications"]), m["material_grade"], m["dimensions"],
                    json.dumps(m["standards"]), json.dumps(m["certifications_required"]),
                    m["required_quantity"], m["required_delivery_date"], m["current_inventory"],
                    m["safety_stock"], m["reorder_level"], m["warehouse_id"], m["dept_id"],
                    m["criticality"], json.dumps(m["approved_substitutes"]), m["benchmark_unit_price_inr"], m["synthetic_tag"],
                ) for m in bundle["materials"]],
            )
            conn.executemany(
                """INSERT INTO eco_vendor_catalog (
                    sku_id, vendor_id, material_id, vendor_sku, product_name, category, manufacturer,
                    model_number, specifications_json, material_grade, dimensions, certifications_json,
                    quality_standards_json, available_stock, reserved_stock, moq, max_supply_capacity,
                    unit_price_inr, discount_tiers_json, tax_rate_pct, transportation_charge_inr,
                    installation_charge_inr, lead_time_days, expedited_available, expedited_lead_time_days,
                    expedited_surcharge_inr, estimated_delivery_date, warranty_months, return_policy,
                    payment_terms, quotation_valid_until, partial_delivery_allowed, delivery_confidence,
                    updated_at, synthetic_tag
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (sku_id) DO NOTHING""",
                [(
                    s["sku_id"], s["vendor_id"], s["material_id"], s["vendor_sku"], s["product_name"],
                    s["category"], s["manufacturer"], s["model_number"], json.dumps(s["specifications"]),
                    s["material_grade"], s["dimensions"], json.dumps(s["certifications"]), json.dumps(s["quality_standards"]),
                    s["available_stock"], s["reserved_stock"], s["moq"], s["max_supply_capacity"],
                    s["unit_price_inr"], json.dumps(s["discount_tiers"]), s["tax_rate_pct"], s["transportation_charge_inr"],
                    s["installation_charge_inr"], s["lead_time_days"], s["expedited_available"], s["expedited_lead_time_days"],
                    s["expedited_surcharge_inr"], s["estimated_delivery_date"], s["warranty_months"], s["return_policy"],
                    s["payment_terms"], s["quotation_valid_until"], s["partial_delivery_allowed"],
                    s["delivery_confidence"], s["updated_at"], s["synthetic_tag"],
                ) for s in bundle["vendor_catalog"]],
            )
            conn.executemany(
                "INSERT INTO eco_purchase_requisitions VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (pr_id) DO NOTHING",
                [(pr["pr_id"], pr["dept_id"], pr["material_id"], pr["warehouse_id"], pr["requested_by"], pr["quantity"], pr["unit"], pr["budget_limit_inr"], pr["required_date"], pr["priority"], pr["status"], pr["created_at"], pr["synthetic_tag"]) for pr in bundle["purchase_requisitions"]],
            )
            conn.executemany(
                "INSERT INTO eco_rfqs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (rfq_id) DO NOTHING",
                [(r["rfq_id"], r["pr_id"], r["material_id"], r["requested_by_user_id"], r["quantity"], r["budget_limit_inr"], r["deadline_date"], json.dumps(r["invited_vendor_ids"]), json.dumps(r["requirements"]), r["status"], r["created_at"], r["synthetic_tag"]) for r in bundle["rfqs"]],
            )
            conn.executemany(
                "INSERT INTO eco_quotations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (quote_id) DO NOTHING",
                [(q["quote_id"], q["rfq_id"], q["vendor_id"], q["material_id"], q["sku_id"], q["unit_price_inr"], q["quantity"], q["discount_pct"], q["tax_rate_pct"], q["transportation_charge_inr"], q["installation_charge_inr"], q["total_landed_cost_inr"], q["lead_time_days"], q["promised_delivery_date"], q["valid_until"], q["warranty_months"], q["is_alternative"], q["status"], q["notes"], q["created_at"], q["synthetic_tag"]) for q in bundle["quotations"]],
            )
            conn.executemany(
                "INSERT INTO eco_purchase_orders VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (po_id) DO NOTHING",
                [(p["po_id"], p["pr_id"], p["rfq_id"], p["quote_id"], p["dept_id"], p["vendor_id"], p["warehouse_id"], p["created_by_user_id"], p["order_date"], p["promised_delivery_date"], p["revised_delivery_date"], p["actual_delivery_date"], p["status"], p["vendor_acceptance"], p["subtotal_inr"], p["tax_inr"], p["freight_inr"], p["total_amount_inr"], p["payment_terms"], p["idempotency_key"], p["synthetic_tag"]) for p in bundle["purchase_orders"]],
            )
            conn.executemany(
                "INSERT INTO eco_po_lines VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (line_id) DO NOTHING",
                [(ln["line_id"], ln["po_id"], ln["material_id"], ln["sku_id"], ln["ordered_qty"], ln["dispatched_qty"], ln["received_qty"], ln["accepted_qty"], ln["rejected_qty"], ln["unit_price_inr"], ln["line_total_inr"]) for ln in bundle["po_lines"]],
            )
            conn.executemany(
                "INSERT INTO eco_shipments VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (shipment_id) DO NOTHING",
                [(sh["shipment_id"], sh["po_id"], sh["vendor_id"], sh["warehouse_id"], sh["tracking_number"], sh["carrier"], sh["dispatch_date"], sh["estimated_arrival_date"], sh["actual_arrival_date"], sh["dispatched_qty"], sh["status"], sh["is_partial"]) for sh in bundle["shipments"]],
            )
            conn.executemany(
                "INSERT INTO eco_inspections VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (inspection_id) DO NOTHING",
                [(ins["inspection_id"], ins["po_id"], ins["shipment_id"], ins["material_id"], ins["vendor_id"], ins["inspector_name"], ins["inspected_qty"], ins["passed_qty"], ins["failed_qty"], ins["result"], ins["defect_notes"], ins["inspected_at"]) for ins in bundle["inspections"]],
            )
            conn.executemany(
                "INSERT INTO eco_invoices VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (invoice_id) DO NOTHING",
                [(inv["invoice_id"], inv["po_id"], inv["vendor_id"], inv["invoice_date"], inv["due_date"], inv["subtotal_inr"], inv["tax_inr"], inv["freight_inr"], inv["total_amount_inr"], inv["paid_amount_inr"], inv["payment_status"], inv["discrepancy_flag"], inv["discrepancy_note"]) for inv in bundle["invoices"]],
            )
            conn.executemany(
                "INSERT INTO eco_payments VALUES (?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (payment_id) DO NOTHING",
                [(pay["payment_id"], pay["invoice_id"], pay["po_id"], pay["vendor_id"], pay["amount_inr"], pay["payment_date"], pay["payment_method"], pay["status"]) for pay in bundle["payments"]],
            )
            conn.executemany(
                "INSERT INTO eco_delay_events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (delay_id) DO NOTHING",
                [(dly["delay_id"], dly["po_id"], dly["material_id"], dly["vendor_id"], dly["original_promised_date"], dly["revised_delivery_date"], dly["delay_days"], dly["affected_quantity"], dly["root_cause_category"], dly["root_cause_detail"], dly["cause_certainty"], dly["business_impact"], dly["corrective_action"], dly["resolution_status"]) for dly in bundle["delay_events"]],
            )
            conn.executemany(
                "INSERT INTO eco_communications VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT (comm_id) DO NOTHING",
                [(cm["comm_id"], cm["vendor_id"], cm["po_id"], cm["rfq_id"], cm["material_id"], cm["direction"], cm["message_type"], cm["subject"], cm["body"], cm["thread_id"], cm["sent_at"]) for cm in bundle["communications"]],
            )
            for key in ("organizations", "departments", "warehouses", "vendors", "materials", "vendor_catalog", "purchase_requisitions", "rfqs", "quotations", "purchase_orders", "po_lines", "shipments", "inspections", "invoices", "payments", "delay_events", "communications"):
                counts[key] = len(bundle[key])
        return counts

    def _decode_json_cols(self, row: dict[str, Any]) -> dict[str, Any]:
        out = dict(row)
        for k in list(out.keys()):
            if k.endswith("_json") and isinstance(out[k], str):
                base = k[:-5]
                try:
                    out[base] = json.loads(out[k])
                except Exception:
                    out[base] = {}
        return out

    def list_materials(self, category: Optional[str] = None, search: Optional[str] = None) -> list[dict[str, Any]]:
        self.ensure_seeded()
        sql = "SELECT * FROM eco_materials WHERE 1=1"
        params: list[Any] = []
        if category:
            sql += " AND LOWER(category) = LOWER(?)"
            params.append(category.strip())
        if search:
            sql += " AND (LOWER(material_name) LIKE LOWER(?) OR LOWER(material_id) LIKE LOWER(?))"
            like = f"%{search.strip()}%"
            params.extend([like, like])
        sql += " ORDER BY material_id ASC"
        conn = self.store._connect()
        try:
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()
        return [self._decode_json_cols(dict(r)) for r in rows]

    def list_vendors(self, category: Optional[str] = None) -> list[dict[str, Any]]:
        self.ensure_seeded()
        sql = "SELECT * FROM eco_vendors WHERE 1=1"
        params: list[Any] = []
        if category:
            sql += " AND LOWER(supplier_category) = LOWER(?)"
            params.append(category.strip())
        sql += " ORDER BY vendor_id ASC"
        conn = self.store._connect()
        try:
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()
        return [self._decode_json_cols(dict(r)) for r in rows]

    def list_catalog(
        self,
        *,
        category: Optional[str] = None,
        material_id: Optional[str] = None,
        vendor_id: Optional[str] = None,
        query: Optional[str] = None,
    ) -> list[dict[str, Any]]:
        self.ensure_seeded()
        sql = (
            "SELECT c.*, v.company_name AS vendor_name, v.city AS vendor_city, v.risk_classification, "
            "v.on_time_delivery_pct, v.quality_acceptance_pct, v.rejection_rate_pct, v.response_time_hours, v.after_sales_score, "
            "v.email AS vendor_email, v.approved_status "
            "FROM eco_vendor_catalog c JOIN eco_vendors v ON c.vendor_id = v.vendor_id WHERE 1=1"
        )
        params: list[Any] = []
        if category:
            sql += " AND LOWER(c.category) = LOWER(?)"
            params.append(category.strip())
        if material_id:
            sql += " AND UPPER(c.material_id) = UPPER(?)"
            params.append(material_id.strip())
        if vendor_id:
            sql += " AND UPPER(c.vendor_id) = UPPER(?)"
            params.append(vendor_id.strip())
        if query:
            like = f"%{query.strip()}%"
            sql += " AND (LOWER(c.product_name) LIKE LOWER(?) OR LOWER(c.category) LIKE LOWER(?) OR LOWER(c.model_number) LIKE LOWER(?))"
            params.extend([like, like, like])
        sql += " ORDER BY c.material_id ASC, c.unit_price_inr ASC"
        conn = self.store._connect()
        try:
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()
        return [self._decode_json_cols(dict(r)) for r in rows]

    def upsert_catalog_item(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Allow authorized vendor to add or update SKU specs, stock, pricing, and lead times live."""
        self.ensure_seeded()
        sku_id = str(payload.get("sku_id") or f"SKU-V-{uuid.uuid4().hex[:6].upper()}")
        now = utc_now_iso()
        conn = self.store._connect()
        try:
            existing = conn.execute("SELECT * FROM eco_vendor_catalog WHERE sku_id = ?", (sku_id,)).fetchone()
            if existing:
                cur = self._decode_json_cols(dict(existing))
                merged = {**cur, **payload, "sku_id": sku_id, "updated_at": now}
                specs = merged.get("specifications") if isinstance(merged.get("specifications"), dict) else cur.get("specifications", {})
                certs = merged.get("certifications") if isinstance(merged.get("certifications"), list) else cur.get("certifications", [])
                stds = merged.get("quality_standards") if isinstance(merged.get("quality_standards"), list) else cur.get("quality_standards", [])
                discs = merged.get("discount_tiers") if isinstance(merged.get("discount_tiers"), list) else cur.get("discount_tiers", [])
                with self.store.transaction() as tx:
                    tx.execute(
                        """UPDATE eco_vendor_catalog SET
                            product_name = ?, specifications_json = ?, material_grade = ?, dimensions = ?,
                            certifications_json = ?, quality_standards_json = ?, available_stock = ?, reserved_stock = ?,
                            moq = ?, max_supply_capacity = ?, unit_price_inr = ?, discount_tiers_json = ?,
                            tax_rate_pct = ?, transportation_charge_inr = ?, installation_charge_inr = ?,
                            lead_time_days = ?, expedited_available = ?, expedited_lead_time_days = ?,
                            expedited_surcharge_inr = ?, estimated_delivery_date = ?, warranty_months = ?,
                            payment_terms = ?, quotation_valid_until = ?, partial_delivery_allowed = ?,
                            delivery_confidence = ?, updated_at = ?
                        WHERE sku_id = ?""",
                        (
                            merged["product_name"], json.dumps(specs), merged.get("material_grade", ""), merged.get("dimensions", ""),
                            json.dumps(certs), json.dumps(stds), int(merged["available_stock"]), int(merged.get("reserved_stock", 0)),
                            int(merged.get("moq", 1)), int(merged.get("max_supply_capacity", 100)), int(merged["unit_price_inr"]),
                            json.dumps(discs), float(merged.get("tax_rate_pct", 18.0)), int(merged.get("transportation_charge_inr", 0)),
                            int(merged.get("installation_charge_inr", 0)), int(merged.get("lead_time_days", 14)),
                            int(bool(merged.get("expedited_available", 0))), merged.get("expedited_lead_time_days"),
                            int(merged.get("expedited_surcharge_inr", 0)), merged["estimated_delivery_date"],
                            int(merged.get("warranty_months", 12)), merged.get("payment_terms", "Net 30"),
                            merged["quotation_valid_until"], int(bool(merged.get("partial_delivery_allowed", 1))),
                            merged.get("delivery_confidence", "CONFIRMED_COMMITMENT"), now, sku_id,
                        ),
                    )
            else:
                with self.store.transaction() as tx:
                    tx.execute(
                        """INSERT INTO eco_vendor_catalog (
                            sku_id, vendor_id, material_id, vendor_sku, product_name, category, manufacturer, model_number,
                            specifications_json, material_grade, dimensions, certifications_json, quality_standards_json,
                            available_stock, reserved_stock, moq, max_supply_capacity, unit_price_inr, discount_tiers_json,
                            tax_rate_pct, transportation_charge_inr, installation_charge_inr, lead_time_days,
                            expedited_available, expedited_lead_time_days, expedited_surcharge_inr, estimated_delivery_date,
                            warranty_months, return_policy, payment_terms, quotation_valid_until, partial_delivery_allowed,
                            delivery_confidence, updated_at, synthetic_tag
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'SYNTHETIC_DEMO')""",
                        (
                            sku_id, payload["vendor_id"], payload["material_id"], payload.get("vendor_sku", sku_id),
                            payload["product_name"], payload["category"], payload.get("manufacturer", payload["vendor_id"]),
                            payload.get("model_number", sku_id), json.dumps(payload.get("specifications") or {}),
                            payload.get("material_grade", ""), payload.get("dimensions", ""),
                            json.dumps(payload.get("certifications") or []), json.dumps(payload.get("quality_standards") or []),
                            int(payload.get("available_stock", 0)), int(payload.get("reserved_stock", 0)),
                            int(payload.get("moq", 1)), int(payload.get("max_supply_capacity", 100)),
                            int(payload["unit_price_inr"]), json.dumps(payload.get("discount_tiers") or []),
                            float(payload.get("tax_rate_pct", 18.0)), int(payload.get("transportation_charge_inr", 0)),
                            int(payload.get("installation_charge_inr", 0)), int(payload.get("lead_time_days", 14)),
                            int(bool(payload.get("expedited_available", 0))), payload.get("expedited_lead_time_days"),
                            int(payload.get("expedited_surcharge_inr", 0)), payload.get("estimated_delivery_date", "2026-09-01"),
                            int(payload.get("warranty_months", 12)), payload.get("return_policy", "Standard 15-day return"),
                            payload.get("payment_terms", "Net 30"), payload.get("quotation_valid_until", "2026-12-31"),
                            int(bool(payload.get("partial_delivery_allowed", 1))),
                            payload.get("delivery_confidence", "CONFIRMED_COMMITMENT"), now,
                        ),
                    )
        finally:
            conn.close()
        res = self.list_catalog(vendor_id=payload.get("vendor_id"))
        return next((r for r in res if r["sku_id"] == sku_id), {"sku_id": sku_id})

    def create_sourcing_rfq(
        self,
        *,
        material_id: str,
        user_id: str,
        quantity: int,
        budget_limit_inr: Optional[int],
        deadline_date: Optional[str],
        vendor_ids: list[str],
        requirements: dict[str, Any],
    ) -> dict[str, Any]:
        self.ensure_seeded()
        rfq_id = f"RFQ-SRC-{uuid.uuid4().hex[:6].upper()}"
        now = utc_now_iso()
        with self.store.transaction() as tx:
            tx.execute(
                "INSERT INTO eco_rfqs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'OPEN', ?, 'SYNTHETIC_DEMO')",
                (rfq_id, None, material_id, user_id, int(quantity), budget_limit_inr, deadline_date, json.dumps(vendor_ids), json.dumps(requirements), now),
            )
            for vid in vendor_ids:
                comm_id = f"COMM-{uuid.uuid4().hex[:8].upper()}"
                tx.execute(
                    "INSERT INTO eco_communications VALUES (?, ?, NULL, ?, ?, 'OUTBOUND', 'RFQ_SENT', ?, ?, ?, ?)",
                    (
                        comm_id,
                        vid,
                        rfq_id,
                        material_id,
                        f"[{rfq_id}] Quotation Request for {requirements.get('product_name', material_id)} ({quantity} {requirements.get('unit', 'units')})",
                        json.dumps({"quantity": quantity, "deadline": deadline_date, "specs": requirements.get("specs")}),
                        f"THR-{rfq_id}-{vid}",
                        now,
                    ),
                )
        return {"rfq_id": rfq_id, "material_id": material_id, "invited_vendor_ids": vendor_ids, "status": "OPEN", "created_at": now}

    def submit_vendor_quote(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Vendor submits a live quotation for an RFQ; synchronizes cleanly for client re-evaluation."""
        self.ensure_seeded()
        quote_id = f"QT-LIVE-{uuid.uuid4().hex[:6].upper()}"
        qty = int(payload["quantity"])
        unit_p = int(payload["unit_price_inr"])
        disc = float(payload.get("discount_pct", 0.0))
        tax_pct = float(payload.get("tax_rate_pct", 18.0))
        freight = int(payload.get("transportation_charge_inr", 0))
        inst = int(payload.get("installation_charge_inr", 0))
        sub = int(round(qty * unit_p * (1.0 - disc / 100.0)))
        tax = int(round(sub * (tax_pct / 100.0)))
        landed = sub + tax + freight + inst
        now = utc_now_iso()
        with self.store.transaction() as tx:
            tx.execute(
                "INSERT INTO eco_quotations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'SUBMITTED', ?, ?, 'SYNTHETIC_DEMO')",
                (
                    quote_id,
                    payload["rfq_id"],
                    payload["vendor_id"],
                    payload["material_id"],
                    payload["sku_id"],
                    unit_p,
                    qty,
                    disc,
                    tax_pct,
                    freight,
                    inst,
                    landed,
                    int(payload.get("lead_time_days", 14)),
                    payload["promised_delivery_date"],
                    payload.get("valid_until", "2026-12-31"),
                    int(payload.get("warranty_months", 24)),
                    int(bool(payload.get("is_alternative", False))),
                    payload.get("notes", ""),
                    now,
                ),
            )
            comm_id = f"COMM-{uuid.uuid4().hex[:8].upper()}"
            tx.execute(
                "INSERT INTO eco_communications VALUES (?, ?, NULL, ?, ?, 'INBOUND', 'QUOTE_SUBMITTED', ?, ?, ?, ?)",
                (
                    comm_id,
                    payload["vendor_id"],
                    payload["rfq_id"],
                    payload["material_id"],
                    f"[{payload['rfq_id']}] Vendor Quote {quote_id} — Landed ₹{landed:,}",
                    payload.get("notes") or f"Submitted quote {quote_id} delivering {payload['promised_delivery_date']}.",
                    f"THR-{payload['rfq_id']}-{payload['vendor_id']}",
                    now,
                ),
            )
        return {
            "quote_id": quote_id,
            "rfq_id": payload["rfq_id"],
            "vendor_id": payload["vendor_id"],
            "material_id": payload["material_id"],
            "sku_id": payload["sku_id"],
            "total_landed_cost_inr": landed,
            "promised_delivery_date": payload["promised_delivery_date"],
            "status": "SUBMITTED",
        }

    def create_idempotent_po(
        self,
        *,
        user_id: str,
        vendor_id: str,
        material_id: str,
        sku_id: str,
        quantity: int,
        unit_price_inr: int,
        tax_rate_pct: float,
        freight_inr: int,
        promised_delivery_date: str,
        idempotency_key: str,
        dept_id: Optional[str] = None,
        warehouse_id: Optional[str] = None,
        rfq_id: Optional[str] = None,
        quote_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Create a Purchase Order once per idempotency_key — preventing duplicate POs across retries/failovers."""
        self.ensure_seeded()
        conn = self.store._connect()
        try:
            existing = conn.execute("SELECT * FROM eco_purchase_orders WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
            if existing:
                return {**dict(existing), "duplicate_suppressed": True}
            mat_row = conn.execute("SELECT dept_id, warehouse_id FROM eco_materials WHERE material_id = ?", (material_id,)).fetchone()
            v_row = conn.execute("SELECT payment_terms FROM eco_vendors WHERE vendor_id = ?", (vendor_id,)).fetchone()
        finally:
            conn.close()

        eff_dept = dept_id or (mat_row["dept_id"] if mat_row else "DEPT-PWR")
        eff_wh = warehouse_id or (mat_row["warehouse_id"] if mat_row else "WH-HYD-01")
        pay_terms = (v_row["payment_terms"] if v_row else None) or "Net 30"
        subtotal = int(quantity) * int(unit_price_inr)
        tax_inr = int(round(subtotal * (float(tax_rate_pct) / 100.0)))
        total_amt = subtotal + tax_inr + int(freight_inr)
        po_id = f"ECO-PO-LIVE-{uuid.uuid4().hex[:6].upper()}"
        line_id = f"POL-LIVE-{uuid.uuid4().hex[:6].upper()}"
        order_dt = utc_now_iso()[:10]
        with self.store.transaction() as tx:
            tx.execute(
                "INSERT INTO eco_purchase_orders VALUES (?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, 'PENDING_VENDOR_ACCEPTANCE', 'PENDING', ?, ?, ?, ?, ?, ?, 'SYNTHETIC_DEMO')",
                (po_id, rfq_id, quote_id, eff_dept, vendor_id, eff_wh, user_id, order_dt, promised_delivery_date, subtotal, tax_inr, int(freight_inr), total_amt, pay_terms, idempotency_key),
            )
            tx.execute(
                "INSERT INTO eco_po_lines VALUES (?, ?, ?, ?, ?, 0, 0, 0, 0, ?, ?)",
                (line_id, po_id, material_id, sku_id, int(quantity), int(unit_price_inr), subtotal),
            )
            tx.execute(
                "UPDATE eco_departments SET committed_budget_inr = committed_budget_inr + ? WHERE dept_id = ?",
                (total_amt, eff_dept),
            )
        return {
            "po_id": po_id,
            "vendor_id": vendor_id,
            "material_id": material_id,
            "sku_id": sku_id,
            "quantity": int(quantity),
            "total_amount_inr": total_amt,
            "status": "PENDING_VENDOR_ACCEPTANCE",
            "vendor_acceptance": "PENDING",
            "duplicate_suppressed": False,
        }

    def update_vendor_po_status(self, *, po_id: str, vendor_id: str, action: str, revised_delivery_date: Optional[str] = None) -> dict[str, Any]:
        """Vendor-side order acceptance and production/shipment status update (verified ownership)."""
        self.ensure_seeded()
        conn = self.store._connect()
        try:
            row = conn.execute("SELECT * FROM eco_purchase_orders WHERE po_id = ?", (po_id,)).fetchone()
        finally:
            conn.close()
        if not row:
            raise KeyError(f"Purchase order '{po_id}' not found.")
        po = dict(row)
        if str(po["vendor_id"]).upper() != vendor_id.strip().upper():
            raise PermissionError(f"Vendor '{vendor_id}' is not authorized to modify PO '{po_id}'.")

        act = action.strip().upper()
        status_map = {
            "ACCEPT": ("IN_PRODUCTION", "ACCEPTED"),
            "REJECT": ("REJECTED_BY_VENDOR", "REJECTED"),
            "READY_TO_DISPATCH": ("READY_TO_DISPATCH", "ACCEPTED"),
            "DISPATCHED": ("IN_TRANSIT", "ACCEPTED"),
            "DELIVERED": ("COMPLETED", "ACCEPTED"),
        }
        if act not in status_map:
            raise ValueError(f"Unsupported PO action '{action}'.")
        new_st, new_acc = status_map[act]
        with self.store.transaction() as tx:
            tx.execute(
                "UPDATE eco_purchase_orders SET status = ?, vendor_acceptance = ?, revised_delivery_date = COALESCE(?, revised_delivery_date) WHERE po_id = ?",
                (new_st, new_acc, revised_delivery_date, po_id),
            )
        return {"po_id": po_id, "vendor_id": vendor_id, "status": new_st, "vendor_acceptance": new_acc}

    def save_sourcing_request(
        self,
        *,
        req_id: str,
        conversation_id: Optional[str],
        user_id: str,
        raw_query: str,
        requirements: dict[str, Any],
        recommended_vendor_id: Optional[str],
        recommended_sku_id: Optional[str],
        summary: dict[str, Any],
        status: str = "EVALUATED",
    ) -> None:
        self.ensure_seeded()
        now = utc_now_iso()
        with self.store.transaction() as tx:
            tx.execute(
                """INSERT INTO eco_sourcing_requests (
                    req_id, conversation_id, user_id, raw_query, requirements_json, status,
                    recommended_vendor_id, recommended_sku_id, evaluation_summary_json, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT (req_id) DO UPDATE SET
                    requirements_json = EXCLUDED.requirements_json,
                    status = EXCLUDED.status,
                    recommended_vendor_id = EXCLUDED.recommended_vendor_id,
                    recommended_sku_id = EXCLUDED.recommended_sku_id,
                    evaluation_summary_json = EXCLUDED.evaluation_summary_json,
                    updated_at = EXCLUDED.updated_at""",
                (req_id, conversation_id, user_id, raw_query, json.dumps(requirements), status, recommended_vendor_id, recommended_sku_id, json.dumps(summary), now, now),
            )

    def get_client_dashboard_metrics(self) -> dict[str, Any]:
        """Reconciled client-side procurement KPIs directly from PostgreSQL eco_* tables."""
        self.ensure_seeded()
        conn = self.store._connect()
        try:
            depts = conn.execute("SELECT * FROM eco_departments ORDER BY dept_id").fetchall()
            po_stats = conn.execute(
                "SELECT status, COUNT(*) AS cnt, COALESCE(SUM(total_amount_inr), 0) AS val FROM eco_purchase_orders GROUP BY status"
            ).fetchall()
            shortages = conn.execute(
                "SELECT material_id, material_name, category, current_inventory, safety_stock, reorder_level, required_quantity, required_delivery_date FROM eco_materials WHERE current_inventory < reorder_level ORDER BY criticality ASC, material_id ASC LIMIT 12"
            ).fetchall()
            delayed_pos = conn.execute(
                """SELECT d.delay_id, d.po_id, d.material_id, m.material_name, d.vendor_id, v.company_name AS vendor_name,
                          d.delay_days, d.cause_certainty, d.root_cause_category, d.root_cause_detail, d.resolution_status
                   FROM eco_delay_events d
                   JOIN eco_materials m ON d.material_id = m.material_id
                   JOIN eco_vendors v ON d.vendor_id = v.vendor_id
                   WHERE d.resolution_status = 'OPEN'
                   ORDER BY d.delay_days DESC LIMIT 12"""
            ).fetchall()
            upcoming = conn.execute(
                "SELECT shipment_id, po_id, vendor_id, warehouse_id, estimated_arrival_date, dispatched_qty, status FROM eco_shipments WHERE status IN ('IN_TRANSIT', 'PARTIAL_DELIVERED') ORDER BY estimated_arrival_date ASC LIMIT 10"
            ).fetchall()
            pending_prs = conn.execute("SELECT COUNT(*) AS cnt FROM eco_purchase_requisitions WHERE status = 'PENDING_APPROVAL'").fetchone()
            open_rfqs = conn.execute("SELECT COUNT(*) AS cnt FROM eco_rfqs WHERE status = 'OPEN'").fetchone()
            top_vendors = conn.execute(
                "SELECT vendor_id, company_name, supplier_category, on_time_delivery_pct, quality_acceptance_pct, historical_order_count, risk_classification FROM eco_vendors ORDER BY on_time_delivery_pct DESC, quality_acceptance_pct DESC LIMIT 8"
            ).fetchall()
        finally:
            conn.close()

        total_allocated = sum(int(d["allocated_budget_inr"]) for d in depts)
        total_committed = sum(int(d["committed_budget_inr"]) for d in depts)
        total_spent = sum(int(d["spent_budget_inr"]) for d in depts)
        status_counts = {r["status"]: int(r["cnt"]) for r in po_stats}
        active_pos = sum(cnt for st, cnt in status_counts.items() if st != "COMPLETED")
        return {
            "synthetic_tag": "SYNTHETIC_DEMO",
            "allocated_budget_inr": total_allocated,
            "committed_expenditure_inr": total_committed,
            "actual_spent_inr": total_spent,
            "remaining_budget_inr": total_allocated - total_committed,
            "active_purchase_orders": active_pos,
            "completed_purchase_orders": status_counts.get("COMPLETED", 0),
            "delayed_purchase_orders": status_counts.get("DELAYED", 0) + status_counts.get("PARTIALLY_DELIVERED", 0),
            "critical_shortages_count": len(shortages),
            "pending_requisitions_count": int(pending_prs["cnt"] if isinstance(pending_prs, dict) else pending_prs[0]),
            "open_rfqs_count": int(open_rfqs["cnt"] if isinstance(open_rfqs, dict) else open_rfqs[0]),
            "departments": [dict(d) for d in depts],
            "shortages": [dict(s) for s in shortages],
            "delayed_orders": [dict(x) for x in delayed_pos],
            "upcoming_deliveries": [dict(u) for u in upcoming],
            "supplier_performance": [dict(v) for v in top_vendors],
        }

    def get_vendor_dashboard_metrics(self, vendor_id: str) -> dict[str, Any]:
        """Strictly vendor-scoped dashboard KPIs — NEVER leaks competitor quotes or confidential client budgets."""
        self.ensure_seeded()
        vid = vendor_id.strip().upper()
        conn = self.store._connect()
        try:
            v_row = conn.execute("SELECT * FROM eco_vendors WHERE vendor_id = ?", (vid,)).fetchone()
            if not v_row:
                raise KeyError(f"Vendor '{vendor_id}' not found.")
            pos = conn.execute("SELECT * FROM eco_purchase_orders WHERE vendor_id = ? ORDER BY order_date DESC LIMIT 25", (vid,)).fetchall()
            invs = conn.execute("SELECT * FROM eco_invoices WHERE vendor_id = ? ORDER BY invoice_date DESC LIMIT 20", (vid,)).fetchall()
            rfqs = conn.execute("SELECT rfq_id, material_id, quantity, deadline_date, status, invited_vendor_ids_json, created_at FROM eco_rfqs WHERE status = 'OPEN' ORDER BY created_at DESC").fetchall()
            my_quotes = conn.execute("SELECT * FROM eco_quotations WHERE vendor_id = ? ORDER BY created_at DESC LIMIT 20", (vid,)).fetchall()
        finally:
            conn.close()

        v_info = self._decode_json_cols(dict(v_row))
        catalog = self.list_catalog(vendor_id=vid)
        po_list = [dict(p) for p in pos]
        inv_list = [dict(i) for i in invs]
        open_rfqs_for_vendor = []
        for r in rfqs:
            rd = dict(r)
            invited = json.loads(rd.pop("invited_vendor_ids_json", "[]") or "[]")
            if vid in [str(x).upper() for x in invited]:
                # Note: intentionally omits client confidential `budget_limit_inr`!
                open_rfqs_for_vendor.append(rd)

        return {
            "synthetic_tag": "SYNTHETIC_DEMO",
            "vendor": v_info,
            "kpis": {
                "received_purchase_orders": len(po_list),
                "pending_order_acceptance": sum(1 for p in po_list if p["vendor_acceptance"] == "PENDING"),
                "active_production_orders": sum(1 for p in po_list if p["status"] == "IN_PRODUCTION"),
                "ready_to_dispatch": sum(1 for p in po_list if p["status"] == "READY_TO_DISPATCH"),
                "delayed_shipments": sum(1 for p in po_list if p["status"] in ("DELAYED", "PARTIALLY_DELIVERED")),
                "catalog_skus_count": len(catalog),
                "total_available_stock": sum(int(c["available_stock"]) for c in catalog),
                "outstanding_invoices_inr": sum(int(i["total_amount_inr"]) - int(i["paid_amount_inr"]) for i in inv_list if i["payment_status"] != "PAID"),
                "on_time_delivery_pct": v_info["on_time_delivery_pct"],
                "quality_acceptance_pct": v_info["quality_acceptance_pct"],
            },
            "catalog": catalog,
            "purchase_orders": po_list,
            "invoices": inv_list,
            "open_rfqs": open_rfqs_for_vendor,
            "my_quotations": [dict(q) for q in my_quotes],
        }
