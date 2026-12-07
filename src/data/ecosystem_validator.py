"""Automated relational, financial, inventory, date, and KPI reconciliation validator
for the synthetic client + vendor procurement ecosystem."""
from __future__ import annotations

from typing import Any


def validate_ecosystem_bundle(bundle: dict[str, Any]) -> dict[str, Any]:
    """Validate foreign keys, uniqueness, financial reconciliation, date order, and vendor KPIs."""
    errors: list[str] = []
    warnings: list[str] = []

    counts = {k: len(v) for k, v in bundle.items() if isinstance(v, list)}

    # 1. Duplicate primary-key checks
    pk_rules = [
        ("organizations", "org_id"),
        ("departments", "dept_id"),
        ("warehouses", "warehouse_id"),
        ("vendors", "vendor_id"),
        ("materials", "material_id"),
        ("vendor_catalog", "sku_id"),
        ("purchase_requisitions", "pr_id"),
        ("rfqs", "rfq_id"),
        ("quotations", "quote_id"),
        ("purchase_orders", "po_id"),
        ("po_lines", "line_id"),
        ("shipments", "shipment_id"),
        ("inspections", "inspection_id"),
        ("invoices", "invoice_id"),
        ("payments", "payment_id"),
        ("delay_events", "delay_id"),
        ("communications", "comm_id"),
    ]
    id_sets: dict[str, set[str]] = {}
    for table, key in pk_rules:
        seen: set[str] = set()
        for row in bundle.get(table) or []:
            val = str(row.get(key) or "").strip()
            if not val:
                errors.append(f"{table}: missing primary key {key}")
            elif val in seen:
                errors.append(f"{table}: duplicate {key}={val}")
            seen.add(val)
        id_sets[table] = seen

    # 2. Foreign key checks
    fk_checks = [
        ("departments", "org_id", "organizations"),
        ("warehouses", "org_id", "organizations"),
        ("materials", "dept_id", "departments"),
        ("materials", "warehouse_id", "warehouses"),
        ("vendor_catalog", "vendor_id", "vendors"),
        ("vendor_catalog", "material_id", "materials"),
        ("purchase_requisitions", "dept_id", "departments"),
        ("purchase_requisitions", "material_id", "materials"),
        ("purchase_requisitions", "warehouse_id", "warehouses"),
        ("rfqs", "material_id", "materials"),
        ("quotations", "rfq_id", "rfqs"),
        ("quotations", "vendor_id", "vendors"),
        ("quotations", "material_id", "materials"),
        ("quotations", "sku_id", "vendor_catalog"),
        ("purchase_orders", "dept_id", "departments"),
        ("purchase_orders", "vendor_id", "vendors"),
        ("purchase_orders", "warehouse_id", "warehouses"),
        ("po_lines", "po_id", "purchase_orders"),
        ("po_lines", "material_id", "materials"),
        ("shipments", "po_id", "purchase_orders"),
        ("shipments", "vendor_id", "vendors"),
        ("shipments", "warehouse_id", "warehouses"),
        ("inspections", "po_id", "purchase_orders"),
        ("inspections", "shipment_id", "shipments"),
        ("inspections", "material_id", "materials"),
        ("inspections", "vendor_id", "vendors"),
        ("invoices", "po_id", "purchase_orders"),
        ("invoices", "vendor_id", "vendors"),
        ("payments", "invoice_id", "invoices"),
        ("payments", "po_id", "purchase_orders"),
        ("payments", "vendor_id", "vendors"),
        ("delay_events", "po_id", "purchase_orders"),
        ("delay_events", "material_id", "materials"),
        ("delay_events", "vendor_id", "vendors"),
        ("communications", "vendor_id", "vendors"),
    ]
    for table, fk_col, ref_table in fk_checks:
        ref_ids = id_sets[ref_table]
        for row in bundle.get(table) or []:
            fv = row.get(fk_col)
            if fv and fv not in ref_ids:
                errors.append(f"{table}: orphan FK {fk_col}={fv} not found in {ref_table}")

    # 3. Line, PO, Budget, Shipment, Inspection & Invoice reconciliation
    lines_by_po: dict[str, list[dict[str, Any]]] = {}
    for ln in bundle.get("po_lines") or []:
        lines_by_po.setdefault(ln["po_id"], []).append(ln)
        if ln["ordered_qty"] <= 0 or ln["unit_price_inr"] <= 0:
            errors.append(f"po_lines {ln['line_id']}: invalid qty/price")
        if ln["ordered_qty"] * ln["unit_price_inr"] != ln["line_total_inr"]:
            errors.append(f"po_lines {ln['line_id']}: line_total_inr mismatch")
        if ln["accepted_qty"] + ln["rejected_qty"] > ln["ordered_qty"]:
            errors.append(f"po_lines {ln['line_id']}: accepted+rejected exceeds ordered_qty")

    po_by_id: dict[str, dict[str, Any]] = {}
    dept_calc = {d["dept_id"]: {"committed": 0, "spent": 0} for d in (bundle.get("departments") or [])}
    for po in bundle.get("purchase_orders") or []:
        pid = po["po_id"]
        po_by_id[pid] = po
        ln_sum = sum(x["line_total_inr"] for x in lines_by_po.get(pid, []))
        if ln_sum != po["subtotal_inr"]:
            errors.append(f"purchase_orders {pid}: subtotal_inr ({po['subtotal_inr']}) != lines sum ({ln_sum})")
        if po["subtotal_inr"] + po["tax_inr"] + po["freight_inr"] != po["total_amount_inr"]:
            errors.append(f"purchase_orders {pid}: total_amount_inr arithmetic mismatch")
        if po["actual_delivery_date"] and po["actual_delivery_date"] < po["order_date"]:
            errors.append(f"purchase_orders {pid}: actual_delivery_date before order_date")
        dept_calc[po["dept_id"]]["committed"] += po["total_amount_inr"]
        if po["status"] == "COMPLETED":
            dept_calc[po["dept_id"]]["spent"] += po["total_amount_inr"]

    for d in bundle.get("departments") or []:
        did = d["dept_id"]
        if d["committed_budget_inr"] != dept_calc[did]["committed"]:
            errors.append(f"departments {did}: committed_budget_inr mismatch")
        if d["spent_budget_inr"] != dept_calc[did]["spent"]:
            errors.append(f"departments {did}: spent_budget_inr mismatch")

    for ins in bundle.get("inspections") or []:
        if ins["passed_qty"] + ins["failed_qty"] != ins["inspected_qty"]:
            errors.append(f"inspections {ins['inspection_id']}: passed+failed != inspected_qty")

    for inv in bundle.get("invoices") or []:
        if inv["subtotal_inr"] + inv["tax_inr"] + inv["freight_inr"] != inv["total_amount_inr"]:
            errors.append(f"invoices {inv['invoice_id']}: total_amount_inr mismatch")
        po = po_by_id.get(inv["po_id"], {})
        if not inv["discrepancy_flag"] and po and inv["total_amount_inr"] != po["total_amount_inr"]:
            errors.append(f"invoices {inv['invoice_id']}: non-discrepancy invoice != PO total")

    # 4. Vendor KPI historical reconciliation
    completed_by_v: dict[str, list[dict[str, Any]]] = {}
    for po in bundle.get("purchase_orders") or []:
        if po["status"] == "COMPLETED":
            completed_by_v.setdefault(po["vendor_id"], []).append(po)
    for v in bundle.get("vendors") or []:
        vid = v["vendor_id"]
        h_pos = completed_by_v.get(vid, [])
        if v["historical_order_count"] != len(h_pos):
            errors.append(f"vendors {vid}: historical_order_count={v['historical_order_count']} != {len(h_pos)}")
        elif h_pos:
            on_time = sum(1 for p in h_pos if (p["actual_delivery_date"] or p["promised_delivery_date"]) <= p["promised_delivery_date"])
            expected_ot = round((on_time / len(h_pos)) * 100.0, 2)
            if abs(v["on_time_delivery_pct"] - expected_ot) > 0.05:
                errors.append(f"vendors {vid}: on_time_delivery_pct={v['on_time_delivery_pct']} != computed {expected_ot}")

    # 5. Catalog stock/price sanity
    for sku in bundle.get("vendor_catalog") or []:
        if sku["unit_price_inr"] <= 0 or sku["available_stock"] < 0 or sku["reserved_stock"] < 0 or sku["moq"] <= 0:
            errors.append(f"vendor_catalog {sku['sku_id']}: negative stock or invalid unit_price/moq")

    return {
        "valid": len(errors) == 0,
        "error_count": len(errors),
        "warning_count": len(warnings),
        "errors": errors[:50],
        "warnings": warnings[:50],
        "table_counts": counts,
    }
