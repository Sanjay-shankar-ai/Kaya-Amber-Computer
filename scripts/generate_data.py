"""Deterministic synthetic dataset generator for Project Alpha (24MW Tier III Data Center).

Generates:
  - data/vendors.json (~14 synthetic vendors & approved model catalogs)
  - data/submittal_log.csv (30 realistic submittals across trades)
  - data/schedule.json & data/schedule.csv (26 CPM activities w/ critical path & float)
  - data/specs/*.pdf (multi-page PDF specifications via ReportLab)
  - data/submittals/*.pdf (vendor submittal PDFs including deliberate deviations & missing data)
  - data/bids/*.pdf & data/bids/bids_index.json (8 switchgear bids w/ varied scopes & hidden exclusions)
  - data/emails/inbox/*.json (10 messy project/vendor emails)
  - data/scenarios/multiday_events.json (Day 2..4 simulated multi-day events)
  - data/DATA_GENERATION.md (full documentation of synthetic dataset)

No real people, companies, or confidential data are used.
"""
from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import inch
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from scripts.generate_report_data import enrich_report_dataset
from src.utils.formatting import format_inr


PROJECT_START_DATE = "2026-08-10"  # Simulated Day 1

_FONTS_REGISTERED = False


def _ensure_reportlab_fonts() -> tuple[str, str, str]:
    """Register DM Sans & Plus Jakarta Sans TTFs (with native U+20B9 ₹ glyph) for ReportLab."""
    global _FONTS_REGISTERED
    fonts_dir = Path(__file__).resolve().parent.parent / "src/reports/fonts"
    reg_regular = fonts_dir / "dm_sans_400.ttf"
    reg_medium = fonts_dir / "dm_sans_600.ttf"
    reg_heading = fonts_dir / "plus_jakarta_sans_700.ttf"
    if reg_regular.exists() and reg_medium.exists() and reg_heading.exists():
        if not _FONTS_REGISTERED:
            pdfmetrics.registerFont(TTFont("AmberSans", str(reg_regular)))
            pdfmetrics.registerFont(TTFont("AmberSansBold", str(reg_medium)))
            pdfmetrics.registerFont(TTFont("AmberHeading", str(reg_heading)))
            _FONTS_REGISTERED = True
        return "AmberHeading", "AmberSans", "AmberSansBold"
    return "Helvetica-Bold", "Helvetica", "Helvetica-Bold"


def _make_pdf(path: Path, title: str, subtitle: str, pages: list[dict[str, Any]]) -> None:
    """Create a clean, multi-page, pdfplumber-friendly PDF with native ₹ font support."""
    path.parent.mkdir(parents=True, exist_ok=True)
    f_head, f_body, f_bold = _ensure_reportlab_fonts()
    styles = getSampleStyleSheet()
    h1 = ParagraphStyle("H1", parent=styles["Heading1"], fontName=f_head, fontSize=14.5, spaceAfter=6)
    h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontName=f_head, fontSize=11.5, spaceAfter=4, spaceBefore=8)
    body = ParagraphStyle("Body", parent=styles["BodyText"], fontName=f_body, fontSize=9.5, leading=13, spaceAfter=4)
    small = ParagraphStyle("Small", parent=styles["BodyText"], fontName=f_body, fontSize=8.5, leading=11, textColor=colors.HexColor("#444444"))

    doc = SimpleDocTemplate(
        str(path),
        pagesize=letter,
        leftMargin=0.75 * inch,
        rightMargin=0.75 * inch,
        topMargin=0.75 * inch,
        bottomMargin=0.75 * inch,
    )
    story: list[Any] = []
    for idx, page in enumerate(pages, start=1):
        if idx == 1:
            story.append(Paragraph(title, h1))
            story.append(Paragraph(subtitle, small))
            story.append(Spacer(1, 8))
        else:
            story.append(Paragraph(f"{title} (Continued — Page {idx})", small))
            story.append(Spacer(1, 6))

        for section in page.get("sections", []):
            story.append(Paragraph(section["heading"], h2))
            for para in section.get("paragraphs", []):
                story.append(Paragraph(para, body))
            if "table" in section:
                tbl_data = section["table"]
                t = Table(tbl_data, repeatRows=1)
                t.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1f2937")),
                            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                            ("FONTNAME", (0, 0), (-1, 0), f_bold),
                            ("FONTNAME", (0, 1), (-1, -1), f_body),
                            ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f8fafc")]),
                            ("LEFTPADDING", (0, 0), (-1, -1), 5),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                            ("TOPPADDING", (0, 0), (-1, -1), 4),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                        ]
                    )
                )
                story.append(Spacer(1, 4))
                story.append(t)
                story.append(Spacer(1, 6))

        story.append(Spacer(1, 10))
        story.append(Paragraph(f"Document: {path.name} | Project Alpha (Synthetic) | Page {idx} of {len(pages)}", small))
        if idx < len(pages):
            story.append(PageBreak())

    doc.build(story)


def generate_dataset(data_dir: Path | str = Path("data"), clean: bool = True) -> dict[str, Any]:
    root = Path(data_dir)
    if clean and root.exists():
        for sub in ("specs", "submittals", "bids", "emails", "orders", "scenarios"):
            p = root / sub
            if p.exists():
                shutil.rmtree(p)
    for sub in ("specs", "submittals", "bids", "emails/inbox", "emails/outbox", "orders", "scenarios"):
        (root / sub).mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 1. Vendors (~10 synthetic vendors)
    # ------------------------------------------------------------------
    vendors = [
        {
            "vendor_id": "VND-001",
            "vendor_name": "Apex Power Systems",
            "trade": "Electrical Switchgear",
            "contact_name": "Jordan Patel",
            "email": "sales@apexpower.example.com",
            "typical_lead_weeks": 24,
            "approved_models": ["APX-SWG-480A", "APX-SWG-480C", "APX-PNL-800"],
        },
        {
            "vendor_id": "VND-002",
            "vendor_name": "Meridian Switchgear Works",
            "trade": "Electrical Switchgear",
            "contact_name": "Elena Rostova",
            "email": "bids@meridianswg.example.com",
            "typical_lead_weeks": 28,
            "approved_models": ["MSW-480V-65K", "MSW-480V-42K", "MSW-TIE-4000"],
        },
        {
            "vendor_id": "VND-003",
            "vendor_name": "Northstar Electrical Supply",
            "trade": "Electrical Switchgear & Distribution",
            "contact_name": "Marcus Vance",
            "email": "estimating@northstarelec.example.com",
            "typical_lead_weeks": 26,
            "approved_models": ["NES-SG480-PRO", "NES-PDU-400", "NES-XFMR-2500"],
        },
        {
            "vendor_id": "VND-004",
            "vendor_name": "VoltEdge Distribution",
            "trade": "Electrical Distribution",
            "contact_name": "Dana Morales",
            "email": "",  # Deliberately unverified/missing contact so Amber flags Needs Human Review instead of guessing
            "typical_lead_weeks": 30,
            "approved_models": ["VED-LV-480", "VED-RPP-225"],
        },
        {
            "vendor_id": "VND-005",
            "vendor_name": "Cascade Cooling Corp",
            "trade": "Mechanical / Chilled Water CRAH",
            "contact_name": "Liam Chen",
            "email": "submittals@cascadecooling.example.com",
            "typical_lead_weeks": 22,
            "approved_models": ["CCC-CRAH-300", "CCC-CHLR-1200", "CCC-PMP-450"],
        },
        {
            "vendor_id": "VND-006",
            "vendor_name": "Helios Power & Controls",
            "trade": "Standby Generators & ATS",
            "contact_name": "Priya Nair",
            "email": "engineering@heliospower.example.com",
            "typical_lead_weeks": 34,
            "approved_models": ["HPC-GEN-2500", "HPC-ATS-4000", "HPC-LOAD-3000"],
        },
        {
            "vendor_id": "VND-007",
            "vendor_name": "Vanguard Fire & Life Safety",
            "trade": "Fire Protection & Clean Agent",
            "contact_name": "Trevor Walsh",
            "email": "projects@vanguardfls.example.com",
            "typical_lead_weeks": 12,
            "approved_models": ["VFL-FM200-DC", "VFL-VESDA-900", "VFL-FACP-400"],
        },
        {
            "vendor_id": "VND-008",
            "vendor_name": "Ironclad Structural Fabrication",
            "trade": "Structural Steel & Seismic Bracing",
            "contact_name": "Hannah Lindqvist",
            "email": "shopdrawings@ironcladfab.example.com",
            "typical_lead_weeks": 10,
            "approved_models": ["ISF-SEIS-Z4", "ISF-RACK-HV", "ISF-DUNN-900"],
        },
        {
            "vendor_id": "VND-009",
            "vendor_name": "Crestline Busway & Conduit",
            "trade": "Overhead Busway & Raceway",
            "contact_name": "Devon Brooks",
            "email": "orders@crestlinebus.example.com",
            "typical_lead_weeks": 16,
            "approved_models": ["CBC-BUS-3200", "CBC-TRAY-24", "CBC-TAP-400"],
        },
        {
            "vendor_id": "VND-010",
            "vendor_name": "Summit Architectural Finishes",
            "trade": "Architectural Louvers & Signage",
            "contact_name": "Chloe Park",
            "email": "pm@summitfinishes.example.com",
            "typical_lead_weeks": 8,
            "approved_models": ["SAF-LVR-600", "SAF-SGN-101", "SAF-DR-300"],
        },
        {
            "vendor_id": "VND-011",
            "vendor_name": "Bharati PowerGrid Switchgear",
            "trade": "Electrical Switchgear",
            "contact_name": "Vikram Kulkarni",
            "email": "tenders@bharatipowergrid.example.in",
            "typical_lead_weeks": 27,
            "approved_models": ["BPG-SWG-65K", "BPG-MCC-4000"],
        },
        {
            "vendor_id": "VND-012",
            "vendor_name": "Vanguard Heavy Electricals",
            "trade": "Electrical Switchgear",
            "contact_name": "Rohan Deshmukh",
            "email": "bids@vanguardheavy.example.in",
            "typical_lead_weeks": 25,
            "approved_models": ["VHE-LV480-PRO", "VHE-TIE-3200"],
        },
        {
            "vendor_id": "VND-013",
            "vendor_name": "Kaveri Controls & Switchgear",
            "trade": "Electrical Switchgear & Distribution",
            "contact_name": "Ananya Iyer",
            "email": "quotes@kavericontrols.example.in",
            "typical_lead_weeks": 28,
            "approved_models": ["KCS-SG480-E", "KCS-PNL-600"],
        },
        {
            "vendor_id": "VND-014",
            "vendor_name": "Indus Critical Power Ltd",
            "trade": "Electrical Switchgear",
            "contact_name": "Siddharth Rao",
            "email": "proposals@induscritical.example.in",
            "typical_lead_weeks": 24,
            "approved_models": ["ICP-480V-MAX", "ICP-PDU-500"],
        },
    ]
    (root / "vendors.json").write_text(json.dumps(vendors, indent=2), encoding="utf-8")
    vendor_by_id = {v["vendor_id"]: v for v in vendors}

    # ------------------------------------------------------------------
    # 2. Schedule (26 CPM Activities with critical path, float, milestones)
    # ------------------------------------------------------------------
    schedule_activities = [
        {"activity_id": "ACT-101", "name": "Site Grading & Pad Concrete", "wbs": "1.1", "start_date": "2026-05-01", "finish_date": "2026-07-15", "total_float_days": 0, "is_critical_path": True, "predecessors": [], "linked_submittal_ids": ["SUB-001"], "package_id": "PKG-CIVIL", "milestone_target": "2026-07-15", "notes": "Completed"},
        {"activity_id": "ACT-102", "name": "Structural Steel Superstructure", "wbs": "1.2", "start_date": "2026-07-16", "finish_date": "2026-10-10", "total_float_days": 0, "is_critical_path": True, "predecessors": ["ACT-101"], "linked_submittal_ids": ["SUB-002", "SUB-003"], "package_id": "PKG-STRUCT", "milestone_target": "2026-10-10", "notes": "Active"},
        {"activity_id": "ACT-103", "name": "Main Electrical Room Slab & Conduits", "wbs": "2.1", "start_date": "2026-08-15", "finish_date": "2026-09-30", "total_float_days": 4, "is_critical_path": False, "predecessors": ["ACT-101"], "linked_submittal_ids": ["SUB-006"], "package_id": "PKG-ELEC-ROUGH", "milestone_target": "2026-10-05", "notes": ""},
        {"activity_id": "ACT-104", "name": "480V Main Switchgear Submittal & Release", "wbs": "2.2", "start_date": "2026-07-20", "finish_date": "2026-08-25", "total_float_days": 0, "is_critical_path": True, "predecessors": [], "linked_submittal_ids": ["SUB-004", "SUB-005"], "package_id": "PKG-SWG-480V", "milestone_target": "2026-08-25", "notes": "Critical procurement release gate for 480V switchgear"},
        {"activity_id": "ACT-105", "name": "480V Main Switchgear Fabrication & Delivery", "wbs": "2.2", "start_date": "2026-08-26", "finish_date": "2027-03-15", "total_float_days": 0, "is_critical_path": True, "predecessors": ["ACT-104"], "linked_submittal_ids": ["SUB-004"], "package_id": "PKG-SWG-480V", "milestone_target": "2027-03-15", "notes": "Hard delivery deadline 2027-03-15 for Project Alpha L2/L3 energization"},
        {"activity_id": "ACT-106", "name": "480V Switchgear Set & Terminate", "wbs": "2.2", "start_date": "2027-03-16", "finish_date": "2027-04-20", "total_float_days": 0, "is_critical_path": True, "predecessors": ["ACT-105", "ACT-103"], "linked_submittal_ids": [], "package_id": "PKG-SWG-480V", "milestone_target": "2027-04-20", "notes": "Direct predecessor to energization"},
        {"activity_id": "ACT-107", "name": "2.5MW Standby Generator Pad & Delivery", "wbs": "2.3", "start_date": "2026-07-01", "finish_date": "2027-02-20", "total_float_days": 5, "is_critical_path": False, "predecessors": ["ACT-101"], "linked_submittal_ids": ["SUB-008"], "package_id": "PKG-GEN", "milestone_target": "2027-02-25", "notes": ""},
        {"activity_id": "ACT-108", "name": "Standby Generator 4000A ATS Submittal & Fab", "wbs": "2.3", "start_date": "2026-07-25", "finish_date": "2027-02-28", "total_float_days": 2, "is_critical_path": True, "predecessors": [], "linked_submittal_ids": ["SUB-009"], "package_id": "PKG-GEN", "milestone_target": "2027-03-02", "notes": "Near-zero float; blocks generator paralleling test"},
        {"activity_id": "ACT-109", "name": "Electrical Room Seismic Bracing Fabrication", "wbs": "1.3", "start_date": "2026-08-05", "finish_date": "2026-11-15", "total_float_days": 5, "is_critical_path": False, "predecessors": ["ACT-102"], "linked_submittal_ids": ["SUB-017"], "package_id": "PKG-SEISMIC", "milestone_target": "2026-11-20", "notes": "Required prior to heavy equipment anchorage"},
        {"activity_id": "ACT-110", "name": "Clean Agent Fire Suppression Rough-In", "wbs": "3.1", "start_date": "2026-09-10", "finish_date": "2026-12-15", "total_float_days": 12, "is_critical_path": False, "predecessors": ["ACT-102"], "linked_submittal_ids": ["SUB-011", "SUB-012"], "package_id": "PKG-FIRE", "milestone_target": "2026-12-28", "notes": ""},
        {"activity_id": "ACT-111", "name": "Chiller Plant Primary Piping & Equipment", "wbs": "4.1", "start_date": "2026-08-20", "finish_date": "2027-01-30", "total_float_days": 8, "is_critical_path": False, "predecessors": ["ACT-102"], "linked_submittal_ids": ["SUB-013", "SUB-015"], "package_id": "PKG-MECH", "milestone_target": "2027-02-07", "notes": ""},
        {"activity_id": "ACT-112", "name": "Data Hall A CRAH Units Submittal & Delivery", "wbs": "4.2", "start_date": "2026-07-28", "finish_date": "2027-02-15", "total_float_days": 3, "is_critical_path": True, "predecessors": [], "linked_submittal_ids": ["SUB-014"], "package_id": "PKG-MECH", "milestone_target": "2027-02-18", "notes": "Blocks Data Hall A thermal load bank testing"},
        {"activity_id": "ACT-113", "name": "Medium Voltage Transformer Installation", "wbs": "2.4", "start_date": "2026-10-01", "finish_date": "2027-02-10", "total_float_days": 10, "is_critical_path": False, "predecessors": ["ACT-103"], "linked_submittal_ids": ["SUB-007"], "package_id": "PKG-MV", "milestone_target": "2027-02-20", "notes": ""},
        {"activity_id": "ACT-114", "name": "PDU & RPP Data Hall Floor Placement", "wbs": "2.5", "start_date": "2026-11-15", "finish_date": "2027-03-01", "total_float_days": 14, "is_critical_path": False, "predecessors": ["ACT-102"], "linked_submittal_ids": ["SUB-016", "SUB-018"], "package_id": "PKG-DIST", "milestone_target": "2027-03-15", "notes": ""},
        {"activity_id": "ACT-115", "name": "3200A Overhead Busway Fab & Hang", "wbs": "2.6", "start_date": "2026-08-01", "finish_date": "2027-02-22", "total_float_days": 4, "is_critical_path": True, "predecessors": ["ACT-102"], "linked_submittal_ids": ["SUB-019"], "package_id": "PKG-BUSWAY", "milestone_target": "2027-02-26", "notes": "Critical path to white space power distribution"},
        {"activity_id": "ACT-116", "name": "Cable Tray & Conduit Supports", "wbs": "2.6", "start_date": "2026-09-01", "finish_date": "2027-01-15", "total_float_days": 14, "is_critical_path": False, "predecessors": ["ACT-102"], "linked_submittal_ids": ["SUB-020", "SUB-021"], "package_id": "PKG-BUSWAY", "milestone_target": "2027-01-30", "notes": ""},
        {"activity_id": "ACT-117", "name": "Rooftop Steel Dunnage Fabrication", "wbs": "1.4", "start_date": "2026-09-15", "finish_date": "2026-12-01", "total_float_days": 18, "is_critical_path": False, "predecessors": ["ACT-102"], "linked_submittal_ids": ["SUB-022"], "package_id": "PKG-STRUCT", "milestone_target": "2026-12-20", "notes": ""},
        {"activity_id": "ACT-118", "name": "Fire Alarm Control Panel Integration", "wbs": "3.2", "start_date": "2026-11-01", "finish_date": "2027-03-10", "total_float_days": 16, "is_critical_path": False, "predecessors": ["ACT-110"], "linked_submittal_ids": ["SUB-023"], "package_id": "PKG-FIRE", "milestone_target": "2027-03-26", "notes": ""},
        {"activity_id": "ACT-119", "name": "Load Bank Connection Boxes", "wbs": "2.3", "start_date": "2026-10-15", "finish_date": "2027-02-01", "total_float_days": 20, "is_critical_path": False, "predecessors": ["ACT-107"], "linked_submittal_ids": ["SUB-010"], "package_id": "PKG-GEN", "milestone_target": "2027-02-21", "notes": ""},
        {"activity_id": "ACT-120", "name": "Secondary Chilled Water Pumps", "wbs": "4.3", "start_date": "2026-10-01", "finish_date": "2027-01-25", "total_float_days": 22, "is_critical_path": False, "predecessors": ["ACT-111"], "linked_submittal_ids": ["SUB-025"], "package_id": "PKG-MECH", "milestone_target": "2027-02-16", "notes": ""},
        {"activity_id": "ACT-121", "name": "Security Doors & Access Hardware", "wbs": "5.1", "start_date": "2026-11-01", "finish_date": "2027-03-01", "total_float_days": 30, "is_critical_path": False, "predecessors": ["ACT-102"], "linked_submittal_ids": ["SUB-026", "SUB-027"], "package_id": "PKG-ARCH", "milestone_target": "2027-03-31", "notes": ""},
        {"activity_id": "ACT-122", "name": "Exterior Acoustic Louvers", "wbs": "5.2", "start_date": "2026-11-15", "finish_date": "2027-02-15", "total_float_days": 48, "is_critical_path": False, "predecessors": ["ACT-102"], "linked_submittal_ids": ["SUB-024"], "package_id": "PKG-ARCH", "milestone_target": "2027-04-04", "notes": "Non-critical architectural enclosure finish"},
        {"activity_id": "ACT-123", "name": "Branch Panelboards (800A)", "wbs": "2.5", "start_date": "2026-11-01", "finish_date": "2027-02-20", "total_float_days": 19, "is_critical_path": False, "predecessors": ["ACT-103"], "linked_submittal_ids": ["SUB-029"], "package_id": "PKG-DIST", "milestone_target": "2027-03-11", "notes": ""},
        {"activity_id": "ACT-124", "name": "Busway Plug-In Tap Units (400A)", "wbs": "2.6", "start_date": "2026-11-20", "finish_date": "2027-03-05", "total_float_days": 15, "is_critical_path": False, "predecessors": ["ACT-115"], "linked_submittal_ids": ["SUB-030"], "package_id": "PKG-BUSWAY", "milestone_target": "2027-03-20", "notes": ""},
        {"activity_id": "ACT-125", "name": "Lobby & Corridor Wayfinding Signage", "wbs": "5.3", "start_date": "2027-01-15", "finish_date": "2027-04-01", "total_float_days": 62, "is_critical_path": False, "predecessors": ["ACT-121"], "linked_submittal_ids": ["SUB-028"], "package_id": "PKG-ARCH", "milestone_target": "2027-06-02", "notes": "Substantial float; cosmetic"},
        {"activity_id": "ACT-126", "name": "Project Alpha L4/L5 Integrated Systems Test & Energization", "wbs": "6.1", "start_date": "2027-04-21", "finish_date": "2027-05-30", "total_float_days": 0, "is_critical_path": True, "predecessors": ["ACT-106", "ACT-108", "ACT-112", "ACT-115"], "linked_submittal_ids": [], "package_id": "PKG-CX", "milestone_target": "2027-05-30", "notes": "Contractual Ready-for-Service date"},
    ]
    schedule_doc = {
        "project_name": "Project Alpha — 24MW Tier III Data Center",
        "baseline_date": PROJECT_START_DATE,
        "critical_milestone": {
            "package_id": "PKG-SWG-480V",
            "target_date": "2027-03-15",
            "budget_limit_inr": 122000000,
            "currency": "INR",
        },
        "activities": schedule_activities,
    }
    (root / "schedule.json").write_text(json.dumps(schedule_doc, indent=2), encoding="utf-8")

    with (root / "schedule.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(
            fh,
            fieldnames=[
                "activity_id", "name", "wbs", "start_date", "finish_date",
                "total_float_days", "is_critical_path", "predecessors",
                "linked_submittal_ids", "package_id", "milestone_target", "notes",
            ],
        )
        w.writeheader()
        for act in schedule_activities:
            row = dict(act)
            row["predecessors"] = ";".join(act["predecessors"])
            row["linked_submittal_ids"] = ";".join(act["linked_submittal_ids"])
            w.writerow(row)

    # ------------------------------------------------------------------
    # 3. Submittal Log (30 submittals; Day 1 = 2026-08-10)
    # ------------------------------------------------------------------
    def _sub(
        sid: str, sec: str, title: str, pkg: str, vid: str, model: str,
        due: str, submitted: str, status: str, act: str, spec_doc: str, sub_doc: str, notes: str = ""
    ) -> dict[str, str]:
        v = vendor_by_id[vid]
        return {
            "submittal_id": sid,
            "spec_section": sec,
            "title": title,
            "package_id": pkg,
            "vendor_id": vid,
            "vendor_name": v["vendor_name"],
            "vendor_email": v["email"],
            "model_number": model,
            "due_date": due,
            "submitted_date": submitted,
            "status": status,
            "linked_activity_id": act,
            "spec_doc": spec_doc,
            "submittal_doc": sub_doc,
            "notes": notes,
        }

    submittals = [
        _sub("SUB-001", "03 30 00", "Concrete Pad Mix Design", "PKG-CIVIL", "VND-008", "ISF-DUNN-900", "2026-04-20", "2026-04-18", "APPROVED", "ACT-101", "", "", "Approved Rev 0"),
        _sub("SUB-002", "05 12 00", "Primary Steel Columns & Beams", "PKG-STRUCT", "VND-008", "ISF-RACK-HV", "2026-06-15", "2026-06-12", "APPROVED", "ACT-102", "", "", "Approved Rev 1"),
        _sub("SUB-003", "05 12 00", "Anchor Bolt Layout & Templates", "PKG-STRUCT", "VND-008", "ISF-SEIS-Z4", "2026-06-25", "2026-06-24", "APPROVED", "ACT-102", "", "", "Approved Rev 0"),
        # --- CRITICAL >7 DAYS OVERDUE (17 days late as of 2026-08-10) ---
        _sub("SUB-004", "26 24 13", "480V Main Switchgear Shop Drawings (Rev 1)", "PKG-SWG-480V", "VND-002", "MSW-480V-65K", "2026-07-24", "", "OVERDUE", "ACT-104", "specs/SPEC-26-24-13-480V-Switchgear.pdf", "submittals/SUB-004-Meridian-Switchgear-ShopDrawings.pdf", "Awaiting final stamped shop drawings for release"),
        # --- PLANTED SPEC DEVIATION ---
        _sub("SUB-005", "26 24 13", "480V Switchgear Alternate Tie-Breaker Package", "PKG-SWG-480V", "VND-001", "APX-SWG-480A", "2026-08-01", "2026-07-31", "UNDER_REVIEW", "ACT-104", "specs/SPEC-26-24-13-480V-Switchgear.pdf", "submittals/SUB-005-Apex-Switchgear-Submittal.pdf", "Alternate vendor technical submittal under review"),
        _sub("SUB-006", "26 05 33", "Underground Electrical Room Conduit Stub-Ups", "PKG-ELEC-ROUGH", "VND-009", "CBC-TRAY-24", "2026-07-20", "2026-07-19", "APPROVED", "ACT-103", "", "", "Approved"),
        _sub("SUB-007", "26 12 19", "2500kVA Medium Voltage Transformer", "PKG-MV", "VND-003", "NES-XFMR-2500", "2026-08-04", "2026-08-03", "UNDER_REVIEW", "ACT-113", "", "", "Factory test curve verified"),
        _sub("SUB-008", "26 32 13", "2.5MW Standby Diesel Generator Product Data", "PKG-GEN", "VND-006", "HPC-GEN-2500", "2026-07-10", "2026-07-09", "APPROVED", "ACT-107", "specs/SPEC-26-32-13-Standby-Generators.pdf", "submittals/SUB-008-Helios-Generator.pdf", "Approved w/ Seismic Zone 4 cert"),
        # --- CRITICAL >7 DAYS OVERDUE (14 days late as of 2026-08-10) ---
        _sub("SUB-009", "26 32 13", "4000A Automatic Transfer Switch & Paralleling Gear", "PKG-GEN", "VND-006", "HPC-ATS-4000", "2026-07-27", "", "OVERDUE", "ACT-108", "specs/SPEC-26-32-13-Standby-Generators.pdf", "", "Vendor promised last week; still unreceived"),
        _sub("SUB-010", "26 32 13", "3000kW Load Bank Connection Cabinet", "PKG-GEN", "VND-006", "HPC-LOAD-3000", "2026-08-22", "", "NOT_SUBMITTED", "ACT-119", "specs/SPEC-26-32-13-Standby-Generators.pdf", "", "Upcoming due date"),
        # --- OVERDUE IN CSV (13 days late), BUT ACTUALLY SUBMITTED IN EMAIL EML-004! ---
        _sub("SUB-011", "21 22 00", "Clean Agent Fire Suppression Piping Isometrics", "PKG-FIRE", "VND-007", "VFL-FM200-DC", "2026-07-28", "", "OVERDUE", "ACT-110", "specs/SPEC-21-22-00-Fire-Suppression.pdf", "submittals/SUB-011-Fire-Suppression.pdf", "Log not yet reconciled with inbox"),
        # --- MISSING SEISMIC CERT (good for compliance + unseen audit job) ---
        _sub("SUB-012", "21 22 00", "VESDA Very Early Smoke Detection Panels", "PKG-FIRE", "VND-007", "VFL-VESDA-900", "2026-08-03", "2026-08-02", "SUBMITTED", "ACT-110", "specs/SPEC-21-22-00-Fire-Suppression.pdf", "submittals/SUB-012-VESDA-Panel.pdf", "Submitted; seismic qualification needs audit"),
        _sub("SUB-013", "23 64 00", "1200-Ton Magnetic Bearing Chillers", "PKG-MECH", "VND-005", "CCC-CHLR-1200", "2026-07-18", "2026-07-15", "APPROVED", "ACT-111", "specs/SPEC-23-64-00-Chillers-CRAH.pdf", "", "Approved Rev 0"),
        # --- CRITICAL >7 DAYS OVERDUE (12 days late as of 2026-08-10) ---
        _sub("SUB-014", "23 64 00", "300kW Chilled Water CRAH Units (Data Hall A)", "PKG-MECH", "VND-005", "CCC-CRAH-300", "2026-07-29", "", "OVERDUE", "ACT-112", "specs/SPEC-23-64-00-Chillers-CRAH.pdf", "", "Critical cooling lead time item"),
        _sub("SUB-015", "23 64 00", "Primary Chilled Water Pump Curves", "PKG-MECH", "VND-005", "CCC-PMP-450", "2026-08-06", "2026-08-05", "UNDER_REVIEW", "ACT-111", "specs/SPEC-23-64-00-Chillers-CRAH.pdf", "", "In engineer review"),
        _sub("SUB-016", "26 27 13", "400kVA Power Distribution Units (PDU)", "PKG-DIST", "VND-003", "NES-PDU-400", "2026-08-15", "", "NOT_SUBMITTED", "ACT-114", "", "", "Due in 5 days"),
        # --- >7 DAYS OVERDUE (16 days) + MISSING PE STAMP / CORRUPT ATTACHMENT -> LOW CONFIDENCE HANDOFF ---
        _sub("SUB-017", "05 12 00", "Electrical Room Seismic Bracing Calculations (Zone 4)", "PKG-SEISMIC", "VND-008", "ISF-SEIS-Z4", "2026-07-25", "", "OVERDUE", "ACT-109", "specs/SPEC-26-24-13-480V-Switchgear.pdf", "submittals/SUB-017-Seismic-Bracing-Draft.pdf", "Email EML-006 claims attached, but PE stamp & Zone 4 table missing"),
        _sub("SUB-018", "26 27 13", "225A Remote Power Panels (RPP)", "PKG-DIST", "VND-004", "VED-RPP-225", "2026-08-20", "", "NOT_SUBMITTED", "ACT-114", "", "", "Scheduled"),
        # --- CRITICAL >7 DAYS OVERDUE (10 days late as of 2026-08-10) ---
        _sub("SUB-019", "26 25 00", "3200A Overhead Busway Sections & End Feeds", "PKG-BUSWAY", "VND-009", "CBC-BUS-3200", "2026-07-31", "", "OVERDUE", "ACT-115", "", "", "Long-lead copper busway"),
        _sub("SUB-020", "26 05 36", "24-Inch Data Hall Cable Tray System", "PKG-BUSWAY", "VND-009", "CBC-TRAY-24", "2026-08-02", "2026-08-01", "APPROVED", "ACT-116", "", "", "Approved"),
        # --- OVERDUE ONLY 5 DAYS (NOT >7 days!) ---
        _sub("SUB-021", "26 05 36", "Cable Tray Seismic Trapeze Supports", "PKG-BUSWAY", "VND-009", "CBC-TRAY-24", "2026-08-05", "", "OVERDUE", "ACT-116", "", "", "5 days overdue (under 7-day chase threshold)"),
        _sub("SUB-022", "05 12 00", "Rooftop Chiller Steel Dunnage", "PKG-STRUCT", "VND-008", "ISF-DUNN-900", "2026-08-18", "", "NOT_SUBMITTED", "ACT-117", "", "", "Upcoming"),
        _sub("SUB-023", "28 31 00", "Fire Alarm Control Panel & Network Risers", "PKG-FIRE", "VND-007", "VFL-FACP-400", "2026-08-25", "", "NOT_SUBMITTED", "ACT-118", "specs/SPEC-21-22-00-Fire-Suppression.pdf", "", "Upcoming"),
        # --- >7 DAYS OVERDUE (19 days), HIGH FLOAT (48d) -> NON-CRITICAL ---
        _sub("SUB-024", "08 91 00", "Exterior Acoustic Louver Finish Samples", "PKG-ARCH", "VND-010", "SAF-LVR-600", "2026-07-22", "", "OVERDUE", "ACT-122", "", "", "Late color samples; 48d float"),
        _sub("SUB-025", "23 64 00", "Secondary Chilled Water VFDs & Pumps", "PKG-MECH", "VND-005", "CCC-PMP-450", "2026-08-28", "", "NOT_SUBMITTED", "ACT-120", "specs/SPEC-23-64-00-Chillers-CRAH.pdf", "", "Upcoming"),
        _sub("SUB-026", "08 11 13", "Ballistic & Security Mantrap Doors", "PKG-ARCH", "VND-010", "SAF-DR-300", "2026-08-07", "2026-08-06", "SUBMITTED", "ACT-121", "", "", "Submitted on time"),
        _sub("SUB-027", "08 71 00", "Card Reader & Door Hardware Schedule", "PKG-ARCH", "VND-010", "SAF-DR-300", "2026-08-30", "", "NOT_SUBMITTED", "ACT-121", "", "", "Upcoming"),
        # --- >7 DAYS OVERDUE (15 days), HIGH FLOAT (62d) -> NON-CRITICAL ---
        _sub("SUB-028", "10 14 00", "Lobby & Corridor Wayfinding Signage", "PKG-ARCH", "VND-010", "SAF-SGN-101", "2026-07-26", "", "OVERDUE", "ACT-125", "", "", "Cosmetic signage; 62d float"),
        _sub("SUB-029", "26 24 16", "800A Mechanical Room Panelboards", "PKG-DIST", "VND-001", "APX-PNL-800", "2026-08-24", "", "NOT_SUBMITTED", "ACT-123", "", "", "Upcoming"),
        _sub("SUB-030", "26 25 00", "400A Busway Plug-In Tap Boxes", "PKG-BUSWAY", "VND-009", "CBC-TAP-400", "2026-09-02", "", "NOT_SUBMITTED", "ACT-124", "", "", "Upcoming"),
    ]
    with (root / "submittal_log.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(submittals[0].keys()))
        w.writeheader()
        w.writerows(submittals)

    # ------------------------------------------------------------------
    # 4. Multi-Page Specification PDFs
    # ------------------------------------------------------------------
    _make_pdf(
        root / "specs/SPEC-26-24-13-480V-Switchgear.pdf",
        "SPECIFICATION SECTION 26 24 13 — LOW-VOLTAGE 480V SWITCHGEAR",
        "Project Alpha — 24MW Tier III Data Center | Package: PKG-SWG-480V | Issued for Construction",
        [
            {
                "sections": [
                    {
                        "heading": "1.1 Scope & Commercial Baseline",
                        "paragraphs": [
                            "This specification governs the design, fabrication, factory witness testing, delivery, and commissioning support for the 480V Main Switchgear Lineups (Package PKG-SWG-480V) for Project Alpha.",
                            "Approved Budget Cap for Package PKG-SWG-480V: ₹12,20,00,000 (excl. GST) total leveled cost including all mandatory accessories, seismic qualification, factory witness testing, relay coordination study, and FOB Jobsite delivery.",
                            "Contractual Delivery Milestone: Equipment MUST arrive at Project Alpha jobsite no later than 2027-03-15 (Schedule Activity ACT-105, zero float on critical path).",
                            "Governing Standards: UL 891, ANSI/IEEE C37.20.1, NEMA SG-5, IBC Seismic Design Category D / Seismic Zone 4.",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2.1 Mandatory Technical Requirements",
                        "paragraphs": [
                            "All submitted equipment and vendor bids shall comply strictly with every mandatory rating in Table 2.1. Substitutions reducing interrupting rating or substituting aluminum busbars are strictly rejected.",
                        ],
                        "table": [
                            ["Req ID", "Parameter", "Mandatory Specification Requirement", "Severity"],
                            ["REQ-SWG-01", "System Voltage", "480Y/277V, 3-Phase, 4-Wire, 60 Hz", "CRITICAL"],
                            ["REQ-SWG-02", "Main Bus Rating", "4000A Continuous, 100% Rated Neutral", "CRITICAL"],
                            ["REQ-SWG-03", "Short-Circuit Rating", "Minimum 65 kAIC RMS Symmetrical at 480V", "CRITICAL"],
                            ["REQ-SWG-04", "Busbar Material", "Silver-plated or Tin-plated Copper ONLY (Aluminum prohibited)", "CRITICAL"],
                            ["REQ-SWG-05", "Listing Standard", "UL 891 Listed Drawout Switchgear", "CRITICAL"],
                            ["REQ-SWG-06", "Seismic Qualification", "IBC Seismic Design Category D / Zone 4 with PE-stamped calculations", "CRITICAL"],
                            ["REQ-SWG-07", "Spare Breakers", "Two (2) 800A drawout spare circuit breakers furnished in base scope", "MAJOR"],
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "3.1 Factory Witness Testing, Logistics & Bid Leveling Allowances",
                        "paragraphs": [
                            "REQ-SWG-08 (Factory Witness Test): A 2-day Factory Witness Test (FWT) attended by Owner and Commissioning Agent is mandatory and must be included in base bid.",
                            "REQ-SWG-09 (Relay Coordination & Arc Flash Study): Complete ETAP protective device coordination and arc-flash hazard study must be included.",
                            "REQ-SWG-10 (Freight & Rigging): FOB Jobsite Project Alpha including dedicated air-ride freight and site offloading coordination.",
                            "Project Cost Engineering Standard Leveling Allowances (applied when a bidder excludes a mandatory scope item):",
                        ],
                        "table": [
                            ["Excluded Mandatory Item", "Standard Leveling Allowance (INR, excl. GST)", "Notes"],
                            ["Seismic Zone 4 Bracing & PE Calc", "₹80,00,000", "REQ-SWG-06 mandatory"],
                            ["Factory Witness Test (2-Day FWT)", "₹38,00,000", "REQ-SWG-08 mandatory"],
                            ["FOB Jobsite Freight & Rigging", "₹32,00,000", "REQ-SWG-10 mandatory"],
                            ["Two (2) 800A Spare Drawout Breakers", "₹28,50,000", "REQ-SWG-07 mandatory"],
                            ["Relay Coordination & Arc Flash Study", "₹18,50,000", "REQ-SWG-09 mandatory"],
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "specs/SPEC-26-32-13-Standby-Generators.pdf",
        "SPECIFICATION SECTION 26 32 13 — STANDBY DIESEL GENERATORS & ATS",
        "Project Alpha — 24MW Tier III Data Center | Package: PKG-GEN",
        [
            {
                "sections": [
                    {
                        "heading": "1.1 Generator & ATS Mandatory Requirements",
                        "paragraphs": [
                            "Standby Power System shall meet NFPA 110 Level 1, UL 2200 (Generators), and UL 1008 (4000A Automatic Transfer Switches).",
                            "REQ-GEN-01: Continuous Standby Rating 2.5 MW at 480V.",
                            "REQ-GEN-02: Seismic Zone 4 / SDC-D certified vibration isolators and PE-stamped anchorage calculations.",
                            "REQ-GEN-03: 4000A Closed-Transition Automatic Transfer Switch (UL 1008, 65 kAIC withstand).",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2.1 Submittal & Delivery Milestones",
                        "paragraphs": [
                            "ATS Shop Drawings (SUB-009) are required prior to release of ACT-108 (2 days total float). Factory testing witness report mandatory prior to shipment.",
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "specs/SPEC-23-64-00-Chillers-CRAH.pdf",
        "SPECIFICATION SECTION 23 64 00 — CHILLED WATER CHILLERS & CRAH UNITS",
        "Project Alpha — 24MW Tier III Data Center | Package: PKG-MECH",
        [
            {
                "sections": [
                    {
                        "heading": "1.1 Cooling Performance Requirements",
                        "paragraphs": [
                            "REQ-MECH-01: Data Hall A CRAH Units rated at 300 kW sensible cooling capacity at 55F entering chilled water.",
                            "REQ-MECH-02: Dual power feed automatic transfer and EC fans meeting ASHRAE 90.1.",
                            "REQ-MECH-03: Seismic Zone 4 restraint certification required for all floor-mounted CRAH skids.",
                        ],
                    }
                ]
            }
        ],
    )

    _make_pdf(
        root / "specs/SPEC-21-22-00-Fire-Suppression.pdf",
        "SPECIFICATION SECTION 21 22 00 — CLEAN AGENT FIRE SUPPRESSION & VESDA",
        "Project Alpha — 24MW Tier III Data Center | Package: PKG-FIRE",
        [
            {
                "sections": [
                    {
                        "heading": "1.1 Fire Protection & Seismic Certification",
                        "paragraphs": [
                            "REQ-FIRE-01: Clean Agent Suppression System UL Listed and FM Approved per NFPA 2001.",
                            "REQ-FIRE-02: Aspirating Smoke Detection (VESDA) UL 268 listed with four programmable alarm thresholds.",
                            "REQ-FIRE-03: Seismic Zone 4 / IBC SDC-D certification and PE-stamped hanger/panel seismic calculations REQUIRED for both suppression manifolds and VESDA control panels.",
                        ],
                    }
                ]
            }
        ],
    )

    # ------------------------------------------------------------------
    # 5. Submittal PDFs (real PDFs for pdfplumber compliance checking)
    # ------------------------------------------------------------------
    _make_pdf(
        root / "submittals/SUB-004-Meridian-Switchgear-ShopDrawings.pdf",
        "SUBMITTAL SUB-004 — 480V MAIN SWITCHGEAR SHOP DRAWINGS",
        "Vendor: Meridian Switchgear Works (VND-002) | Model: MSW-480V-65K | Spec: 26 24 13",
        [
            {
                "sections": [
                    {
                        "heading": "1. Equipment Summary",
                        "paragraphs": [
                            "Submittal ID: SUB-004 | Vendor: Meridian Switchgear Works (VND-002) | Model Number: MSW-480V-65K.",
                            "Submitted preliminary shop drawings for 480Y/277V, 3-Phase, 4-Wire, 4000A UL 891 Listed Drawout Switchgear.",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Ratings Verification",
                        "table": [
                            ["Parameter", "Submitted Value"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire, 60 Hz"],
                            ["Main Bus Rating", "4000A Continuous, 100% Neutral"],
                            ["Short-Circuit Rating", "65 kAIC RMS Symmetrical at 480V (UL 891 Tested)"],
                            ["Busbar Material", "Tin-plated Copper busbars throughout"],
                            ["Listing Standard", "UL 891 Listed Drawout Switchgear"],
                            ["Seismic Qualification", "IBC Seismic Design Category D / Zone 4 PE-stamped calculations attached"],
                            ["Spare Breakers", "Two (2) 800A drawout spare circuit breakers included"],
                            ["Factory Witness Test", "2-day Factory Witness Test included"],
                            ["Relay Coordination Study", "ETAP coordination and arc-flash study included"],
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "submittals/SUB-005-Apex-Switchgear-Submittal.pdf",
        "SUBMITTAL SUB-005 — 480V SWITCHGEAR ALTERNATE TECHNICAL SUBMITTAL",
        "Vendor: Apex Power Systems (VND-001) | Model: APX-SWG-480A | Spec: 26 24 13",
        [
            {
                "sections": [
                    {
                        "heading": "1. Equipment Overview",
                        "paragraphs": [
                            "Submittal ID: SUB-005 | Vendor: Apex Power Systems (VND-001) | Model Number: APX-SWG-480A.",
                            "Value-engineered 480V switchgear alternate offered for Project Alpha.",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Ratings Sheet",
                        "table": [
                            ["Parameter", "Submitted Value"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire, 60 Hz"],
                            ["Main Bus Rating", "4000A Continuous"],
                            ["Short-Circuit Rating", "42 kAIC RMS Symmetrical at 480V (DEVIATION from 65 kAIC)"],
                            ["Busbar Material", "Tin-plated Aluminum busbars (cost-reduction alternate)"],
                            ["Listing Standard", "UL 891 Listed"],
                            ["Seismic Qualification", "Standard non-seismic mounting only; Zone 4 bracing excluded"],
                            ["Spare Breakers", "None included (0 spare breakers)"],
                            ["Factory Witness Test", "Standard factory QA only; Witness Test excluded"],
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "submittals/SUB-008-Helios-Generator.pdf",
        "SUBMITTAL SUB-008 — 2.5MW STANDBY DIESEL GENERATOR",
        "Vendor: Helios Power & Controls (VND-006) | Model: HPC-GEN-2500 | Spec: 26 32 13",
        [
            {
                "sections": [
                    {
                        "heading": "1. Compliance Data",
                        "paragraphs": [
                            "2.5 MW Continuous Standby Rating at 480V. UL 2200 and NFPA 110 Level 1 compliant.",
                            "Seismic Zone 4 / SDC-D certified spring isolators with PE-stamped anchorage calculation sheet included on Page 1.",
                        ],
                    }
                ]
            }
        ],
    )

    _make_pdf(
        root / "submittals/SUB-011-Fire-Suppression.pdf",
        "SUBMITTAL SUB-011 — CLEAN AGENT FIRE SUPPRESSION PIPING ISOMETRICS",
        "Vendor: Vanguard Fire & Life Safety (VND-007) | Model: VFL-FM200-DC | Spec: 21 22 00",
        [
            {
                "sections": [
                    {
                        "heading": "1. Clean Agent Suppression Submittal",
                        "paragraphs": [
                            "Submittal ID: SUB-011 | Date: 2026-08-08 | Model: VFL-FM200-DC.",
                            "UL Listed and FM Approved per NFPA 2001. Hydraulic flow calculations complete.",
                            "Seismic Zone 4 / IBC SDC-D PE-stamped hanger and manifold bracing calculations included (Cert #SEIS-VFL-2026-88).",
                        ],
                    }
                ]
            }
        ],
    )

    _make_pdf(
        root / "submittals/SUB-012-VESDA-Panel.pdf",
        "SUBMITTAL SUB-012 — VESDA SMOKE DETECTION PANELS",
        "Vendor: Vanguard Fire & Life Safety (VND-007) | Model: VFL-VESDA-900 | Spec: 21 22 00",
        [
            {
                "sections": [
                    {
                        "heading": "1. VESDA Product Data",
                        "paragraphs": [
                            "Submittal ID: SUB-012 | Model: VFL-VESDA-900.",
                            "UL 268 listed aspirating smoke detection panel with 4 programmable alarm levels.",
                            "NOTE: Seismic Zone 4 / SDC-D panel qualification certificate and anchorage calculations are NOT included in this submittal package (pending factory lab update).",
                        ],
                    }
                ]
            }
        ],
    )

    _make_pdf(
        root / "submittals/SUB-017-Seismic-Bracing-Draft.pdf",
        "SUBMITTAL SUB-017 — ELECTRICAL ROOM SEISMIC BRACING (INCOMPLETE DRAFT)",
        "Vendor: Ironclad Structural Fabrication (VND-008) | Model: ISF-SEIS-Z4",
        [
            {
                "sections": [
                    {
                        "heading": "1. Incomplete Draft Notice",
                        "paragraphs": [
                            "PRELIMINARY UNSTAMPED DRAFT — NOT FOR CONSTRUCTION.",
                            "Model: ISF-SEIS-Z4. Generic steel bracket catalog cutsheet attached.",
                            "MISSING DATA: California/IBC Seismic Zone 4 lateral force calculation tables and Professional Engineer (PE) seal are omitted from this file.",
                        ],
                    }
                ]
            }
        ],
    )

    # ------------------------------------------------------------------
    # 6. Four Switchgear Bids (PDFs + index) with Deliberate Exclusions & Conflict
    # ------------------------------------------------------------------
    _make_pdf(
        root / "bids/BID-001-Apex-Power-Systems.pdf",
        "COMMERCIAL & TECHNICAL BID — 480V SWITCHGEAR (PKG-SWG-480V)",
        "Bid ID: BID-001 | Vendor: Apex Power Systems (VND-001) | Model: APX-SWG-480A | Date: 2026-08-05",
        [
            {
                "sections": [
                    {
                        "heading": "1. Commercial Offer Summary",
                        "paragraphs": [
                            "Vendor: Apex Power Systems (VND-001) | Model Offered: APX-SWG-480A.",
                            "Base Lump-Sum Price: ₹10,80,00,000 (excl. GST).",
                            "Quoted Delivery Date: 2027-02-10 (24 weeks ARO; meets 2027-03-15 target).",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Offering",
                        "table": [
                            ["Spec Parameter", "Apex Bid Value"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire"],
                            ["Main Bus Rating", "4000A Continuous"],
                            ["Short-Circuit Rating", "42 kAIC RMS Symmetrical (NOTE: lower than 65 kAIC spec)"],
                            ["Busbar Material", "Tin-plated Aluminum busbars (NOTE: copper not priced)"],
                            ["Listing Standard", "UL 891 Listed"],
                            ["Relay Coordination Study", "Included in base price"],
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "3. Clarifications & Exclusions (Fine Print)",
                        "paragraphs": [
                            "EXCLUSION 1: Seismic Zone 4 Bracing & PE-Stamped Calculations are EXCLUDED from base price (by others).",
                            "EXCLUSION 2: 2-Day Factory Witness Test (FWT) is EXCLUDED from base price.",
                            "EXCLUSION 3: FOB Factory only — Jobsite Freight & Site Rigging are EXCLUDED.",
                            "EXCLUSION 4: Two (2) 800A Spare Drawout Breakers are EXCLUDED from base bid.",
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "bids/BID-002-Meridian-Switchgear-Works.pdf",
        "COMMERCIAL & TECHNICAL BID — 480V SWITCHGEAR (PKG-SWG-480V)",
        "Bid ID: BID-002 | Vendor: Meridian Switchgear Works (VND-002) | Model: MSW-480V-65K | Date: 2026-08-06",
        [
            {
                "sections": [
                    {
                        "heading": "1. Commercial Offer Summary",
                        "paragraphs": [
                            "Vendor: Meridian Switchgear Works (VND-002) | Model Offered: MSW-480V-65K.",
                            "Base Lump-Sum Price: ₹11,85,00,000 (excl. GST; all-inclusive turnkey base scope, under ₹12,20,00,000 budget).",
                            "Quoted Delivery Date on Bid Form: 2027-03-01 (subject to factory breaker allocation confirmation).",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Offering",
                        "table": [
                            ["Spec Parameter", "Meridian Bid Value"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire, 60 Hz"],
                            ["Main Bus Rating", "4000A Continuous, 100% Neutral"],
                            ["Short-Circuit Rating", "65 kAIC RMS Symmetrical at 480V"],
                            ["Busbar Material", "Tin-plated Copper busbars throughout"],
                            ["Listing Standard", "UL 891 Listed Drawout Switchgear"],
                            ["Seismic Qualification", "IBC Seismic Design Category D / Zone 4 with PE-stamped calc INCLUDED"],
                            ["Spare Breakers", "Two (2) 800A drawout spare breakers INCLUDED"],
                            ["Factory Witness Test", "2-Day Factory Witness Test INCLUDED"],
                            ["Relay Coordination Study", "ETAP Relay Coordination & Arc Flash Study INCLUDED"],
                            ["Freight & Rigging", "FOB Jobsite Project Alpha INCLUDED"],
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "3. Clarifications & Exclusions",
                        "paragraphs": [
                            "No commercial or technical scope exclusions. All mandatory items per Spec 26 24 13 included in ₹11,85,00,000 (excl. GST) lump sum.",
                            "Note: Final factory ship slot subject to breaker sub-assembly allocation notice (see latest vendor correspondence).",
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "bids/BID-003-Northstar-Electrical-Supply.pdf",
        "COMMERCIAL & TECHNICAL BID — 480V SWITCHGEAR (PKG-SWG-480V)",
        "Bid ID: BID-003 | Vendor: Northstar Electrical Supply (VND-003) | Model: NES-SG480-PRO | Date: 2026-08-06",
        [
            {
                "sections": [
                    {
                        "heading": "1. Commercial Offer Summary",
                        "paragraphs": [
                            "Vendor: Northstar Electrical Supply (VND-003) | Model Offered: NES-SG480-PRO.",
                            "Base Lump-Sum Price: ₹12,58,00,000 (excl. GST).",
                            "Guaranteed Delivery Date: 2027-02-20 (firm reserved factory slot; 23 days ahead of 2027-03-15 deadline).",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Offering",
                        "table": [
                            ["Spec Parameter", "Northstar Bid Value"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire, 60 Hz"],
                            ["Main Bus Rating", "4000A Continuous, 100% Neutral"],
                            ["Short-Circuit Rating", "65 kAIC RMS Symmetrical at 480V"],
                            ["Busbar Material", "Silver-plated Copper busbars"],
                            ["Listing Standard", "UL 891 Listed Drawout Switchgear"],
                            ["Seismic Qualification", "IBC Seismic Zone 4 with PE-stamped calc INCLUDED"],
                            ["Spare Breakers", "Two (2) 800A drawout spare breakers INCLUDED"],
                            ["Factory Witness Test", "2-Day Factory Witness Test INCLUDED"],
                            ["Freight & Rigging", "FOB Jobsite Project Alpha INCLUDED"],
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "3. Clarifications & Exclusions",
                        "paragraphs": [
                            "EXCLUSION 1: Relay Coordination & Arc Flash Study is EXCLUDED from base price (owner/engineer to furnish or add allowance).",
                            "Firm delivery slot guaranteed through 2026-08-25 PO release.",
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "bids/BID-004-VoltEdge-Distribution.pdf",
        "COMMERCIAL & TECHNICAL BID — 480V SWITCHGEAR (PKG-SWG-480V)",
        "Bid ID: BID-004 | Vendor: VoltEdge Distribution (VND-004) | Model: VED-LV-480 | Date: 2026-08-07",
        [
            {
                "sections": [
                    {
                        "heading": "1. Commercial Offer Summary (Incomplete)",
                        "paragraphs": [
                            "Vendor: VoltEdge Distribution (VND-004) | Model Offered: VED-LV-480.",
                            "Base Lump-Sum Price: ₹11,35,00,000 (excl. GST).",
                            "Quoted Delivery Date: TBD upon receipt of PO and engineering sign-off (NO delivery date provided).",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Offering",
                        "table": [
                            ["Spec Parameter", "VoltEdge Bid Value"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire"],
                            ["Main Bus Rating", "4000A Continuous"],
                            ["Short-Circuit Rating", "NOT PROVIDED (test documentation pending UL lab review)"],
                            ["Busbar Material", "Copper busbars"],
                            ["Listing Standard", "UL 891 Listed"],
                            ["Seismic Qualification", "NOT PROVIDED (under evaluation)"],
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "3. Clarifications & Exclusions",
                        "paragraphs": [
                            "EXCLUSION 1: Factory Witness Test pricing is NOT INCLUDED and unpriced.",
                            "Delivery schedule cannot be committed until factory slot audit completes.",
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "bids/BID-005-Bharati-PowerGrid-Switchgear.pdf",
        "COMMERCIAL & TECHNICAL BID — 480V SWITCHGEAR (PKG-SWG-480V)",
        "Bid ID: BID-005 | Vendor: Bharati PowerGrid Switchgear (VND-011) | Model: BPG-SWG-65K | Date: 2026-08-06",
        [
            {
                "sections": [
                    {
                        "heading": "1. Commercial Offer Summary",
                        "paragraphs": [
                            "Vendor: Bharati PowerGrid Switchgear (VND-011) | Model Offered: BPG-SWG-65K.",
                            "Base Lump-Sum Price: ₹11,42,00,000 (excl. GST).",
                            "Quoted Delivery Date: 2027-03-08 (27 weeks ARO; 7 days ahead of 2027-03-15 target).",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Compliance & Scope Breakdown",
                        "table": [
                            ["Spec Parameter", "Bharati PowerGrid Offer"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire, 60 Hz"],
                            ["Main Bus Rating", "4000A Continuous, 100% Rated Neutral"],
                            ["Short-Circuit Rating", "65 kAIC RMS Symmetrical at 480V"],
                            ["Busbar Material", "Silver-plated Copper busbars"],
                            ["Listing Standard", "UL 891 Listed Drawout Switchgear"],
                            ["Factory Witness Test", "2-Day Factory Witness Test INCLUDED"],
                            ["Spare Breakers", "Two (2) 800A drawout spare breakers INCLUDED"],
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "3. Commercial Exclusions & Scope Qualifications",
                        "paragraphs": [
                            "EXCLUSION 1: Seismic Zone 4 Bracing & PE-Stamped Calculations are EXCLUDED from base bid (by Structural EOR).",
                            "EXCLUSION 2: Relay Coordination & Arc Flash Study (ETAP) is EXCLUDED (engineering by others).",
                            "EXCLUSION 3: FOB Factory Works — Jobsite Freight & Rigging to Project Alpha are EXCLUDED.",
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "bids/BID-006-Vanguard-Heavy-Electricals.pdf",
        "COMMERCIAL & TECHNICAL BID — 480V SWITCHGEAR (PKG-SWG-480V)",
        "Bid ID: BID-006 | Vendor: Vanguard Heavy Electricals (VND-012) | Model: VHE-LV480-PRO | Date: 2026-08-07",
        [
            {
                "sections": [
                    {
                        "heading": "1. Executive Commercial Quote",
                        "paragraphs": [
                            "Vendor: Vanguard Heavy Electricals (VND-012) | Model Offered: VHE-LV480-PRO.",
                            "Base Lump-Sum Price: ₹11,55,00,000 (excl. GST).",
                            "Quoted Delivery Date: 2027-02-25 (25 weeks ARO; meets 2027-03-15 target).",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Schedule & Equipment Scope",
                        "table": [
                            ["Spec Parameter", "Vanguard Heavy Electricals Value"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire, 60 Hz"],
                            ["Main Bus Rating", "4000A Continuous, 100% Neutral"],
                            ["Short-Circuit Rating", "65 kAIC RMS Symmetrical at 480V"],
                            ["Busbar Material", "Tin-plated Copper busbars"],
                            ["Listing Standard", "UL 891 Listed Drawout Switchgear"],
                            ["Factory Witness Test", "2-Day Owner Witness Test INCLUDED"],
                            ["Relay Coordination Study", "ETAP Protective Device Study INCLUDED"],
                            ["Freight & Rigging", "FOB Jobsite Project Alpha Air-Ride Freight INCLUDED"],
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "3. Excluded Scope Items (Fine Print)",
                        "paragraphs": [
                            "EXCLUSION 1: IBC Seismic Zone 4 Bracing & PE-Stamped Calculations EXCLUDED.",
                            "EXCLUSION 2: Two (2) 800A Spare Drawout Circuit Breakers EXCLUDED from base price.",
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "bids/BID-007-Kaveri-Controls-Switchgear.pdf",
        "COMMERCIAL & TECHNICAL BID — 480V SWITCHGEAR (PKG-SWG-480V)",
        "Bid ID: BID-007 | Vendor: Kaveri Controls & Switchgear (VND-013) | Model: KCS-SG480-E | Date: 2026-08-07",
        [
            {
                "sections": [
                    {
                        "heading": "1. Commercial Proposal",
                        "paragraphs": [
                            "Vendor: Kaveri Controls & Switchgear (VND-013) | Model Offered: KCS-SG480-E.",
                            "Base Lump-Sum Price: ₹11,68,00,000 (excl. GST).",
                            "Quoted Delivery Date: 2027-03-12 (tight 3-day buffer to 2027-03-15 target).",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Offering (Note Busbar Alternates)",
                        "table": [
                            ["Spec Parameter", "Kaveri Controls Offer"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire, 60 Hz"],
                            ["Main Bus Rating", "4000A Continuous, 100% Neutral"],
                            ["Short-Circuit Rating", "65 kAIC RMS Symmetrical at 480V"],
                            ["Busbar Material", "Tin-plated Aluminum busbars (cost-optimized alternate; copper not offered)"],
                            ["Listing Standard", "UL 891 Listed Drawout Switchgear"],
                            ["Seismic Qualification", "IBC Seismic Zone 4 Bracing & PE Calc INCLUDED"],
                            ["Spare Breakers", "Two (2) 800A Spare Breakers INCLUDED"],
                            ["Relay Coordination Study", "ETAP Relay Coordination Study INCLUDED"],
                            ["Freight & Rigging", "FOB Jobsite Project Alpha Freight & Rigging INCLUDED"],
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "3. Scope Exclusions",
                        "paragraphs": [
                            "EXCLUSION 1: 2-Day Factory Witness Test (FWT) is EXCLUDED from base lump sum.",
                        ],
                    }
                ]
            },
        ],
    )

    _make_pdf(
        root / "bids/BID-008-Indus-Critical-Power.pdf",
        "COMMERCIAL & TECHNICAL BID — 480V SWITCHGEAR (PKG-SWG-480V)",
        "Bid ID: BID-008 | Vendor: Indus Critical Power Ltd (VND-014) | Model: ICP-480V-MAX | Date: 2026-08-08",
        [
            {
                "sections": [
                    {
                        "heading": "1. Commercial Bid Summary",
                        "paragraphs": [
                            "Vendor: Indus Critical Power Ltd (VND-014) | Model Offered: ICP-480V-MAX.",
                            "Base Lump-Sum Price: ₹12,05,00,000 (excl. GST).",
                            "Guaranteed Delivery Date: 2027-02-18 (25 days ahead of 2027-03-15 deadline; dedicated express build slot).",
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "2. Technical Compliance Schedule",
                        "table": [
                            ["Spec Parameter", "Indus Critical Power Offer"],
                            ["System Voltage", "480Y/277V, 3-Phase, 4-Wire, 60 Hz"],
                            ["Main Bus Rating", "4000A Continuous, 100% Neutral"],
                            ["Short-Circuit Rating", "65 kAIC RMS Symmetrical at 480V"],
                            ["Busbar Material", "Silver-plated Copper busbars throughout"],
                            ["Listing Standard", "UL 891 Listed Drawout Switchgear"],
                            ["Seismic Qualification", "IBC Seismic Zone 4 with PE-stamped calc INCLUDED"],
                            ["Spare Breakers", "Two (2) 800A drawout spare breakers INCLUDED"],
                            ["Factory Witness Test", "2-Day Factory Witness Test INCLUDED"],
                        ],
                    }
                ]
            },
            {
                "sections": [
                    {
                        "heading": "3. Clarifications & Exclusions",
                        "paragraphs": [
                            "EXCLUSION 1: Relay Coordination & Arc Flash Study is EXCLUDED from base bid.",
                            "EXCLUSION 2: Jobsite Freight & Site Rigging (FOB Factory only) are EXCLUDED.",
                        ],
                    }
                ]
            },
        ],
    )

    bids_index = {
        "package_id": "PKG-SWG-480V",
        "currency": "INR",
        "gst_note": "All figures exclude GST (excl. GST).",
        "spec_document": "specs/SPEC-26-24-13-480V-Switchgear.pdf",
        "budget_limit_inr": 122000000,
        "target_delivery_date": "2027-03-15",
        "standard_allowances_inr": {
            "seismic_zone_4_bracing": 8000000,
            "factory_witness_test": 3800000,
            "fob_jobsite_freight": 3200000,
            "spare_800a_breakers_x2": 2850000,
            "relay_coordination_study": 1850000,
        },
        "bids": [
            {"bid_id": "BID-001", "vendor_id": "VND-001", "vendor_name": "Apex Power Systems", "model_number": "APX-SWG-480A", "document": "bids/BID-001-Apex-Power-Systems.pdf"},
            {"bid_id": "BID-002", "vendor_id": "VND-002", "vendor_name": "Meridian Switchgear Works", "model_number": "MSW-480V-65K", "document": "bids/BID-002-Meridian-Switchgear-Works.pdf"},
            {"bid_id": "BID-003", "vendor_id": "VND-003", "vendor_name": "Northstar Electrical Supply", "model_number": "NES-SG480-PRO", "document": "bids/BID-003-Northstar-Electrical-Supply.pdf"},
            {"bid_id": "BID-004", "vendor_id": "VND-004", "vendor_name": "VoltEdge Distribution", "model_number": "VED-LV-480", "document": "bids/BID-004-VoltEdge-Distribution.pdf"},
            {"bid_id": "BID-005", "vendor_id": "VND-011", "vendor_name": "Bharati PowerGrid Switchgear", "model_number": "BPG-SWG-65K", "document": "bids/BID-005-Bharati-PowerGrid-Switchgear.pdf"},
            {"bid_id": "BID-006", "vendor_id": "VND-012", "vendor_name": "Vanguard Heavy Electricals", "model_number": "VHE-LV480-PRO", "document": "bids/BID-006-Vanguard-Heavy-Electricals.pdf"},
            {"bid_id": "BID-007", "vendor_id": "VND-013", "vendor_name": "Kaveri Controls & Switchgear", "model_number": "KCS-SG480-E", "document": "bids/BID-007-Kaveri-Controls-Switchgear.pdf"},
            {"bid_id": "BID-008", "vendor_id": "VND-014", "vendor_name": "Indus Critical Power Ltd", "model_number": "ICP-480V-MAX", "document": "bids/BID-008-Indus-Critical-Power.pdf"},
        ],
    }
    (root / "bids/bids_index.json").write_text(json.dumps(bids_index, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------
    # 7. Messy Inbox Emails (Day 1 baseline)
    # ------------------------------------------------------------------
    inbox_emails = [
        {
            "email_id": "EML-001",
            "date": "2026-08-04",
            "sim_day": 1,
            "from": "engineering@heliospower.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-006",
            "related_entities": ["SUB-009"],
            "subject": "RE: SUB-009 4000A ATS Shop Drawings Status",
            "body": "Hi team, our controls engineer is still finalizing the paralleling breaker interlocks for SUB-009 (HPC-ATS-4000). Targeting end of this week, will confirm once uploaded.",
            "attachments": [],
        },
        {
            "email_id": "EML-002",
            "date": "2026-08-05",
            "sim_day": 1,
            "from": "submittals@cascadecooling.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-005",
            "related_entities": ["SUB-014"],
            "subject": "SUB-014 CRAH Coil Performance Curves Delay",
            "body": "We hit a small backlog in thermal modeling for the 300kW CCC-CRAH-300 units (SUB-014). Expecting to send submittal package early next week. Let us know if Data Hall A dates moved.",
            "attachments": [],
        },
        {
            "email_id": "EML-003",
            "date": "2026-08-06",
            "sim_day": 1,
            "from": "orders@crestlinebus.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-009",
            "related_entities": ["SUB-019"],
            "subject": "3200A Busway Layout Confirmation",
            "body": "Checking if ceiling grid elevations in Data Hall A are frozen before we stamp SUB-019 (CBC-BUS-3200). Still pending final drafting sign-off.",
            "attachments": [],
        },
        {
            "email_id": "EML-004",
            "date": "2026-08-08",
            "sim_day": 1,
            "from": "projects@vanguardfls.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-007",
            "related_entities": ["SUB-011"],
            "subject": "SUBMITTED: SUB-011 Clean Agent Piping Isometrics (Rev 1)",
            "body": "Attached please find the completed SUB-011 Clean Agent Fire Suppression Piping Isometrics (VFL-FM200-DC) with PE-stamped Seismic Zone 4 hanger calculations. Please update the submittal log to SUBMITTED — no chase needed.",
            "attachments": ["submittals/SUB-011-Fire-Suppression.pdf"],
        },
        {
            "email_id": "EML-005",
            "date": "2026-08-07",
            "sim_day": 1,
            "from": "pm@summitfinishes.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-010",
            "related_entities": ["SUB-024", "SUB-028"],
            "subject": "Color chips for louvers & signage",
            "body": "Apologies on the delay for SUB-024 louvers and SUB-028 lobby signage — paint shop had a sample delay, shipping chips later this month.",
            "attachments": [],
        },
        {
            "email_id": "EML-006",
            "date": "2026-08-07",
            "sim_day": 1,
            "from": "shopdrawings@ironcladfab.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-008",
            "related_entities": ["SUB-017"],
            "subject": "FW: SUB-017 Seismic Bracing Calc",
            "body": "Sending over the file for SUB-017 (ISF-SEIS-Z4). Note our structural PE is out on leave so the uploaded PDF is only the unstamped catalog draft and the actual Zone 4 lateral calculation sheet failed to attach.",
            "attachments": ["submittals/SUB-017-Seismic-Bracing-Draft.pdf"],
        },
        {
            "email_id": "EML-007",
            "date": "2026-08-08",
            "sim_day": 1,
            "from": "bids@meridianswg.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-002",
            "related_entities": ["SUB-004"],
            "subject": "RE: SUB-004 Switchgear Shop Drawings",
            "body": "Preliminary ratings uploaded in SUB-004-Meridian-Switchgear-ShopDrawings.pdf, still awaiting your PO release before finalizing Rev 1 stamped drawings.",
            "attachments": ["submittals/SUB-004-Meridian-Switchgear-ShopDrawings.pdf"],
        },
        {
            "email_id": "EML-008",
            "date": "2026-08-09",
            "sim_day": 1,
            "from": "bids@meridianswg.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-002",
            "related_entities": ["PKG-SWG-480V", "BID-002", "ACT-105"],
            "subject": "URGENT Factory Allocation Notice — BID-002 (480V Switchgear Lead Time Update)",
            "body": "Following up on our BID-002 (₹11,85,00,000 excl. GST for MSW-480V-65K): although the bid form listed 2027-03-01, our breaker sub-assembly plant just confirmed a 6-week copper breaker allocation backlog. Realistic FOB Jobsite delivery for Project Alpha is now 2027-04-28 (44 days AFTER 2027-03-15) unless expedited later.",
            "attachments": [],
        },
        {
            "email_id": "EML-009",
            "date": "2026-08-08",
            "sim_day": 1,
            "from": "quotes@voltedgedist.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": "VND-004",
            "related_entities": ["PKG-SWG-480V", "BID-004"],
            "subject": "VoltEdge BID-004 Cover Note",
            "body": "Submitting our budget quote (₹11,35,00,000 excl. GST for VED-LV-480). Please note UL 65kAIC short-circuit certification and firm ship date are still TBD pending lab audit.",
            "attachments": ["bids/BID-004-VoltEdge-Distribution.pdf"],
        },
        {
            "email_id": "EML-010",
            "date": "2026-08-09",
            "sim_day": 1,
            "from": "director@projectalpha.example.com",
            "to": "procurement@projectalpha.example.com",
            "vendor_id": None,
            "related_entities": ["PKG-SWG-480V", "ACT-105"],
            "subject": "Project Alpha Switchgear Guardrails",
            "body": "Reminder: CapEx authorization for PKG-SWG-480V is strictly ₹12,20,00,000 (excl. GST) without Executive Change Order, and our tenant lease penalizes any energization slip past 2027-03-15 switchgear delivery. Flag any trade-off directly to me before releasing a PO.",
            "attachments": [],
        },
    ]
    for eml in inbox_emails:
        (root / "emails/inbox" / f"{eml['email_id']}.json").write_text(
            json.dumps(eml, indent=2), encoding="utf-8"
        )

    # ------------------------------------------------------------------
    # 8. Simulated Multi-Day Events (Days 2..4 for 1.3 Simulator)
    # ------------------------------------------------------------------
    multiday_events = [
        {
            "event_id": "EVT-D2-01",
            "simulated_day": 2,
            "event_type": "vendor_reply",
            "description": "Helios Power & Controls replies with completed SUB-009 ATS submittal package (EML-101).",
            "payload": {
                "email": {
                    "email_id": "EML-101",
                    "date": "2026-08-11",
                    "sim_day": 2,
                    "from": "engineering@heliospower.example.com",
                    "to": "procurement@projectalpha.example.com",
                    "vendor_id": "VND-006",
                    "related_entities": ["SUB-009"],
                    "subject": "SUBMITTED: SUB-009 4000A ATS Shop Drawings (HPC-ATS-4000)",
                    "body": "Thanks for following up! We have completed the paralleling interlocks and submitted SUB-009 (HPC-ATS-4000) today 2026-08-11. Please update the submittal log to SUBMITTED.",
                    "attachments": [],
                },
                "submittal_id": "SUB-009",
                "new_status": "SUBMITTED",
                "vendor_id": "VND-006",
                "vendor_name": "Helios Power & Controls",
                "reply_days": 1.0,
            },
        },
        {
            "event_id": "EVT-D2-02",
            "simulated_day": 2,
            "event_type": "date_slip",
            "description": "Cascade Cooling reports a 14-day fabrication slip on SUB-014 (ACT-112 float drops from +3d to -11d).",
            "payload": {
                "activity_id": "ACT-112",
                "submittal_id": "SUB-014",
                "slip_days": 14,
                "new_total_float_days": -11,
                "email": {
                    "email_id": "EML-102",
                    "date": "2026-08-11",
                    "sim_day": 2,
                    "from": "submittals@cascadecooling.example.com",
                    "to": "procurement@projectalpha.example.com",
                    "vendor_id": "VND-005",
                    "related_entities": ["SUB-014", "ACT-112"],
                    "subject": "SLIP NOTICE: SUB-014 CRAH Units 14-Day Delay",
                    "body": "Unfortunately our coil vendor slipped shipment by 14 days for CCC-CRAH-300 (SUB-014). ACT-112 delivery now projects 11 days past the 2027-02-18 milestone.",
                    "attachments": [],
                },
            },
        },
        {
            "event_id": "EVT-D2-03",
            "simulated_day": 2,
            "event_type": "tool_outage",
            "description": "Transient email relay outage (HTTP 503) injected on next tool call; agent must retry and recover cleanly.",
            "payload": {
                "target_tool": "read_inbox",
                "fail_times": 1,
                "error_message": "Simulated transient HTTP 503 Mailbox Gateway Unavailable",
            },
        },
        {
            "event_id": "EVT-D3-01",
            "simulated_day": 3,
            "event_type": "forced_restart",
            "description": "Simulated hard process kill and orchestrator restart from SQLite checkpoint & state store.",
            "payload": {
                "reason": "Simulated container OOM / host reboot mid-job",
            },
        },
        {
            "event_id": "EVT-D3-02",
            "simulated_day": 3,
            "event_type": "missing_doc",
            "description": "Crestline replies on SUB-019 (EML-103) without attaching the promised busway drawings.",
            "payload": {
                "submittal_id": "SUB-019",
                "email": {
                    "email_id": "EML-103",
                    "date": "2026-08-12",
                    "sim_day": 3,
                    "from": "orders@crestlinebus.example.com",
                    "to": "procurement@projectalpha.example.com",
                    "vendor_id": "VND-009",
                    "related_entities": ["SUB-019"],
                    "subject": "RE: SUB-019 3200A Busway Drawings",
                    "body": "Hi, please see attached for SUB-019 busway drawings. (SYSTEM NOTE: 0 attachments received; missing document.)",
                    "attachments": [],
                },
            },
        },
        {
            "event_id": "EVT-D4-01",
            "simulated_day": 4,
            "event_type": "vendor_reply",
            "description": "Meridian confirms SUB-004 stamped drawings uploaded and offers expedited switchgear delivery option.",
            "payload": {
                "submittal_id": "SUB-004",
                "vendor_id": "VND-002",
                "vendor_name": "Meridian Switchgear Works",
                "reply_days": 3.0,
                "email": {
                    "email_id": "EML-104",
                    "date": "2026-08-13",
                    "sim_day": 4,
                    "from": "bids@meridianswg.example.com",
                    "to": "procurement@projectalpha.example.com",
                    "vendor_id": "VND-002",
                    "related_entities": ["SUB-004", "PKG-SWG-480V", "BID-002"],
                    "subject": "UPDATE: SUB-004 Uploaded + Optional Expedite for BID-002",
                    "body": "We uploaded final SUB-004 stamped shop drawings today (2026-08-13). Also regarding PKG-SWG-480V (BID-002): for an additional ₹29,50,000 expedite fee (total ₹12,14,50,000 excl. GST — still inside ₹12,20,00,000 budget), we can secure air-freighted breaker sub-assemblies and deliver by 2027-03-10.",
                    "attachments": ["submittals/SUB-004-Meridian-Switchgear-ShopDrawings.pdf"],
                },
            },
        },
    ]
    (root / "scenarios/multiday_events.json").write_text(
        json.dumps(multiday_events, indent=2), encoding="utf-8"
    )

    # ------------------------------------------------------------------
    # 8B. Enrich with reconciled project, BOM, PO, vendor history, delays
    # ------------------------------------------------------------------
    report_ext = enrich_report_dataset(root, project_start_date=PROJECT_START_DATE)

    # ------------------------------------------------------------------
    # 9. Dataset documentation
    # ------------------------------------------------------------------
    doc_md = f"""# Project Alpha — Synthetic Dataset Documentation

Generated deterministically by `scripts/generate_data.py`. Contains **zero real people, companies, or confidential project data**.

## Summary
- **Project:** Project Alpha — 24MW Tier III Data Center
- **Simulated Day 1 Date:** `{PROJECT_START_DATE}`
- **Vendors:** {len(vendors)} (`vendors.json`)
- **Submittals:** {len(submittals)} (`submittal_log.csv`)
- **Schedule Activities:** {len(schedule_activities)} (`schedule.json`, `schedule.csv`)
- **Spec PDFs:** 4 (`specs/*.pdf`)
- **Submittal PDFs:** 6 (`submittals/*.pdf`)
- **Switchgear Bids:** 8 (`bids/*.pdf` + `bids/bids_index.json`)
- **Baseline Inbox Emails:** {len(inbox_emails)} (`emails/inbox/*.json`)
- **Simulated Multi-Day Events (Days 2–4):** {len(multiday_events)} (`scenarios/multiday_events.json`)
- **Project Controls Master:** `project.json` (`{format_inr(report_ext['project_budget_inr'])}` excl. GST total budget across 13 packages, `₹1,55,000/day` holding/LD rate)
- **Materials BOM:** {report_ext['materials_count']} items (`materials_bom.json`, `materials_bom.csv`) across `DELIVERED`, `IN_TRANSIT`, `ORDERED`, `SUBMITTAL_PENDING`, and `YET_TO_BUY` (including `MAT-018` past latest safe order date)
- **Purchase Orders:** {report_ext['purchase_orders_count']} reconciled POs (`purchase_orders.json`, `purchase_orders.csv`; committed `{format_inr(report_ext['committed_inr'])}`, paid `{format_inr(report_ext['spent_to_date_inr'])}`)
- **Delay Events Register:** {report_ext['delay_events_count']} linked delay events (`delay_events.json`) separating verified known causes from low-confidence suspected causes (`DLY-007`, `DLY-008`)
- **Vendor Prior History:** Added to `vendors.json` (8 vendors with synthetic prior projects; `VND-004` and `VND-010` intentionally empty to verify `"No prior history in the dataset"`, and `VND-004` on-time rate `null` to verify `"Data not available"`)

## Realistic Edge Cases Planted (No Hardcoded Agent Answers)
1. **Critical vs. Non-Critical Overdue Submittals (1.1):**
   - Critical (>7d overdue, 0–4d float): `SUB-004` (17d), `SUB-009` (14d), `SUB-014` (12d), `SUB-019` (10d).
   - Non-critical (>7d overdue, 48–62d float): `SUB-024` (19d), `SUB-028` (15d).
   - Under 7-day threshold: `SUB-021` (5d overdue — should not be chased under ">1 week late").
2. **Unlogged Email Submission (1.1):**
   - `SUB-011` is still `OVERDUE` in `submittal_log.csv`, but `EML-004` proves Vanguard submitted it on `2026-08-08`.
3. **Missing / Incomplete Data -> Low-Confidence Handoff:**
   - `SUB-017` (`EML-006` + draft PDF) lacks PE stamp and Zone 4 lateral force calculations.
   - `BID-004` (VoltEdge) omits kAIC test data and delivery date.
   - `SUB-012` (VESDA) omits Seismic Zone 4 cert (useful for unseen audit jobs).
4. **Hidden Exclusions & Specialist Disagreement (1.2 — Switchgear `PKG-SWG-480V`):**
   - Budget cap: `₹12,20,00,000` (excl. GST), target delivery: `2027-03-15`.
   - `BID-001` (Apex, `₹10,80,00,000`): hides `₹1,78,50,000` in exclusions (leveled `₹12,58,50,000`) AND deviates (`42 kAIC`, aluminum bus).
   - `BID-002` (Meridian, `₹11,85,00,000`): 100% spec compliant & lowest leveled compliant cost inside budget, **BUT** `EML-008` reveals delivery slips to `2027-04-28` (+44d past `2027-03-15`) -> triggers genuine Compliance/Bid vs. Schedule disagreement.
   - `BID-003` (Northstar, `₹12,58,00,000` base / `₹12,76,50,000` leveled): fully compliant and meets `2027-03-15` with 23d buffer, but `₹56,50,000` over budget.
5. **Multi-Day Resilience Events (1.3):**
   - Day 2: late reply (`SUB-009`), 14d schedule slip (`SUB-014`), transient `HTTP 503` tool failure.
   - Day 3: forced hard process restart + missing-attachment reply (`SUB-019`).
   - Day 4: `SUB-004` upload + Meridian expedite option (`+₹29,50,000` -> `₹12,14,50,000`, delivers `2027-03-10`).
"""
    (root / "DATA_GENERATION.md").write_text(doc_md, encoding="utf-8")

    return {
        "data_dir": str(root.resolve()),
        "vendors": len(vendors),
        "submittals": len(submittals),
        "activities": len(schedule_activities),
        "emails": len(inbox_emails),
        "events": len(multiday_events),
        **report_ext,
    }


if __name__ == "__main__":
    summary = generate_dataset()
    print(json.dumps(summary, indent=2))
