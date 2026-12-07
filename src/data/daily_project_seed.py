"""Deterministic dated Project Management & Daily Activity seed generator (seed=42)
supporting intelligent "yesterday" calendar-day BI, month-end/year-end boundary checks,
planned-vs-actual task progress, material consumption, vendor linkage, financials, workforce,
and multi-severity confirmed/suspected/unknown issues across PostgreSQL `pm_*` tables."""
from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any


def generate_daily_project_bundle(seed: int = 42, anchor_today: str = "2026-12-05") -> dict[str, Any]:
    """Build reproducible dated project records across consecutive workdays, weekends/holidays,
    delayed workdays, month-end (2026-02-28) & year-end (2025-12-31) boundary windows."""
    today_dt = date.fromisoformat(anchor_today[:10])
    yday_dt = today_dt - timedelta(days=1)
    prev_yday_dt = today_dt - timedelta(days=2)

    projects = [
        {
            "project_id": "PRJ-ALPHA-DC",
            "org_id": "ORG-ALPHA-DC",
            "project_name": "Project Alpha — 24MW Tier III Data Center",
            "project_manager": "Vikramaditya Nair",
            "start_date": "2026-06-15",
            "planned_completion_date": "2027-05-30",
            "status": "DELAYED",
            "timezone": "Asia/Kolkata",
            "allocated_budget_inr": 600_000_000,
            "spent_budget_inr": 412_500_000,
            "methodology_note": "Weighted Task Execution Progress: Sum(task_weight * task_completion_ratio) / Sum(task_weight)",
            "synthetic_tag": "SYNTHETIC_DEMO",
        }
    ]

    milestones = [
        {"milestone_id": "MS-001", "project_id": "PRJ-ALPHA-DC", "title": "Core Structural & Piling Frame Complete", "owner_team": "Civil & Structural", "planned_date": "2026-09-15", "actual_date": "2026-09-14", "status": "COMPLETED", "weight_pct": 20.0, "synthetic_tag": "SYNTHETIC_DEMO"},
        {"milestone_id": "MS-002", "project_id": "PRJ-ALPHA-DC", "title": "Main Chiller Plant & Hydronic Risers Installed", "owner_team": "HVAC & Mechanical", "planned_date": "2026-11-20", "actual_date": "2026-11-24", "status": "COMPLETED", "weight_pct": 20.0, "synthetic_tag": "SYNTHETIC_DEMO"},
        {"milestone_id": "MS-003", "project_id": "PRJ-ALPHA-DC", "title": "Data Hall 1-2 Containment & Busway Rough-In", "owner_team": "MEP Installation", "planned_date": yday_dt.isoformat(), "actual_date": yday_dt.isoformat(), "status": "COMPLETED", "weight_pct": 15.0, "synthetic_tag": "SYNTHETIC_DEMO"},
        {"milestone_id": "MS-004", "project_id": "PRJ-ALPHA-DC", "title": "480V Main Switchgear & ATS Energization", "owner_team": "Electrical Commissioning", "planned_date": (today_dt + timedelta(days=12)).isoformat(), "actual_date": None, "status": "AT_RISK", "weight_pct": 25.0, "synthetic_tag": "SYNTHETIC_DEMO"},
        {"milestone_id": "MS-005", "project_id": "PRJ-ALPHA-DC", "title": "Integrated Systems Testing (IST Tier III)", "owner_team": "Commissioning QA", "planned_date": "2027-04-20", "actual_date": None, "status": "PENDING", "weight_pct": 20.0, "synthetic_tag": "SYNTHETIC_DEMO"},
    ]

    tasks = [
        {"task_id": "TSK-001", "project_id": "PRJ-ALPHA-DC", "department": "Civil & Structural", "responsible_team": "Structural Bay Alpha", "task_name": "Data Hall 3 Overhead Cable Tray & Frame Weld", "weight": 8.0, "planned_total_qty": 40.0, "unit": "bays", "baseline_start": "2026-11-25", "baseline_end": yday_dt.isoformat(), "current_status": "COMPLETED", "synthetic_tag": "SYNTHETIC_DEMO"},
        {"task_id": "TSK-002", "project_id": "PRJ-ALPHA-DC", "department": "MEP & Drives", "responsible_team": "Cooling Drive Team B", "task_name": "CRAH Cooling Fan IE3 Motor Mounting & Alignment", "weight": 12.0, "planned_total_qty": 20.0, "unit": "units", "baseline_start": "2026-11-28", "baseline_end": (today_dt + timedelta(days=3)).isoformat(), "current_status": "IN_PROGRESS", "synthetic_tag": "SYNTHETIC_DEMO"},
        {"task_id": "TSK-003", "project_id": "PRJ-ALPHA-DC", "department": "Plant Electrical", "responsible_team": "HV/LV Distribution Crew", "task_name": "480V Main Switchgear Lineup Anchoring & Busbar Tie-In", "weight": 18.0, "planned_total_qty": 12.0, "unit": "cubicles", "baseline_start": "2026-12-01", "baseline_end": (today_dt + timedelta(days=5)).isoformat(), "current_status": "DELAYED", "synthetic_tag": "SYNTHETIC_DEMO"},
        {"task_id": "TSK-004", "project_id": "PRJ-ALPHA-DC", "department": "Thermal & Process", "responsible_team": "Chilled Water Piping Team", "task_name": "Secondary Chilled-Water Centrifugal Pump Skid Grouting", "weight": 10.0, "planned_total_qty": 10.0, "unit": "skids", "baseline_start": "2026-11-29", "baseline_end": yday_dt.isoformat(), "current_status": "AWAITING_VERIFICATION", "synthetic_tag": "SYNTHETIC_DEMO"},
        {"task_id": "TSK-005", "project_id": "PRJ-ALPHA-DC", "department": "Plant Electrical", "responsible_team": "Paralleling Controls Team", "task_name": "4000A Automatic Transfer Switch & Relay Control Wiring", "weight": 12.0, "planned_total_qty": 16.0, "unit": "panels", "baseline_start": "2026-12-02", "baseline_end": (today_dt + timedelta(days=6)).isoformat(), "current_status": "BLOCKED", "synthetic_tag": "SYNTHETIC_DEMO"},
        {"task_id": "TSK-006", "project_id": "PRJ-ALPHA-DC", "department": "Safety & EHS", "responsible_team": "EHS & Arc-Flash Team", "task_name": "Main Electrical Room LOTO & Arc-Flash Boundary Signage", "weight": 6.0, "planned_total_qty": 12.0, "unit": "zones", "baseline_start": "2026-12-01", "baseline_end": yday_dt.isoformat(), "current_status": "COMPLETED", "synthetic_tag": "SYNTHETIC_DEMO"},
        {"task_id": "TSK-007", "project_id": "PRJ-ALPHA-DC", "department": "Automation & BMS", "responsible_team": "PLC & SCADA Team", "task_name": "Redundant PLC Rack Termination & Loop Checks", "weight": 14.0, "planned_total_qty": 30.0, "unit": "loops", "baseline_start": "2026-11-30", "baseline_end": (today_dt + timedelta(days=4)).isoformat(), "current_status": "IN_PROGRESS", "synthetic_tag": "SYNTHETIC_DEMO"},
        {"task_id": "TSK-008", "project_id": "PRJ-ALPHA-DC", "department": "MEP & Drives", "responsible_team": "Busway Riser Crew", "task_name": "Floor 4 Overhead Busway Tap-Off Box Installation", "weight": 20.0, "planned_total_qty": 24.0, "unit": "runs", "baseline_start": prev_yday_dt.isoformat(), "baseline_end": (today_dt + timedelta(days=2)).isoformat(), "current_status": "COMPLETED", "synthetic_tag": "SYNTHETIC_DEMO"},
    ]

    # Helpers to produce IST-morning / afternoon timestamps safely inside the exact UTC range of local IST day!
    def _ist_noon_utc(d: date, hour_ist: int = 14) -> str:
        # IST = UTC+05:30 -> 14:30 IST = 09:00 UTC (same calendar date in IST & UTC!)
        dt_local = datetime(d.year, d.month, d.day, hour_ist, 30, 0, tzinfo=timezone(timedelta(hours=5, minutes=30)))
        return dt_local.astimezone(timezone.utc).isoformat()

    work_logs: list[dict[str, Any]] = []
    snapshots: list[dict[str, Any]] = []
    financials: list[dict[str, Any]] = []
    issues: list[dict[str, Any]] = []

    # 1. Build consecutive 10-day history ending on today_dt (inclusive of a no-activity Sunday, prev_yday, yday, and today!)
    base_cum = 54.0
    fin_idx = 1
    log_idx = 1

    for offset in range(-9, 1):
        d = today_dt + timedelta(days=offset)
        ds = d.isoformat()
        # Make offset == -5 a zero-activity Sunday/Holiday to test "day with no recorded work"!
        if offset == -5:
            snapshots.append({
                "snapshot_id": f"SNP-{ds}",
                "project_id": "PRJ-ALPHA-DC",
                "snapshot_date": ds,
                "cumulative_completion_pct": round(base_cum, 1),
                "planned_completion_pct": round(base_cum + 2.0, 1),
                "daily_contribution_pct": 0.0,
                "completed_tasks": 2,
                "in_progress_tasks": 3,
                "pending_tasks": 2,
                "blocked_tasks": 1,
                "total_tasks": 8,
                "actual_spent_inr": 398_000_000,
                "workday_type": "WEEKEND_NO_ACTIVITY",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            continue

        if d == prev_yday_dt:
            contrib = 2.5
            base_cum = 65.0
            snapshots.append({
                "snapshot_id": f"SNP-{ds}",
                "project_id": "PRJ-ALPHA-DC",
                "snapshot_date": ds,
                "cumulative_completion_pct": 65.0,
                "planned_completion_pct": 67.0,
                "daily_contribution_pct": contrib,
                "completed_tasks": 2,
                "in_progress_tasks": 4,
                "pending_tasks": 1,
                "blocked_tasks": 1,
                "total_tasks": 8,
                "actual_spent_inr": 405_200_000,
                "workday_type": "NORMAL",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            work_logs.extend([
                {
                    "log_id": f"WL-{log_idx:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "task_id": "TSK-008",
                    "work_date": ds,
                    "work_timestamp_utc": _ist_noon_utc(d, 11),
                    "department": "MEP & Drives",
                    "responsible_team": "Busway Riser Crew",
                    "planned_qty": 10.0,
                    "actual_qty": 10.0,
                    "completion_status": "COMPLETED_AS_PLANNED",
                    "progress_delta_pct": 1.5,
                    "material_id": "ECO-MAT-052",
                    "material_consumed_qty": 10.0,
                    "po_id": "ECO-PO-0008",
                    "vendor_id": "ECO-VND-021",
                    "variance_reason": "",
                    "evidence_ref": f"SITE-LOG-{ds}-01",
                    "quality_status": "PASSED",
                    "workforce_planned": 14,
                    "workforce_actual": 14,
                    "notes": "Completed 10 overhead busway tap-off box runs on Floor 4 East wing.",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "log_id": f"WL-{log_idx + 1:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "task_id": "TSK-002",
                    "work_date": ds,
                    "work_timestamp_utc": _ist_noon_utc(d, 16),
                    "department": "MEP & Drives",
                    "responsible_team": "Cooling Drive Team B",
                    "planned_qty": 4.0,
                    "actual_qty": 3.0,
                    "completion_status": "PARTIALLY_COMPLETED",
                    "progress_delta_pct": 1.0,
                    "material_id": "ECO-MAT-001",
                    "material_consumed_qty": 3.0,
                    "po_id": "ECO-PO-0001",
                    "vendor_id": "ECO-VND-001",
                    "variance_reason": "Crane rigging shared with Data Hall 3 structural steel lift for 2 hours.",
                    "evidence_ref": f"SITE-LOG-{ds}-02",
                    "quality_status": "PASSED",
                    "workforce_planned": 10,
                    "workforce_actual": 9,
                    "notes": "Mounted 3 of 4 planned 5 HP TEFC IE3 drive units cleanly.",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
            ])
            log_idx += 2
            financials.append({
                "fin_id": f"FIN-{fin_idx:04d}",
                "project_id": "PRJ-ALPHA-DC",
                "txn_date": ds,
                "txn_timestamp_utc": _ist_noon_utc(d, 15),
                "category": "MATERIAL",
                "planned_amount_inr": 420_000,
                "actual_amount_inr": 405_000,
                "is_commitment": 0,
                "is_payment": 0,
                "reference_id": "ECO-PO-0008",
                "description": "Busway riser installation materials consumed (Day -2)",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            fin_idx += 1
        elif d == yday_dt:
            # Rich "YESTERDAY" narrative (+3.0 percentage points: 65.0% -> 68.0%!)
            base_cum = 68.0
            snapshots.append({
                "snapshot_id": f"SNP-{ds}",
                "project_id": "PRJ-ALPHA-DC",
                "snapshot_date": ds,
                "cumulative_completion_pct": 68.0,
                "planned_completion_pct": 71.0,
                "daily_contribution_pct": 3.0,
                "completed_tasks": 4,
                "in_progress_tasks": 2,
                "pending_tasks": 1,
                "blocked_tasks": 1,
                "total_tasks": 8,
                "actual_spent_inr": 409_850_000,
                "workday_type": "DELAYED",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            work_logs.extend([
                {
                    "log_id": f"WL-{log_idx:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "task_id": "TSK-001",
                    "work_date": ds,
                    "work_timestamp_utc": _ist_noon_utc(d, 11),
                    "department": "Civil & Structural",
                    "responsible_team": "Structural Bay Alpha",
                    "planned_qty": 8.0,
                    "actual_qty": 10.0,
                    "completion_status": "COMPLETED_AHEAD",
                    "progress_delta_pct": 1.1,
                    "material_id": "ECO-MAT-011",
                    "material_consumed_qty": 10.0,
                    "po_id": "ECO-PO-0012",
                    "vendor_id": "ECO-VND-005",
                    "variance_reason": "Pre-assembled IS 2062 steel brackets enabled +2 extra bays.",
                    "evidence_ref": f"QC-PASS-{ds}-101",
                    "quality_status": "PASSED",
                    "workforce_planned": 16,
                    "workforce_actual": 16,
                    "notes": "Achieved MS-003 containment frame sign-off ahead of target shift.",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "log_id": f"WL-{log_idx + 1:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "task_id": "TSK-006",
                    "work_date": ds,
                    "work_timestamp_utc": _ist_noon_utc(d, 13),
                    "department": "Safety & EHS",
                    "responsible_team": "EHS & Arc-Flash Team",
                    "planned_qty": 6.0,
                    "actual_qty": 6.0,
                    "completion_status": "COMPLETED_AS_PLANNED",
                    "progress_delta_pct": 0.6,
                    "material_id": "ECO-MAT-041",
                    "material_consumed_qty": 6.0,
                    "po_id": "ECO-PO-0041",
                    "vendor_id": "ECO-VND-017",
                    "variance_reason": "",
                    "evidence_ref": f"EHS-AUDIT-{ds}-04",
                    "quality_status": "PASSED",
                    "workforce_planned": 6,
                    "workforce_actual": 6,
                    "notes": "Completed arc-flash boundary interlocks & LOTO signage across all 6 bays.",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "log_id": f"WL-{log_idx + 2:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "task_id": "TSK-004",
                    "work_date": ds,
                    "work_timestamp_utc": _ist_noon_utc(d, 15),
                    "department": "Thermal & Process",
                    "responsible_team": "Chilled Water Piping Team",
                    "planned_qty": 4.0,
                    "actual_qty": 4.0,
                    "completion_status": "AWAITING_VERIFICATION",
                    "progress_delta_pct": 0.7,
                    "material_id": "ECO-MAT-031",
                    "material_consumed_qty": 4.0,
                    "po_id": "ECO-PO-0031",
                    "vendor_id": "ECO-VND-013",
                    "variance_reason": "Hydro-pressure test completed; QA sign-off certificate pending ultrasonic check.",
                    "evidence_ref": f"HYDRO-LOG-{ds}-09",
                    "quality_status": "AWAITING_QA",
                    "workforce_planned": 10,
                    "workforce_actual": 10,
                    "notes": "4 pump skids aligned & grouted; awaiting final ultrasonic weld clearance.",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "log_id": f"WL-{log_idx + 3:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "task_id": "TSK-007",
                    "work_date": ds,
                    "work_timestamp_utc": _ist_noon_utc(d, 16),
                    "department": "Automation & BMS",
                    "responsible_team": "PLC & SCADA Team",
                    "planned_qty": 8.0,
                    "actual_qty": 6.0,
                    "completion_status": "PARTIALLY_COMPLETED",
                    "progress_delta_pct": 0.6,
                    "material_id": "ECO-MAT-021",
                    "material_consumed_qty": 6.0,
                    "po_id": "ECO-PO-0021",
                    "vendor_id": "ECO-VND-009",
                    "variance_reason": "2 PLC I/O sub-racks reworked due to shielded gland mismatch.",
                    "evidence_ref": f"BMS-LOOP-{ds}-12",
                    "quality_status": "REWORK_REQUIRED",
                    "workforce_planned": 8,
                    "workforce_actual": 6,
                    "notes": "Completed 6 telemetry loops; 2 instrumentation techs shifted to safety interlock audit.",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "log_id": f"WL-{log_idx + 4:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "task_id": "TSK-003",
                    "work_date": ds,
                    "work_timestamp_utc": _ist_noon_utc(d, 17),
                    "department": "Plant Electrical",
                    "responsible_team": "HV/LV Distribution Crew",
                    "planned_qty": 4.0,
                    "actual_qty": 1.0,
                    "completion_status": "DELAYED",
                    "progress_delta_pct": 0.0,
                    "material_id": "ECO-MAT-051",
                    "material_consumed_qty": 1.0,
                    "po_id": "ECO-PO-0051",
                    "vendor_id": "ECO-VND-020",
                    "variance_reason": "Copper breaker sub-assembly shipment from Meridian Switchgear Works delayed +5 days in transit.",
                    "evidence_ref": f"EML-DELAY-{ds}-01",
                    "quality_status": "INSPECTED_PARTIAL",
                    "workforce_planned": 14,
                    "workforce_actual": 11,
                    "notes": "Installed only 1 cubicle; remaining 3 stalls stalled waiting on ECO-VND-020 delivery.",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "log_id": f"WL-{log_idx + 5:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "task_id": "TSK-005",
                    "work_date": ds,
                    "work_timestamp_utc": _ist_noon_utc(d, 18),
                    "department": "Plant Electrical",
                    "responsible_team": "Paralleling Controls Team",
                    "planned_qty": 4.0,
                    "actual_qty": 0.0,
                    "completion_status": "BLOCKED",
                    "progress_delta_pct": 0.0,
                    "material_id": "ECO-MAT-052",
                    "material_consumed_qty": 0.0,
                    "po_id": "ECO-PO-0052",
                    "vendor_id": "ECO-VND-022",
                    "variance_reason": "4000A ATS paralleling harness pending factory witness test sign-off.",
                    "evidence_ref": f"ISSUE-LOG-{ds}-02",
                    "quality_status": "PENDING_MATERIAL",
                    "workforce_planned": 8,
                    "workforce_actual": 5,
                    "notes": "Crew reassigned to conduit dressing after ATS material bay arrived empty.",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
            ])
            log_idx += 6
            financials.extend([
                {
                    "fin_id": f"FIN-{fin_idx:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "txn_date": ds,
                    "txn_timestamp_utc": _ist_noon_utc(d, 12),
                    "category": "MATERIAL",
                    "planned_amount_inr": 1_850_000,
                    "actual_amount_inr": 1_780_000,
                    "is_commitment": 0,
                    "is_payment": 0,
                    "reference_id": "ECO-PO-0012",
                    "description": "IS 2062 steel & arc-flash kits drawn from store for yesterday's bays",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "fin_id": f"FIN-{fin_idx + 1:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "txn_date": ds,
                    "txn_timestamp_utc": _ist_noon_utc(d, 14),
                    "category": "LABOR",
                    "planned_amount_inr": 620_000,
                    "actual_amount_inr": 595_000,
                    "is_commitment": 0,
                    "is_payment": 0,
                    "reference_id": f"PAYROLL-{ds}",
                    "description": "Daily site crew labor across Civil, MEP, Electrical & EHS (54 workers active)",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "fin_id": f"FIN-{fin_idx + 2:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "txn_date": ds,
                    "txn_timestamp_utc": _ist_noon_utc(d, 16),
                    "category": "TRANSPORTATION",
                    "planned_amount_inr": 95_000,
                    "actual_amount_inr": 145_000,
                    "is_commitment": 0,
                    "is_payment": 0,
                    "reference_id": "FRT-HOTSHOT-09",
                    "description": "Emergency trailer demurrage & standby crane charge from switchgear delivery delay",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "fin_id": f"FIN-{fin_idx + 3:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "txn_date": ds,
                    "txn_timestamp_utc": _ist_noon_utc(d, 17),
                    "category": "COMMITMENT",
                    "planned_amount_inr": 2_200_000,
                    "actual_amount_inr": 2_130_000,
                    "is_commitment": 1,
                    "is_payment": 0,
                    "reference_id": "ECO-PO-0059",
                    "description": "New approved PO commitment issued yesterday for chilled water pump spares",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "fin_id": f"FIN-{fin_idx + 4:04d}",
                    "project_id": "PRJ-ALPHA-DC",
                    "txn_date": ds,
                    "txn_timestamp_utc": _ist_noon_utc(d, 18),
                    "category": "PAYMENT",
                    "planned_amount_inr": 1_650_000,
                    "actual_amount_inr": 1_650_000,
                    "is_commitment": 0,
                    "is_payment": 1,
                    "reference_id": "ECO-INV-0044",
                    "description": "Settled invoice payment to Jindal Alloy & Structural Supply Co (NEFT verified)",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
            ])
            fin_idx += 5
            issues.extend([
                {
                    "issue_id": "ISS-YDAY-001",
                    "project_id": "PRJ-ALPHA-DC",
                    "reported_date": ds,
                    "updated_date": ds,
                    "task_id": "TSK-003",
                    "material_id": "ECO-MAT-051",
                    "po_id": "ECO-PO-0051",
                    "vendor_id": "ECO-VND-020",
                    "severity": "CRITICAL",
                    "title": "480V Main Switchgear Cu Breaker Sub-Assembly Delivery Slip",
                    "root_cause_status": "CONFIRMED",
                    "root_cause_detail": "Confirmed vendor factory breaker sub-assembly backlog at Meridian Switchgear Works; freight trailer held at Pune hub (+5 days).",
                    "business_impact": "Stalled 3 of 4 scheduled Data Hall 2 switchgear cubicles; risks Tier III energization milestone MS-004.",
                    "schedule_impact_days": 5,
                    "estimated_cost_inr": 145_000,
                    "responsible_team": "Plant Electrical",
                    "resolution_status": "OPEN",
                    "evidence_ref": "ECO-COMM-DELAY-051",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "issue_id": "ISS-YDAY-002",
                    "project_id": "PRJ-ALPHA-DC",
                    "reported_date": ds,
                    "updated_date": ds,
                    "task_id": "TSK-005",
                    "material_id": "ECO-MAT-052",
                    "po_id": "ECO-PO-0052",
                    "vendor_id": "ECO-VND-022",
                    "severity": "HIGH",
                    "title": "4000A ATS Paralleling Control Harness Missing Receipt",
                    "root_cause_status": "SUSPECTED",
                    "root_cause_detail": "Suspected OEM factory witness-test hold at Helios Power & Controls; supplier written confirmation still awaited.",
                    "business_impact": "Blocked 4 paralleling panel installations; 3 crew members reallocated.",
                    "schedule_impact_days": 3,
                    "estimated_cost_inr": 65_000,
                    "responsible_team": "Paralleling Controls Team",
                    "resolution_status": "OPEN",
                    "evidence_ref": f"ISSUE-LOG-{ds}-02",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
                {
                    "issue_id": "ISS-YDAY-003",
                    "project_id": "PRJ-ALPHA-DC",
                    "reported_date": ds,
                    "updated_date": ds,
                    "task_id": "TSK-007",
                    "material_id": "ECO-MAT-021",
                    "po_id": "ECO-PO-0021",
                    "vendor_id": "ECO-VND-009",
                    "severity": "MEDIUM",
                    "title": "PLC Telemetry Gland Size Mismatch on 2 Loops",
                    "root_cause_status": "CONFIRMED",
                    "root_cause_detail": "Field inspection confirmed wrong PG21 vs PG29 cable gland batch supplied on TSK-007 loops 19-20.",
                    "business_impact": "2 loops require rework tomorrow once store issues replacement glands.",
                    "schedule_impact_days": 1,
                    "estimated_cost_inr": 18_500,
                    "responsible_team": "PLC & SCADA Team",
                    "resolution_status": "IN_REWORK",
                    "evidence_ref": f"BMS-LOOP-{ds}-12",
                    "synthetic_tag": "SYNTHETIC_DEMO",
                },
            ])
        elif d == today_dt:
            # TODAY'S records — MUST be EXCLUDED from "Yesterday's Report", included only in "Overall Status — As of Generation"
            base_cum = 69.2
            snapshots.append({
                "snapshot_id": f"SNP-{ds}",
                "project_id": "PRJ-ALPHA-DC",
                "snapshot_date": ds,
                "cumulative_completion_pct": 69.2,
                "planned_completion_pct": 72.0,
                "daily_contribution_pct": 1.2,
                "completed_tasks": 5,
                "in_progress_tasks": 1,
                "pending_tasks": 1,
                "blocked_tasks": 1,
                "total_tasks": 8,
                "actual_spent_inr": 412_500_000,
                "workday_type": "NORMAL",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            work_logs.append({
                "log_id": f"WL-{log_idx:04d}",
                "project_id": "PRJ-ALPHA-DC",
                "task_id": "TSK-002",
                "work_date": ds,
                "work_timestamp_utc": _ist_noon_utc(d, 10),
                "department": "MEP & Drives",
                "responsible_team": "Cooling Drive Team B",
                "planned_qty": 5.0,
                "actual_qty": 5.0,
                "completion_status": "COMPLETED_AS_PLANNED",
                "progress_delta_pct": 1.2,
                "material_id": "ECO-MAT-001",
                "material_consumed_qty": 5.0,
                "po_id": "ECO-PO-0001",
                "vendor_id": "ECO-VND-001",
                "variance_reason": "",
                "evidence_ref": f"TODAY-LOG-{ds}-01",
                "quality_status": "PASSED",
                "workforce_planned": 10,
                "workforce_actual": 10,
                "notes": "TODAY-ONLY ACTIVITY: Finished 5 CRAH drive mounts on morning shift (must not leak into yesterday report).",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            log_idx += 1
            financials.append({
                "fin_id": f"FIN-{fin_idx:04d}",
                "project_id": "PRJ-ALPHA-DC",
                "txn_date": ds,
                "txn_timestamp_utc": _ist_noon_utc(d, 10),
                "category": "MATERIAL",
                "planned_amount_inr": 900_000,
                "actual_amount_inr": 900_000,
                "is_commitment": 0,
                "is_payment": 0,
                "reference_id": f"TODAY-FIN-{ds}",
                "description": "TODAY-ONLY spend entry — must never appear in yesterday totals",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            fin_idx += 1
        else:
            # Earlier normal historical workdays leading smoothly to 62.5% before prev_yday
            step_delta = 1.4
            base_cum = round(min(62.5, base_cum + step_delta), 1)
            snapshots.append({
                "snapshot_id": f"SNP-{ds}",
                "project_id": "PRJ-ALPHA-DC",
                "snapshot_date": ds,
                "cumulative_completion_pct": base_cum,
                "planned_completion_pct": round(base_cum + 1.5, 1),
                "daily_contribution_pct": step_delta,
                "completed_tasks": 2,
                "in_progress_tasks": 4,
                "pending_tasks": 2,
                "blocked_tasks": 0,
                "total_tasks": 8,
                "actual_spent_inr": 395_000_000 + (offset + 9) * 1_100_000,
                "workday_type": "NORMAL",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            work_logs.append({
                "log_id": f"WL-{log_idx:04d}",
                "project_id": "PRJ-ALPHA-DC",
                "task_id": "TSK-001",
                "work_date": ds,
                "work_timestamp_utc": _ist_noon_utc(d, 14),
                "department": "Civil & Structural",
                "responsible_team": "Structural Bay Alpha",
                "planned_qty": 4.0,
                "actual_qty": 4.0,
                "completion_status": "COMPLETED_AS_PLANNED",
                "progress_delta_pct": step_delta,
                "material_id": "ECO-MAT-011",
                "material_consumed_qty": 4.0,
                "po_id": "ECO-PO-0012",
                "vendor_id": "ECO-VND-005",
                "variance_reason": "",
                "evidence_ref": f"HIST-LOG-{ds}",
                "quality_status": "PASSED",
                "workforce_planned": 14,
                "workforce_actual": 14,
                "notes": f"Historical structural frame fabrication on {ds}.",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            log_idx += 1

    # 2. Month-end (2026-02-27..2026-03-01) & Year-end (2025-12-30..2026-01-01) explicit boundary test records
    boundary_days = [
        ("2025-12-30", 38.0, 39.0, 1.0, "NORMAL"),
        ("2025-12-31", 39.5, 40.0, 1.5, "NORMAL"),
        ("2026-01-01", 39.5, 40.0, 0.0, "HOLIDAY_NO_ACTIVITY"),
        ("2026-02-27", 47.0, 48.0, 1.2, "NORMAL"),
        ("2026-02-28", 48.4, 49.0, 1.4, "NORMAL"),
        ("2026-03-01", 48.4, 49.0, 0.0, "WEEKEND_NO_ACTIVITY"),
    ]
    for ds, cum, pln, dlt, wtype in boundary_days:
        d_obj = date.fromisoformat(ds)
        snapshots.append({
            "snapshot_id": f"SNP-{ds}",
            "project_id": "PRJ-ALPHA-DC",
            "snapshot_date": ds,
            "cumulative_completion_pct": cum,
            "planned_completion_pct": pln,
            "daily_contribution_pct": dlt,
            "completed_tasks": 2,
            "in_progress_tasks": 3,
            "pending_tasks": 3,
            "blocked_tasks": 0,
            "total_tasks": 8,
            "actual_spent_inr": 250_000_000,
            "workday_type": wtype,
            "synthetic_tag": "SYNTHETIC_DEMO",
        })
        if dlt > 0:
            work_logs.append({
                "log_id": f"WL-{log_idx:04d}",
                "project_id": "PRJ-ALPHA-DC",
                "task_id": "TSK-001",
                "work_date": ds,
                "work_timestamp_utc": _ist_noon_utc(d_obj, 15),
                "department": "Civil & Structural",
                "responsible_team": "Structural Bay Alpha",
                "planned_qty": 4.0,
                "actual_qty": 4.0,
                "completion_status": "COMPLETED_AS_PLANNED",
                "progress_delta_pct": dlt,
                "material_id": "ECO-MAT-011",
                "material_consumed_qty": 4.0,
                "po_id": "ECO-PO-0012",
                "vendor_id": "ECO-VND-005",
                "variance_reason": "",
                "evidence_ref": f"BND-LOG-{ds}",
                "quality_status": "PASSED",
                "workforce_planned": 12,
                "workforce_actual": 12,
                "notes": f"Calendar boundary logged execution cleanly inside {ds}.",
                "synthetic_tag": "SYNTHETIC_DEMO",
            })
            log_idx += 1

    return {
        "meta": {"seed": seed, "anchor_today": anchor_today, "synthetic_tag": "SYNTHETIC_DEMO"},
        "projects": projects,
        "milestones": milestones,
        "tasks": tasks,
        "daily_work_logs": work_logs,
        "daily_snapshots": snapshots,
        "daily_financials": financials,
        "daily_issues": issues,
    }


def write_daily_project_seed_json(output_path: Path | str, seed: int = 42, anchor_today: str = "2026-12-05") -> dict[str, Any]:
    bundle = generate_daily_project_bundle(seed=seed, anchor_today=anchor_today)
    p = Path(output_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(bundle, indent=2), encoding="utf-8")
    return bundle


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent.parent
    out = root / "data" / "daily_project_seed.json"
    b = write_daily_project_seed_json(out, seed=42)
    print("Generated daily_project_seed.json:", {k: len(v) for k, v in b.items() if isinstance(v, list)})
