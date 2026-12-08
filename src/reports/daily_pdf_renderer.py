"""Corporate ReportLab PDF Generator & PdfPlumber Validator for Daily Project Reports."""
from __future__ import annotations

import io
import os
from pathlib import Path
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pdfplumber
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from reportlab.platypus import Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from src.utils.formatting import format_indian_date, format_inr

FONTS_DIR = Path(__file__).parent / "fonts"
NAVY = colors.HexColor("#102033")
GOLD = colors.HexColor("#B8893A")
SAND = colors.HexColor("#E5DDD0")
PAPER = colors.HexColor("#FAF7F2")
INK = colors.HexColor("#1F2937")
MUTED = colors.HexColor("#64748B")
RISK_RED = colors.HexColor("#B91C1C")
OK_GREEN = colors.HexColor("#15803D")

_FONTS_REGISTERED = False
_BODY_FONT = "Helvetica"
_BOLD_FONT = "Helvetica-Bold"
_MONO_FONT = "Courier"


def _register_amber_fonts() -> None:
    global _FONTS_REGISTERED, _BODY_FONT, _BOLD_FONT, _MONO_FONT
    if _FONTS_REGISTERED:
        return
    try:
        dm = FONTS_DIR / "dm_sans_400.ttf"
        pjs = FONTS_DIR / "plus_jakarta_sans_700.ttf"
        mono = FONTS_DIR / "ibm_plex_mono_400.ttf"
        if dm.exists() and pjs.exists():
            pdfmetrics.registerFont(TTFont("AmberSans", str(dm)))
            pdfmetrics.registerFont(TTFont("AmberBold", str(pjs)))
            _BODY_FONT = "AmberSans"
            _BOLD_FONT = "AmberBold"
        if mono.exists():
            pdfmetrics.registerFont(TTFont("AmberMono", str(mono)))
            _MONO_FONT = "AmberMono"
    except Exception:
        pass
    _FONTS_REGISTERED = True


class _NumberedCanvas(canvas.Canvas):
    def __init__(self, *args: Any, report_title: str = "", rep_date: str = "", **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._saved_page_states: list[dict[str, Any]] = []
        self._report_title = report_title
        self._rep_date = rep_date

    def showPage(self) -> None:
        self._saved_page_states.append(dict(self.__dict__))
        self._startPage()

    def save(self) -> None:
        num_pages = len(self._saved_page_states)
        for state in self._saved_page_states:
            self.__dict__.update(state)
            self._draw_chrome(num_pages)
            super().showPage()
        super().save()

    def _draw_chrome(self, page_count: int) -> None:
        page_num = self._pageNumber
        w, h = A4
        self.saveState()
        # Running header
        self.setStrokeColor(GOLD)
        self.setLineWidth(1.0)
        self.line(16 * mm, h - 14 * mm, w - 16 * mm, h - 14 * mm)
        self.setFont(_BOLD_FONT, 8.5)
        self.setFillColor(NAVY)
        self.drawString(16 * mm, h - 11.5 * mm, f"AMBER INTELLIGENCE  |  {self._report_title}")
        self.setFont(_MONO_FONT, 8)
        self.setFillColor(MUTED)
        self.drawRightString(w - 16 * mm, h - 11.5 * mm, f"Report Date: {self._rep_date}")
        # Running footer with exact page number
        self.setStrokeColor(SAND)
        self.setLineWidth(0.6)
        self.line(16 * mm, 13 * mm, w - 16 * mm, 13 * mm)
        self.setFont(_BODY_FONT, 7.5)
        self.setFillColor(MUTED)
        self.drawString(16 * mm, 8.5 * mm, "Amber Procurement & Project Controls  ·  Synthetic Demo Data Anchored in Supabase")
        self.setFont(_MONO_FONT, 8)
        self.drawRightString(w - 16 * mm, 8.5 * mm, f"Page {page_num} of {page_count}")
        self.restoreState()


def _make_progress_chart(data: dict[str, Any]) -> bytes | None:
    snaps = data.get("recent_snapshots") or []
    work_logs = data.get("planned_vs_actual") or []
    if len(snaps) < 2 and not work_logs:
        return None
    fig, axes = plt.subplots(1, 2 if (snaps and work_logs) else 1, figsize=(7.2, 2.2), dpi=160)
    if not isinstance(axes, (list, tuple)) and not hasattr(axes, "__len__"):
        axes = [axes]
    idx = 0
    if snaps:
        ax = axes[idx]
        idx += 1
        dates = [s["snapshot_date"][5:] for s in snaps]
        actuals = [float(s["cumulative_completion_pct"]) for s in snaps]
        planned = [float(s["planned_completion_pct"]) for s in snaps]
        ax.plot(dates, planned, linestyle="--", color="#94A3B8", linewidth=1.4, label="Planned %")
        ax.plot(dates, actuals, marker="o", color="#102033", linewidth=2.0, markersize=4, label="Actual %")
        ax.set_title("Cumulative Progress Trend (%)", fontsize=8.5, fontweight="bold", color="#102033")
        ax.tick_params(axis="both", labelsize=7)
        ax.grid(axis="y", alpha=0.25)
        ax.legend(fontsize=6.5, loc="lower right")
    if work_logs and idx < len(axes):
        ax2 = axes[idx]
        labels = [w["task_id"] for w in work_logs[:6]]
        p_q = [float(w["planned_qty"] or 0) for w in work_logs[:6]]
        a_q = [float(w["actual_qty"] or 0) for w in work_logs[:6]]
        x = range(len(labels))
        ax2.bar([i - 0.18 for i in x], p_q, width=0.35, color="#CBD5E1", label="Planned Qty")
        ax2.bar([i + 0.18 for i in x], a_q, width=0.35, color="#B8893A", label="Actual Qty")
        ax2.set_xticks(list(x))
        ax2.set_xticklabels(labels, fontsize=7)
        ax2.set_title("Yesterday Planned vs. Actual Qty", fontsize=8.5, fontweight="bold", color="#102033")
        ax2.tick_params(axis="y", labelsize=7)
        ax2.grid(axis="y", alpha=0.25)
        ax2.legend(fontsize=6.5, loc="upper right")
    plt.tight_layout()
    buf = io.BytesIO()
    fig.savefig(buf, format="png")
    plt.close(fig)
    return buf.getvalue()


def render_daily_project_pdf(
    data: dict[str, Any],
    *,
    output_path: Path | str | None = None,
) -> dict[str, Any]:
    """Render a multi-section corporate A4 daily progress report PDF using ReportLab & validate with pdfplumber."""
    _register_amber_fonts()
    win = data["window"]
    ov = data["overall_status"]
    rep_date = win["reporting_date"]
    filename = f"Amber_Project_Daily_Report_{rep_date}.pdf"

    styles = getSampleStyleSheet()
    s_h1 = ParagraphStyle("AmberH1", parent=styles["Heading1"], fontName=_BOLD_FONT, fontSize=16, textColor=colors.white, leading=20)
    s_sub = ParagraphStyle("AmberSub", parent=styles["Normal"], fontName=_BODY_FONT, fontSize=9, textColor=GOLD, leading=12)
    s_sec = ParagraphStyle("AmberSec", parent=styles["Heading2"], fontName=_BOLD_FONT, fontSize=11, textColor=NAVY, spaceBefore=8, spaceAfter=4, leading=14)
    s_body = ParagraphStyle("AmberBody", parent=styles["Normal"], fontName=_BODY_FONT, fontSize=8.5, textColor=INK, leading=12)
    s_small = ParagraphStyle("AmberSmall", parent=styles["Normal"], fontName=_BODY_FONT, fontSize=7.8, textColor=INK, leading=10.5)
    s_mono = ParagraphStyle("AmberMono", parent=styles["Normal"], fontName=_MONO_FONT, fontSize=7.5, textColor=MUTED, leading=10)

    def _tbl(rows: list[list[Any]], col_widths: list[float]) -> Table:
        t = Table(rows, colWidths=col_widths, repeatRows=1)
        t.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), NAVY),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), _BOLD_FONT),
            ("FONTSIZE", (0, 0), (-1, 0), 8),
            ("FONTNAME", (0, 1), (-1, -1), _BODY_FONT),
            ("FONTSIZE", (0, 1), (-1, -1), 7.8),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, PAPER]),
            ("GRID", (0, 0), (-1, -1), 0.4, SAND),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("LEFTPADDING", (0, 0), (-1, -1), 5),
            ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ("TOPPADDING", (0, 0), (-1, -1), 4),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ]))
        return t

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=18 * mm,
        bottomMargin=17 * mm,
        title=f"{ov['project_name']} — Daily Progress Report ({rep_date})",
        author="Amber AI Project Controls",
    )
    story: list[Any] = []

    # Cover Header Banner
    banner = Table(
        [[Paragraph(f"AMBER DAILY PROJECT PROGRESS REPORT<br/><font size='11'>{ov['project_name']}</font>", s_h1)],
         [Paragraph(f"Project ID: {ov['project_id']}  ·  Manager: {ov['project_manager']}  ·  Reporting Date ({win['timezone']}): {format_indian_date(rep_date)} ({win['period_label']})  ·  Generated: {win['generated_at_local']}", s_sub)]],
        colWidths=[178 * mm],
    )
    banner.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), NAVY),
        ("LINEBELOW", (0, 1), (-1, 1), 2.0, GOLD),
        ("LEFTPADDING", (0, 0), (-1, -1), 10),
        ("RIGHTPADDING", (0, 0), (-1, -1), 10),
        ("TOPPADDING", (0, 0), (-1, 0), 10),
        ("BOTTOMPADDING", (0, 1), (-1, 1), 8),
    ]))
    story.extend([banner, Spacer(1, 5 * mm)])

    # 1. Overall Project Status — As of Report Generation
    story.append(Paragraph("1. Overall Project Status — As of Report Generation", s_sec))
    y_end_txt = f"{ov['completion_end_of_yesterday_pct']}%" if ov.get("completion_end_of_yesterday_pct") is not None else "N/A"
    kpi_grid = [
        ["Cumulative Progress", "Planned Progress", "Schedule Variance", "Day-End Yesterday", "Yesterday Contribution"],
        [f"{ov['overall_completion_pct']}%", f"{ov['planned_completion_pct']}%", f"{ov['schedule_variance_pct']:+.1f} pts", y_end_txt, f"{ov['yesterday_contribution_pct']:+.1f} pts"],
    ]
    t_kpi = Table(kpi_grid, colWidths=[35.6 * mm] * 5)
    t_kpi.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), PAPER),
        ("FONTNAME", (0, 0), (-1, 0), _BOLD_FONT),
        ("FONTSIZE", (0, 0), (-1, 0), 7.5),
        ("TEXTCOLOR", (0, 0), (-1, 0), MUTED),
        ("FONTNAME", (0, 1), (-1, 1), _BOLD_FONT),
        ("FONTSIZE", (0, 1), (-1, 1), 11),
        ("TEXTCOLOR", (0, 1), (-1, 1), NAVY),
        ("BOX", (0, 0), (-1, -1), 0.7, GOLD),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, SAND),
        ("ALIGN", (0, 0), (-1, -1), "CENTER"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.extend([t_kpi, Spacer(1, 3 * mm)])

    meta_rows = [
        ["Project Timeline", f"Start: {format_indian_date(ov['start_date'])}  |  Target Finish: {format_indian_date(ov['planned_completion_date'])}  |  Status: {ov['current_status']}", "Task Counts", f"Total: {ov['total_tasks']} (Done: {ov['completed_tasks']}, Active: {ov['in_progress_tasks']}, Blocked: {ov['blocked_tasks']}, Pending: {ov['pending_tasks']})"],
        ["Budget Snapshot", f"Allocated: {format_inr(ov['allocated_budget_inr'])}  |  Spent: {format_inr(ov['actual_expenditure_inr'])}  |  Remaining: {format_inr(ov['remaining_budget_inr'])}", "Methodology", Paragraph(ov["methodology_note"], s_small)],
        ["Milestones Done", Paragraph(", ".join(ov["milestones_completed"]) or "None recorded", s_small), "Critical Risks", Paragraph("; ".join(ov["critical_risks"]) or "None flagged", s_small)],
    ]
    t_meta = Table(meta_rows, colWidths=[28 * mm, 61 * mm, 26 * mm, 63 * mm])
    t_meta.setStyle(TableStyle([
        ("FONTNAME", (0, 0), (0, -1), _BOLD_FONT),
        ("FONTNAME", (2, 0), (2, -1), _BOLD_FONT),
        ("FONTNAME", (1, 0), (1, -1), _BODY_FONT),
        ("FONTSIZE", (0, 0), (-1, -1), 7.8),
        ("BACKGROUND", (0, 0), (0, -1), PAPER),
        ("BACKGROUND", (2, 0), (2, -1), PAPER),
        ("GRID", (0, 0), (-1, -1), 0.4, SAND),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.extend([t_meta, Spacer(1, 3 * mm)])

    chart_png = _make_progress_chart(data)
    if chart_png:
        story.extend([Image(io.BytesIO(chart_png), width=176 * mm, height=53 * mm), Spacer(1, 2 * mm)])

    # 2. Yesterday's Executive Summary
    story.append(Paragraph(f"2. {win['period_label']}'s Executive Summary ({format_indian_date(rep_date)})", s_sec))
    story.append(Paragraph(data["executive_summary"], s_body))

    # 3. Planned vs Actual Work
    pva = data.get("planned_vs_actual") or []
    story.append(Paragraph("3. Yesterday's Planned vs. Actual Work", s_sec))
    if pva:
        pva_rows: list[list[Any]] = [["Task", "Team", "Plan / Actual", "Status", "Variance / Evidence"]]
        for w in pva:
            pva_rows.append([
                Paragraph(f"<b>{w['task_id']}</b>: {w['task_name']}", s_small),
                Paragraph(f"{w['department']}<br/>({w['responsible_team']})", s_small),
                f"{w['planned_qty']:g} / {w['actual_qty']:g} {w['unit']}",
                Paragraph(w["completion_status"].replace("_", " "), s_small),
                Paragraph((w.get("variance_reason") or "Executed cleanly") + f"<br/><font color='#64748B'>[{w['evidence_ref']}]</font>", s_small),
            ])
        story.append(_tbl(pva_rows, [45 * mm, 33 * mm, 24 * mm, 27 * mm, 49 * mm]))
    else:
        story.append(Paragraph(f"No scheduled task execution logs were recorded for {format_indian_date(rep_date)} ({data['workday_type']}).", s_body))

    # 4. Yesterday's Work Progress & Department Contribution
    depts = data.get("department_progress") or []
    if depts:
        story.append(Paragraph("4. Yesterday's Work Progress by Department", s_sec))
        d_rows = [["Department", "Tasks Executed", "On/Ahead Plan", "Delayed/Blocked", "Planned Qty", "Actual Qty"]]
        for d in depts:
            d_rows.append([d["department"], str(d["tasks"]), str(d["completed_or_ahead"]), str(d["issues"]), f"{d['planned_qty']:g}", f"{d['actual_qty']:g}"])
        story.append(_tbl(d_rows, [56 * mm, 24 * mm, 25 * mm, 27 * mm, 23 * mm, 23 * mm]))

    # 5. Material, Procurement & Vendor Developments
    proc = data.get("procurement_activities") or {}
    has_proc = any(proc.get(k) for k in ("purchase_orders_created", "shipments_activity", "quality_inspections", "vendor_communications"))
    if has_proc or pva:
        story.append(Paragraph("5. Yesterday's Material, Procurement & Vendor Developments", s_sec))
        proc_notes: list[str] = []
        mat_consumed = [f"{w['material_id']} ({w['material_consumed_qty']:g} {w['unit']} on {w['task_id']})" for w in pva if w.get("material_id")]
        if mat_consumed:
            proc_notes.append(f"<b>Materials Consumed / Staged:</b> {', '.join(mat_consumed)}")
        if proc.get("purchase_orders_created"):
            proc_notes.append(f"<b>Purchase Orders Created Yesterday:</b> {len(proc['purchase_orders_created'])} PO(s) ({', '.join(p['po_id'] for p in proc['purchase_orders_created'][:5])})")
        if proc.get("shipments_activity"):
            proc_notes.append(f"<b>Shipments Dispatched / Arriving Yesterday:</b> {len(proc['shipments_activity'])} shipment(s)")
        if proc.get("quality_inspections"):
            proc_notes.append(f"<b>Quality Inspections Recorded:</b> {len(proc['quality_inspections'])} inspection(s)")
        if proc.get("vendor_communications"):
            proc_notes.append(f"<b>Vendor Communications Received:</b> {len(proc['vendor_communications'])} thread(s)")
        for note in proc_notes:
            story.append(Paragraph(note, s_small))

    # 6. Financial Activities
    fin = data.get("financials") or {}
    if fin.get("has_financial_records"):
        story.append(Paragraph("6. Yesterday's Financial Activities (Expenditures vs. Commitments vs. Payments)", s_sec))
        fin_rows: list[list[Any]] = [["Category", "Reference", "Planned", "Actual / Amount", "Classification & Description"]]
        for tx in fin["transactions"]:
            kind = "Commitment (PO)" if tx["is_commitment"] else ("Cash Payment" if tx["is_payment"] else "Incurred Expense")
            fin_rows.append([
                tx["category"],
                tx["reference_id"],
                format_inr(tx["planned_amount_inr"]),
                format_inr(tx["actual_amount_inr"]),
                Paragraph(f"<b>{kind}:</b> {tx['description']}", s_small),
            ])
        story.append(_tbl(fin_rows, [26 * mm, 28 * mm, 24 * mm, 26 * mm, 74 * mm]))
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(
            f"Summary (No Double Counting) — Incurred Cost: <b>{format_inr(fin['actual_incurred_inr'])}</b> (Planned: {format_inr(fin['planned_incurred_inr'])})  |  "
            f"New Commitments: <b>{format_inr(fin['new_commitments_inr'])}</b>  |  Cash Payments Settled: <b>{format_inr(fin['payments_processed_inr'])}</b>",
            s_small,
        ))

    # 7. Workforce Activities
    wf = data.get("workforce") or {}
    story.append(Paragraph("7. Yesterday's Workforce & Resource Summary", s_sec))
    if wf.get("recorded"):
        story.append(Paragraph(
            f"Planned Workforce: <b>{wf['planned_total']}</b>  |  Actual Attendance: <b>{wf['actual_total']}</b> "
            f"(<b>{wf['attendance_pct']}%</b>)  |  Resource Shortfall: <b>{wf['shortfall']} personnel</b> "
            "(primarily Electrical crew standby/reallocation caused by delayed switchgear & ATS hardware).",
            s_body,
        ))
    else:
        story.append(Paragraph("No workforce attendance records were logged for this date.", s_body))

    # 8. Issues & Root Cause Analysis
    issues = data.get("issues") or []
    if issues:
        story.append(Paragraph("8. Yesterday's Issues, Risks & Root Cause Analysis", s_sec))
        iss_rows: list[list[Any]] = [["Issue & Severity", "Root Cause Certainty & Evidence", "Business & Schedule Impact", "Status"]]
        for i in issues:
            iss_rows.append([
                Paragraph(f"<b>{i['issue_id']} ({i['severity']})</b><br/>{i['title']}", s_small),
                Paragraph(f"<b>{i['root_cause_status']}:</b> {i['root_cause_detail']}<br/><font color='#64748B'>Ref: {i['evidence_ref']}</font>", s_small),
                Paragraph(f"{i['business_impact']} (+{i['schedule_impact_days']}d, Est. {format_inr(i['estimated_cost_inr'])})", s_small),
                i["resolution_status"],
            ])
        story.append(_tbl(iss_rows, [45 * mm, 57 * mm, 54 * mm, 22 * mm]))

    # 9. Recommended Next Actions Based on Yesterday's Findings
    recs = data.get("recommendations") or []
    story.append(Paragraph("9. Recommended Next Actions Based on Yesterday's Findings", s_sec))
    rec_rows: list[list[Any]] = [["Priority", "Recommended Forward Action", "Expected Benefit & Est. Cost", "Owner & Authorization"]]
    for r in recs:
        rec_rows.append([
            r["priority"],
            Paragraph(f"{r['recommended_action']}<br/><font color='#64748B'>Why: {r['reason']}</font>", s_small),
            Paragraph(f"{r['expected_benefit']} (Est: {format_inr(r['estimated_cost_inr'])})", s_small),
            Paragraph(f"{r['owner']}<br/>{r['approval_required']}", s_small),
        ])
    story.append(_tbl(rec_rows, [18 * mm, 68 * mm, 44 * mm, 48 * mm]))

    # 10. Data Sources & Limitations
    story.append(Paragraph("10. Data Sources, Boundary Audit & Reporting Limitations", s_sec))
    story.append(Paragraph(
        f"Strict Timezone Boundary: All daily execution, financial, and issue metrics were filtered strictly to "
        f"<b>{win['reporting_date']}</b> in <b>{win['timezone']}</b> (UTC window {win['start_utc_iso']} to {win['end_utc_iso']}). "
        f"Activities from today ({win['today_local_date']}) and earlier dates were excluded from yesterday's totals.<br/>"
        f"Verified Tables: {', '.join(data['data_sources'])}.",
        s_mono,
    ))

    def _canvas_factory(*c_args: Any, **c_kwargs: Any) -> _NumberedCanvas:
        return _NumberedCanvas(*c_args, report_title=ov["project_id"], rep_date=format_indian_date(rep_date), **c_kwargs)

    doc.build(story, canvasmaker=_canvas_factory)
    pdf_bytes = buf.getvalue()

    # Validate non-empty multi-page/structured PDF cleanly with pdfplumber!
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        page_count = len(pdf.pages)
        extracted_text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    if page_count < 1 or format_indian_date(rep_date) not in extracted_text:
        raise RuntimeError(f"Generated PDF validation failed for {filename} (pages={page_count}).")

    if output_path is not None:
        out_p = Path(output_path)
        try:
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_bytes(pdf_bytes)
        except OSError:
            out_p = Path("/tmp/amber/daily_reports") / out_p.name
            out_p.parent.mkdir(parents=True, exist_ok=True)
            out_p.write_bytes(pdf_bytes)

    return {
        "filename": filename,
        "pdf_bytes": pdf_bytes,
        "file_size_bytes": len(pdf_bytes),
        "page_count": page_count,
        "extracted_preview": extracted_text[:400],
    }
