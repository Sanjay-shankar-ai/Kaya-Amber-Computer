"""Transactional, idempotent synthetic vendor catalog expansion for Project Alpha MAT-* materials.

Adds 12 synthetic vendors (ECO-VND-025..036), 11 Project Alpha BOM material records
(MAT-008..MAT-010, MAT-013..MAT-020), and 66 competing catalog SKUs (SKU-241..SKU-306)
tagged with `synthetic_tag = 'SYNTHETIC_MAT_EXPANSION_V1'`.

Zero existing records (`ECO-MAT-*`, `ECO-VND-001..024`, `SKU-001..240`, POs, schedules,
or project JSONs) are modified or overwritten.
"""
from __future__ import annotations

import argparse
import json
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from src.config import get_settings
from src.storage.db import StateStore

SYNTHETIC_TAG = "SYNTHETIC_MAT_EXPANSION_V1"
SIM_ANCHOR_DATE = date(2026, 8, 10)
SIM_ANCHOR_STR = SIM_ANCHOR_DATE.isoformat()
VALID_UNTIL_STR = "2027-06-30"
UPDATED_AT_STR = "2026-08-10T09:00:00Z"


def _add_days_str(base: date, days: int) -> str:
    return (base + timedelta(days=days)).isoformat()


def build_expansion_bundle() -> dict[str, Any]:
    """Construct the deterministic, relationally valid expansion dataset."""
    vendors_seed = [
        (
            "ECO-VND-025", "Schneider-Spec Critical Power (Demo)", "Electrical Switchgear", "Bengaluru",
            "Karthikeya Rao", "criticalpower@schneider-demo.example.in", "+91-80-5550-0125",
            "APPROVED", ["IEC 61439", "UL 891", "UL 1008", "UL 1561", "IEEE C37.20.1", "Seismic Zone 4", "ISO 9001"],
            ["480V 65kAIC Switchgear", "4000A Paralleling ATS", "400kVA PDUs", "3200A Copper Busway", "225A RPPs"],
            ["All India"], "Net 45", "CON-EXP-2026-25", "LOW", 5, 93.0, 95.0, 1.5, 98.5, 0.4, 98.0, 18, 0,
        ),
        (
            "ECO-VND-026", "BharatGrid Economy Electricals", "Electrical Switchgear", "Mumbai",
            "Pradeep Kulkarni", "sales@bharatgrid-econ.example.in", "+91-22-5550-0126",
            "APPROVED", ["ISO 9001", "IS 8623"],
            ["Aluminum Bus Panels", "Economy Distribution Gear"],
            ["West", "South"], "50% Advance", "CON-EXP-2026-26", "HIGH", 22, 74.0, 74.0, 7.5, 86.0, 4.2, 85.0, 9, 3,
        ),
        (
            "ECO-VND-027", "Siemens-Spec Distribution India (Demo)", "Electrical Switchgear", "Pune",
            "Ananya Joshi", "switchgear@siemens-demo.example.in", "+91-20-5550-0127",
            "APPROVED", ["IEC 61439", "UL 891", "UL 1008", "UL 1561", "UL 67", "IEEE C37.20.1", "NEMA SG-5", "Seismic Zone 4", "CE", "ISO 9001"],
            ["Type-Tested 480V Switchgear", "Copper Sandwich Busway", "High-Efficiency Isolation PDUs", "RPPs"],
            ["All India"], "Net 30", "CON-EXP-2026-27", "LOW", 4, 95.0, 96.5, 1.0, 99.0, 0.2, 99.0, 24, 0,
        ),
        (
            "ECO-VND-028", "Vertiv-Spec Thermal Systems (Demo)", "Thermal & HVAC Cooling", "Pune",
            "Rohan Deshpande", "thermal@vertiv-demo.example.in", "+91-20-5550-0128",
            "APPROVED", ["ASHRAE 90.1", "AHRI 550/590", "Seismic Zone 4", "CE", "UL", "ISO 9001"],
            ["300kW Chilled Water CRAH", "Data Hall Precision Cooling", "Magnetic Bearing Chillers"],
            ["All India"], "Net 30", "CON-EXP-2026-28", "LOW", 5, 94.0, 96.0, 1.2, 98.8, 0.3, 98.5, 21, 0,
        ),
        (
            "ECO-VND-029", "BlueStar Industrial HVAC (Demo)", "Thermal & HVAC Cooling", "Chennai",
            "Sundaram Natarajan", "datacenter@bluestar-demo.example.in", "+91-44-5550-0129",
            "APPROVED", ["ASHRAE 90.1", "AHRI 550/590", "Seismic Zone 4", "CE", "ISO 9001"],
            ["CRAH Cooling Units", "Centrifugal & Magnetic Chillers"],
            ["All India"], "Net 45", "CON-EXP-2026-29", "LOW", 7, 90.0, 92.0, 2.0, 97.5, 0.8, 96.0, 16, 1,
        ),
        (
            "ECO-VND-030", "TempCon Value Cooling Pvt Ltd", "Thermal & HVAC Cooling", "Ahmedabad",
            "Mahesh Patel", "quotes@tempcon-val.example.in", "+91-79-5550-0130",
            "APPROVED", ["ISO 9001"],
            ["Standard AC Fan Coil Units", "Non-Seismic Commercial Chillers"],
            ["West", "South"], "Advance", "CON-EXP-2026-30", "HIGH", 26, 72.0, 71.0, 9.0, 84.0, 5.0, 82.0, 7, 3,
        ),
        (
            "ECO-VND-031", "Hilti-Spec Seismic Engineering (Demo)", "Structural & Seismic Bracing", "Hyderabad",
            "Siddharth Varma", "seismic@hilti-demo.example.in", "+91-40-5550-0131",
            "APPROVED", ["IBC SDC-D", "Seismic Zone 4", "ASCE 7", "IS 2062", "PE Stamped", "ISO 9001"],
            ["PE-Stamped Seismic Zone 4 Assemblies", "Heavy Equipment Restraint Systems"],
            ["All India"], "Net 30", "CON-EXP-2026-31", "LOW", 4, 96.0, 97.0, 0.8, 99.4, 0.1, 99.5, 28, 0,
        ),
        (
            "ECO-VND-032", "Deccan Anchor & Strut Works", "Structural & Seismic Bracing", "Pune",
            "Nilesh Pawar", "eng@deccanstrut.example.in", "+91-20-5550-0132",
            "APPROVED", ["IBC SDC-D", "Seismic Zone 4", "IS 2062", "PE Stamped", "ISO 9001"],
            ["Zone 4 Cable Tray & Electrical Room Bracing", "Galvanized Structural Struts"],
            ["South", "West"], "Net 30", "CON-EXP-2026-32", "MEDIUM", 9, 89.0, 90.0, 2.5, 96.5, 1.0, 95.0, 14, 1,
        ),
        (
            "ECO-VND-033", "Economy Steel Brackets Co", "Structural & Seismic Bracing", "Raipur",
            "Sanjay Tiwari", "sales@econbrackets.example.in", "+91-771-5550-0133",
            "APPROVED", ["IS 2062"],
            ["Unstamped Standard Mild Steel Brackets"],
            ["South", "West", "East"], "Advance", "CON-EXP-2026-33", "HIGH", 28, 70.0, 73.0, 8.0, 85.0, 4.8, 84.0, 6, 2,
        ),
        (
            "ECO-VND-034", "Kidde-Spec Fire & VESDA Systems (Demo)", "Fire & Life Safety", "Hyderabad",
            "Preeti Nair", "fire@kidde-demo.example.in", "+91-40-5550-0134",
            "APPROVED", ["UL Listed", "FM Approved", "NFPA 2001", "UL 268", "Seismic Zone 4", "PE Stamped", "ISO 9001"],
            ["Clean Agent FM-200 Suppression", "VESDA LaserPLUS Aspirating Smoke Detection"],
            ["All India"], "Net 30", "CON-EXP-2026-34", "LOW", 5, 95.0, 96.0, 1.0, 99.2, 0.2, 99.0, 19, 0,
        ),
        (
            "ECO-VND-035", "Cummins-Spec Standby Power (Demo)", "Standby Power Systems", "Pune",
            "Vikram Gokhale", "genset@cummins-demo.example.in", "+91-20-5550-0135",
            "APPROVED", ["NFPA 110 Level 1", "UL 2200", "Tier 4F", "Seismic Zone 4", "PE Stamped", "ISO 9001"],
            ["2.5MW Tier 4F Diesel Generators", "3000kW Load Bank Cabinets"],
            ["All India"], "Net 45", "CON-EXP-2026-35", "LOW", 5, 94.0, 95.5, 1.4, 98.9, 0.3, 98.0, 22, 0,
        ),
        (
            "ECO-VND-036", "National Industrial Genset & Fire Corp", "Standby Power Systems", "Chennai",
            "Aravind Subramaniam", "bids@natgensetfire.example.in", "+91-44-5550-0136",
            "APPROVED", ["NFPA 110 Level 1", "UL 2200", "Tier 4F", "UL Listed", "FM Approved", "NFPA 2001", "UL 268", "Seismic Zone 4", "ISO 9001"],
            ["Standby Diesel Generators", "NFPA 2001 Clean Agent Suppression"],
            ["All India"], "Net 30", "CON-EXP-2026-36", "MEDIUM", 8, 90.0, 91.5, 2.2, 97.2, 0.9, 96.0, 15, 1,
        ),
    ]

    vendors: list[dict[str, Any]] = []
    vendor_by_id: dict[str, dict[str, Any]] = {}
    for row in vendors_seed:
        v = {
            "vendor_id": row[0],
            "company_name": row[1],
            "supplier_category": row[2],
            "city": row[3],
            "country": "India",
            "contact_name": row[4],
            "email": row[5],
            "phone": row[6],
            "approved_status": row[7],
            "certifications": row[8],
            "manufacturing_capabilities": row[9],
            "service_regions": row[10],
            "payment_terms": row[11],
            "contract_ref": row[12],
            "risk_classification": row[13],
            "response_time_hours": row[14],
            "after_sales_score": row[15],
            "on_time_delivery_pct": row[16],
            "avg_delay_days": row[17],
            "quality_acceptance_pct": row[18],
            "rejection_rate_pct": row[19],
            "order_fulfillment_pct": row[20],
            "historical_order_count": row[21],
            "complaints_count": row[22],
            "synthetic_tag": SYNTHETIC_TAG,
        }
        vendors.append(v)
        vendor_by_id[v["vendor_id"]] = v

    # Map existing Project Alpha BOM materials (MAT-008..010, MAT-013..020)
    # Benchmarks chosen so GST + freight keeps feasible vendors under BOM/package budget caps.
    mat_specs = [
        (
            "MAT-013", "480V Main Switchgear Lineup (4000A, 65 kAIC Copper)", "Electrical Switchgear",
            "480V Main Switchgear", "section", "Silver-Plated Copper Bus", "6800 x 1200 x 2200 mm",
            {"voltage_v": 480, "current_a": 4000, "kaic": 65, "bus_material": "copper", "phase": "three-phase"},
            ["UL 891", "ANSI/IEEE C37.20.1", "NEMA SG-5", "IEC 61439", "SPEC-26-24-13"],
            ["UL 891", "Seismic Zone 4", "ISO 9001"],
            4, "2027-03-15", "WH-HYD-01", "DEPT-ELC", "CRITICAL", 23_200_000,
        ),
        (
            "MAT-014", "4000A Automatic Transfer Switch & Paralleling Gear", "Electrical Switchgear",
            "4000A Paralleling ATS", "unit", "Copper Bus / Arc-Resistant", "3200 x 1100 x 2200 mm",
            {"voltage_v": 480, "current_a": 4000, "kaic": 65, "bus_material": "copper", "phase": "three-phase"},
            ["UL 1008", "NFPA 110 Level 1", "IEC 60947-6-1", "SPEC-26-32-13"],
            ["UL 1008", "Seismic Zone 4", "ISO 9001"],
            2, "2027-02-28", "WH-HYD-01", "DEPT-ELC", "CRITICAL", 21_500_000,
        ),
        (
            "MAT-015", "300kW Chilled Water CRAH Units (Data Hall A)", "Thermal & HVAC Cooling",
            "300kW CRAH Cooling Unit", "unit", "Galvanized Steel / EC Fans", "2600 x 980 x 2150 mm",
            {"power_kw": 300.0, "voltage_v": 480, "phase": "three-phase"},
            ["ASHRAE 90.1", "SPEC-23-64-00"],
            ["ASHRAE 90.1", "Seismic Zone 4", "CE"],
            8, "2027-02-15", "WH-PUN-02", "DEPT-FLUID", "CRITICAL", 6_500_000,
        ),
        (
            "MAT-016", "Electrical Room Seismic Zone 4 Bracing Assemblies", "Structural & Seismic Bracing",
            "Seismic Zone 4 Bracing", "zone", "Hot-Dip Galvanized E350 / Anchor Kit", "Modular Zone-4 Frame Set",
            {"grade": "IS 2062 E350", "tensile_mpa_min": 490},
            ["IBC SDC-D", "ASCE 7", "IS 2062"],
            ["Seismic Zone 4", "PE Stamped", "IBC SDC-D"],
            6, "2026-11-15", "WH-HYD-01", "DEPT-FAB", "CRITICAL", 3_050_000,
        ),
        (
            "MAT-017", "3200A Overhead Copper Busway & Tap Units", "Electrical Switchgear",
            "3200A Copper Busway", "run", "Electrolytic Copper IP55", "4000 x 240 x 180 mm",
            {"voltage_v": 480, "current_a": 3200, "kaic": 65, "bus_material": "copper", "ip_rating": "IP55", "phase": "three-phase"},
            ["IEC 61439-6", "UL 857"],
            ["IEC 61439", "CE", "ISO 9001"],
            4, "2027-02-22", "WH-HYD-01", "DEPT-ELC", "HIGH", 12_800_000,
        ),
        (
            "MAT-018", "400kVA Power Distribution Units (PDU) — Data Hall A", "Electrical Switchgear",
            "400kVA Data Hall PDU", "unit", "Copper-Wound K-13 Isolation Transformer", "1400 x 1000 x 2100 mm",
            {"power_kw": 400.0, "voltage_v": 480, "kaic": 50, "bus_material": "copper", "phase": "three-phase"},
            ["UL 1561", "IEC 61439"],
            ["UL 1561", "Seismic Zone 4", "CE"],
            6, "2027-01-15", "WH-HYD-01", "DEPT-ELC", "HIGH", 10_100_000,
        ),
        (
            "MAT-019", "225A Remote Power Panels (RPP) & 800A Panelboards", "Electrical Switchgear",
            "225A RPP & 800A Panelboard", "unit", "Copper Bus / Sub-Metered Split", "950 x 600 x 1950 mm",
            {"voltage_v": 480, "current_a": 225, "kaic": 42, "bus_material": "copper", "phase": "three-phase"},
            ["UL 67", "UL 891", "IEC 61439"],
            ["UL 67", "CE", "ISO 9001"],
            12, "2027-02-15", "WH-HYD-01", "DEPT-ELC", "HIGH", 2_850_000,
        ),
        (
            "MAT-020", "3000kW Commissioning Load Bank Connection Cabinet", "Electrical Switchgear",
            "3000kW Load Bank Cabinet", "unit", "Copper Cam-Lok Tap / NEMA 3R", "1800 x 900 x 2050 mm",
            {"power_kw": 3000.0, "voltage_v": 480, "bus_material": "copper", "phase": "three-phase"},
            ["UL 891", "NFPA 110"],
            ["UL 891", "ISO 9001"],
            2, "2027-02-01", "WH-HYD-01", "DEPT-ELC", "MEDIUM", 6_000_000,
        ),
        (
            "MAT-008", "2.5MW Standby Diesel Generators (Tier 4F)", "Standby Power Systems",
            "2.5MW Tier 4F Generator", "unit", "Acoustic Skid / Copper Alternator", "9200 x 2800 x 3400 mm",
            {"power_kw": 2500.0, "voltage_v": 480, "phase": "three-phase"},
            ["NFPA 110 Level 1", "UL 2200", "EPA Tier 4F", "SPEC-26-32-13"],
            ["UL 2200", "NFPA 110 Level 1", "Seismic Zone 4"],
            2, "2027-02-20", "WH-HYD-01", "DEPT-ELC", "CRITICAL", 64_000_000,
        ),
        (
            "MAT-009", "1200-Ton Magnetic Bearing Chillers", "Thermal & HVAC Cooling",
            "1200-Ton Magnetic Chiller", "unit", "Oil-Free Dual Magnetic Bearing", "5400 x 2100 x 2600 mm",
            {"power_kw": 4200.0, "voltage_v": 480, "phase": "three-phase"},
            ["ASHRAE 90.1", "AHRI 550/590", "SPEC-23-64-00"],
            ["ASHRAE 90.1", "AHRI 550/590", "Seismic Zone 4"],
            2, "2027-01-20", "WH-PUN-02", "DEPT-FLUID", "CRITICAL", 45_500_000,
        ),
        (
            "MAT-010", "Clean Agent FM-200 Suppression & VESDA System", "Fire & Life Safety",
            "FM-200 & VESDA System", "zone", "NFPA 2001 Manifolds + UL 268 VESDA", "4-Zone Rack & Subfloor Skid",
            {"voltage_v": 24},
            ["NFPA 2001", "UL 268", "SPEC-21-22-00"],
            ["UL Listed", "FM Approved", "NFPA 2001", "Seismic Zone 4"],
            4, "2026-12-01", "WH-HYD-01", "DEPT-EHS", "HIGH", 10_800_000,
        ),
    ]

    materials: list[dict[str, Any]] = []
    for (
        mid, name, cat, sub_cat, unit, grade, dims, specs, stds, certs,
        req_qty, req_date, wh_id, dept_id, crit, bench_unit,
    ) in mat_specs:
        materials.append(
            {
                "material_id": mid,
                "material_name": name,
                "category": cat,
                "sub_category": sub_cat,
                "unit": unit,
                "specifications": specs,
                "material_grade": grade,
                "dimensions": dims,
                "standards": stds,
                "certifications_required": certs,
                "required_quantity": req_qty,
                "required_delivery_date": req_date,
                "current_inventory": 0,
                "safety_stock": max(1, req_qty // 4),
                "reorder_level": max(1, req_qty // 2),
                "warehouse_id": wh_id,
                "dept_id": dept_id,
                "criticality": crit,
                "approved_substitutes": [],
                "benchmark_unit_price_inr": bench_unit,
                "synthetic_tag": SYNTHETIC_TAG,
            }
        )

    # Vendor-slot assignment by material:
    # (mat_id, [(role, vendor_id, price_mult, stock_mode, lead_days, specs_override, certs_override, warranty_m, note_suffix), ...])
    # Roles per material (6 SKUs each -> 66 SKUs total, SKU-241..SKU-306):
    #   feasible_balanced -> Best Overall
    #   feasible_lowcost  -> Most Economical Compliant
    #   feasible_fast     -> Fastest / Highest Reliability
    #   fail_spec         -> Lower-cost failing mandatory spec or certification
    #   fail_budget       -> Compatible exceeding applicable budget
    #   fail_deadline     -> Compatible build-to-order missing required_on_site_date
    vendor_slots_by_cat: dict[str, list[str]] = {
        "Electrical Switchgear": [
            "ECO-VND-027",  # feasible_balanced (Siemens-Spec)
            "ECO-VND-025",  # feasible_lowcost (Schneider-Spec)
            "ECO-VND-023",  # feasible_fast (Northstar Eco - existing vendor)
            "ECO-VND-026",  # fail_spec (BharatGrid Economy - aluminum/underrated/missing cert)
            "ECO-VND-021",  # fail_budget (Indus Critical Power Eco - high price)
            "ECO-VND-020",  # fail_deadline (Meridian Switchgear Eco - BTO backlog)
        ],
        "Thermal & HVAC Cooling": [
            "ECO-VND-028",  # feasible_balanced (Vertiv-Spec)
            "ECO-VND-029",  # feasible_lowcost (BlueStar Demo)
            "ECO-VND-028",  # feasible_fast (Vertiv Quick-Ship Express Unit - distinct model/SKU)
            "ECO-VND-030",  # fail_spec (TempCon Value - non-seismic / undersized)
            "ECO-VND-029",  # fail_budget (BlueStar Redundant N+2 Skid - over budget)
            "ECO-VND-028",  # fail_deadline (Vertiv Custom BTO - misses delivery date)
        ],
        "Structural & Seismic Bracing": [
            "ECO-VND-031",  # feasible_balanced (Hilti-Spec)
            "ECO-VND-032",  # feasible_lowcost (Deccan Anchor)
            "ECO-VND-031",  # feasible_fast (Hilti Fast-Track Stock)
            "ECO-VND-033",  # fail_spec (Economy Steel Brackets - missing Zone 4 / PE Stamped)
            "ECO-VND-032",  # fail_budget (Deccan Stainless Seismic Heavy Kit - over budget)
            "ECO-VND-031",  # fail_deadline (Hilti Custom Fabricated Skid - misses 2026-11-15)
        ],
        "Standby Power Systems": [
            "ECO-VND-035",  # feasible_balanced (Cummins-Spec)
            "ECO-VND-036",  # feasible_lowcost (National Industrial Genset & Fire)
            "ECO-VND-035",  # feasible_fast (Cummins Depot Stocked)
            "ECO-VND-026",  # fail_spec (BharatGrid Economy - underrated / non-Tier4F)
            "ECO-VND-035",  # fail_budget (Cummins Acoustic Super-Silent Package)
            "ECO-VND-036",  # fail_deadline (National BTO Alternator Backlog)
        ],
        "Fire & Life Safety": [
            "ECO-VND-034",  # feasible_balanced (Kidde-Spec)
            "ECO-VND-036",  # feasible_lowcost (National Industrial Genset & Fire)
            "ECO-VND-034",  # feasible_fast (Kidde Ready Stock)
            "ECO-VND-033",  # fail_spec (Economy Steel Brackets/Fire - missing UL/FM/NFPA 2001/Zone 4)
            "ECO-VND-034",  # fail_budget (Kidde Dual-Redundant Clean Agent Skid)
            "ECO-VND-036",  # fail_deadline (National Imported Manifold BTO)
        ],
    }

    catalog: list[dict[str, Any]] = []
    sku_num = 241
    mat_idx = 0
    for m in materials:
        mat_idx += 1
        mid = m["material_id"]
        cat = m["category"]
        req_qty = m["required_quantity"]
        bench = m["benchmark_unit_price_inr"]
        req_dt = date.fromisoformat(m["required_delivery_date"])
        # Exact days from live ceiling (2026-12-08) AND sim anchor (2026-08-10) so deadline-failing builds fail both
        days_from_sim_to_req = (req_dt - SIM_ANCHOR_DATE).days
        bto_lead = max(days_from_sim_to_req + 28, 95)
        bto_est_date = _add_days_str(req_dt, 35)

        vlist = vendor_slots_by_cat[cat]
        roles_cfg = [
            ("feasible_balanced", vlist[0], 0.96, "full_stock", 12, 36, "Exact Compliant Balanced"),
            ("feasible_lowcost", vlist[1], 0.87, "full_stock", 16, 24, "Economical Compliant"),
            ("feasible_fast", vlist[2], 1.00, "full_stock", 6, 48, "Fast-Dispatch Ready Stock"),
            ("fail_spec", vlist[3], 0.72, "full_stock", 14, 12, "Economy Non-Compliant"),
            ("fail_budget", vlist[4], 1.32, "full_stock", 14, 48, "Over-Budget Premium"),
            ("fail_deadline", vlist[5], 0.92, "bto_zero_stock", bto_lead, 24, "Factory-Backlog Late BTO"),
        ]

        for slot_i, (role, vid, p_mult, stk_mode, lead_d, war_m, tag_lbl) in enumerate(roles_cfg):
            sid = f"SKU-{sku_num:03d}"
            sku_num += 1
            specs_v = dict(m["specifications"])
            certs_v = list(m["certifications_required"])
            if any(str(c).upper().startswith("UL") for c in certs_v) and "UL" not in certs_v:
                certs_v.append("UL")
            stds_v = list(m["standards"])
            prod_name = m["material_name"]
            grade_v = m["material_grade"]

            if role == "fail_spec":
                if "bus_material" in specs_v:
                    specs_v["bus_material"] = "aluminum"
                if "kaic" in specs_v:
                    specs_v["kaic"] = max(25, int(specs_v["kaic"]) - 23)
                if mid == "MAT-018":
                    specs_v["power_kw"] = 300.0
                    certs_v = ["ISO 9001"]
                    prod_name = "300kVA Aluminum-Bus Economy PDU (Non-Seismic)"
                elif mid == "MAT-017":
                    specs_v["current_a"] = 1600
                    certs_v = ["ISO 9001"]
                    prod_name = "1600A Aluminum Busway Assembly"
                elif mid == "MAT-015":
                    specs_v["power_kw"] = 200.0
                    certs_v = ["ISO 9001"]
                    prod_name = "200kW Standard Fan Coil Unit (Non-ASHRAE / Non-Seismic)"
                elif mid == "MAT-016":
                    specs_v["grade"] = "E250A"
                    specs_v["tensile_mpa_min"] = 330
                    certs_v = ["IS 2062"]
                    grade_v = "IS 2062 E250A Mild Steel"
                    prod_name = "Standard Mild Steel Brackets (Unstamped, Non-Zone 4)"
                elif mid == "MAT-008":
                    specs_v["power_kw"] = 1800.0
                    certs_v = ["ISO 9001"]
                    prod_name = "1.8MW Economy Diesel Generator (Non-Tier4F / Uncertified)"
                elif mid == "MAT-009":
                    specs_v["power_kw"] = 3000.0
                    certs_v = ["ISO 9001"]
                    prod_name = "850-Ton Screw Chiller (Non-ASHRAE / Non-Seismic)"
                elif mid == "MAT-010":
                    certs_v = ["ISI"]
                    prod_name = "CO2 Economy Cylinder Pack (No UL/FM/NFPA 2001/Seismic Zone 4)"
                elif mid == "MAT-020":
                    specs_v["power_kw"] = 2000.0
                    certs_v = ["ISO 9001"]
                    prod_name = "2000kW Economy Aluminum Load Bank Cabinet (Non-UL)"
                else:
                    certs_v = ["ISO 9001"]
                    prod_name = f"{m['sub_category']} Economy Spec Variant ({tag_lbl})"
            elif role == "fail_budget":
                prod_name = f"{m['material_name']} — Premium Extended Spec Package"
            elif role == "fail_deadline":
                prod_name = f"{m['material_name']} — Factory Build-to-Order Backlog"

            if stk_mode == "full_stock":
                avail = req_qty + 6 + slot_i
                reserved = 2
                est_dt = _add_days_str(SIM_ANCHOR_DATE, lead_d)
                exp_avail = 1
                exp_lead = max(2, lead_d - 4)
                exp_sur = max(25_000, int(bench * req_qty * 0.02))
                del_conf = "CONFIRMED_COMMITMENT"
            else:
                avail = 0
                reserved = 0
                est_dt = bto_est_date
                exp_avail = 0
                exp_lead = None
                exp_sur = 0
                del_conf = "REQUIRES_VENDOR_CONFIRMATION"

            unit_price = int(round(bench * p_mult))
            freight = max(45_000, int(round(unit_price * req_qty * 0.015)))
            install = max(60_000, int(round(unit_price * req_qty * 0.02)))
            disc_tiers = (
                [{"min_qty": max(2, req_qty), "discount_pct": 2.0}]
                if role in ("feasible_balanced", "feasible_lowcost", "feasible_fast")
                else []
            )
            mfr = {
                "ECO-VND-020": "Meridian Switchgear",
                "ECO-VND-021": "Indus Critical",
                "ECO-VND-023": "Northstar Supply",
                "ECO-VND-025": "Schneider-Spec",
                "ECO-VND-026": "BharatGrid",
                "ECO-VND-027": "Siemens-Spec",
                "ECO-VND-028": "Vertiv-Spec",
                "ECO-VND-029": "BlueStar HVAC",
                "ECO-VND-030": "TempCon",
                "ECO-VND-031": "Hilti-Spec",
                "ECO-VND-032": "Deccan Strut",
                "ECO-VND-033": "Economy Brackets",
                "ECO-VND-034": "Kidde-Spec",
                "ECO-VND-035": "Cummins-Spec",
                "ECO-VND-036": "National Corp",
            }.get(vid, vid)

            catalog.append(
                {
                    "sku_id": sid,
                    "vendor_id": vid,
                    "material_id": mid,
                    "vendor_sku": f"{vid[-3:]}-{mid}-{role[:3].upper()}",
                    "product_name": prod_name,
                    "category": cat,
                    "manufacturer": mfr,
                    "model_number": f"{mfr.split()[0].upper()}-{mid}-{slot_i+1}",
                    "specifications": specs_v,
                    "material_grade": grade_v,
                    "dimensions": m["dimensions"],
                    "certifications": certs_v,
                    "quality_standards": stds_v,
                    "available_stock": avail,
                    "reserved_stock": reserved,
                    "moq": 1,
                    "max_supply_capacity": max(req_qty * 4, avail * 2, 10),
                    "unit_price_inr": unit_price,
                    "discount_tiers": disc_tiers,
                    "tax_rate_pct": 18.0,
                    "transportation_charge_inr": freight,
                    "installation_charge_inr": install,
                    "lead_time_days": lead_d,
                    "expedited_available": exp_avail,
                    "expedited_lead_time_days": exp_lead,
                    "expedited_surcharge_inr": exp_sur,
                    "estimated_delivery_date": est_dt,
                    "warranty_months": war_m,
                    "return_policy": "30-day replacement guarantee for verified defects",
                    "payment_terms": "Net 30",
                    "quotation_valid_until": VALID_UNTIL_STR,
                    "partial_delivery_allowed": 1,
                    "delivery_confidence": del_conf,
                    "updated_at": UPDATED_AT_STR,
                    "synthetic_tag": SYNTHETIC_TAG,
                    "scenario_role": role,
                }
            )

    return {
        "synthetic_tag": SYNTHETIC_TAG,
        "simulation_anchor_date": SIM_ANCHOR_STR,
        "vendors": vendors,
        "materials": materials,
        "vendor_catalog": catalog,
    }


def apply_seed(*, dry_run: bool = False, write_manifest: bool = True) -> dict[str, Any]:
    cfg = get_settings()
    bundle = build_expansion_bundle()
    manifest_path = cfg.data_dir / "synthetic_catalog_expansion_manifest.json"
    if write_manifest and not dry_run:
        manifest_path.write_text(
            json.dumps(
                {
                    "synthetic_tag": bundle["synthetic_tag"],
                    "simulation_anchor_date": bundle["simulation_anchor_date"],
                    "vendor_ids": [v["vendor_id"] for v in bundle["vendors"]],
                    "material_ids": [m["material_id"] for m in bundle["materials"]],
                    "sku_ids": [s["sku_id"] for s in bundle["vendor_catalog"]],
                    "counts": {
                        "vendors": len(bundle["vendors"]),
                        "materials": len(bundle["materials"]),
                        "vendor_catalog": len(bundle["vendor_catalog"]),
                    },
                },
                indent=2,
            ),
            encoding="utf-8",
        )

    if dry_run:
        return {
            "dry_run": True,
            "vendors": len(bundle["vendors"]),
            "materials": len(bundle["materials"]),
            "vendor_catalog": len(bundle["vendor_catalog"]),
        }

    store = StateStore()
    with store.transaction() as conn:
        before_v = int(conn.execute("SELECT COUNT(*) FROM eco_vendors").fetchone()["count"])
        before_m = int(conn.execute("SELECT COUNT(*) FROM eco_materials").fetchone()["count"])
        before_c = int(conn.execute("SELECT COUNT(*) FROM eco_vendor_catalog").fetchone()["count"])

        conn.executemany(
            """INSERT INTO eco_vendors (
                vendor_id, company_name, supplier_category, city, country, contact_name, email, phone,
                approved_status, certifications_json, manufacturing_capabilities_json, service_regions_json,
                payment_terms, contract_ref, risk_classification, response_time_hours, after_sales_score,
                on_time_delivery_pct, avg_delay_days, quality_acceptance_pct, rejection_rate_pct,
                order_fulfillment_pct, historical_order_count, complaints_count, synthetic_tag
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (vendor_id) DO NOTHING""",
            [
                (
                    v["vendor_id"], v["company_name"], v["supplier_category"], v["city"], v["country"],
                    v["contact_name"], v["email"], v["phone"], v["approved_status"],
                    json.dumps(v["certifications"]), json.dumps(v["manufacturing_capabilities"]), json.dumps(v["service_regions"]),
                    v["payment_terms"], v["contract_ref"], v["risk_classification"], v["response_time_hours"],
                    v["after_sales_score"], v["on_time_delivery_pct"], v["avg_delay_days"],
                    v["quality_acceptance_pct"], v["rejection_rate_pct"], v["order_fulfillment_pct"],
                    v["historical_order_count"], v["complaints_count"], v["synthetic_tag"],
                )
                for v in bundle["vendors"]
            ],
        )

        conn.executemany(
            """INSERT INTO eco_materials (
                material_id, material_name, category, sub_category, unit, specifications_json,
                material_grade, dimensions, standards_json, certifications_required_json,
                required_quantity, required_delivery_date, current_inventory, safety_stock, reorder_level,
                warehouse_id, dept_id, criticality, approved_substitutes_json, benchmark_unit_price_inr, synthetic_tag
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (material_id) DO NOTHING""",
            [
                (
                    m["material_id"], m["material_name"], m["category"], m["sub_category"], m["unit"],
                    json.dumps(m["specifications"]), m["material_grade"], m["dimensions"],
                    json.dumps(m["standards"]), json.dumps(m["certifications_required"]),
                    m["required_quantity"], m["required_delivery_date"], m["current_inventory"],
                    m["safety_stock"], m["reorder_level"], m["warehouse_id"], m["dept_id"],
                    m["criticality"], json.dumps(m["approved_substitutes"]), m["benchmark_unit_price_inr"], m["synthetic_tag"],
                )
                for m in bundle["materials"]
            ],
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
            [
                (
                    s["sku_id"], s["vendor_id"], s["material_id"], s["vendor_sku"], s["product_name"],
                    s["category"], s["manufacturer"], s["model_number"], json.dumps(s["specifications"]),
                    s["material_grade"], s["dimensions"], json.dumps(s["certifications"]), json.dumps(s["quality_standards"]),
                    s["available_stock"], s["reserved_stock"], s["moq"], s["max_supply_capacity"],
                    s["unit_price_inr"], json.dumps(s["discount_tiers"]), s["tax_rate_pct"], s["transportation_charge_inr"],
                    s["installation_charge_inr"], s["lead_time_days"], s["expedited_available"], s["expedited_lead_time_days"],
                    s["expedited_surcharge_inr"], s["estimated_delivery_date"], s["warranty_months"], s["return_policy"],
                    s["payment_terms"], s["quotation_valid_until"], s["partial_delivery_allowed"],
                    s["delivery_confidence"], s["updated_at"], s["synthetic_tag"],
                )
                for s in bundle["vendor_catalog"]
            ],
        )

        after_v = int(conn.execute("SELECT COUNT(*) FROM eco_vendors").fetchone()["count"])
        after_m = int(conn.execute("SELECT COUNT(*) FROM eco_materials").fetchone()["count"])
        after_c = int(conn.execute("SELECT COUNT(*) FROM eco_vendor_catalog").fetchone()["count"])

    return {
        "synthetic_tag": SYNTHETIC_TAG,
        "manifest": str(manifest_path),
        "vendors": {"before": before_v, "after": after_v, "inserted": after_v - before_v},
        "materials": {"before": before_m, "after": after_m, "inserted": after_m - before_m},
        "vendor_catalog": {"before": before_c, "after": after_c, "inserted": after_c - before_c},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed synthetic MAT-* vendor catalog expansion idempotently.")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    print(json.dumps(apply_seed(dry_run=args.dry_run), indent=2))
