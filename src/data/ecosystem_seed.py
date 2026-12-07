"""Deterministic reproducible synthetic ecosystem generator (seed=42) covering
client organizations, departments, warehouses, 24 vendors, 60 multi-category materials,
200+ vendor catalog SKUs, 120 PRs, 80 RFQs, 220+ quotations, 220 POs + 440 PO lines,
220 shipments, 180 inspections, 210 invoices, payments, 36 delay events (incl. UNKNOWN),
and 340+ vendor communications — mathematically reconciled end-to-end.
"""
from __future__ import annotations

import json
import random
from datetime import date, timedelta
from pathlib import Path
from typing import Any

AS_OF_DATE = date(2026, 8, 10)
AS_OF_STR = AS_OF_DATE.isoformat()
CATALOG_REF_DATE = date(2026, 12, 5)
CATALOG_REF_STR = CATALOG_REF_DATE.isoformat()


def _iso(d: date) -> str:
    return d.isoformat()


def generate_ecosystem_bundle(seed: int = 42) -> dict[str, Any]:
    """Generate the complete, relationally consistent, reproducible procurement ecosystem."""
    rng = random.Random(seed)

    organizations = [
        {
            "org_id": "ORG-APEX-IND",
            "org_name": "Apex Heavy Manufacturing & Infrastructure Ltd (Synthetic Demo)",
            "industry": "Industrial Manufacturing & Critical Facilities",
            "headquarters": "Hyderabad, Telangana",
            "currency": "INR",
            "synthetic_tag": "SYNTHETIC_DEMO",
        },
        {
            "org_id": "ORG-ALPHA-DC",
            "org_name": "Project Alpha Data Center Engineering Division (Synthetic Demo)",
            "industry": "Hyperscale Data Center & MEP",
            "headquarters": "Hyderabad Hi-Tech Corridor",
            "currency": "INR",
            "synthetic_tag": "SYNTHETIC_DEMO",
        },
    ]

    departments = [
        {"dept_id": "DEPT-PWR", "org_id": "ORG-APEX-IND", "dept_name": "Powertrain & Drives Manufacturing", "manager_name": "Raghavendra Kulkarni", "allocated_budget_inr": 95_000_000},
        {"dept_id": "DEPT-FAB", "org_id": "ORG-APEX-IND", "dept_name": "Heavy Structural & Alloy Steel", "manager_name": "Meenakshi Deshmukh", "allocated_budget_inr": 140_000_000},
        {"dept_id": "DEPT-ELC", "org_id": "ORG-ALPHA-DC", "dept_name": "Plant Electrical & Switchgear", "manager_name": "Vikramaditya Nair", "allocated_budget_inr": 180_000_000},
        {"dept_id": "DEPT-FLUID", "org_id": "ORG-APEX-IND", "dept_name": "Thermal & Process Fluid Systems", "manager_name": "Suhasini Reddy", "allocated_budget_inr": 85_000_000},
        {"dept_id": "DEPT-CTRL", "org_id": "ORG-APEX-IND", "dept_name": "Industrial Electronics & Automation", "manager_name": "Arjun Subramanian", "allocated_budget_inr": 65_000_000},
        {"dept_id": "DEPT-EHS", "org_id": "ORG-ALPHA-DC", "dept_name": "Plant Safety & EHS Compliance", "manager_name": "Kavita Krishnan", "allocated_budget_inr": 35_000_000},
    ]

    warehouses = [
        {"warehouse_id": "WH-HYD-01", "org_id": "ORG-ALPHA-DC", "name": "Hyderabad Central Receiving Hub", "city": "Hyderabad", "region": "South", "capacity_utilization_pct": 74.5, "manager_name": "Srinivas Rao"},
        {"warehouse_id": "WH-PUN-02", "org_id": "ORG-APEX-IND", "name": "Pune Chakan Heavy Plant Depot", "city": "Pune", "region": "West", "capacity_utilization_pct": 68.0, "manager_name": "Prashant Joshi"},
        {"warehouse_id": "WH-CHN-03", "org_id": "ORG-APEX-IND", "name": "Chennai Sriperumbudur Motor Store", "city": "Chennai", "region": "South", "capacity_utilization_pct": 81.2, "manager_name": "Karthik Sundaram"},
        {"warehouse_id": "WH-BLR-04", "org_id": "ORG-APEX-IND", "name": "Bengaluru Peenya Electronics Vault", "city": "Bengaluru", "region": "South", "capacity_utilization_pct": 62.8, "manager_name": "Deepa Shetty"},
        {"warehouse_id": "WH-AMD-05", "org_id": "ORG-APEX-IND", "name": "Ahmedabad Sanand Steel Yard", "city": "Ahmedabad", "region": "West", "capacity_utilization_pct": 58.4, "manager_name": "Harshil Patel"},
    ]

    # 24 realistic vendors covering all categories with rich, differentiating operational profiles
    vendors_seed = [
        ("ECO-VND-001", "Kirloskar Precision Drives Pvt Ltd", "Industrial Motors", "Pune", "Anil Deshpande", "quotes@kpd-drives.example.in", "+91-20-5550-0101", ["ISO 9001", "IE3/IS 12615", "CE"], ["AC Induction Motors 1-250 HP", "VFD Coupled Drives"], ["South", "West"], "Net 30", "CON-MTR-2026-01", "LOW", 6, 94.0),
        ("ECO-VND-002", "Bharat Heavy Motors & Stators Ltd", "Industrial Motors", "Coimbatore", "Nandini Balasubramanian", "sales@bhms-motors.example.in", "+91-422-5550-0102", ["ISO 9001", "IE3", "ISO 14001"], ["Cast Iron TEFC Motors", "Explosion-Proof Motors"], ["South", "West", "North"], "Net 45", "CON-MTR-2026-02", "LOW", 8, 91.0),
        ("ECO-VND-003", "Deccan Value Electro-Mech", "Industrial Motors", "Secunderabad", "Ramesh Goud", "orders@deccanval.example.in", "+91-40-5550-0103", ["ISO 9001", "IS 12615"], ["Budget Industrial Motors", "Standard Duty Pumps"], ["South"], "50% Advance", "CON-MTR-2026-03", "HIGH", 24, 72.0),
        ("ECO-VND-004", "Surya High-Efficiency Motors Corp", "Industrial Motors", "Bengaluru", "Meera Iyengar", "bid@suryamotors.example.in", "+91-80-5550-0104", ["ISO 9001", "IE3", "IE4", "UL", "CE"], ["Super-Premium IE3/IE4 Drives"], ["All India"], "Net 30", "CON-MTR-2026-04", "LOW", 4, 96.0),
        ("ECO-VND-005", "Jindal Alloy & Structural Supply Co", "Structural Steel", "Raipur", "Sandeep Agarwal", "commercial@jindalalloy-demo.example.in", "+91-771-5550-0105", ["IS 2062", "ASTM A36", "ISO 9001"], ["Hot Rolled Beams", "IS 2062 Plates", "Rebar"], ["All India"], "Net 30", "CON-STL-2026-05", "LOW", 10, 90.0),
        ("ECO-VND-006", "Kalyani Ferrous Metalworks", "Structural Steel", "Pune", "Tushar Kalyani", "rfq@kalyaniferrous.example.in", "+91-20-5550-0106", ["IS 2062", "EN 10025", "ISO 9001"], ["Alloy Plates", "Seamless Hollow Sections"], ["West", "South"], "Net 45", "CON-STL-2026-06", "MEDIUM", 14, 86.0),
        ("ECO-VND-007", "Vizag Coastal Steel Traders", "Structural Steel", "Visakhapatnam", "Prakash Naidu", "trade@vizagsteel.example.in", "+91-891-5550-0107", ["IS 2062"], ["Merchant Bars", "Plates"], ["South", "East"], "Advance against PI", "CON-STL-2026-07", "HIGH", 30, 74.0),
        ("ECO-VND-008", "Tata Alloyed Steels Distribution (Demo)", "Structural Steel", "Jamshedpur", "Ritu Sinha", "dist@tataalloy-demo.example.in", "+91-657-5550-0108", ["IS 2062", "ASTM A572", "CE", "ISO 9001"], ["High-Tensile Plates", "Structural Fabrications"], ["All India"], "Net 30", "CON-STL-2026-08", "LOW", 6, 95.0),
        ("ECO-VND-009", "Semicon Industrial Electronics India", "Electronic Components", "Bengaluru", "Ashwin Hegde", "sales@semicon-ind.example.in", "+91-80-5550-0109", ["RoHS", "AEC-Q200", "UL", "ISO 9001"], ["IGBT Modules", "Industrial Relays", "PLCs"], ["All India"], "Net 30", "CON-ELN-2026-09", "LOW", 5, 93.0),
        ("ECO-VND-010", "Nandi MicroControls & Sensors", "Electronic Components", "Pune", "Pallavi Gokhale", "rfq@nandimicro.example.in", "+91-20-5550-0110", ["RoHS", "CE", "ISO 9001"], ["DIN Power Supplies", "Sensor Arrays", "PCB Modules"], ["West", "South"], "Net 30", "CON-ELN-2026-10", "MEDIUM", 12, 87.0),
        ("ECO-VND-011", "RapidTech Component Brokers", "Electronic Components", "Mumbai", "Farhan Merchant", "spot@rapidtech.example.in", "+91-22-5550-0111", ["RoHS"], ["Spot Electronics", "Legacy Controllers"], ["All India"], "100% Advance", "CON-ELN-2026-11", "HIGH", 18, 70.0),
        ("ECO-VND-012", "ABB-Spec Automation Partners (Demo)", "Electronic Components", "Chennai", "Shankar Narayan", "partners@abbspec-demo.example.in", "+91-44-5550-0112", ["RoHS", "UL", "CE", "SIL-3", "ISO 9001"], ["Safety Relays", "VFD Modules", "Smart Meters"], ["All India"], "Net 45", "CON-ELN-2026-12", "LOW", 6, 95.0),
        ("ECO-VND-013", "Flowserve Fluid Tech India (Demo)", "Industrial Pumps", "Coimbatore", "Ganeshan Iyer", "quotes@flowserve-demo.example.in", "+91-422-5550-0113", ["API 610", "ISO 5199", "ISO 9001", "CE"], ["Centrifugal Process Pumps", "Chilled Water Pumps"], ["All India"], "Net 30", "CON-PMP-2026-13", "LOW", 8, 94.0),
        ("ECO-VND-014", "AquaDyne Rotors & Hydronics", "Industrial Pumps", "Ahmedabad", "Jignesh Shah", "sales@aquadyne.example.in", "+91-79-5550-0114", ["ISO 5199", "ISO 9001"], ["Multistage Booster Pumps", "Dosing Skids"], ["West", "South"], "Net 30", "CON-PMP-2026-14", "MEDIUM", 12, 85.0),
        ("ECO-VND-015", "Kaveri Hydro Value Pumps", "Industrial Pumps", "Salem", "Murali Krishnan", "dispatch@kaverihydro.example.in", "+91-427-5550-0115", ["ISI"], ["Cast Iron Monoblock Pumps"], ["South"], "50% Advance", "CON-PMP-2026-15", "HIGH", 28, 73.0),
        ("ECO-VND-016", "Grundfos-Grade Systems Ltd (Demo)", "Industrial Pumps", "Chennai", "Lakshmi Venkat", "systems@grundfos-demo.example.in", "+91-44-5550-0116", ["ISO 5199", "WRAS", "CE", "UL", "ISO 9001"], ["Precision VFD Chill Pumps", "High-Head Inline Pumps"], ["All India"], "Net 45", "CON-PMP-2026-16", "LOW", 6, 97.0),
        ("ECO-VND-017", "SafeGuard Industrial PPE Corp", "Safety Equipment", "Hyderabad", "Divya Choudhary", "ehs@safeguard-ppe.example.in", "+91-40-5550-0117", ["EN 397", "ANSI Z89.1", "NFPA 70E", "ISI", "ISO 9001"], ["Arc-Flash Suits", "Fall Arrest Harnesses", "Helmets"], ["All India"], "Net 30", "CON-SAF-2026-17", "LOW", 4, 94.0),
        ("ECO-VND-018", "ShieldPro EHS Supply Co", "Safety Equipment", "Pune", "Nitin Kulkarni", "orders@shieldpro.example.in", "+91-20-5550-0118", ["EN 397", "EN 361", "ISI"], ["Respirators", "Chemical Gloves", "Safety Footwear"], ["West", "South"], "Net 30", "CON-SAF-2026-18", "MEDIUM", 10, 88.0),
        ("ECO-VND-019", "Metro Cheap Safety Mart", "Safety Equipment", "Mumbai", "Imran Shaikh", "mart@metrosafety.example.in", "+91-22-5550-0119", ["ISI"], ["Basic PPE Kits"], ["West"], "Advance", "CON-SAF-2026-19", "HIGH", 36, 68.0),
        ("ECO-VND-020", "Meridian Switchgear Works (Eco)", "Electrical Switchgear", "Hyderabad", "Suresh Venkataraman", "bids@meridianswg.example.com", "+91-40-5550-0120", ["IEC 61439", "IS 8623", "CE", "ISO 9001"], ["480V Switchgear", "MCC Panels", "ATS"], ["All India"], "Net 30", "CON-ELC-2026-20", "MEDIUM", 10, 89.0),
        ("ECO-VND-021", "Indus Critical Power Ltd (Eco)", "Electrical Switchgear", "Pune", "Ajay Malhotra", "power@induscritical.example.in", "+91-20-5550-0121", ["IEC 61439", "UL 891", "CE", "ISO 9001"], ["65kAIC Switchgear", "Busway Risers"], ["All India"], "Net 30", "CON-ELC-2026-21", "LOW", 6, 95.0),
        ("ECO-VND-022", "Helios Power & Controls (Eco)", "Electrical Switchgear", "Bengaluru", "Sonia Verma", "bids@heliospower.example.in", "+91-80-5550-0122", ["IEC 61439", "ISO 9001"], ["Paralleling ATS", "PDUs"], ["South", "West"], "Net 30", "CON-ELC-2026-22", "MEDIUM", 14, 84.0),
        ("ECO-VND-023", "Northstar Electrical Supply (Eco)", "Electrical Switchgear", "Ahmedabad", "Karan Mehta", "rfq@northstarelec.example.in", "+91-79-5550-0123", ["IEC 61439", "CE", "ISO 9001"], ["480V/415V Panels", "Transformers"], ["All India"], "Net 45", "CON-ELC-2026-23", "LOW", 8, 92.0),
        ("ECO-VND-024", "Apex Power Systems (Eco)", "Electrical Switchgear", "Chennai", "Rajesh Menon", "sales@apexpower.example.in", "+91-44-5550-0124", ["ISO 9001"], ["Aluminum-Bus Switchboards"], ["South"], "50% Advance", "CON-ELC-2026-24", "HIGH", 20, 75.0),
    ]

    vendor_map: dict[str, dict[str, Any]] = {}
    vendors: list[dict[str, Any]] = []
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
            "approved_status": "APPROVED",
            "certifications": row[7],
            "manufacturing_capabilities": row[8],
            "service_regions": row[9],
            "payment_terms": row[10],
            "contract_ref": row[11],
            "risk_classification": row[12],
            "response_time_hours": row[13],
            "after_sales_score": row[14],
            "on_time_delivery_pct": 0.0,
            "avg_delay_days": 0.0,
            "quality_acceptance_pct": 0.0,
            "rejection_rate_pct": 0.0,
            "order_fulfillment_pct": 0.0,
            "historical_order_count": 0,
            "complaints_count": 0,
            "synthetic_tag": "SYNTHETIC_DEMO",
        }
        vendors.append(v)
        vendor_map[v["vendor_id"]] = v

    # 60 unique materials across 6 categories (10 per category) with realistic domain specs!
    category_specs = [
        ("Industrial Motors", "DEPT-PWR", "WH-CHN-03", "unit", [
            ("5 HP Three-Phase TEFC Induction Motor (415V, IE3)", "Cast Iron FG260", "Frame 112M · Shaft 28x60mm", {"power_hp": 5.0, "power_kw": 3.7, "voltage_v": 415, "phase": "three-phase", "rpm": 1500, "efficiency_class": "IE3", "mounting": "Foot B3", "ip_rating": "IP55"}, ["IS 12615", "IEC 60034-30"], ["CE", "IE3", "ISO 9001"], 7200, 50),
            ("10 HP High-Efficiency Induction Motor (415V, IE3)", "Cast Iron FG260", "Frame 132M · Shaft 38x80mm", {"power_hp": 10.0, "power_kw": 7.5, "voltage_v": 415, "phase": "three-phase", "rpm": 1500, "efficiency_class": "IE3", "mounting": "Foot B3", "ip_rating": "IP55"}, ["IS 12615", "IEC 60034"], ["CE", "IE3"], 14500, 30),
            ("15 HP Flange-Mounted AC Motor (415V, IE3)", "Cast Iron", "Frame 160M · Flange B5", {"power_hp": 15.0, "power_kw": 11.0, "voltage_v": 415, "phase": "three-phase", "rpm": 1500, "efficiency_class": "IE3", "mounting": "Flange B5", "ip_rating": "IP55"}, ["IEC 60034"], ["CE", "IE3"], 24000, 20),
            ("25 HP Inverter-Duty Process Motor (415V, IE4)", "Cast Iron FG260", "Frame 180M · Foot/Flange", {"power_hp": 25.0, "power_kw": 18.5, "voltage_v": 415, "phase": "three-phase", "rpm": 1500, "efficiency_class": "IE4", "mounting": "B35", "ip_rating": "IP56"}, ["IEC 60034-30"], ["CE", "UL", "IE4"], 46000, 12),
            ("2 HP Compact Conveyor Motor (415V, IE3)", "Aluminum Alloy", "Frame 90L · 1440 RPM", {"power_hp": 2.0, "power_kw": 1.5, "voltage_v": 415, "phase": "three-phase", "rpm": 1440, "efficiency_class": "IE3", "mounting": "Foot B3", "ip_rating": "IP55"}, ["IS 12615"], ["CE", "IE3"], 4900, 60),
            ("7.5 HP VFD-Rated Fan Drive Motor (415V, IE3)", "Cast Iron", "Frame 132S · 1450 RPM", {"power_hp": 7.5, "power_kw": 5.5, "voltage_v": 415, "phase": "three-phase", "rpm": 1450, "efficiency_class": "IE3", "mounting": "Foot B3", "ip_rating": "IP55"}, ["IS 12615", "IEC 60034"], ["CE", "IE3"], 11200, 35),
            ("50 HP Heavy Crusher Drive Motor (415V, IE3)", "Cast Iron FG300", "Frame 225M · Dual Bearing", {"power_hp": 50.0, "power_kw": 37.0, "voltage_v": 415, "phase": "three-phase", "rpm": 1500, "efficiency_class": "IE3", "mounting": "Foot B3", "ip_rating": "IP55"}, ["IEC 60034"], ["CE", "IE3"], 98000, 6),
            ("3 HP Flameproof Ex-d Chemical Motor (415V, IE3)", "Cast Iron Ex-d", "Frame 100L · IIC T4", {"power_hp": 3.0, "power_kw": 2.2, "voltage_v": 415, "phase": "three-phase", "rpm": 1440, "efficiency_class": "IE3", "mounting": "Foot B3", "ip_rating": "IP66"}, ["IS/IEC 60079-1"], ["ATEX", "PESO", "IE3"], 15800, 18),
            ("20 HP Cooling Tower Fan Motor (415V, IE3)", "Cast Iron Epoxy", "Frame 160L · 980 RPM", {"power_hp": 20.0, "power_kw": 15.0, "voltage_v": 415, "phase": "three-phase", "rpm": 980, "efficiency_class": "IE3", "mounting": "Vertical V1", "ip_rating": "IP56"}, ["IEC 60034"], ["CE", "IE3"], 34500, 16),
            ("1 HP Single-Phase Auxiliary Blower Motor (230V)", "Aluminum", "Frame 80M · 1420 RPM", {"power_hp": 1.0, "power_kw": 0.75, "voltage_v": 230, "phase": "single-phase", "rpm": 1420, "efficiency_class": "IE3", "mounting": "Foot B3", "ip_rating": "IP54"}, ["IS 996"], ["ISI", "CE"], 3400, 45),
        ]),
        ("Structural Steel", "DEPT-FAB", "WH-AMD-05", "tonne", [
            ("IS 2062 E250B Structural Steel Plate (12mm)", "IS 2062 E250B", "2500 x 6300 x 12 mm", {"grade": "E250B", "thickness_mm": 12.0, "tensile_mpa_min": 410, "yield_mpa_min": 250, "width_mm": 2500, "length_mm": 6300}, ["IS 2062", "EN 10025"], ["MTC EN 10204 3.1", "ISI"], 68000, 80),
            ("IS 2062 E350BR High-Tensile Steel Plate (20mm)", "IS 2062 E350BR", "2500 x 10000 x 20 mm", {"grade": "E350BR", "thickness_mm": 20.0, "tensile_mpa_min": 490, "yield_mpa_min": 350, "width_mm": 2500, "length_mm": 10000}, ["IS 2062", "ASTM A572"], ["MTC 3.1", "ISI"], 73500, 60),
            ("ASTM A36 Hot-Rolled Structural Wide Flange Beam (W12x40)", "ASTM A36", "300 x 200 x 12000 mm", {"grade": "ASTM A36", "thickness_mm": 13.0, "tensile_mpa_min": 400, "yield_mpa_min": 250, "length_mm": 12000}, ["ASTM A36", "IS 2062"], ["MTC 3.1", "CE"], 71000, 95),
            ("ISMB 300 Heavy Structural I-Beam", "IS 2062 E250A", "300 x 140 x 12000 mm", {"grade": "E250A", "thickness_mm": 12.4, "tensile_mpa_min": 410, "yield_mpa_min": 250, "length_mm": 12000}, ["IS 808", "IS 2062"], ["ISI", "MTC 3.1"], 66500, 110),
            ("Fe 550D Seismic TMT Rebar (20mm)", "Fe 550D", "20mm Dia x 12000 mm", {"grade": "Fe 550D", "diameter_mm": 20.0, "tensile_mpa_min": 600, "yield_mpa_min": 550, "length_mm": 12000}, ["IS 1786"], ["ISI", "MTC 3.1"], 64000, 150),
            ("SS 304L Corrosion-Resistant Process Plate (8mm)", "SS 304L", "1500 x 3000 x 8 mm", {"grade": "SS 304L", "thickness_mm": 8.0, "tensile_mpa_min": 485, "yield_mpa_min": 170, "width_mm": 1500, "length_mm": 3000}, ["ASTM A240"], ["MTC 3.1", "ISO 9001"], 245000, 18),
            ("SS 316L Marine Grade Seamless Pipe (DN100 Sch 40)", "SS 316L", "114.3mm OD x 6.02mm WT x 6000mm", {"grade": "SS 316L", "thickness_mm": 6.02, "tensile_mpa_min": 485, "yield_mpa_min": 170, "od_mm": 114.3}, ["ASTM A312"], ["MTC 3.1", "PED"], 410000, 12),
            ("IS 4923 YSt 310 Hollow Structural Square Section (150x150x8)", "YSt 310", "150 x 150 x 8 x 6000 mm", {"grade": "YSt 310", "thickness_mm": 8.0, "tensile_mpa_min": 450, "yield_mpa_min": 310, "length_mm": 6000}, ["IS 4923"], ["ISI", "MTC 3.1"], 74500, 45),
            ("ISMC 250 Structural Channel Section", "IS 2062 E250", "250 x 80 x 12000 mm", {"grade": "E250", "thickness_mm": 14.1, "tensile_mpa_min": 410, "yield_mpa_min": 250, "length_mm": 12000}, ["IS 808"], ["ISI"], 65500, 55),
            ("ASTM A516 Gr 70 Boiler Pressure Vessel Plate (16mm)", "ASTM A516 Gr 70", "2000 x 6000 x 16 mm", {"grade": "A516 Gr 70", "thickness_mm": 16.0, "tensile_mpa_min": 485, "yield_mpa_min": 260, "width_mm": 2000, "length_mm": 6000}, ["ASTM A516", "ASME SA516"], ["MTC 3.2", "IBR"], 89000, 25),
        ]),
        ("Electronic Components", "DEPT-CTRL", "WH-BLR-04", "unit", [
            ("24VDC 20A Industrial DIN-Rail Power Supply (480W)", "Industrial FR4 / Aluminum", "125 x 85 x 121 mm", {"voltage_v": 24, "current_a": 20, "power_w": 480, "tolerance_pct": 1.0, "operating_temp_min_c": -25, "operating_temp_max_c": 70}, ["IEC 61000", "UL 508"], ["CE", "UL", "RoHS"], 6800, 40),
            ("1200V 100A Dual IGBT Power Module", "Silicon / AlN Ceramic", "106 x 62 x 30 mm", {"voltage_v": 1200, "current_a": 100, "tolerance_pct": 2.0, "operating_temp_min_c": -40, "operating_temp_max_c": 150}, ["IEC 60747"], ["RoHS", "UL"], 9200, 80),
            ("SIL-3 Dual-Channel Safety Relay Module (24VDC)", "Polyamide PA66", "22.5 x 99 x 114 mm", {"voltage_v": 24, "current_a": 6, "tolerance_pct": 0.5, "operating_temp_min_c": -25, "operating_temp_max_c": 65}, ["IEC 61508", "EN ISO 13849"], ["CE", "TUV", "UL", "RoHS"], 11500, 35),
            ("Modular Edge PLC Controller (32 I/O Ethernet/Modbus)", "Industrial Polymer", "140 x 110 x 85 mm", {"voltage_v": 24, "current_a": 2, "tolerance_pct": 0.2, "operating_temp_min_c": -20, "operating_temp_max_c": 65}, ["IEC 61131-2"], ["CE", "UL", "RoHS"], 38500, 18),
            ("4-20mA Industrial Temperature Transmitter (PT100, ±0.1%)", "SS 316L / Die-cast Al", "110 x 95 x 95 mm", {"voltage_v": 24, "current_a": 0.02, "tolerance_pct": 0.1, "operating_temp_min_c": -40, "operating_temp_max_c": 85}, ["IEC 60751"], ["CE", "ATEX", "RoHS"], 5400, 65),
            ("0.5 Class Multifunction Panel Power Meter (RS485)", "ABS Flame Retardant", "96 x 96 x 68 mm", {"voltage_v": 415, "current_a": 5, "tolerance_pct": 0.5, "operating_temp_min_c": -10, "operating_temp_max_c": 60}, ["IEC 62053-22"], ["CE", "UL", "RoHS"], 7900, 50),
            ("22kW 415V Industrial Variable Frequency Drive (VFD)", "Coated Steel Enclosure", "420 x 210 x 240 mm", {"voltage_v": 415, "current_a": 45, "power_kw": 22.0, "tolerance_pct": 1.0, "operating_temp_min_c": -10, "operating_temp_max_c": 50}, ["IEC 61800-3"], ["CE", "UL", "RoHS"], 64000, 14),
            ("PTFE High-Temp Shielded Instrumentation Cable (2-Core, per m)", "Tinned Copper / PTFE", "6.2mm OD", {"voltage_v": 600, "current_a": 12, "tolerance_pct": 2.0, "operating_temp_min_c": -65, "operating_temp_max_c": 200}, ["IEC 60332"], ["RoHS", "UL"], 210, 1500),
            ("3-Phase Surge Protection Device Type 1+2 (415V, 50kA)", "Polycarbonate", "72 x 90 x 65 mm", {"voltage_v": 415, "current_a": 50000, "tolerance_pct": 5.0, "operating_temp_min_c": -40, "operating_temp_max_c": 80}, ["IEC 61643-11"], ["CE", "RoHS"], 8600, 45),
            ("Industrial 8-Port Managed DIN PoE+ Gigabit Switch", "Rugged Aluminum IP40", "54 x 142 x 108 mm", {"voltage_v": 48, "current_a": 5, "tolerance_pct": 1.0, "operating_temp_min_c": -40, "operating_temp_max_c": 75}, ["IEEE 802.3at", "IEC 61000-6-2"], ["CE", "UL", "RoHS"], 24500, 22),
        ]),
        ("Industrial Pumps", "DEPT-FLUID", "WH-PUN-02", "unit", [
            ("End-Suction Centrifugal Process Pump (120 m3/h, 4.5 bar, SS316)", "SS 316", "DN100 x DN80 · Impeller 260mm", {"flow_rate_m3h": 120.0, "flow_rate_lpm": 2000.0, "pressure_bar": 4.5, "power_kw": 22.0, "material": "SS 316", "voltage_v": 415}, ["ISO 5199", "API 610"], ["CE", "ISO 9001"], 185000, 8),
            ("Chilled Water Inline Circulation Pump (250 m3/h, 6 bar)", "Ductile Iron / SS304", "DN150 Flange PN16", {"flow_rate_m3h": 250.0, "flow_rate_lpm": 4166.7, "pressure_bar": 6.0, "power_kw": 55.0, "material": "SS 304 Impeller", "voltage_v": 415}, ["ISO 5199"], ["CE", "WRAS", "ISO 9001"], 320000, 6),
            ("Vertical Multistage High-Head Boiler Feed Pump (45 m3/h, 16 bar)", "SS 316L", "DN65 Flange PN25", {"flow_rate_m3h": 45.0, "flow_rate_lpm": 750.0, "pressure_bar": 16.0, "power_kw": 30.0, "material": "SS 316L", "voltage_v": 415}, ["ISO 5199"], ["CE", "UL"], 215000, 7),
            ("Submersible Dewatering Sump Pump (80 m3/h, 2.5 bar)", "Cast Iron / High Chrome", "DN100 Hose Discharge", {"flow_rate_m3h": 80.0, "flow_rate_lpm": 1333.3, "pressure_bar": 2.5, "power_kw": 11.0, "material": "Cast Iron", "voltage_v": 415}, ["IS 14220"], ["ISI", "CE"], 78000, 12),
            ("Positive Displacement Diaphragm Chemical Dosing Pump (500 LPH, 10 bar)", "PVDF / PTFE", "DN25 Union", {"flow_rate_m3h": 0.5, "flow_rate_lpm": 8.33, "pressure_bar": 10.0, "power_kw": 0.75, "material": "PVDF", "voltage_v": 230}, ["API 675"], ["CE", "ISO 9001"], 62000, 15),
            ("Horizontal Split-Case Fire Fighting Jockey & Main Pump (410 m3/h, 8.8 bar)", "Cast Iron / Bronze", "DN200 x DN150", {"flow_rate_m3h": 410.0, "flow_rate_lpm": 6833.0, "pressure_bar": 8.8, "power_kw": 160.0, "material": "Bronze Impeller", "voltage_v": 415}, ["NFPA 20", "UL 448"], ["UL", "FM", "CE"], 890000, 3),
            ("Magnetic Drive Zero-Leakage Acid Transfer Pump (30 m3/h, 4 bar)", "ETFE Lined Cast Steel", "DN50 x DN40", {"flow_rate_m3h": 30.0, "flow_rate_lpm": 500.0, "pressure_bar": 4.0, "power_kw": 7.5, "material": "ETFE", "voltage_v": 415}, ["ISO 2858"], ["CE", "ATEX"], 148000, 5),
            ("Condenser Cooling Water Booster Pump (180 m3/h, 5 bar)", "Cast Iron / SS316", "DN125 Flange", {"flow_rate_m3h": 180.0, "flow_rate_lpm": 3000.0, "pressure_bar": 5.0, "power_kw": 37.0, "material": "SS 316", "voltage_v": 415}, ["ISO 5199"], ["CE", "ISO 9001"], 245000, 6),
            ("Rotary Screw Lube Oil Transfer Pump (18 m3/h, 12 bar)", "Carbon Steel / Nitride Screws", "DN50 Flange", {"flow_rate_m3h": 18.0, "flow_rate_lpm": 300.0, "pressure_bar": 12.0, "power_kw": 11.0, "material": "Alloy Steel", "voltage_v": 415}, ["API 676"], ["CE", "ISO 9001"], 134000, 8),
            ("Sanitary Stainless Hygienic Lobe Pump (25 m3/h, 6 bar)", "SS 316L Electropolished", "2.5-inch Tri-Clamp", {"flow_rate_m3h": 25.0, "flow_rate_lpm": 416.7, "pressure_bar": 6.0, "power_kw": 5.5, "material": "SS 316L", "voltage_v": 415}, ["3-A Sanitary", "EHEDG"], ["CE", "FDA"], 168000, 5),
        ]),
        ("Safety Equipment", "DEPT-EHS", "WH-HYD-01", "unit", [
            ("40 cal/cm2 Arc-Flash PPE Suit Kit (Size L)", "Nomex / Kevlar Blend", "Size L · 175-185cm", {"size": "L", "material": "Nomex/Kevlar", "arc_rating_cal": 40.0, "safety_certification": "NFPA 70E"}, ["NFPA 70E", "ASTM F1506"], ["NFPA 70E", "CE"], 42500, 25),
            ("Full-Body Dual-Lanyard Fall Arrest Harness (Size Universal)", "High-Tenacity Polyester", "Adjustable M-XL", {"size": "Universal", "material": "Polyester Webbing", "rated_load_kg": 140.0, "safety_certification": "EN 361"}, ["EN 361", "EN 355"], ["CE", "ISI"], 4800, 120),
            ("Class-E Dielectric Industrial Safety Helmet (Ratchet)", "HDPE UV-Stabilized", "53-62cm Adjustable", {"size": "Universal", "material": "HDPE", "voltage_insulation_v": 20000, "safety_certification": "EN 397"}, ["EN 397", "ANSI Z89.1"], ["ISI", "CE"], 850, 300),
            ("Self-Contained Breathing Apparatus SCBA (30-Min Carbon Cylinder)", "Carbon Fiber / Silicone Mask", "6.8L 300 bar Cylinder", {"size": "Universal", "material": "Carbon Fiber Composite", "duration_min": 30, "safety_certification": "EN 137"}, ["EN 137 Type 2", "NIOSH"], ["CE", "PESO"], 68000, 14),
            ("Steel-Toe Antistatic Electrical Hazard Safety Boots (Size 9)", "Full-Grain Leather / PU Sole", "UK 9 / EU 43", {"size": "UK 9", "material": "Leather + Composite Toe", "impact_joules": 200, "safety_certification": "EN ISO 20345 S3"}, ["EN ISO 20345", "IS 15298"], ["ISI", "CE"], 2950, 180),
            ("Portable Multi-Gas Detector (O2/CO/H2S/LEL)", "Polycarbonate IP68", "130 x 67 x 36 mm", {"size": "Handheld", "material": "Polycarbonate", "gases_count": 4, "safety_certification": "ATEX"}, ["IEC 60079", "EN 60079"], ["ATEX", "UL", "CE"], 29500, 20),
            ("25kV High-Voltage Electrical Insulating Gloves (Class 3, Size 10)", "Natural Latex Dielectric", "Length 410mm · Size 10", {"size": "10", "material": "Dielectric Latex", "voltage_insulation_v": 26500, "safety_certification": "IEC 60903"}, ["IEC 60903 Class 3"], ["CE", "ISI"], 6200, 60),
            ("Automated External Defibrillator (AED) Industrial Cabinet Kit", "ABS IP55 + Steel Cabinet", "320 x 260 x 110 mm", {"size": "Standard", "material": "ABS + Steel", "ip_rating": "IP55", "safety_certification": "CE Medical"}, ["IEC 60601"], ["CE", "FDA", "ISO 13485"], 94000, 6),
            ("Chemical Splash-Proof Lab & Plant Safety Goggles (Anti-Fog)", "Polycarbonate + PVC Seal", "Universal Fit", {"size": "Universal", "material": "Polycarbonate", "impact_rating": "BT", "safety_certification": "EN 166"}, ["EN 166", "ANSI Z87.1"], ["CE", "ANSI"], 620, 400),
            ("LOTO Master Electrical Lockout Tagout Kit (36-Piece)", "Nylon Non-Conductive", "Carry Box 380x240mm", {"size": "36-piece", "material": "Non-Conductive Nylon", "padlocks": 10, "safety_certification": "OSHA 1910.147"}, ["OSHA 1910.147"], ["CE", "ISO 9001"], 12400, 30),
        ]),
        ("Electrical Switchgear", "DEPT-ELC", "WH-HYD-01", "unit", [
            ("480V Main Switchgear Lineup (4000A, 65 kAIC Copper)", "Silver-Plated Copper Bus", "6800 x 1200 x 2200 mm", {"voltage_v": 480, "current_a": 4000, "kaic": 65, "bus_material": "copper", "phase": "three-phase"}, ["IEC 61439", "SPEC-26-24-13"], ["UL", "CE", "ISO 9001"], 24400000, 5),
            ("4000A Automatic Transfer Switch & Paralleling Gear", "Copper Bus / Arc-Resistant", "3200 x 1100 x 2200 mm", {"voltage_v": 480, "current_a": 4000, "kaic": 65, "bus_material": "copper", "phase": "three-phase"}, ["UL 1008", "IEC 60947-6-1"], ["UL", "CE"], 8850000, 2),
            ("11kV Vacuum Circuit Breaker RMU Panel (630A, 25 kA)", "SF6-Free / Copper", "1400 x 1000 x 2100 mm", {"voltage_v": 11000, "current_a": 630, "kaic": 25, "bus_material": "copper", "phase": "three-phase"}, ["IEC 62271-200"], ["CE", "ISO 9001"], 1650000, 6),
            ("415V Intelligent Motor Control Center (MCC, 1600A, Form 4b)", "Copper Bus", "4200 x 900 x 2200 mm", {"voltage_v": 415, "current_a": 1600, "kaic": 50, "bus_material": "copper", "phase": "three-phase"}, ["IEC 61439-2"], ["CE", "CPRI"], 2850000, 4),
            ("2500 kVA Cast Resin Dry-Type Distribution Transformer (11kV/415V)", "Copper Wound CRGO", "2400 x 1500 x 2350 mm", {"voltage_v": 11000, "power_kw": 2000.0, "bus_material": "copper", "phase": "three-phase", "efficiency_class": "ECODESIGN"}, ["IEC 60076-11"], ["CE", "CPRI"], 3900000, 3),
            ("400A Sandwich Copper Busway Riser Section (per 3m length)", "Electrolytic Copper", "3000 x 160 x 120 mm", {"voltage_v": 480, "current_a": 400, "kaic": 50, "bus_material": "copper", "ip_rating": "IP55"}, ["IEC 61439-6"], ["CE", "UL"], 118000, 24),
            ("500 kVAr Active Harmonic Filter & APFC Panel (415V)", "Copper / IGBT", "1600 x 800 x 2100 mm", {"voltage_v": 415, "current_a": 700, "kaic": 50, "bus_material": "copper", "phase": "three-phase"}, ["IEEE 519", "IEC 61000"], ["CE"], 940000, 4),
            ("300 kVA Floor-Mounted Data Center PDU with Isolation Transformer", "Copper / Powder Steel", "1200 x 900 x 2000 mm", {"voltage_v": 415, "current_a": 420, "kaic": 35, "bus_material": "copper", "phase": "three-phase"}, ["UL 1561", "IEC 61439"], ["UL", "CE"], 1420000, 8),
            ("800A Molded Case Circuit Breaker (MCCB, Electronic LSIG)", "Silver Alloy Contacts", "210 x 280 x 140 mm", {"voltage_v": 690, "current_a": 800, "kaic": 65, "phase": "three-phase"}, ["IEC 60947-2"], ["CE", "UL", "ISI"], 48500, 20),
            ("63A Double-Door Industrial Distribution Board (TPN IP43)", "CRCA Steel + Copper", "620 x 440 x 135 mm", {"voltage_v": 415, "current_a": 63, "kaic": 10, "bus_material": "copper", "ip_rating": "IP43"}, ["IS 8623", "IEC 61439-3"], ["ISI", "CE"], 11800, 40),
        ]),
    ]

    materials: list[dict[str, Any]] = []
    mat_by_cat: dict[str, list[dict[str, Any]]] = {}
    mat_map: dict[str, dict[str, Any]] = {}
    idx_m = 1
    for cat, dept_id, wh_id, unit, items in category_specs:
        mat_by_cat[cat] = []
        for idx_in_cat, (name, grade, dims, specs, stds, certs, bench_price, req_qty) in enumerate(items):
            mid = f"ECO-MAT-{idx_m:03d}"
            idx_m += 1
            due_offset = 18 + (idx_in_cat * 7)
            safety = max(2, req_qty // 4)
            cur_inv = max(0, req_qty // 5 if idx_in_cat % 3 != 0 else 1)
            m = {
                "material_id": mid,
                "material_name": name,
                "category": cat,
                "sub_category": name.split("(")[0].strip(),
                "unit": unit,
                "specifications": specs,
                "material_grade": grade,
                "dimensions": dims,
                "standards": stds,
                "certifications_required": certs,
                "required_quantity": req_qty,
                "required_delivery_date": _iso(AS_OF_DATE + timedelta(days=due_offset)),
                "current_inventory": cur_inv,
                "safety_stock": safety,
                "reorder_level": safety + max(2, req_qty // 3),
                "warehouse_id": wh_id,
                "dept_id": dept_id,
                "criticality": "CRITICAL" if idx_in_cat < 3 else ("HIGH" if idx_in_cat < 7 else "MEDIUM"),
                "approved_substitutes": [],
                "benchmark_unit_price_inr": bench_price,
                "synthetic_tag": "SYNTHETIC_DEMO",
            }
            materials.append(m)
            mat_by_cat[cat].append(m)
            mat_map[mid] = m

    # Set approved substitute material links cleanly inside each category
    for cat, mlist in mat_by_cat.items():
        if len(mlist) >= 3:
            mlist[0]["approved_substitutes"] = [mlist[1]["material_id"]]
            mlist[1]["approved_substitutes"] = [mlist[0]["material_id"]]

    # Group vendors by supplier category (4 vendors per category -> 240 SKUs across 60 materials -> realistic competing scenarios!)
    vendors_by_cat: dict[str, list[dict[str, Any]]] = {}
    for v in vendors:
        vendors_by_cat.setdefault(v["supplier_category"], []).append(v)

    catalog: list[dict[str, Any]] = []
    catalog_by_mat: dict[str, list[dict[str, Any]]] = {}
    sku_counter = 1

    for m in materials:
        cat = m["category"]
        cat_vendors = vendors_by_cat[cat]
        mid = m["material_id"]
        bench = m["benchmark_unit_price_inr"]
        req_qty = m["required_quantity"]
        catalog_by_mat[mid] = []

        # Create 4 distinct competing vendor SKUs per material (60 x 4 = 240 SKUs!)
        # Slot 0: Exact match, balanced price, full stock, meets deadline
        # Slot 1: Cheaper vendor failing mandatory spec OR insufficient stock / partial only
        # Slot 2: Compatible or Alternative vendor (different price/grade or slightly higher cost + superior warranty / bulk discount / expedite!)
        # Slot 3: Fast-lead premium OR incomplete spec / expired quotation edge case depending on material index
        mat_num = int(mid.split("-")[-1])
        for slot_i, v in enumerate(cat_vendors):
            sid = f"SKU-{sku_counter:03d}"
            sku_counter += 1
            specs_v = dict(m["specifications"])
            certs_v = list(m["certifications_required"])
            stds_v = list(m["standards"])
            prod_name = m["material_name"]
            partial_ok = True

            if slot_i == 0:
                # Balanced Exact Match: compliant, on budget, good stock
                unit_p = int(round(bench * rng.uniform(0.96, 1.03)))
                avail = max(req_qty + 12, int(req_qty * 1.4))
                reserved = max(0, avail - req_qty - 6)
                lead_d = 10 + (mat_num % 6)
                exp_avail = 1
                exp_lead = max(3, lead_d - 5)
                exp_sur = max(1500, int(unit_p * req_qty * 0.04))
                warranty_m = 24
                valid_until = _iso(CATALOG_REF_DATE + timedelta(days=45))
                delivery_conf = "CONFIRMED_COMMITMENT"
                moq = 1
                max_cap = max(avail * 2, req_qty * 4)
            elif slot_i == 1:
                # Competing low-cost vendor with realistic scenario variation:
                unit_p = int(round(bench * 0.78))
                if cat == "Industrial Motors" and mat_num == 1:
                    # Cheaper motor is only IE2 & 230V / 3.0 HP -> fails mandatory specs!
                    specs_v["efficiency_class"] = "IE2"
                    specs_v["power_hp"] = 3.0
                    specs_v["power_kw"] = 2.2
                    prod_name = m["material_name"].replace("5 HP", "3 HP").replace("IE3", "IE2")
                elif cat == "Structural Steel" and mat_num % 2 == 1:
                    specs_v["grade"] = "E250A"
                    specs_v["tensile_mpa_min"] = max(290, int(specs_v.get("tensile_mpa_min", 410)) - 90)
                elif cat == "Electrical Switchgear":
                    specs_v["bus_material"] = "aluminum"
                    specs_v["kaic"] = max(25, int(specs_v.get("kaic", 65)) - 23)
                elif cat == "Industrial Pumps":
                    specs_v["material"] = "Cast Iron"
                    specs_v["pressure_bar"] = round(float(specs_v.get("pressure_bar", 4.5)) * 0.65, 1)
                elif cat == "Electronic Components":
                    specs_v["tolerance_pct"] = round(float(specs_v.get("tolerance_pct", 1.0)) * 3.0, 2)
                elif cat == "Safety Equipment":
                    certs_v = ["ISI"]
                avail = max(1, req_qty // 2) if mat_num % 3 == 0 else req_qty + 5
                reserved = 0
                lead_d = 26 + (mat_num % 10)
                exp_avail = 0
                exp_lead = None
                exp_sur = 0
                warranty_m = 12
                valid_until = _iso(AS_OF_DATE - timedelta(days=5)) if mat_num % 5 == 0 else _iso(CATALOG_REF_DATE + timedelta(days=20))
                delivery_conf = "REQUIRES_VENDOR_CONFIRMATION"
                moq = max(1, req_qty // 4) if req_qty >= 8 else 1
                max_cap = max(req_qty, avail * 2)
            elif slot_i == 2:
                # Compatible/Alternative or Expedited option with bulk discounts
                unit_p = int(round(bench * 1.04))
                # For 5 HP motor, express equivalently in kW (3.73 kW -> 5.0 HP via unit conversion!)
                if cat == "Industrial Motors" and mat_num == 1:
                    specs_v.pop("power_hp", None)
                    specs_v["power_kw"] = 3.73
                # Partial delivery / insufficient stock test on selected items
                if mat_num % 4 == 2:
                    avail = max(2, int(req_qty * 0.65))
                    reserved = 0
                    partial_ok = True
                else:
                    avail = req_qty + 25
                    reserved = 5
                lead_d = 12 + (mat_num % 5)
                exp_avail = 1
                exp_lead = max(2, lead_d - 7)
                exp_sur = max(2500, int(unit_p * req_qty * 0.06))
                warranty_m = 36
                valid_until = _iso(CATALOG_REF_DATE + timedelta(days=30))
                delivery_conf = "ESTIMATED_SCHEDULE"
                moq = 1
                max_cap = req_qty * 5
            else:
                # Premium High-Quality / Long-Warranty Vendor (often higher unit price, super fast stock, OR unverified missing spec)
                unit_p = int(round(bench * (1.14 if mat_num % 2 == 0 else 0.99)))
                avail = req_qty + 40
                reserved = 4
                lead_d = 5 + (mat_num % 4)
                exp_avail = 1
                exp_lead = max(1, lead_d - 3)
                exp_sur = max(3000, int(unit_p * req_qty * 0.05))
                warranty_m = 60
                valid_until = _iso(CATALOG_REF_DATE + timedelta(days=60))
                delivery_conf = "CONFIRMED_COMMITMENT"
                moq = 1
                max_cap = req_qty * 6
                if mat_num % 6 == 0:
                    # Missing specification edge case -> must be flagged UNVERIFIED, never assumed match!
                    for drop_k in ("efficiency_class", "tensile_mpa_min", "tolerance_pct", "pressure_bar", "arc_rating_cal", "kaic"):
                        if drop_k in specs_v:
                            specs_v.pop(drop_k, None)
                            break

            discounts = (
                [{"min_qty": max(5, req_qty // 2), "discount_pct": 4.0}, {"min_qty": max(10, req_qty), "discount_pct": 8.0}]
                if slot_i in (0, 2, 3)
                else [{"min_qty": max(10, req_qty), "discount_pct": 2.0}]
            )
            tax_pct = 18.0 if cat != "Safety Equipment" else 12.0
            freight_inr = int(max(1200, min(85000, bench * max(1, req_qty) * 0.015))) if slot_i != 3 else int(max(1800, min(95000, bench * max(1, req_qty) * 0.02)))
            inst_inr = int(max(0, bench * 0.03)) if cat in ("Electrical Switchgear", "Industrial Pumps") and slot_i in (0, 3) else 0

            sku_row = {
                "sku_id": sid,
                "vendor_id": v["vendor_id"],
                "material_id": mid,
                "vendor_sku": f"{v['vendor_id'][-3:]}-{cat[:3].upper()}-{mat_num:02d}{slot_i}",
                "product_name": prod_name,
                "category": cat,
                "manufacturer": v["company_name"].split(" (")[0],
                "model_number": f"MDL-{cat[:2].upper()}-{100 + mat_num * 4 + slot_i}",
                "specifications": specs_v,
                "material_grade": m["material_grade"] if slot_i != 1 else specs_v.get("grade", specs_v.get("material", m["material_grade"])),
                "dimensions": m["dimensions"],
                "certifications": certs_v,
                "quality_standards": stds_v,
                "available_stock": avail,
                "reserved_stock": reserved,
                "moq": moq,
                "max_supply_capacity": max_cap,
                "unit_price_inr": unit_p,
                "discount_tiers": discounts,
                "tax_rate_pct": tax_pct,
                "transportation_charge_inr": freight_inr,
                "installation_charge_inr": inst_inr,
                "lead_time_days": lead_d,
                "expedited_available": exp_avail,
                "expedited_lead_time_days": exp_lead,
                "expedited_surcharge_inr": exp_sur,
                "estimated_delivery_date": _iso(CATALOG_REF_DATE + timedelta(days=min(7, lead_d) if (avail - reserved) >= req_qty else lead_d)),
                "warranty_months": warranty_m,
                "return_policy": "30-day no-questions replacement + site engineer visit" if slot_i in (0, 3) else "Standard 15-day factory return",
                "payment_terms": v["payment_terms"],
                "quotation_valid_until": valid_until,
                "partial_delivery_allowed": 1 if partial_ok else 0,
                "delivery_confidence": delivery_conf,
                "updated_at": f"{CATALOG_REF_STR}T08:00:00Z",
                "synthetic_tag": "SYNTHETIC_DEMO",
            }
            catalog.append(sku_row)
            catalog_by_mat[mid].append(sku_row)

    # Generate 120 Purchase Requisitions, 80 RFQs, 224 Quotations, 220 POs (440 PO lines),
    # 220 Shipments, 180 Inspections, 210 Invoices, 185 Payments, 36 Delays, 340 Communications
    prs: list[dict[str, Any]] = []
    rfqs: list[dict[str, Any]] = []
    quotations: list[dict[str, Any]] = []
    pos: list[dict[str, Any]] = []
    po_lines: list[dict[str, Any]] = []
    shipments: list[dict[str, Any]] = []
    inspections: list[dict[str, Any]] = []
    invoices: list[dict[str, Any]] = []
    payments: list[dict[str, Any]] = []
    delay_events: list[dict[str, Any]] = []
    communications: list[dict[str, Any]] = []

    req_names = ["Raghavendra Kulkarni", "Meenakshi Deshmukh", "Vikramaditya Nair", "Suhasini Reddy", "Arjun Subramanian", "Kavita Krishnan"]
    for i in range(1, 121):
        m = materials[(i - 1) % len(materials)]
        qty = max(2, int(m["required_quantity"] * rng.uniform(0.4, 1.0)))
        budget = int(m["benchmark_unit_price_inr"] * qty * 1.25)
        days_ago = rng.randint(5, 210)
        created = AS_OF_DATE - timedelta(days=days_ago)
        prs.append({
            "pr_id": f"PR-2026-{i:04d}",
            "dept_id": m["dept_id"],
            "material_id": m["material_id"],
            "warehouse_id": m["warehouse_id"],
            "requested_by": req_names[i % len(req_names)],
            "quantity": qty,
            "unit": m["unit"],
            "budget_limit_inr": budget,
            "required_date": _iso(created + timedelta(days=25)),
            "priority": "HIGH" if i % 3 == 0 else "MEDIUM",
            "status": "CONVERTED_TO_PO" if i <= 95 else ("QUOTED" if i <= 112 else "PENDING_APPROVAL"),
            "created_at": f"{_iso(created)}T09:00:00Z",
            "synthetic_tag": "SYNTHETIC_DEMO",
        })

    q_idx = 1
    c_idx = 1
    for i in range(1, 81):
        pr = prs[i - 1]
        mid = pr["material_id"]
        skus = catalog_by_mat[mid]
        invited = [s["vendor_id"] for s in skus[:3]]
        rfq_id = f"RFQ-2026-{i:04d}"
        rfqs.append({
            "rfq_id": rfq_id,
            "pr_id": pr["pr_id"],
            "material_id": mid,
            "requested_by_user_id": "client_seed_pm",
            "quantity": pr["quantity"],
            "budget_limit_inr": pr["budget_limit_inr"],
            "deadline_date": pr["required_date"],
            "invited_vendor_ids": invited,
            "requirements": {"material_id": mid, "quantity": pr["quantity"], "specs": mat_map[mid]["specifications"]},
            "status": "AWARDED" if i <= 68 else "OPEN",
            "created_at": pr["created_at"],
            "synthetic_tag": "SYNTHETIC_DEMO",
        })
        # Create ~2.8 quotes per RFQ (224 quotes total!)
        for k_s, s in enumerate(skus[:3]):
            if i > 74 and k_s == 2:
                continue
            qty = pr["quantity"]
            unit_p = s["unit_price_inr"]
            disc = 4.0 if qty >= 10 else 0.0
            sub = int(round(qty * unit_p * (1.0 - disc / 100.0)))
            tax = int(round(sub * (s["tax_rate_pct"] / 100.0)))
            freight = s["transportation_charge_inr"]
            inst = s["installation_charge_inr"]
            landed = sub + tax + freight + inst
            qid = f"QT-2026-{q_idx:04d}"
            q_idx += 1
            is_exp = (i % 19 == 0 and k_s == 1)
            v_until = _iso(AS_OF_DATE - timedelta(days=4)) if is_exp else _iso(AS_OF_DATE + timedelta(days=25))
            quotations.append({
                "quote_id": qid,
                "rfq_id": rfq_id,
                "vendor_id": s["vendor_id"],
                "material_id": mid,
                "sku_id": s["sku_id"],
                "unit_price_inr": unit_p,
                "quantity": qty,
                "discount_pct": disc,
                "tax_rate_pct": s["tax_rate_pct"],
                "transportation_charge_inr": freight,
                "installation_charge_inr": inst,
                "total_landed_cost_inr": landed,
                "lead_time_days": s["lead_time_days"],
                "promised_delivery_date": pr["required_date"] if k_s == 0 else _iso(date.fromisoformat(pr["required_date"]) + timedelta(days=5)),
                "valid_until": v_until,
                "warranty_months": s["warranty_months"],
                "is_alternative": 1 if k_s == 2 else 0,
                "status": "EXPIRED" if is_exp else ("ACCEPTED" if (i <= 68 and k_s == 0) else "SUBMITTED"),
                "notes": "Expired spot quote" if is_exp else ("Includes bulk discount & MTC 3.1" if disc > 0 else "Standard technical compliance"),
                "created_at": pr["created_at"],
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            if c_idx <= 360:
                communications.append({
                    "comm_id": f"COMM-{c_idx:05d}",
                    "vendor_id": s["vendor_id"],
                    "po_id": None,
                    "rfq_id": rfq_id,
                    "material_id": mid,
                    "direction": "OUTBOUND",
                    "message_type": "RFQ_SENT",
                    "subject": f"[{rfq_id}] Request for Quotation — {mat_map[mid]['material_name']} ({qty} {mat_map[mid]['unit']})",
                    "body": f"Please submit your firm INR quotation for {qty} {mat_map[mid]['unit']} of {mat_map[mid]['material_name']} delivered before {pr['required_date']}.",
                    "thread_id": f"THR-{rfq_id}-{s['vendor_id']}",
                    "sent_at": pr["created_at"],
                })
                c_idx += 1
                communications.append({
                    "comm_id": f"COMM-{c_idx:05d}",
                    "vendor_id": s["vendor_id"],
                    "po_id": None,
                    "rfq_id": rfq_id,
                    "material_id": mid,
                    "direction": "INBOUND",
                    "message_type": "QUOTE_SUBMITTED",
                    "subject": f"RE: [{rfq_id}] Quotation {qid} — Landed ₹{landed:,}",
                    "body": f"Quoted unit price ₹{unit_p:,}, lead time {s['lead_time_days']}d, landed total ₹{landed:,}. Valid until {v_until}.",
                    "thread_id": f"THR-{rfq_id}-{s['vendor_id']}",
                    "sent_at": pr["created_at"],
                })
                c_idx += 1

    # 220 Purchase Orders spanning 8 months (~240 days) so historical vendor KPIs are computed cleanly!
    # Also craft rich delay events (confirmed causes, unknown causes, quality failure, payment hold, partial shipments)
    dept_spend = {d["dept_id"]: {"committed": 0, "spent": 0} for d in departments}
    vendor_stats: dict[str, dict[str, Any]] = {
        v["vendor_id"]: {"orders": 0, "on_time": 0, "delays": [], "insp_pass": 0, "insp_total": 0, "ordered_qty": 0, "received_qty": 0, "complaints": 0}
        for v in vendors
    }

    delay_scenarios = [
        ("RAW_MATERIAL_SHORTAGE", "KNOWN", "Copper cathode / lamination steel shortage at rolling mill delayed winding by 12 days."),
        ("EQUIPMENT_BREAKDOWN", "KNOWN", "CNC stator boring machine spindle failure halted Shop #2 for 9 days."),
        ("PRODUCTION_CAPACITY", "KNOWN", "Export batch backlog pushed domestic assembly slot out by 14 days."),
        ("LOGISTICS_DISRUPTION", "KNOWN", "Interstate highway flood diversion near Nagpur delayed flat-bed trailer 7 days."),
        ("QUALITY_INSPECTION_FAIL", "KNOWN", "Third-party ultrasonic weld/insulation test failed batch #1, requiring rework."),
        ("PAYMENT_HOLD", "KNOWN", "Credit limit hold pending prior invoice milestone clearance."),
        ("UNKNOWN", "UNKNOWN", "Shipment slip reported without confirmed factory/carrier root cause in vendor logs."),
    ]

    line_idx = 1
    insp_idx = 1
    inv_idx = 1
    pay_idx = 1
    dly_idx = 1
    ship_idx = 1

    for p_i in range(1, 221):
        # Mix historical completed POs (1..184) and active/open/delayed POs (185..220)
        v = vendors[(p_i - 1) % len(vendors)]
        cat_mats = mat_by_cat.get(v["supplier_category"]) or materials[:10]
        m1 = cat_mats[(p_i - 1) % len(cat_mats)]
        m2 = cat_mats[p_i % len(cat_mats)]
        sku1 = next(s for s in catalog_by_mat[m1["material_id"]] if s["vendor_id"] == v["vendor_id"])
        sku2 = next(s for s in catalog_by_mat[m2["material_id"]] if s["vendor_id"] == v["vendor_id"])

        po_id = f"ECO-PO-2026-{p_i:04d}"
        if p_i <= 184:
            days_ago = 220 - p_i
            order_dt = AS_OF_DATE - timedelta(days=days_ago)
            promised_dt = order_dt + timedelta(days=max(7, sku1["lead_time_days"]))
        else:
            order_dt = AS_OF_DATE - timedelta(days=(p_i - 180))
            promised_dt = AS_OF_DATE + timedelta(days=(p_i - 202))

        q1 = max(2, min(15, m1["required_quantity"] // 2 + 1))
        q2 = max(1, min(10, m2["required_quantity"] // 3 + 1))
        up1 = sku1["unit_price_inr"]
        up2 = sku2["unit_price_inr"]
        lt1 = q1 * up1
        lt2 = q2 * up2
        subtotal = lt1 + lt2
        tax_inr = int(round(subtotal * (sku1["tax_rate_pct"] / 100.0)))
        freight_inr = sku1["transportation_charge_inr"]
        total_amt = subtotal + tax_inr + freight_inr

        # Determine realistic delivery & delay outcome aligned with vendor risk tier!
        risk = v["risk_classification"]
        is_hist_late = (p_i <= 184) and ((risk == "HIGH" and p_i % 2 == 0) or (risk == "MEDIUM" and p_i % 4 == 0) or (risk == "LOW" and p_i % 10 == 0))
        is_active_delayed = (p_i > 184) and (p_i <= 204)

        if p_i <= 184:
            delay_d = rng.randint(4, 16) if is_hist_late else 0
            actual_dt = promised_dt + timedelta(days=delay_d)
            if actual_dt > AS_OF_DATE:
                actual_dt = AS_OF_DATE - timedelta(days=1)
                delay_d = max(0, (actual_dt - promised_dt).days)
            po_status = "COMPLETED"
            acceptance = "ACCEPTED"
            revised_dt = actual_dt if delay_d > 0 else None
            disp1, disp2 = q1, q2
            # Realistic partial / rejection adjustments
            rej1 = 1 if (is_hist_late and risk == "HIGH" and q1 > 2) else 0
            acc1 = q1 - rej1
            acc2 = q2
        elif is_active_delayed:
            delay_d = 6 + (p_i % 14)
            revised_dt = promised_dt + timedelta(days=delay_d)
            actual_dt = None
            po_status = "PARTIALLY_DELIVERED" if p_i % 3 == 0 else "DELAYED"
            acceptance = "ACCEPTED"
            disp1 = max(1, q1 // 2) if p_i % 3 == 0 else 0
            disp2 = q2 if p_i % 3 == 0 else 0
            acc1 = disp1
            acc2 = disp2
            rej1 = 0
        else:
            delay_d = 0
            revised_dt = None
            actual_dt = None
            po_status = "IN_TRANSIT" if p_i <= 212 else ("PENDING_VENDOR_ACCEPTANCE" if p_i > 216 else "IN_PRODUCTION")
            acceptance = "PENDING" if p_i > 216 else "ACCEPTED"
            disp1 = q1 if po_status == "IN_TRANSIT" else 0
            disp2 = q2 if po_status == "IN_TRANSIT" else 0
            acc1 = 0
            acc2 = 0
            rej1 = 0

        linked_rfq = rfqs[(p_i - 1) % 68]["rfq_id"] if p_i <= 68 else None
        linked_pr = prs[(p_i - 1) % 95]["pr_id"] if p_i <= 95 else None
        po_row = {
            "po_id": po_id,
            "pr_id": linked_pr,
            "rfq_id": linked_rfq,
            "quote_id": None,
            "dept_id": m1["dept_id"],
            "vendor_id": v["vendor_id"],
            "warehouse_id": m1["warehouse_id"],
            "created_by_user_id": "client_seed_pm",
            "order_date": _iso(order_dt),
            "promised_delivery_date": _iso(promised_dt),
            "revised_delivery_date": _iso(revised_dt) if revised_dt else None,
            "actual_delivery_date": _iso(actual_dt) if actual_dt else None,
            "status": po_status,
            "vendor_acceptance": acceptance,
            "subtotal_inr": subtotal,
            "tax_inr": tax_inr,
            "freight_inr": freight_inr,
            "total_amount_inr": total_amt,
            "payment_terms": v["payment_terms"],
            "idempotency_key": f"seed-po-{po_id}",
            "synthetic_tag": "SYNTHETIC_DEMO",
        }
        pos.append(po_row)

        dept_spend[m1["dept_id"]]["committed"] += total_amt
        if po_status == "COMPLETED":
            dept_spend[m1["dept_id"]]["spent"] += total_amt

        po_lines.append({
            "line_id": f"POL-{line_idx:05d}",
            "po_id": po_id,
            "material_id": m1["material_id"],
            "sku_id": sku1["sku_id"],
            "ordered_qty": q1,
            "dispatched_qty": disp1,
            "received_qty": disp1 if po_status in ("COMPLETED", "PARTIALLY_DELIVERED") else 0,
            "accepted_qty": acc1 if po_status in ("COMPLETED", "PARTIALLY_DELIVERED") else 0,
            "rejected_qty": rej1,
            "unit_price_inr": up1,
            "line_total_inr": lt1,
        })
        line_idx += 1
        po_lines.append({
            "line_id": f"POL-{line_idx:05d}",
            "po_id": po_id,
            "material_id": m2["material_id"],
            "sku_id": sku2["sku_id"],
            "ordered_qty": q2,
            "dispatched_qty": disp2,
            "received_qty": disp2 if po_status in ("COMPLETED", "PARTIALLY_DELIVERED") else 0,
            "accepted_qty": acc2 if po_status in ("COMPLETED", "PARTIALLY_DELIVERED") else 0,
            "rejected_qty": 0,
            "unit_price_inr": up2,
            "line_total_inr": lt2,
        })
        line_idx += 1

        # Historical stats accumulation
        vs = vendor_stats[v["vendor_id"]]
        if po_status == "COMPLETED":
            vs["orders"] += 1
            if delay_d == 0:
                vs["on_time"] += 1
            else:
                vs["delays"].append(delay_d)
            vs["ordered_qty"] += (q1 + q2)
            vs["received_qty"] += (acc1 + acc2)
            if rej1 > 0:
                vs["complaints"] += 1

        # Shipment record per PO (220 total)
        ship_id = f"SHP-{ship_idx:05d}"
        ship_idx += 1
        disp_dt = actual_dt - timedelta(days=2) if actual_dt else (promised_dt - timedelta(days=2) if disp1 > 0 else order_dt + timedelta(days=5))
        ship_status = "DELIVERED" if po_status == "COMPLETED" else ("PARTIAL_DELIVERED" if po_status == "PARTIALLY_DELIVERED" else ("IN_TRANSIT" if po_status == "IN_TRANSIT" else ("DELAYED" if is_active_delayed else "PENDING_DISPATCH")))
        shipments.append({
            "shipment_id": ship_id,
            "po_id": po_id,
            "vendor_id": v["vendor_id"],
            "warehouse_id": m1["warehouse_id"],
            "tracking_number": f"TRK-{v['vendor_id'][-3:]}-{p_i:05d}",
            "carrier": ["BlueDart Freight", "TCI Express", "Safexpress Heavy", "Gati Industrial"][p_i % 4],
            "dispatch_date": _iso(disp_dt),
            "estimated_arrival_date": _iso(revised_dt or promised_dt),
            "actual_arrival_date": _iso(actual_dt) if actual_dt else None,
            "dispatched_qty": disp1 + disp2,
            "status": ship_status,
            "is_partial": 1 if po_status == "PARTIALLY_DELIVERED" else 0,
        })

        # Inspection record on first 180 completed POs
        if p_i <= 180:
            insp_qty = q1 + q2
            passed = (q1 - rej1) + q2
            failed = rej1
            vs["insp_total"] += insp_qty
            vs["insp_pass"] += passed
            inspections.append({
                "inspection_id": f"INS-{insp_idx:05d}",
                "po_id": po_id,
                "shipment_id": ship_id,
                "material_id": m1["material_id"],
                "vendor_id": v["vendor_id"],
                "inspector_name": ["S. Krishnan (QA)", "R. Patil (QC)", "M. Verma (EHS/QA)"][insp_idx % 3],
                "inspected_qty": insp_qty,
                "passed_qty": passed,
                "failed_qty": failed,
                "result": "PASSED_WITH_NOTES" if failed > 0 else "PASSED",
                "defect_notes": "1 unit failed dimensional tolerance check & returned for replacement." if failed > 0 else "All test certificates & dimensional checks passed.",
                "inspected_at": f"{_iso(actual_dt or AS_OF_DATE)}T15:30:00Z",
            })
            insp_idx += 1

        # Invoice + payment records on first 210 POs (aligned with PO totals, plus 4 intentional discrepancy flags)
        if p_i <= 210:
            inv_id = f"INV-2026-{inv_idx:04d}"
            inv_idx += 1
            is_disc = p_i in (192, 195, 198, 201)
            inv_total = total_amt + (12500 if is_disc else 0)
            is_paid = p_i <= 185
            invoices.append({
                "invoice_id": inv_id,
                "po_id": po_id,
                "vendor_id": v["vendor_id"],
                "invoice_date": _iso(actual_dt or promised_dt),
                "due_date": _iso((actual_dt or promised_dt) + timedelta(days=30)),
                "subtotal_inr": subtotal,
                "tax_inr": tax_inr,
                "freight_inr": freight_inr + (12500 if is_disc else 0),
                "total_amount_inr": inv_total,
                "paid_amount_inr": total_amt if is_paid else 0,
                "payment_status": "DISPUTED_DISCREPANCY" if is_disc else ("PAID" if is_paid else "PENDING"),
                "discrepancy_flag": 1 if is_disc else 0,
                "discrepancy_note": "Unapproved ₹12,500 demurrage/freight surcharge over PO value." if is_disc else "",
            })
            if is_paid:
                payments.append({
                    "payment_id": f"PAY-2026-{pay_idx:04d}",
                    "invoice_id": inv_id,
                    "po_id": po_id,
                    "vendor_id": v["vendor_id"],
                    "amount_inr": total_amt,
                    "payment_date": _iso((actual_dt or promised_dt) + timedelta(days=14)),
                    "payment_method": "NEFT/RTGS",
                    "status": "SETTLED",
                })
                pay_idx += 1

        # Active & historical Delay Events (36 total, explicitly including UNKNOWN causes!)
        if is_active_delayed or (is_hist_late and dly_idx <= 36):
            sc = delay_scenarios[(dly_idx - 1) % len(delay_scenarios)]
            delay_events.append({
                "delay_id": f"ECO-DLY-{dly_idx:04d}",
                "po_id": po_id,
                "material_id": m1["material_id"],
                "vendor_id": v["vendor_id"],
                "original_promised_date": _iso(promised_dt),
                "revised_delivery_date": _iso(revised_dt or (promised_dt + timedelta(days=delay_d))),
                "delay_days": max(1, delay_d),
                "affected_quantity": q1,
                "root_cause_category": sc[0],
                "root_cause_detail": sc[2],
                "cause_certainty": sc[1],
                "business_impact": f"Impacts {m1['dept_id']} assembly schedule ({m1['material_name']}) at {m1['warehouse_id']}.",
                "corrective_action": "Await supplier root-cause confirmation & factory recovery plan." if sc[1] == "UNKNOWN" else "Triggered expedite & dual-source evaluation.",
                "resolution_status": "RESOLVED" if po_status == "COMPLETED" else "OPEN",
            })
            dly_idx += 1
            if c_idx <= 360 and sc[1] != "UNKNOWN":
                communications.append({
                    "comm_id": f"COMM-{c_idx:05d}",
                    "vendor_id": v["vendor_id"],
                    "po_id": po_id,
                    "rfq_id": None,
                    "material_id": m1["material_id"],
                    "direction": "INBOUND",
                    "message_type": "DELAY_NOTICE",
                    "subject": f"[{po_id}] Delivery Schedule Revision Notice (+{delay_d}d)",
                    "body": sc[2],
                    "thread_id": f"THR-{po_id}",
                    "sent_at": f"{AS_OF_STR}T10:15:00Z",
                })
                c_idx += 1

    # Top up communications to >= 320 with realistic PO acknowledgments & dispatch confirmations
    for po in pos[:140]:
        if c_idx > 350:
            break
        communications.append({
            "comm_id": f"COMM-{c_idx:05d}",
            "vendor_id": po["vendor_id"],
            "po_id": po["po_id"],
            "rfq_id": po["rfq_id"],
            "material_id": None,
            "direction": "INBOUND",
            "message_type": "PO_ACKNOWLEDGMENT",
            "subject": f"[{po['po_id']}] Order Acknowledged — Target {_iso(date.fromisoformat(po['promised_delivery_date']))}",
            "body": f"Order {po['po_id']} accepted under {po['payment_terms']}. Production slot confirmed.",
            "thread_id": f"THR-{po['po_id']}",
            "sent_at": f"{po['order_date']}T16:00:00Z",
        })
        c_idx += 1

    # Reconcile department budgets & vendor KPIs strictly from historical records!
    for d in departments:
        did = d["dept_id"]
        d["committed_budget_inr"] = dept_spend[did]["committed"]
        d["spent_budget_inr"] = dept_spend[did]["spent"]
        # Ensure allocated budget comfortably reflects enterprise multi-quarter capex while letting scenarios hit tight bounds
        if d["allocated_budget_inr"] < d["committed_budget_inr"]:
            d["allocated_budget_inr"] = int(d["committed_budget_inr"] * 1.18)

    for v in vendors:
        vs = vendor_stats[v["vendor_id"]]
        cnt = vs["orders"]
        v["historical_order_count"] = cnt
        v["on_time_delivery_pct"] = round((vs["on_time"] / cnt) * 100.0, 2) if cnt else 0.0
        v["avg_delay_days"] = round(sum(vs["delays"]) / cnt, 2) if cnt else 0.0
        v["quality_acceptance_pct"] = round((vs["insp_pass"] / vs["insp_total"]) * 100.0, 2) if vs["insp_total"] else 100.0
        v["rejection_rate_pct"] = round(100.0 - v["quality_acceptance_pct"], 2)
        v["order_fulfillment_pct"] = round((vs["received_qty"] / vs["ordered_qty"]) * 100.0, 2) if vs["ordered_qty"] else 100.0
        v["complaints_count"] = vs["complaints"]

    return {
        "meta": {"seed": seed, "as_of_date": AS_OF_STR, "synthetic_tag": "SYNTHETIC_DEMO"},
        "organizations": organizations,
        "departments": departments,
        "warehouses": warehouses,
        "vendors": vendors,
        "materials": materials,
        "vendor_catalog": catalog,
        "purchase_requisitions": prs,
        "rfqs": rfqs,
        "quotations": quotations,
        "purchase_orders": pos,
        "po_lines": po_lines,
        "shipments": shipments,
        "inspections": inspections,
        "invoices": invoices,
        "payments": payments,
        "delay_events": delay_events,
        "communications": communications,
    }


def write_ecosystem_seed_json(output_path: Path | str, seed: int = 42) -> dict[str, Any]:
    bundle = generate_ecosystem_bundle(seed=seed)
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    return bundle


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent.parent
    out = root / "data" / "ecosystem_seed.json"
    b = write_ecosystem_seed_json(out, seed=42)
    counts = {k: len(v) for k, v in b.items() if isinstance(v, list)}
    print("Generated ecosystem_seed.json:", counts)
