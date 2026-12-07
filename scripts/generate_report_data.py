"""Supplemental synthetic project, BOM, PO, vendor-history, and delay-event generator (INR).

Extends scripts/generate_data.py with internally reconciled project controls data
in Indian Rupees (integer rupees, excl. GST) for Project Alpha (24MW Tier III Data Center):
  - data/project.json
  - data/materials_bom.json & data/materials_bom.csv
  - data/purchase_orders.json & data/purchase_orders.csv
  - data/delay_events.json
  - enriches data/vendors.json and data/schedule.json / data/schedule.csv in place.

All numbers reconcile programmatically in integer rupees:
  sum(package_budgets) == project.total_budget_inr == sum(activity.budget_weight_inr)
  sum(po.value_inr) == committed_inr
  sum(po.paid_inr) == spent_to_date_inr
  po.value_inr == material.quantity * material.unit_cost_inr
  po.outstanding_inr == po.value_inr - po.paid_inr
"""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any


PACKAGE_META: dict[str, dict[str, Any]] = {
    "PKG-SWG-480V": {
        "group_id": "SWG",
        "group_name": "480V Main Switchgear",
        "budget_inr": 122_000_000,
    },
    "PKG-MECH": {
        "group_id": "MECH",
        "group_name": "Chillers & Cooling (CRAH)",
        "budget_inr": 201_500_000,
    },
    "PKG-GEN": {
        "group_id": "GEN",
        "group_name": "Standby Generators & ATS",
        "budget_inr": 222_500_000,
    },
    "PKG-DIST": {
        "group_id": "DIST",
        "group_name": "UPS, PDUs & Distribution",
        "budget_inr": 117_500_000,
    },
    "PKG-MV": {
        "group_id": "MV",
        "group_name": "Medium Voltage Transformers",
        "budget_inr": 71_500_000,
    },
    "PKG-BUSWAY": {
        "group_id": "BUSWAY",
        "group_name": "Overhead Busway & Cabling",
        "budget_inr": 79_500_000,
    },
    "PKG-ELEC-ROUGH": {
        "group_id": "ELEC_ROUGH",
        "group_name": "Electrical Room Rough-In",
        "budget_inr": 25_200_000,
    },
    "PKG-FIRE": {
        "group_id": "FIRE",
        "group_name": "Fire & Life Safety",
        "budget_inr": 57_000_000,
    },
    "PKG-CIVIL": {
        "group_id": "CIVIL",
        "group_name": "Civil & Site Concrete",
        "budget_inr": 35_300_000,
    },
    "PKG-STRUCT": {
        "group_id": "STRUCT",
        "group_name": "Structural Steel & Dunnage",
        "budget_inr": 52_000_000,
    },
    "PKG-SEISMIC": {
        "group_id": "SEISMIC",
        "group_name": "Seismic Bracing (Zone 4)",
        "budget_inr": 23_500_000,
    },
    "PKG-ARCH": {
        "group_id": "ARCH",
        "group_name": "Architectural Enclosure & Security",
        "budget_inr": 22_500_000,
    },
    "PKG-CX": {
        "group_id": "CX",
        "group_name": "L4/L5 Commissioning & Energization",
        "budget_inr": 15_000_000,
    },
}


# Per-activity planned vs actual progress as of baseline Day 1 (2026-08-10)
# Sum of weight_inr == 1,04,50,00,000 (₹104.5 Cr), reconciling 1:1 per package
ACTIVITY_PROGRESS_DEFAULTS: dict[str, dict[str, Any]] = {
    "ACT-101": {"planned_pct": 100.0, "actual_pct": 100.0, "actual_start": "2026-05-01", "actual_finish": "2026-07-14", "weight_inr": 35_300_000, "is_milestone": True},
    "ACT-102": {"planned_pct": 42.0, "actual_pct": 38.0, "actual_start": "2026-07-16", "actual_finish": None, "weight_inr": 38_500_000, "is_milestone": True},
    "ACT-103": {"planned_pct": 15.0, "actual_pct": 12.0, "actual_start": "2026-08-06", "actual_finish": None, "weight_inr": 25_200_000, "is_milestone": False},
    "ACT-104": {"planned_pct": 65.0, "actual_pct": 25.0, "actual_start": "2026-07-20", "actual_finish": None, "weight_inr": 15_000_000, "is_milestone": True},
    "ACT-105": {"planned_pct": 5.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 88_500_000, "is_milestone": True},
    "ACT-106": {"planned_pct": 0.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 18_500_000, "is_milestone": False},
    "ACT-107": {"planned_pct": 28.0, "actual_pct": 26.0, "actual_start": "2026-07-02", "actual_finish": None, "weight_inr": 155_500_000, "is_milestone": True},
    "ACT-108": {"planned_pct": 18.0, "actual_pct": 5.0, "actual_start": "2026-07-25", "actual_finish": None, "weight_inr": 52_000_000, "is_milestone": True},
    "ACT-109": {"planned_pct": 12.0, "actual_pct": 4.0, "actual_start": "2026-08-05", "actual_finish": None, "weight_inr": 23_500_000, "is_milestone": False},
    "ACT-110": {"planned_pct": 14.0, "actual_pct": 14.0, "actual_start": "2026-08-01", "actual_finish": None, "weight_inr": 40_200_000, "is_milestone": False},
    "ACT-111": {"planned_pct": 22.0, "actual_pct": 20.0, "actual_start": "2026-07-22", "actual_finish": None, "weight_inr": 113_500_000, "is_milestone": True},
    "ACT-112": {"planned_pct": 16.0, "actual_pct": 4.0, "actual_start": "2026-07-28", "actual_finish": None, "weight_inr": 65_500_000, "is_milestone": True},
    "ACT-113": {"planned_pct": 20.0, "actual_pct": 18.0, "actual_start": "2026-07-25", "actual_finish": None, "weight_inr": 71_500_000, "is_milestone": False},
    "ACT-114": {"planned_pct": 8.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 102_500_000, "is_milestone": False},
    "ACT-115": {"planned_pct": 15.0, "actual_pct": 5.0, "actual_start": "2026-08-01", "actual_finish": None, "weight_inr": 53_800_000, "is_milestone": True},
    "ACT-116": {"planned_pct": 22.0, "actual_pct": 20.0, "actual_start": "2026-08-01", "actual_finish": None, "weight_inr": 16_000_000, "is_milestone": False},
    "ACT-117": {"planned_pct": 15.0, "actual_pct": 15.0, "actual_start": "2026-08-02", "actual_finish": None, "weight_inr": 13_500_000, "is_milestone": False},
    "ACT-118": {"planned_pct": 0.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 16_800_000, "is_milestone": False},
    "ACT-119": {"planned_pct": 0.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 15_000_000, "is_milestone": False},
    "ACT-120": {"planned_pct": 12.0, "actual_pct": 10.0, "actual_start": "2026-08-04", "actual_finish": None, "weight_inr": 22_500_000, "is_milestone": False},
    "ACT-121": {"planned_pct": 10.0, "actual_pct": 10.0, "actual_start": "2026-08-05", "actual_finish": None, "weight_inr": 12_500_000, "is_milestone": False},
    "ACT-122": {"planned_pct": 0.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 6_600_000, "is_milestone": False},
    "ACT-123": {"planned_pct": 0.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 15_000_000, "is_milestone": False},
    "ACT-124": {"planned_pct": 0.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 9_700_000, "is_milestone": False},
    "ACT-125": {"planned_pct": 0.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 3_400_000, "is_milestone": False},
    "ACT-126": {"planned_pct": 0.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 15_000_000, "is_milestone": True},
}


VENDOR_ENRICHMENTS: dict[str, dict[str, Any]] = {
    "VND-001": {
        "category": "Switchgear & Panelboards",
        "on_time_delivery_rate": 0.82,
        "avg_lead_time_days": 168,
        "reply_profile": {
            "behavior": "vague_reply",
            "typical_response_days": 3,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "reliability_notes": "Slow to commit to binding copper-bus redesign dates; often sends tentative estimates.",
        },
        "prior_purchase_history": [
            {"project": "Project Borealis 12MW", "period": "2024 Q2–Q4", "po_count": 3, "total_value_inr": 136_000_000},
            {"project": "Project Cedar 16MW", "period": "2025 Q1–Q3", "po_count": 2, "total_value_inr": 79_000_000},
        ],
    },
    "VND-002": {
        "category": "Switchgear & Power Gear",
        "on_time_delivery_rate": 0.76,
        "avg_lead_time_days": 196,
        "reply_profile": {
            "behavior": "confirms_date",
            "typical_response_days": 2,
            "expedite_available": True,
            "expedite_days_saved": 24,
            "expedite_cost_inr": 2_950_000,
            "reliability_notes": "Responds with factory slot ranges and an air-freight expedite option once escalated.",
        },
        "prior_purchase_history": [
            {"project": "Project Cedar 16MW", "period": "2025 Q1–Q4", "po_count": 2, "total_value_inr": 200_000_000},
        ],
    },
    "VND-003": {
        "category": "Medium Voltage & PDUs",
        "on_time_delivery_rate": 0.95,
        "avg_lead_time_days": 182,
        "reply_profile": {
            "behavior": "confirms_date",
            "typical_response_days": 1,
            "expedite_available": True,
            "expedite_days_saved": 14,
            "expedite_cost_inr": 1_250_000,
            "reliability_notes": "Highly responsive supplier; confirms production slots rapidly upon PO inquiry.",
        },
        "prior_purchase_history": [
            {"project": "Project Borealis 12MW", "period": "2024 Q1–Q3", "po_count": 4, "total_value_inr": 158_800_000},
            {"project": "Project Horizon 8MW", "period": "2025 Q2–Q4", "po_count": 2, "total_value_inr": 94_000_000},
        ],
    },
    "VND-004": {
        "category": "Electrical Distribution",
        "on_time_delivery_rate": None,  # Deliberately missing -> "Data not available"
        "avg_lead_time_days": 210,
        "reply_profile": {
            "behavior": "silent",
            "typical_response_days": None,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "reliability_notes": "Verified contact email missing from dataset; no automated reply expected.",
        },
        "prior_purchase_history": [],  # Deliberately empty -> "No prior history in the dataset"
    },
    "VND-005": {
        "category": "Chillers & Cooling",
        "on_time_delivery_rate": 0.86,
        "avg_lead_time_days": 154,
        "reply_profile": {
            "behavior": "asks_for_info",
            "typical_response_days": 2,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "clarification_needed": "Confirm chilled-water glycol mix percentage and Floor 4 structural curb load limit before releasing CRAH production.",
            "reliability_notes": "Requests engineering clarification before locking manufacturing slots.",
        },
        "prior_purchase_history": [
            {"project": "Project Borealis 12MW", "period": "2024 Q2–2025 Q1", "po_count": 3, "total_value_inr": 264_500_000},
            {"project": "Project Horizon 8MW", "period": "2025 Q1–Q4", "po_count": 2, "total_value_inr": 146_000_000},
        ],
    },
    "VND-006": {
        "category": "Standby Generators & ATS",
        "on_time_delivery_rate": 0.89,
        "avg_lead_time_days": 238,
        "reply_profile": {
            "behavior": "vague_reply",
            "typical_response_days": 3,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "reliability_notes": "Often replies without a firm delivery window until engineering management escalates.",
        },
        "prior_purchase_history": [
            {"project": "Project Cedar 16MW", "period": "2024 Q3–2025 Q3", "po_count": 3, "total_value_inr": 346_000_000},
        ],
    },
    "VND-007": {
        "category": "Fire Protection & Clean Agent",
        "on_time_delivery_rate": 0.93,
        "avg_lead_time_days": 84,
        "reply_profile": {
            "behavior": "confirms_date",
            "typical_response_days": 2,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "reliability_notes": "Consistent delivery windows once piping isometrics are signed off.",
        },
        "prior_purchase_history": [
            {"project": "Project Borealis 12MW", "period": "2024 Q3–Q4", "po_count": 2, "total_value_inr": 43_600_000},
            {"project": "Project Cedar 16MW", "period": "2025 Q2–Q3", "po_count": 2, "total_value_inr": 51_200_000},
        ],
    },
    "VND-008": {
        "category": "Structural Steel & Seismic",
        "on_time_delivery_rate": 0.84,
        "avg_lead_time_days": 70,
        "reply_profile": {
            "behavior": "asks_for_info",
            "typical_response_days": 2,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "clarification_needed": "Confirm Engineer-of-Record seismic anchor bolt spacing on the Floor 3 electrical room slab to complete the PE stamp.",
            "reliability_notes": "Needs structural engineer sign-off on Zone 4 lateral calculations before stamping.",
        },
        "prior_purchase_history": [
            {"project": "Project Borealis 12MW", "period": "2024 Q1–Q2", "po_count": 5, "total_value_inr": 124_300_000},
        ],
    },
    "VND-009": {
        "category": "Overhead Busway & Raceway",
        "on_time_delivery_rate": 0.88,
        "avg_lead_time_days": 112,
        "reply_profile": {
            "behavior": "silent",
            "typical_response_days": None,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "reliability_notes": "Unresponsive during peak copper mill allocation periods; requires reminder escalation past reply-by date.",
        },
        "prior_purchase_history": [
            {"project": "Project Horizon 8MW", "period": "2025 Q1–Q3", "po_count": 3, "total_value_inr": 73_000_000},
        ],
    },
    "VND-010": {
        "category": "Architectural Finishes & Security",
        "on_time_delivery_rate": 0.94,
        "avg_lead_time_days": 56,
        "reply_profile": {
            "behavior": "confirms_date",
            "typical_response_days": 2,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "reliability_notes": "Steady schedule adherence with prompt confirmations.",
        },
        "prior_purchase_history": [],  # Deliberately empty -> "No prior history in the dataset"
    },
    "VND-011": {
        "category": "Switchgear & Power Distribution",
        "on_time_delivery_rate": 0.87,
        "avg_lead_time_days": 189,
        "reply_profile": {
            "behavior": "confirms_date",
            "typical_response_days": 2,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "reliability_notes": "Competitive base equipment pricing; routinely excludes site rigging and ETAP studies.",
        },
        "prior_purchase_history": [
            {"project": "Project Deccan 10MW", "period": "2025 Q1–Q3", "po_count": 2, "total_value_inr": 98_500_000},
        ],
    },
    "VND-012": {
        "category": "Switchgear & Heavy Electricals",
        "on_time_delivery_rate": 0.90,
        "avg_lead_time_days": 175,
        "reply_profile": {
            "behavior": "confirms_date",
            "typical_response_days": 2,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "reliability_notes": "Includes freight and factory testing; excludes structural seismic anchorage by trade convention.",
        },
        "prior_purchase_history": [
            {"project": "Project Cedar 16MW", "period": "2024 Q4–2025 Q2", "po_count": 2, "total_value_inr": 114_000_000},
        ],
    },
    "VND-013": {
        "category": "Switchgear & Controls",
        "on_time_delivery_rate": 0.81,
        "avg_lead_time_days": 196,
        "reply_profile": {
            "behavior": "asks_for_info",
            "typical_response_days": 3,
            "expedite_available": False,
            "expedite_days_saved": 0,
            "expedite_cost_inr": 0,
            "clarification_needed": "Confirm whether owner accepts tin-plated aluminum busbars instead of copper.",
            "reliability_notes": "Submits value-engineered aluminum bus alternates below budget cap.",
        },
        "prior_purchase_history": [
            {"project": "Project Horizon 8MW", "period": "2025 Q2–Q4", "po_count": 1, "total_value_inr": 64_000_000},
        ],
    },
    "VND-014": {
        "category": "Switchgear & Critical Power",
        "on_time_delivery_rate": 0.96,
        "avg_lead_time_days": 168,
        "reply_profile": {
            "behavior": "confirms_date",
            "typical_response_days": 1,
            "expedite_available": True,
            "expedite_days_saved": 12,
            "expedite_cost_inr": 1_800_000,
            "reliability_notes": "High schedule reliability with dedicated express assembly line; excludes site freight.",
        },
        "prior_purchase_history": [
            {"project": "Project Borealis 12MW", "period": "2024 Q2–Q4", "po_count": 3, "total_value_inr": 142_000_000},
        ],
    },
}


# Building cross-section (6 floors + Roof) reconciled 1:1 with materials_bom & delay_events
BUILDING_FLOORS_SPEC: list[dict[str, Any]] = [
    {
        "floor_id": "FLR-01",
        "floor_number": 1,
        "is_roof": False,
        "short_label": "Floor 1",
        "name": "Floor 1 — Foundation Pad & Ground Utility Yard",
        "status": "BUILT",
        "plain_status": "Built",
        "pct_complete": 100.0,
        "work_done": [
            "Concrete equipment pads poured and cured (15 of 15 pours completed)",
            "Anchor bolt templates and embed plates installed (48 of 48 sets)",
            "Primary electrical room conduit stub-ups and ductbank received on site (4 of 12 runs installed, 8 staged)",
        ],
        "work_remaining": [],
        "product_codes": ["MAT-001", "MAT-003", "MAT-004"],
        "linked_delay_ids": [],
    },
    {
        "floor_id": "FLR-02",
        "floor_number": 2,
        "is_roof": False,
        "short_label": "Floor 2",
        "name": "Floor 2 — Structural Frame & Lower Cable Gallery",
        "status": "BUILT",
        "plain_status": "Built",
        "pct_complete": 100.0,
        "work_done": [
            "Main structural steel columns and girders erected across core bays (16 installed, 4 staged for upper tie-in)",
            "Lower cable gallery decking and tray supports completed (2 tray zones staged on site)",
            "Security lobby rough-in ready for ballistic mantrap doors",
        ],
        "work_remaining": [],
        "product_codes": ["MAT-002", "MAT-006", "MAT-012"],
        "linked_delay_ids": [],
    },
    {
        "floor_id": "FLR-03",
        "floor_number": 3,
        "is_roof": False,
        "short_label": "Floor 3",
        "name": "Floor 3 — Main Switchgear & Power Distribution Hall",
        "status": "IN_PROGRESS",
        "plain_status": "In progress",
        "pct_complete": 55.0,
        "work_done": [
            "Electrical room slab, raised-floor pedestals, and busway hangers installed",
            "Medium-voltage transformer vault pad ready for heavy-haul rigging",
        ],
        "work_remaining": [
            "Receive and install 480V Main Switchgear lineup (delayed by vendor factory backlog)",
            "Complete stamped Seismic Zone 4 bracing drawings and install bracing assemblies",
            "Receive 2500kVA Medium Voltage Substation Transformers (currently on the way)",
            "Approve shop drawings and install 3200A Overhead Copper Busway",
        ],
        "product_codes": ["MAT-005", "MAT-013", "MAT-016", "MAT-017"],
        "linked_delay_ids": ["DLY-001", "DLY-004", "DLY-005", "DLY-007"],
    },
    {
        "floor_id": "FLR-04",
        "floor_number": 4,
        "is_roof": False,
        "short_label": "Floor 4",
        "name": "Floor 4 — Data Hall A (Server White Space)",
        "status": "REMAINING",
        "plain_status": "Remaining",
        "pct_complete": 10.0,
        "work_done": [
            "Core floor slab poured; fire suppression piping layout submitted",
        ],
        "work_remaining": [
            "Place urgent purchase order for 400kVA Power Distribution Units (past safe order date)",
            "Finalize vendor quote and order 225A Remote Power Panels",
            "Release 300kW Chilled Water CRAH cooling units after submittal approval",
            "Install Clean Agent FM-200 & VESDA fire suppression system",
        ],
        "product_codes": ["MAT-010", "MAT-015", "MAT-018", "MAT-019"],
        "linked_delay_ids": ["DLY-003", "DLY-006", "DLY-008"],
    },
    {
        "floor_id": "FLR-05",
        "floor_number": 5,
        "is_roof": False,
        "short_label": "Floor 5",
        "name": "Floor 5 — Standby Generation & Transfer Hall",
        "status": "REMAINING",
        "plain_status": "Remaining",
        "pct_complete": 5.0,
        "work_done": [
            "Generator acoustic enclosure and vibration slab design reviewed",
        ],
        "work_remaining": [
            "Receive and rig 2.5MW Standby Diesel Generators (currently in factory production)",
            "Approve overdue submittal for 4000A Automatic Transfer Switches",
            "Order 3000kW Commissioning Load Bank Connection Cabinets before safe order date",
        ],
        "product_codes": ["MAT-008", "MAT-014", "MAT-020"],
        "linked_delay_ids": ["DLY-002"],
    },
    {
        "floor_id": "FLR-06",
        "floor_number": 6,
        "is_roof": False,
        "short_label": "Floor 6",
        "name": "Floor 6 — Chilled Water Plant & Mechanical Level",
        "status": "REMAINING",
        "plain_status": "Remaining",
        "pct_complete": 0.0,
        "work_done": [
            "Mechanical piping routing coordinated with structural frame",
        ],
        "work_remaining": [
            "Receive and set 1200-Ton Magnetic Bearing Chillers (ordered, production slot locked)",
            "Receive and connect Primary & Secondary Chilled Water Pump Skids (ordered)",
        ],
        "product_codes": ["MAT-009", "MAT-011"],
        "linked_delay_ids": [],
    },
    {
        "floor_id": "FLR-ROOF",
        "floor_number": 7,
        "is_roof": True,
        "short_label": "Roof",
        "name": "Roof — Chiller Structural Dunnage & Exhaust Deck",
        "status": "REMAINING",
        "plain_status": "Remaining",
        "pct_complete": 15.0,
        "work_done": [
            "Roof curb anchor templates verified; galvanized steel dunnage dispatched from plant",
        ],
        "work_remaining": [
            "Crane-lift and bolt Rooftop Chiller Structural Steel Dunnage upon flatbed arrival",
            "Complete roof weatherproofing and lightning protection grid",
        ],
        "product_codes": ["MAT-007"],
        "linked_delay_ids": [],
    },
]


def enrich_report_dataset(root: Path, project_start_date: str = "2026-08-10") -> dict[str, Any]:
    """Extend generated Project Alpha files with reconciled integer-INR project, BOM, PO, and delay data."""
    # ------------------------------------------------------------------
    # 1. Enrich vendors.json
    # ------------------------------------------------------------------
    vendors_path = root / "vendors.json"
    vendors: list[dict[str, Any]] = json.loads(vendors_path.read_text(encoding="utf-8"))
    for v in vendors:
        extra = VENDOR_ENRICHMENTS.get(v["vendor_id"], {})
        v.update(extra)
    vendors_path.write_text(json.dumps(vendors, indent=2), encoding="utf-8")
    vendor_by_id = {v["vendor_id"]: v for v in vendors}

    # ------------------------------------------------------------------
    # 2. Enrich schedule.json & schedule.csv with planned/actual progress
    # ------------------------------------------------------------------
    sched_path = root / "schedule.json"
    sched_doc: dict[str, Any] = json.loads(sched_path.read_text(encoding="utf-8"))
    activities = sched_doc["activities"]
    total_weight = 0
    for act in activities:
        prog = ACTIVITY_PROGRESS_DEFAULTS.get(
            act["activity_id"],
            {"planned_pct": 0.0, "actual_pct": 0.0, "actual_start": None, "actual_finish": None, "weight_inr": 8_000_000, "is_milestone": False},
        )
        act["planned_start"] = act["start_date"]
        act["planned_finish"] = act["finish_date"]
        act["actual_start"] = prog["actual_start"]
        act["actual_finish"] = prog["actual_finish"]
        act["planned_pct_complete"] = prog["planned_pct"]
        act["actual_pct_complete"] = prog["actual_pct"]
        act["budget_weight_inr"] = int(prog["weight_inr"])
        act["is_milestone"] = prog["is_milestone"]
        total_weight += int(prog["weight_inr"])

    sched_doc["currency"] = "INR"
    sched_doc["contract_start_date"] = "2026-05-01"
    sched_doc["contract_finish_date"] = "2027-05-30"
    sched_path.write_text(json.dumps(sched_doc, indent=2), encoding="utf-8")

    csv_fields = [
        "activity_id", "name", "wbs", "start_date", "finish_date",
        "total_float_days", "is_critical_path", "predecessors",
        "linked_submittal_ids", "package_id", "milestone_target", "notes",
        "planned_pct_complete", "actual_pct_complete", "actual_start",
        "actual_finish", "budget_weight_inr", "is_milestone",
    ]
    with (root / "schedule.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=csv_fields)
        w.writeheader()
        for act in activities:
            row = {k: act.get(k, "") for k in csv_fields}
            row["predecessors"] = ";".join(act.get("predecessors", []))
            row["linked_submittal_ids"] = ";".join(act.get("linked_submittal_ids", []))
            w.writerow(row)

    # ------------------------------------------------------------------
    # 3. Project master metadata & budget breakdown (data/project.json)
    # ------------------------------------------------------------------
    total_budget = sum(int(p["budget_inr"]) for p in PACKAGE_META.values())
    assert total_budget == total_weight, (
        f"Package budget ({total_budget}) must equal sum of schedule activity weights ({total_weight})"
    )

    project_doc = {
        "project_id": "PA-24MW-2026",
        "project_name": "Project Alpha — 24MW Tier III Data Center",
        "client_name": "Atlas Cloud Infrastructure (Synthetic)",
        "location": "Hyderabad Hi-Tech Industrial Corridor (Synthetic)",
        "contract_start_date": "2026-05-01",
        "contract_finish_date": "2027-05-30",
        "baseline_as_of_date": project_start_date,
        "total_budget_inr": total_budget,
        "currency": "INR",
        "gst_note": "All monetary figures exclude GST (excl. GST); tax schedules are not itemized in the project dataset.",
        "delay_cost_rate_per_day_inr": 155_000,
        "delay_cost_basis": "Site general conditions (₹71,000/day) + contractual Ready-for-Service liquidated damages (₹84,000/day), excl. GST",
        "delay_cost_source": "project.json (key=delay_cost_rate_per_day_inr)",
        "pct_complete_method": "Budget-weighted earned value across 26 CPM activities in data/schedule.json (sum(actual_pct * budget_weight_inr) / total_budget_inr)",
        "floors_total": sum(1 for f in BUILDING_FLOORS_SPEC if not f["is_roof"]),
        "floors_built": sum(1 for f in BUILDING_FLOORS_SPEC if not f["is_roof"] and f["status"] == "BUILT"),
        "floors_in_progress": sum(1 for f in BUILDING_FLOORS_SPEC if not f["is_roof"] and f["status"] == "IN_PROGRESS"),
        "today_activity_log": [
            "Verified Floor 3 raised-floor pedestal alignment and busway hanger spacing (ACT-103).",
            "Logged vendor delivery slip email (EML-008) from Meridian Switchgear Works on 480V Main Switchgear (MAT-013).",
            "Flagged 4 overdue equipment submittals (SUB-004, SUB-009, SUB-014, SUB-019) and 1 past-due order window (MAT-018).",
            "Confirmed 2500kVA Substation Transformers (MAT-005) passed factory witness testing and entered heavy-haul transit.",
        ],
        "packages": [
            {
                "package_id": pid,
                "name": meta["group_name"],
                "budget_inr": int(meta["budget_inr"]),
            }
            for pid, meta in PACKAGE_META.items()
        ],
        "s_curve_baseline": [
            {"month": "2026-05", "planned_pct": 3.5, "actual_pct": 3.5},
            {"month": "2026-06", "planned_pct": 9.0, "actual_pct": 8.8},
            {"month": "2026-07", "planned_pct": 15.2, "actual_pct": 13.4},
            {"month": "2026-08", "planned_pct": 19.3, "actual_pct": 15.1},
            {"month": "2026-09", "planned_pct": 26.5, "actual_pct": None},
            {"month": "2026-10", "planned_pct": 35.0, "actual_pct": None},
            {"month": "2026-11", "planned_pct": 44.5, "actual_pct": None},
            {"month": "2026-12", "planned_pct": 54.0, "actual_pct": None},
            {"month": "2027-01", "planned_pct": 65.0, "actual_pct": None},
            {"month": "2027-02", "planned_pct": 76.5, "actual_pct": None},
            {"month": "2027-03", "planned_pct": 86.0, "actual_pct": None},
            {"month": "2027-04", "planned_pct": 94.5, "actual_pct": None},
            {"month": "2027-05", "planned_pct": 100.0, "actual_pct": None},
        ],
    }
    (root / "project.json").write_text(json.dumps(project_doc, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    # 4. Materials / BOM (20 items across all 5 procurement statuses, integer INR
    #    with reconciled installed / on-site / in-transit / ordered / to-buy quantities)
    # ------------------------------------------------------------------
    materials_bom: list[dict[str, Any]] = [
        # --- DELIVERED (4) ---
        {
            "material_id": "MAT-001", "item": "Pad Concrete Mix & Reinforcing Bar", "package_id": "PKG-CIVIL",
            "quantity": 15, "unit": "pour", "unit_cost_inr": 2_300_000, "vendor_id": "VND-008",
            "qty_installed": 15, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 0,
            "status": "DELIVERED", "plain_status": "Installed", "po_number": "PO-2026-001", "activity_id": "ACT-101", "submittal_id": "SUB-001",
            "required_on_site_date": "2026-06-15", "lead_time_min_days": 21, "lead_time_likely_days": 28, "lead_time_max_days": 35,
            "float_days": 0, "notes": "Delivered and poured ahead of baseline",
        },
        {
            "material_id": "MAT-002", "item": "Primary Structural Steel Columns & Girders", "package_id": "PKG-STRUCT",
            "quantity": 20, "unit": "bay", "unit_cost_inr": 1_910_000, "vendor_id": "VND-008",
            "qty_installed": 16, "qty_on_site": 4, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 0,
            "status": "DELIVERED", "plain_status": "Delivered", "po_number": "PO-2026-002", "activity_id": "ACT-102", "submittal_id": "SUB-002",
            "required_on_site_date": "2026-07-15", "lead_time_min_days": 45, "lead_time_likely_days": 56, "lead_time_max_days": 70,
            "float_days": 0, "notes": "16 core bays erected; 4 upper-tie bays staged on site",
        },
        {
            "material_id": "MAT-003", "item": "Electrical Room Conduit Stub-Ups & Ductbank", "package_id": "PKG-ELEC-ROUGH",
            "quantity": 12, "unit": "run", "unit_cost_inr": 2_000_000, "vendor_id": "VND-009",
            "qty_installed": 4, "qty_on_site": 8, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 0,
            "status": "DELIVERED", "plain_status": "Delivered", "po_number": "PO-2026-003", "activity_id": "ACT-103", "submittal_id": "SUB-006",
            "required_on_site_date": "2026-08-05", "lead_time_min_days": 28, "lead_time_likely_days": 35, "lead_time_max_days": 42,
            "float_days": 4, "notes": "4 runs installed; 8 runs received and staged in laydown yard",
        },
        {
            "material_id": "MAT-004", "item": "Anchor Bolt Templates & Embed Plates", "package_id": "PKG-STRUCT",
            "quantity": 48, "unit": "set", "unit_cost_inr": 105_000, "vendor_id": "VND-008",
            "qty_installed": 48, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 0,
            "status": "DELIVERED", "plain_status": "Installed", "po_number": "PO-2026-004", "activity_id": "ACT-102", "submittal_id": "SUB-003",
            "required_on_site_date": "2026-07-05", "lead_time_min_days": 20, "lead_time_likely_days": 25, "lead_time_max_days": 30,
            "float_days": 0, "notes": "All 48 embed sets installed",
        },
        # --- IN TRANSIT (3) ---
        {
            "material_id": "MAT-005", "item": "2500kVA Medium Voltage Substation Transformers", "package_id": "PKG-MV",
            "quantity": 2, "unit": "unit", "unit_cost_inr": 34_800_000, "vendor_id": "VND-003",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 2, "qty_ordered": 0, "qty_to_buy": 0,
            "status": "IN_TRANSIT", "plain_status": "On the way", "po_number": "PO-2026-005", "activity_id": "ACT-113", "submittal_id": "SUB-007",
            "required_on_site_date": "2026-10-01", "lead_time_min_days": 140, "lead_time_likely_days": 168, "lead_time_max_days": 196,
            "float_days": 10, "notes": "Factory witness test passed; heavy haul en route",
        },
        {
            "material_id": "MAT-006", "item": "24-Inch Data Hall Cable Tray System", "package_id": "PKG-BUSWAY",
            "quantity": 10, "unit": "zone", "unit_cost_inr": 1_550_000, "vendor_id": "VND-009",
            "qty_installed": 0, "qty_on_site": 2, "qty_in_transit": 8, "qty_ordered": 0, "qty_to_buy": 0,
            "status": "IN_TRANSIT", "plain_status": "On the way", "po_number": "PO-2026-006", "activity_id": "ACT-116", "submittal_id": "SUB-020",
            "required_on_site_date": "2026-09-01", "lead_time_min_days": 42, "lead_time_likely_days": 56, "lead_time_max_days": 70,
            "float_days": 14, "notes": "2 zones staged on site; 8 zones dispatched from fabrication plant",
        },
        {
            "material_id": "MAT-007", "item": "Rooftop Chiller Structural Steel Dunnage", "package_id": "PKG-STRUCT",
            "quantity": 4, "unit": "frame", "unit_cost_inr": 2_200_000, "vendor_id": "VND-008",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 4, "qty_ordered": 0, "qty_to_buy": 0,
            "status": "IN_TRANSIT", "plain_status": "On the way", "po_number": "PO-2026-007", "activity_id": "ACT-117", "submittal_id": "SUB-022",
            "required_on_site_date": "2026-09-15", "lead_time_min_days": 45, "lead_time_likely_days": 60, "lead_time_max_days": 75,
            "float_days": 18, "notes": "Galvanizing complete; scheduled flatbed delivery",
        },
        # --- ORDERED (5) ---
        {
            "material_id": "MAT-008", "item": "2.5MW Standby Diesel Generators (Tier 4F)", "package_id": "PKG-GEN",
            "quantity": 2, "unit": "unit", "unit_cost_inr": 77_200_000, "vendor_id": "VND-006",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 2, "qty_to_buy": 0,
            "status": "ORDERED", "plain_status": "Ordered", "po_number": "PO-2026-008", "activity_id": "ACT-107", "submittal_id": "SUB-008",
            "required_on_site_date": "2027-02-20", "lead_time_min_days": 210, "lead_time_likely_days": 238, "lead_time_max_days": 266,
            "float_days": 5, "notes": "In factory production; Seismic Zone 4 certified",
        },
        {
            "material_id": "MAT-009", "item": "1200-Ton Magnetic Bearing Chillers", "package_id": "PKG-MECH",
            "quantity": 2, "unit": "unit", "unit_cost_inr": 55_400_000, "vendor_id": "VND-005",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 2, "qty_to_buy": 0,
            "status": "ORDERED", "plain_status": "Ordered", "po_number": "PO-2026-009", "activity_id": "ACT-111", "submittal_id": "SUB-013",
            "required_on_site_date": "2027-01-20", "lead_time_min_days": 140, "lead_time_likely_days": 154, "lead_time_max_days": 175,
            "float_days": 8, "notes": "PO released; compressor assembly slot locked",
        },
        {
            "material_id": "MAT-010", "item": "Clean Agent FM-200 Suppression & VESDA System", "package_id": "PKG-FIRE",
            "quantity": 4, "unit": "zone", "unit_cost_inr": 13_450_000, "vendor_id": "VND-007",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 4, "qty_to_buy": 0,
            "status": "ORDERED", "plain_status": "Ordered", "po_number": "PO-2026-010", "activity_id": "ACT-110", "submittal_id": "SUB-011",
            "required_on_site_date": "2026-12-01", "lead_time_min_days": 70, "lead_time_likely_days": 84, "lead_time_max_days": 98,
            "float_days": 12, "notes": "EML-004 confirms piping isometrics submitted; VESDA seismic cert pending audit",
        },
        {
            "material_id": "MAT-011", "item": "Primary & Secondary Chilled Water Pump Skids", "package_id": "PKG-MECH",
            "quantity": 4, "unit": "unit", "unit_cost_inr": 5_450_000, "vendor_id": "VND-005",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 4, "qty_to_buy": 0,
            "status": "ORDERED", "plain_status": "Ordered", "po_number": "PO-2026-011", "activity_id": "ACT-120", "submittal_id": "SUB-015",
            "required_on_site_date": "2027-01-10", "lead_time_min_days": 95, "lead_time_likely_days": 115, "lead_time_max_days": 135,
            "float_days": 22, "notes": "Pump curves in engineer review",
        },
        {
            "material_id": "MAT-012", "item": "Ballistic Security Mantrap Doors & Louvers", "package_id": "PKG-ARCH",
            "quantity": 4, "unit": "set", "unit_cost_inr": 5_150_000, "vendor_id": "VND-010",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 4, "qty_to_buy": 0,
            "status": "ORDERED", "plain_status": "Ordered", "po_number": "PO-2026-012", "activity_id": "ACT-121", "submittal_id": "SUB-026",
            "required_on_site_date": "2027-02-01", "lead_time_min_days": 45, "lead_time_likely_days": 56, "lead_time_max_days": 70,
            "float_days": 30, "notes": "On track; finish samples non-critical",
        },
        # --- SUBMITTAL PENDING (5) ---
        {
            "material_id": "MAT-013", "item": "480V Main Switchgear Lineup (4000A, 65 kAIC Copper)", "package_id": "PKG-SWG-480V",
            "quantity": 4, "unit": "section", "unit_cost_inr": 29_625_000, "vendor_id": "VND-002",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 4,
            "status": "SUBMITTAL_PENDING", "plain_status": "Delayed", "po_number": None, "activity_id": "ACT-105", "submittal_id": "SUB-004",
            "required_on_site_date": "2027-03-15", "lead_time_min_days": 196, "lead_time_likely_days": 224, "lead_time_max_days": 252,
            "float_days": 0, "notes": "Delayed: Meridian BID-002 (₹11,85,00,000 excl. GST) slips to 28-04-2027 per EML-008; SUB-004 is 17 days overdue",
        },
        {
            "material_id": "MAT-014", "item": "4000A Automatic Transfer Switch & Paralleling Gear", "package_id": "PKG-GEN",
            "quantity": 2, "unit": "unit", "unit_cost_inr": 26_000_000, "vendor_id": "VND-006",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 2, "qty_to_buy": 0,
            "status": "SUBMITTAL_PENDING", "plain_status": "Delayed", "po_number": "PO-2026-013", "activity_id": "ACT-108", "submittal_id": "SUB-009",
            "required_on_site_date": "2027-02-28", "lead_time_min_days": 170, "lead_time_likely_days": 195, "lead_time_max_days": 220,
            "float_days": 2, "notes": "Conditional PO issued; fabrication release blocked by overdue submittal SUB-009 (14 days overdue)",
        },
        {
            "material_id": "MAT-015", "item": "300kW Chilled Water CRAH Units (Data Hall A)", "package_id": "PKG-MECH",
            "quantity": 8, "unit": "unit", "unit_cost_inr": 8_000_000, "vendor_id": "VND-005",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 8, "qty_to_buy": 0,
            "status": "SUBMITTAL_PENDING", "plain_status": "Delayed", "po_number": "PO-2026-014", "activity_id": "ACT-112", "submittal_id": "SUB-014",
            "required_on_site_date": "2027-02-15", "lead_time_min_days": 140, "lead_time_likely_days": 165, "lead_time_max_days": 195,
            "float_days": 3, "notes": "PO on manufacturing hold pending SUB-014 submittal approval",
        },
        {
            "material_id": "MAT-016", "item": "Electrical Room Seismic Zone 4 Bracing Assemblies", "package_id": "PKG-SEISMIC",
            "quantity": 6, "unit": "zone", "unit_cost_inr": 3_700_000, "vendor_id": "VND-008",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 6,
            "status": "SUBMITTAL_PENDING", "plain_status": "Not ordered yet", "po_number": None, "activity_id": "ACT-109", "submittal_id": "SUB-017",
            "required_on_site_date": "2026-11-15", "lead_time_min_days": 56, "lead_time_likely_days": 70, "lead_time_max_days": 84,
            "float_days": 5, "notes": "SUB-017 draft missing PE stamp & Zone 4 calculations (EML-006); needs human review",
        },
        {
            "material_id": "MAT-017", "item": "3200A Overhead Copper Busway & Tap Units", "package_id": "PKG-BUSWAY",
            "quantity": 4, "unit": "run", "unit_cost_inr": 15_550_000, "vendor_id": "VND-009",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 4,
            "status": "SUBMITTAL_PENDING", "plain_status": "Delayed", "po_number": None, "activity_id": "ACT-115", "submittal_id": "SUB-019",
            "required_on_site_date": "2027-02-22", "lead_time_min_days": 105, "lead_time_likely_days": 126, "lead_time_max_days": 147,
            "float_days": 4, "notes": "SUB-019 is 10 days overdue; copper mill allocation at risk",
        },
        # --- YET TO BUY (3 — including 1 deliberately PAST its latest safe order date!) ---
        {
            "material_id": "MAT-018", "item": "400kVA Power Distribution Units (PDU) — Data Hall A", "package_id": "PKG-DIST",
            "quantity": 6, "unit": "unit", "unit_cost_inr": 12_200_000, "vendor_id": "VND-003",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 6,
            "status": "YET_TO_BUY", "plain_status": "Not ordered yet", "po_number": None, "activity_id": "ACT-114", "submittal_id": "SUB-016",
            "required_on_site_date": "2027-01-15", "lead_time_min_days": 140, "lead_time_likely_days": 168, "lead_time_max_days": 182,
            "float_days": 14, "notes": "Past latest safe order date (17-07-2026 at 182-day max lead time); immediate PO needed",
        },
        {
            "material_id": "MAT-019", "item": "225A Remote Power Panels (RPP) & 800A Panelboards", "package_id": "PKG-DIST",
            "quantity": 12, "unit": "unit", "unit_cost_inr": 3_500_000, "vendor_id": "VND-004",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 12,
            "status": "YET_TO_BUY", "plain_status": "Not ordered yet", "po_number": None, "activity_id": "ACT-114", "submittal_id": "SUB-018",
            "required_on_site_date": "2027-02-15", "lead_time_min_days": 130, "lead_time_likely_days": 150, "lead_time_max_days": 170,
            "float_days": 14, "notes": "Order window closes 29-08-2026; VoltEdge lead-time confirmation and verified contact missing",
        },
        {
            "material_id": "MAT-020", "item": "3000kW Commissioning Load Bank Connection Cabinet", "package_id": "PKG-GEN",
            "quantity": 2, "unit": "unit", "unit_cost_inr": 7_350_000, "vendor_id": "VND-006",
            "qty_installed": 0, "qty_on_site": 0, "qty_in_transit": 0, "qty_ordered": 0, "qty_to_buy": 2,
            "status": "YET_TO_BUY", "plain_status": "Not ordered yet", "po_number": None, "activity_id": "ACT-119", "submittal_id": "SUB-010",
            "required_on_site_date": "2027-02-01", "lead_time_min_days": 112, "lead_time_likely_days": 126, "lead_time_max_days": 140,
            "float_days": 20, "notes": "Upcoming purchase; latest safe order date 14-09-2026",
        },
    ]

    # Map each product to its allocated building floor(s)
    mat_to_floors: dict[str, list[str]] = {}
    for fl in BUILDING_FLOORS_SPEC:
        for code in fl["product_codes"]:
            mat_to_floors.setdefault(code, []).append(fl["floor_id"])

    for m in materials_bom:
        m["currency"] = "INR"
        m["vendor_name"] = vendor_by_id[m["vendor_id"]]["vendor_name"]
        m["unit_cost_inr"] = int(m["unit_cost_inr"])
        m["total_cost_inr"] = int(m["quantity"]) * int(m["unit_cost_inr"])
        m["qty_needed"] = int(m["quantity"])
        m["floor_ids"] = mat_to_floors.get(m["material_id"], [])
        inv_sum = (
            int(m["qty_installed"])
            + int(m["qty_on_site"])
            + int(m["qty_in_transit"])
            + int(m["qty_ordered"])
            + int(m["qty_to_buy"])
        )
        assert inv_sum == m["qty_needed"], (
            f"Inventory mismatch for {m['material_id']}: {inv_sum} != {m['qty_needed']}"
        )
        assert m["floor_ids"], f"Material {m['material_id']} has no floor allocation"

    (root / "materials_bom.json").write_text(json.dumps(materials_bom, indent=2), encoding="utf-8")
    csv_cols = [k for k in materials_bom[0].keys() if k != "floor_ids"] + ["floor_ids"]
    with (root / "materials_bom.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=csv_cols)
        w.writeheader()
        for m in materials_bom:
            row = dict(m)
            row["floor_ids"] = ";".join(m["floor_ids"])
            w.writerow(row)

    # Write reconciled data/floors.json
    (root / "floors.json").write_text(json.dumps(BUILDING_FLOORS_SPEC, indent=2), encoding="utf-8")

    mat_by_id = {m["material_id"]: m for m in materials_bom}

    # ------------------------------------------------------------------
    # 5. Purchase Orders (14 reconciled POs: PO.value_inr == MAT.total_cost_inr)
    # ------------------------------------------------------------------
    po_specs = [
        ("PO-2026-001", "MAT-001", "2026-05-05", "2026-06-02", "2026-06-08", "2026-06-15", "2026-06-06", 1.00, 1.00),
        ("PO-2026-002", "MAT-002", "2026-05-12", "2026-07-01", "2026-07-10", "2026-07-18", "2026-07-09", 1.00, 0.90),
        ("PO-2026-003", "MAT-003", "2026-06-22", "2026-07-24", "2026-07-31", "2026-08-06", "2026-07-30", 1.00, 0.85),
        ("PO-2026-004", "MAT-004", "2026-06-01", "2026-06-24", "2026-06-29", "2026-07-04", "2026-06-28", 1.00, 1.00),
        ("PO-2026-005", "MAT-005", "2026-05-10", "2026-09-12", "2026-09-24", "2026-10-08", None, 0.65, 0.50),
        ("PO-2026-006", "MAT-006", "2026-06-28", "2026-08-18", "2026-08-26", "2026-09-05", None, 0.70, 0.60),
        ("PO-2026-007", "MAT-007", "2026-07-02", "2026-08-25", "2026-09-04", "2026-09-18", None, 0.60, 0.50),
        ("PO-2026-008", "MAT-008", "2026-06-15", "2027-01-25", "2027-02-12", "2027-03-02", None, 0.35, 0.30),
        ("PO-2026-009", "MAT-009", "2026-07-10", "2026-12-20", "2027-01-12", "2027-01-28", None, 0.30, 0.25),
        ("PO-2026-010", "MAT-010", "2026-07-20", "2026-11-10", "2026-11-24", "2026-12-10", None, 0.25, 0.20),
        ("PO-2026-011", "MAT-011", "2026-07-25", "2026-12-15", "2027-01-05", "2027-01-22", None, 0.20, 0.15),
        ("PO-2026-012", "MAT-012", "2026-07-28", "2027-01-12", "2027-01-25", "2027-02-10", None, 0.25, 0.20),
        ("PO-2026-013", "MAT-014", "2026-07-22", "2027-02-18", "2027-03-14", "2027-03-28", None, 0.15, 0.10),
        ("PO-2026-014", "MAT-015", "2026-07-24", "2027-02-10", "2027-02-27", "2027-03-15", None, 0.15, 0.10),
    ]

    purchase_orders: list[dict[str, Any]] = []
    for po_num, mat_id, order_dt, exp_min, exp_likely, exp_max, actual_dt, inv_ratio, paid_ratio in po_specs:
        m = mat_by_id[mat_id]
        val = int(m["total_cost_inr"])
        invoiced = int(round(val * inv_ratio))
        paid = int(round(val * paid_ratio))
        outstanding = val - paid
        purchase_orders.append({
            "po_number": po_num,
            "currency": "INR",
            "material_id": mat_id,
            "item": m["item"],
            "package_id": m["package_id"],
            "vendor_id": m["vendor_id"],
            "vendor_name": m["vendor_name"],
            "order_date": order_dt,
            "value_inr": val,
            "invoiced_inr": invoiced,
            "paid_inr": paid,
            "outstanding_inr": outstanding,
            "expected_delivery_earliest": exp_min,
            "expected_delivery_likely": exp_likely,
            "expected_delivery_latest": exp_max,
            "actual_delivery_date": actual_dt,
            "status": "CLOSED" if actual_dt else "OPEN",
        })

    (root / "purchase_orders.json").write_text(json.dumps(purchase_orders, indent=2), encoding="utf-8")
    with (root / "purchase_orders.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(purchase_orders[0].keys()))
        w.writeheader()
        w.writerows(purchase_orders)

    # ------------------------------------------------------------------
    # 6. Structured Delay Events (known causes + suspected causes needing review)
    # ------------------------------------------------------------------
    delay_events = [
        {
            "delay_id": "DLY-001",
            "material_id": "MAT-013",
            "material_name": "480V Main Switchgear Lineup (4000A, 65 kAIC Copper)",
            "package_id": "PKG-SWG-480V",
            "activity_id": "ACT-105",
            "vendor_id": "VND-002",
            "vendor_name": "Meridian Switchgear Works",
            "planned_date": "2027-03-15",
            "forecast_earliest": "2027-04-14",
            "forecast_likely": "2027-04-28",
            "forecast_latest": "2027-05-12",
            "days_late": 44,
            "is_critical_path": True,
            "impact_on_finish_days": 44,
            "root_cause_category": "Factory lead time / vendor delivery slip",
            "root_cause_detail": "Meridian factory breaker sub-assembly backlog slips BID-002 delivery from 15-03-2027 to 28-04-2027; SUB-004 shop drawings also 17 days overdue.",
            "cause_certainty": "KNOWN",
            "confidence": 0.94,
            "source_document": "emails/inbox/EML-008.json",
            "source_locator": "email_id=EML-008",
            "source_excerpt": "Meridian Switchgear factory backlog pushes BID-002 delivery to 28-04-2027 (+44 days past 15-03-2027).",
            "secondary_sources": [
                {"document": "submittal_log.csv", "locator": "row=5", "excerpt": "SUB-004 due 24-07-2026, status OVERDUE (17d late)"},
                {"document": "schedule.json", "locator": "activity_id=ACT-105", "excerpt": "ACT-105 total_float_days=0, milestone 15-03-2027"},
            ],
        },
        {
            "delay_id": "DLY-002",
            "material_id": "MAT-014",
            "material_name": "4000A Automatic Transfer Switch & Paralleling Gear",
            "package_id": "PKG-GEN",
            "activity_id": "ACT-108",
            "vendor_id": "VND-006",
            "vendor_name": "Helios Power & Controls",
            "planned_date": "2027-02-28",
            "forecast_earliest": "2027-03-07",
            "forecast_likely": "2027-03-14",
            "forecast_latest": "2027-03-28",
            "days_late": 14,
            "is_critical_path": True,
            "impact_on_finish_days": 12,
            "root_cause_category": "Submittal overdue",
            "root_cause_detail": "SUB-009 (4000A ATS & paralleling gear) is 14 days overdue as of 10-08-2026, consuming all 2 days of critical-path float on ACT-108.",
            "cause_certainty": "KNOWN",
            "confidence": 0.92,
            "source_document": "submittal_log.csv",
            "source_locator": "row=10",
            "source_excerpt": "SUB-009 due 27-07-2026, status OVERDUE; vendor promised last week, still unreceived.",
            "secondary_sources": [
                {"document": "schedule.json", "locator": "activity_id=ACT-108", "excerpt": "ACT-108 is_critical_path=True, total_float_days=2"},
            ],
        },
        {
            "delay_id": "DLY-003",
            "material_id": "MAT-015",
            "material_name": "300kW Chilled Water CRAH Units (Data Hall A)",
            "package_id": "PKG-MECH",
            "activity_id": "ACT-112",
            "vendor_id": "VND-005",
            "vendor_name": "Cascade Cooling Corp",
            "planned_date": "2027-02-15",
            "forecast_earliest": "2027-02-22",
            "forecast_likely": "2027-02-27",
            "forecast_latest": "2027-03-15",
            "days_late": 12,
            "is_critical_path": True,
            "impact_on_finish_days": 9,
            "root_cause_category": "Submittal overdue",
            "root_cause_detail": "SUB-014 CRAH submittal is 12 days overdue, holding Cascade Cooling manufacturing slot release on ACT-112 (3d float).",
            "cause_certainty": "KNOWN",
            "confidence": 0.91,
            "source_document": "submittal_log.csv",
            "source_locator": "row=15",
            "source_excerpt": "SUB-014 (300kW CRAH Units) due 29-07-2026, status OVERDUE.",
            "secondary_sources": [
                {"document": "schedule.json", "locator": "activity_id=ACT-112", "excerpt": "ACT-112 is_critical_path=True, total_float_days=3"},
            ],
        },
        {
            "delay_id": "DLY-004",
            "material_id": "MAT-017",
            "material_name": "3200A Overhead Copper Busway & Tap Units",
            "package_id": "PKG-BUSWAY",
            "activity_id": "ACT-115",
            "vendor_id": "VND-009",
            "vendor_name": "Crestline Busway & Conduit",
            "planned_date": "2027-02-22",
            "forecast_earliest": "2027-02-28",
            "forecast_likely": "2027-03-04",
            "forecast_latest": "2027-03-18",
            "days_late": 10,
            "is_critical_path": True,
            "impact_on_finish_days": 6,
            "root_cause_category": "Submittal overdue",
            "root_cause_detail": "SUB-019 busway shop drawings are 10 days overdue on critical-path ACT-115 (4d float).",
            "cause_certainty": "KNOWN",
            "confidence": 0.89,
            "source_document": "submittal_log.csv",
            "source_locator": "row=20",
            "source_excerpt": "SUB-019 (3200A Overhead Busway) due 31-07-2026, status OVERDUE.",
            "secondary_sources": [
                {"document": "schedule.json", "locator": "activity_id=ACT-115", "excerpt": "ACT-115 is_critical_path=True, total_float_days=4"},
            ],
        },
        {
            "delay_id": "DLY-005",
            "material_id": "MAT-013",
            "material_name": "480V Switchgear Alternate Tie-Breaker Submittal (Apex)",
            "package_id": "PKG-SWG-480V",
            "activity_id": "ACT-104",
            "vendor_id": "VND-001",
            "vendor_name": "Apex Power Systems",
            "planned_date": "2026-08-25",
            "forecast_earliest": "2026-09-01",
            "forecast_likely": "2026-09-05",
            "forecast_latest": "2026-09-12",
            "days_late": 11,
            "is_critical_path": True,
            "impact_on_finish_days": 0,
            "root_cause_category": "Spec deviation / submittal rejected",
            "root_cause_detail": "Apex SUB-005 deviates from SPEC-26-24-13 (offers 42 kAIC & aluminum bus instead of required 65 kAIC & silver-plated copper bus), forcing resubmittal rejection.",
            "cause_certainty": "KNOWN",
            "confidence": 0.96,
            "source_document": "submittals/SUB-005-Apex-Switchgear-Submittal.pdf",
            "source_locator": "page=2",
            "source_excerpt": "Rated 42 kAIC with tin-plated aluminum main bus; deviates from SPEC-26-24-13 65 kAIC copper requirement.",
            "secondary_sources": [
                {"document": "specs/SPEC-26-24-13-480V-Switchgear.pdf", "locator": "page=1", "excerpt": "Minimum 65 kAIC interrupting rating and silver-plated copper bus mandatory."},
            ],
        },
        {
            "delay_id": "DLY-006",
            "material_id": "MAT-018",
            "material_name": "400kVA Power Distribution Units (PDU) — Data Hall A",
            "package_id": "PKG-DIST",
            "activity_id": "ACT-114",
            "vendor_id": "VND-003",
            "vendor_name": "Northstar Electrical Supply",
            "planned_date": "2027-01-15",
            "forecast_earliest": "2027-01-18",
            "forecast_likely": "2027-02-02",
            "forecast_latest": "2027-02-18",
            "days_late": 18,
            "is_critical_path": False,
            "impact_on_finish_days": 4,
            "root_cause_category": "Late PO (yet to buy)",
            "root_cause_detail": "MAT-018 remains unbought 24 days past its latest safe order date (17-07-2026 at 182d max lead time), eroding ACT-114's 14-day float.",
            "cause_certainty": "KNOWN",
            "confidence": 0.88,
            "source_document": "materials_bom.json",
            "source_locator": "material_id=MAT-018",
            "source_excerpt": "Status YET_TO_BUY; required_on_site_date 15-01-2027 with 140-182d lead time.",
            "secondary_sources": [
                {"document": "schedule.json", "locator": "activity_id=ACT-114", "excerpt": "ACT-114 total_float_days=14, milestone 15-03-2027"},
            ],
        },
        # --- SUSPECTED CAUSES (< 0.75 confidence -> labeled "Needs human review") ---
        {
            "delay_id": "DLY-007",
            "material_id": "MAT-016",
            "material_name": "Electrical Room Seismic Zone 4 Bracing Assemblies",
            "package_id": "PKG-SEISMIC",
            "activity_id": "ACT-109",
            "vendor_id": "VND-008",
            "vendor_name": "Ironclad Structural Fabrication",
            "planned_date": "2026-11-15",
            "forecast_earliest": "2026-11-22",
            "forecast_likely": "2026-12-01",
            "forecast_latest": "2026-12-14",
            "days_late": 16,
            "is_critical_path": False,
            "impact_on_finish_days": 11,
            "root_cause_category": "Missing document",
            "root_cause_detail": "EML-006 claims stamped seismic calculations were attached, but SUB-017 draft PDF omits PE stamp and Zone 4 lateral force tables; true engineering readiness unconfirmed.",
            "cause_certainty": "SUSPECTED",
            "confidence": 0.54,
            "source_document": "emails/inbox/EML-006.json",
            "source_locator": "email_id=EML-006",
            "source_excerpt": "Ironclad claims SUB-017 seismic calcs attached, but PDF lacks PE stamp and Zone 4 tables.",
            "secondary_sources": [
                {"document": "submittals/SUB-017-Seismic-Bracing-Draft.pdf", "locator": "page=1", "excerpt": "DRAFT — PE signature block blank; lateral force calculations omitted."},
            ],
        },
        {
            "delay_id": "DLY-008",
            "material_id": "MAT-019",
            "material_name": "225A Remote Power Panels (RPP) — VoltEdge Quote",
            "package_id": "PKG-DIST",
            "activity_id": "ACT-114",
            "vendor_id": "VND-004",
            "vendor_name": "VoltEdge Distribution",
            "planned_date": "2027-02-15",
            "forecast_earliest": "2027-02-20",
            "forecast_likely": "2027-03-05",
            "forecast_latest": "2027-03-22",
            "days_late": 18,
            "is_critical_path": False,
            "impact_on_finish_days": 0,
            "root_cause_category": "Missing document",
            "root_cause_detail": "VoltEdge quote omits binding factory lead time and test certification; potential additional slip cannot be quantified without vendor clarification.",
            "cause_certainty": "SUSPECTED",
            "confidence": 0.48,
            "source_document": "bids/BID-004-VoltEdge-Distribution.pdf",
            "source_locator": "page=2",
            "source_excerpt": "Delivery schedule listed as TBD pending factory allocation; kAIC test data omitted.",
            "secondary_sources": [],
        },
    ]
    (root / "delay_events.json").write_text(json.dumps(delay_events, indent=2), encoding="utf-8")

    return {
        "currency": "INR",
        "project_budget_inr": total_budget,
        "materials_count": len(materials_bom),
        "purchase_orders_count": len(purchase_orders),
        "committed_inr": sum(int(p["value_inr"]) for p in purchase_orders),
        "spent_to_date_inr": sum(int(p["paid_inr"]) for p in purchase_orders),
        "delay_events_count": len(delay_events),
        "floors_count": len(BUILDING_FLOORS_SPEC),
    }
