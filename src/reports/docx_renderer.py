"""Editable Microsoft Word (.docx) Executive Report renderer using python-docx.

Generates an A4, publication-grade Word document directly from the EXACT same
ExecutiveReport JSON and server-side Matplotlib PNG charts as the PDF renderer —
guaranteeing 1:1 numerical consistency across JSON, PDF, and DOCX.

Design system:
  - A4 paper (210mm x 297mm), balanced 16mm margins
  - Navy (#12263F) headings with thin Soft Gold (#C9A24B) accent rules
  - DM Sans / Plus Jakarta Sans body & headings, IBM Plex Mono for codes
  - Real editable Word tables with navy headers, warm paper (#FBF8F2) alternating rows,
    and sand (#E4DAC8) gridlines
  - Running header (project name | report ID) and footer (Page X of Y native Word fields)
"""
from __future__ import annotations

import io
from typing import Sequence

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Mm, Pt, RGBColor

from src.reports.charts import decode_chart_data_uri
from src.schemas.executive_report import ExecutiveReport
from src.utils.formatting import format_indian_date, format_inr

NAVY_HEX = "12263F"
GOLD_HEX = "C9A24B"
PAPER_HEX = "FBF8F2"
BEIGE_HEX = "EFE7D8"
SAND_HEX = "E4DAC8"
ALERT_HEX = "FBECE9"
WARN_HEX = "FDF5E6"

NAVY_RGB = RGBColor(0x12, 0x26, 0x3F)
GOLD_INK_RGB = RGBColor(0x84, 0x63, 0x1B)
INK_RGB = RGBColor(0x1F, 0x2A, 0x37)
MUTED_RGB = RGBColor(0x5B, 0x66, 0x75)
RISK_RGB = RGBColor(0xB4, 0x40, 0x2F)
WHITE_RGB = RGBColor(0xFF, 0xFF, 0xFF)


def _confidence_word(score: float) -> str:
    if score >= 0.85:
        return "High confidence"
    if score >= 0.70:
        return "Medium confidence"
    return "Low confidence"


def _set_cell_shading(cell, fill_hex: str) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:fill="{fill_hex}"/>')
    tcPr.append(shd)


def _set_cell_margins(cell, top: int = 75, bottom: int = 75, left: int = 100, right: int = 100) -> None:
    tcPr = cell._tc.get_or_add_tcPr()
    tcMar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        el = OxmlElement(f"w:{side}")
        el.set(qn("w:w"), str(val))
        el.set(qn("w:type"), "dxa")
        tcMar.append(el)
    tcPr.append(tcMar)


def _set_table_borders(table, color_hex: str = SAND_HEX) -> None:
    tblPr = table._tbl.tblPr
    borders = parse_xml(
        f'<w:tblBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="6" w:space="0" w:color="{NAVY_HEX}"/>'
        f'<w:bottom w:val="single" w:sz="6" w:space="0" w:color="{NAVY_HEX}"/>'
        f'<w:left w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f'<w:right w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f'<w:insideH w:val="single" w:sz="4" w:space="0" w:color="{color_hex}"/>'
        f'<w:insideV w:val="single" w:sz="4" w:space="0" w:color="{BEIGE_HEX}"/>'
        f"</w:tblBorders>"
    )
    tblPr.append(borders)


def _add_paragraph_bottom_border(paragraph, color_hex: str = GOLD_HEX, size: int = 12) -> None:
    pPr = paragraph._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}>'
        f'<w:bottom w:val="single" w:sz="{size}" w:space="4" w:color="{color_hex}"/>'
        f"</w:pBdr>"
    )
    pPr.append(pBdr)


def _add_field(run, field_text: str) -> None:
    fldChar1 = parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="begin"/>')
    instrText = parse_xml(f'<w:instrText {nsdecls("w")} xml:space="preserve"> {field_text} </w:instrText>')
    fldChar2 = parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="separate"/>')
    fldChar3 = parse_xml(f'<w:fldChar {nsdecls("w")} w:fldCharType="end"/>')
    run._r.append(fldChar1)
    run._r.append(instrText)
    run._r.append(fldChar2)
    run._r.append(fldChar3)


def _add_section_heading(doc: Document, sec_num: str, title: str, page_break: bool = True) -> None:
    if page_break:
        doc.add_page_break()
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(4)
    p.paragraph_format.space_after = Pt(8)
    p.paragraph_format.keep_with_next = True
    r_num = p.add_run(f"SECTION {sec_num}  ·  ")
    r_num.font.name = "IBM Plex Mono"
    r_num.font.size = Pt(9.5)
    r_num.font.bold = True
    r_num.font.color.rgb = GOLD_INK_RGB
    r_title = p.add_run(title)
    r_title.font.name = "Plus Jakarta Sans"
    r_title.font.size = Pt(14)
    r_title.font.bold = True
    r_title.font.color.rgb = NAVY_RGB
    _add_paragraph_bottom_border(p, GOLD_HEX, size=12)


def _add_subheading(doc: Document, title: str) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    r = p.add_run(title)
    r.font.name = "Plus Jakarta Sans"
    r.font.size = Pt(10.5)
    r.font.bold = True
    r.font.color.rgb = NAVY_RGB


def _add_body(doc: Document, text: str, *, bold_prefix: str = "", italic: bool = False, color: RGBColor = INK_RGB) -> None:
    p = doc.add_paragraph()
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(5)
    p.paragraph_format.line_spacing = 1.25
    if bold_prefix:
        rp = p.add_run(bold_prefix)
        rp.font.name = "DM Sans"
        rp.font.size = Pt(9.2)
        rp.font.bold = True
        rp.font.color.rgb = NAVY_RGB
    r = p.add_run(text)
    r.font.name = "DM Sans"
    r.font.size = Pt(9.2)
    r.font.italic = italic
    r.font.color.rgb = color


def _add_bullets(doc: Document, items: Sequence[str]) -> None:
    for item in items:
        p = doc.add_paragraph(style="List Bullet")
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(3)
        p.paragraph_format.line_spacing = 1.2
        r = p.add_run(item)
        r.font.name = "DM Sans"
        r.font.size = Pt(9.0)
        r.font.color.rgb = INK_RGB


def _add_chart(doc: Document, chart_uri: str | None, caption: str, width_inches: float = 6.5) -> None:
    if not chart_uri:
        return
    png_bytes = decode_chart_data_uri(chart_uri)
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(4)
    p_img.paragraph_format.space_after = Pt(2)
    p_img.paragraph_format.keep_with_next = True
    p_img.add_run().add_picture(io.BytesIO(png_bytes), width=Inches(width_inches))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_cap.paragraph_format.space_before = Pt(0)
    p_cap.paragraph_format.space_after = Pt(8)
    rc = p_cap.add_run(caption)
    rc.font.name = "IBM Plex Mono"
    rc.font.size = Pt(7.5)
    rc.font.color.rgb = MUTED_RGB


def _add_styled_table(
    doc: Document,
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    *,
    right_align_cols: set[int] | None = None,
    highlight_rows: dict[int, str] | None = None,
    total_row_idx: int | None = None,
) -> None:
    right_cols = right_align_cols or set()
    hl = highlight_rows or {}

    table = doc.add_table(rows=1 + len(rows), cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = True
    _set_table_borders(table)

    # Repeat header row on page breaks
    hdr_row = table.rows[0]
    trPr = hdr_row._tr.get_or_add_trPr()
    trPr.append(parse_xml(f'<w:tblHeader {nsdecls("w")}/>'))
    trPr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))

    for j, h_text in enumerate(headers):
        cell = hdr_row.cells[j]
        _set_cell_shading(cell, NAVY_HEX)
        _set_cell_margins(cell, top=80, bottom=80, left=85, right=85)
        p = cell.paragraphs[0]
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        if j in right_cols:
            p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        r = p.add_run(h_text)
        r.font.name = "DM Sans"
        r.font.size = Pt(8.0)
        r.font.bold = True
        r.font.color.rgb = WHITE_RGB

    for i, row_vals in enumerate(rows):
        row = table.rows[i + 1]
        r_trPr = row._tr.get_or_add_trPr()
        r_trPr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))

        is_total = total_row_idx is not None and i == total_row_idx
        fill = BEIGE_HEX if is_total else hl.get(i, PAPER_HEX if i % 2 == 1 else "FFFFFF")

        for j, val in enumerate(row_vals):
            cell = row.cells[j]
            if fill != "FFFFFF":
                _set_cell_shading(cell, fill)
            _set_cell_margins(cell, top=60, bottom=60, left=85, right=85)
            p = cell.paragraphs[0]
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            p.paragraph_format.line_spacing = 1.15
            if j in right_cols:
                p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
            r = p.add_run(str(val))
            r.font.name = "IBM Plex Mono" if j in right_cols else "DM Sans"
            r.font.size = Pt(7.9)
            r.font.bold = is_total
            r.font.color.rgb = NAVY_RGB if is_total else INK_RGB

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(4)


def render_executive_docx(report: ExecutiveReport, charts: dict[str, str]) -> bytes:
    """Render ExecutiveReport JSON + embedded server-side charts into an editable A4 Word (.docx) file."""
    doc = Document()

    # Configure A4 Page Setup (210mm x 297mm)
    section = doc.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.top_margin = Mm(18)
    section.bottom_margin = Mm(18)
    section.left_margin = Mm(15)
    section.right_margin = Mm(15)

    # Normal style defaults
    normal_style = doc.styles["Normal"]
    normal_style.font.name = "DM Sans"
    normal_style.font.size = Pt(9.2)
    normal_style.font.color.rgb = INK_RGB

    # Running Header (Project Name | Report ID)
    hdr_p = section.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    rh1 = hdr_p.add_run(f"{report.meta.project_name}  |  {report.meta.report_id}  |  {report.meta.revision}")
    rh1.font.name = "IBM Plex Mono"
    rh1.font.size = Pt(7.5)
    rh1.font.color.rgb = MUTED_RGB
    _add_paragraph_bottom_border(hdr_p, NAVY_HEX, size=6)

    # Running Footer (Prepared by Amber Computer | Page X of Y)
    ftr_p = section.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    rf1 = ftr_p.add_run(
        f"Prepared by {report.meta.prepared_by} · As of {format_indian_date(report.meta.report_date)} "
        f"({report.meta.simulated_day_range}) · INR (excl. GST)     |     Page "
    )
    rf1.font.name = "IBM Plex Mono"
    rf1.font.size = Pt(7.5)
    rf1.font.color.rgb = MUTED_RGB
    _add_field(ftr_p.add_run(), "PAGE")
    rf2 = ftr_p.add_run(" of ")
    rf2.font.name = "IBM Plex Mono"
    rf2.font.size = Pt(7.5)
    rf2.font.color.rgb = MUTED_RGB
    _add_field(ftr_p.add_run(), "NUMPAGES")

    # =========================================================================
    # SECTION 01 — COVER & EXECUTIVE SUMMARY
    # =========================================================================
    p_eye = doc.add_paragraph()
    p_eye.paragraph_format.space_after = Pt(2)
    reye = p_eye.add_run(f"SECTION 01 · AMBER COMPUTER · PROJECT EXECUTIVE REPORT · {report.meta.report_id}")
    reye.font.name = "IBM Plex Mono"
    reye.font.size = Pt(8.0)
    reye.font.bold = True
    reye.font.color.rgb = GOLD_INK_RGB

    p_title = doc.add_paragraph()
    p_title.paragraph_format.space_after = Pt(4)
    rt = p_title.add_run(report.meta.project_name)
    rt.font.name = "Plus Jakarta Sans"
    rt.font.size = Pt(20)
    rt.font.bold = True
    rt.font.color.rgb = NAVY_RGB
    _add_paragraph_bottom_border(p_title, GOLD_HEX, size=14)

    _add_body(
        doc,
        f"Client: {report.meta.client_name}  ·  Report Date: {format_indian_date(report.meta.report_date)} "
        f"({report.meta.simulated_day_range})  ·  Currency: INR (excl. GST)  ·  Prepared by {report.meta.prepared_by}",
        color=MUTED_RGB,
    )

    # Verdict Summary Box
    fr = report.cover.forecast_finish_range
    verdict_plain = report.cover.verdict.title() if report.cover.verdict != "ON TRACK" else "On track"
    _add_styled_table(
        doc,
        ["Project Status", "Contract Finish", "Forecast Finish Range (Earliest / Likely / Latest)", "Confidence"],
        [
            [
                verdict_plain,
                format_indian_date(report.cover.contract_finish_date),
                f"{format_indian_date(fr.earliest)} / {format_indian_date(fr.likely)} / {format_indian_date(fr.latest)}",
                f"{_confidence_word(fr.confidence)} ({round(fr.confidence * 100)}%)",
            ]
        ],
        highlight_rows={0: ALERT_HEX if report.cover.verdict == "DELAYED" else WARN_HEX},
    )

    # 5 Key Figures
    _add_subheading(doc, "Five Key Project Figures")
    _add_styled_table(
        doc,
        ["Metric", "Value", "Context / Comparison", "Source Reference"],
        [
            [
                k.label,
                k.formatted,
                k.delta_text,
                f"{k.citations[0].document} ({k.citations[0].locator})" if k.citations else "Verified dataset",
            ]
            for k in report.cover.kpis
        ],
        right_align_cols={1},
    )

    _add_subheading(doc, "Executive Summary")
    _add_body(doc, report.cover.executive_summary_narrative)

    _add_subheading(doc, "Decisions Needed From You")
    _add_bullets(
        doc,
        [
            f"P{d.priority}: {d.title} — Owner: {d.owner} · Due {format_indian_date(d.deadline)} · {d.impact}"
            for d in report.cover.decisions_needed
        ],
    )

    if report.cover.toc:
        _add_subheading(doc, "Report Contents")
        _add_styled_table(
            doc,
            ["Section", "Title"],
            [[f"Section {e.section_num}", e.title] for e in report.cover.toc],
        )

    # =========================================================================
    # SECTION 02 — TODAY AND TO DATE
    # =========================================================================
    _add_section_heading(doc, "02", "Today and To Date")
    td = report.today_and_to_date
    _add_styled_table(
        doc,
        ["Floors Built", "Milestones Done", "Deliveries Received", "POs Issued", "Total Paid (excl. GST)", "Emails Sent / Replies"],
        [
            [
                f"{td.floors_built} of {td.floors_total} ({td.floors_in_progress} in progress)",
                f"{td.milestones_completed_count} of {td.milestones_total_count}",
                f"{td.deliveries_received_count} lines",
                f"{td.pos_issued_count} POs",
                format_inr(td.total_paid_inr),
                f"{td.emails_sent_count} sent / {td.vendor_replies_received_count} replies",
            ]
        ],
        right_align_cols={4},
    )
    _add_subheading(doc, f"What Was Done Today ({format_indian_date(td.report_date)}, Day {td.simulated_day})")
    _add_bullets(doc, td.done_today)
    _add_subheading(doc, "What Has Been Done Since the Beginning")
    _add_bullets(doc, td.done_since_beginning)

    # =========================================================================
    # SECTION 03 — COMPLETION & BUILDING PROGRESS
    # =========================================================================
    _add_section_heading(doc, "03", "Completion & Building Progress")
    wk = report.work_completed
    _add_body(
        doc,
        f"{wk.overall_actual_pct:.1f}% actual vs. {wk.overall_planned_pct:.1f}% planned "
        f"({wk.variance_pct:+.1f}% variance). Method: {wk.calculation_method}",
        bold_prefix="Overall Earned Progress: ",
    )
    _add_chart(doc, charts.get("completion_donut"), "FIG 3.1 — Overall completion donut chart.", width_inches=3.4)
    _add_chart(doc, charts.get("floors_diagram"), "FIG 3.2 — Building floors built vs. in progress vs. remaining.", width_inches=4.6)
    _add_chart(doc, charts.get("package_completion_bar"), "FIG 3.3 — Completion by package (planned vs. actual %).", width_inches=6.4)
    _add_chart(doc, charts.get("s_curve"), "FIG 3.4 — Planned vs. actual cumulative progress S-curve.", width_inches=6.4)

    _add_subheading(doc, "Building Floors Progress")
    _add_styled_table(
        doc,
        ["Floor", "Status", "% Complete", "Products", "Delays", "Remaining Work"],
        [
            [
                f"{fl.name} ({fl.floor_id})",
                fl.plain_status,
                f"{fl.pct_complete:.0f}%",
                str(fl.product_count),
                str(fl.delay_count),
                "; ".join(fl.work_remaining[:2]) if fl.work_remaining else "All floor work complete",
            ]
            for fl in wk.floors
        ],
        right_align_cols={2, 3, 4},
    )

    _add_subheading(doc, "Progress by Package")
    _add_styled_table(
        doc,
        ["Package", "Planned %", "Actual %", "Variance", "Tasks Done", "Status"],
        [
            [
                f"{p.package_name} ({p.package_id})",
                f"{p.planned_pct:.1f}%",
                f"{p.actual_pct:.1f}%",
                f"{p.variance_pct:+.1f}%",
                f"{p.activities_done}/{p.activities_total}",
                p.status.replace("_", " ").title(),
            ]
            for p in wk.packages
        ],
        right_align_cols={1, 2, 3, 4},
    )

    # =========================================================================
    # SECTION 04 — PRODUCTS & SUPPLY PIPELINE
    # =========================================================================
    _add_section_heading(doc, "04", "Products & Supply Pipeline")
    if report.materials_status.past_safe_order_alerts:
        for alert in report.materials_status.past_safe_order_alerts:
            _add_body(
                doc,
                f"{alert.item} ({alert.material_id}) from {alert.vendor_name} is {alert.days_past_safe_order} days past its "
                f"latest safe order date ({format_indian_date(alert.latest_safe_order_date)}). Cost: {format_inr(alert.cost_inr)} (excl. GST).",
                bold_prefix="ORDER OVERDUE: ",
                color=RISK_RGB,
            )

    _add_chart(
        doc,
        charts.get("products_stacked_bar"),
        "FIG 4.1 — Products used/installed vs. available on site vs. on the way vs. ordered vs. still to buy.",
        width_inches=6.6,
    )

    all_mats = (
        report.materials_status.yet_to_buy
        + report.materials_status.submittal_pending
        + report.materials_status.ordered
        + report.materials_status.in_transit
        + report.materials_status.delivered
    )
    _add_subheading(doc, "Complete Products Inventory & Latest Safe Order Dates")
    mat_hl = {
        idx: ALERT_HEX if m.status_flag == "PAST_ORDER_DEADLINE" else WARN_HEX
        for idx, m in enumerate(all_mats)
        if m.status_flag in ("PAST_ORDER_DEADLINE", "RISK")
    }
    _add_styled_table(
        doc,
        ["Product (Code)", "Vendor", "Used / Site / Transit / Ord / Buy", "Status", "Delivery Range", "Safe Order Date", "Cost (INR)"],
        [
            [
                f"{m.item} ({m.material_id})",
                m.vendor_name,
                f"{m.qty_installed} / {m.qty_on_site} / {m.qty_in_transit} / {m.qty_ordered} / {m.qty_to_buy} {m.unit}",
                m.plain_status or m.status.replace("_", " ").title(),
                format_indian_date(m.expected_delivery_range),
                format_indian_date(m.latest_safe_order_date) if m.latest_safe_order_date else "—",
                format_inr(m.cost_inr),
            ]
            for m in all_mats
        ],
        right_align_cols={6},
        highlight_rows=mat_hl,
    )

    # =========================================================================
    # SECTION 05 — BUDGET & COST EXPOSURE
    # =========================================================================
    _add_section_heading(doc, "05", "Budget & Cost Exposure")
    cb = report.cost_and_budget
    _add_styled_table(
        doc,
        ["Total Budget", "Committed (POs)", "Spent (Paid)", "Remaining", "Forecast Final (EAC)", "Variance"],
        [
            [
                format_inr(cb.total_budget_inr),
                format_inr(cb.committed_inr),
                format_inr(cb.spent_to_date_inr),
                format_inr(cb.remaining_budget_inr),
                format_inr(cb.forecast_at_completion_inr),
                f"{format_inr(cb.variance_inr, signed=True)} ({cb.variance_pct:+.2f}%)",
            ]
        ],
        right_align_cols={0, 1, 2, 3, 4, 5},
    )
    _add_body(
        doc,
        cb.cost_of_delay.display_text + (f" ({cb.cost_of_delay.basis})" if cb.cost_of_delay.available else f" — {cb.cost_of_delay.basis}"),
        bold_prefix="Estimated Cost of Delay Exposure: ",
    )
    _add_chart(doc, charts.get("budget_vs_actual"), "FIG 5.1 — Allocated budget vs. forecast vs. committed vs. paid spend (₹ Crore, excl. GST).", width_inches=6.5)

    pkg_rows = [
        [
            f"{p.package_name} ({p.package_id})",
            format_inr(p.budget_inr),
            format_inr(p.committed_inr),
            format_inr(p.spent_inr),
            format_inr(p.remaining_budget_inr),
            format_inr(p.forecast_inr),
            f"{format_inr(p.variance_inr, signed=True)} ({p.variance_pct:+.1f}%)",
        ]
        for p in cb.packages
    ]
    pkg_rows.append([
        "TOTAL PROJECT ALPHA (RECONCILED · EXCL. GST)",
        format_inr(cb.total_budget_inr),
        format_inr(cb.committed_inr),
        format_inr(cb.spent_to_date_inr),
        format_inr(cb.remaining_budget_inr),
        format_inr(cb.forecast_at_completion_inr),
        f"{format_inr(cb.variance_inr, signed=True)} ({cb.variance_pct:+.2f}%)",
    ])
    _add_styled_table(
        doc,
        ["Package", "Allocated", "Committed", "Spent (Paid)", "Remaining", "Forecast EAC", "Variance"],
        pkg_rows,
        right_align_cols={1, 2, 3, 4, 5, 6},
        total_row_idx=len(pkg_rows) - 1,
    )

    # =========================================================================
    # SECTION 06 — DELAY ANALYSIS (BY VENDOR & CAUSE)
    # =========================================================================
    _add_section_heading(doc, "06", "Delay Analysis (By Vendor & Cause)")
    _add_body(doc, report.delay_analysis.delay_narrative)
    _add_chart(doc, charts.get("delay_by_vendor"), "FIG 6.1 — Delay attribution by vendor (days late & project finish impact).", width_inches=6.4)
    _add_chart(doc, charts.get("delay_by_cause"), "FIG 6.2 — Delay attribution by root cause (confirmed vs. suspected).", width_inches=6.4)
    _add_chart(doc, charts.get("gantt"), "FIG 6.3 — Critical-path & delayed schedule bars showing forecast ranges.", width_inches=6.5)

    _add_subheading(doc, f"Confirmed Delay Causes ({len(report.delay_analysis.known_causes)} Verified)")
    _add_styled_table(
        doc,
        ["Product (Code)", "Vendor Responsible", "Days Late", "Root Cause & Evidence", "Forecast Range", "Source"],
        [
            [
                f"{d.material_or_equipment} ({d.material_id or d.delay_id})",
                f"{d.vendor_name} ({d.vendor_id})" if d.vendor_id else d.vendor_name,
                f"+{d.days_late} days",
                f"{d.root_cause_category}: {d.root_cause_detail}",
                f"{format_indian_date(d.forecast_range.earliest)} – {format_indian_date(d.forecast_range.latest)} (likely {format_indian_date(d.forecast_range.likely)})",
                f"{d.citations[0].document} ({d.citations[0].locator})" if d.citations else "Verified",
            ]
            for d in report.delay_analysis.known_causes
        ],
        right_align_cols={2},
    )

    _add_subheading(doc, f"Suspected Delay Causes — Needs Human Review ({len(report.delay_analysis.suspected_causes)} Unconfirmed)")
    _add_styled_table(
        doc,
        ["Product (Code)", "Vendor", "Est. Days Late", "Suspected Cause (Unconfirmed)", "Confidence", "Source"],
        [
            [
                f"{d.material_or_equipment} ({d.material_id or d.delay_id})",
                f"{d.vendor_name} ({d.vendor_id})" if d.vendor_id else d.vendor_name,
                f"+{d.days_late} days",
                f"NEEDS HUMAN REVIEW — {d.root_cause_category}: {d.root_cause_detail}",
                f"{_confidence_word(d.confidence)} ({round(d.confidence * 100)}%)",
                f"{d.citations[0].document} ({d.citations[0].locator})" if d.citations else "Unverified",
            ]
            for d in report.delay_analysis.suspected_causes
        ],
        right_align_cols={2},
        highlight_rows={i: WARN_HEX for i in range(len(report.delay_analysis.suspected_causes))},
    )

    # =========================================================================
    # SECTION 07 — VENDORS & PAST PURCHASE HISTORY
    # =========================================================================
    _add_section_heading(doc, "07", "Vendors & Past Purchase History")
    _add_chart(doc, charts.get("vendor_spend"), "FIG 7.1 — Committed PO spend share and reliability standing by vendor (INR).", width_inches=6.4)
    _add_styled_table(
        doc,
        ["Vendor (Code)", "Items Supplied", "Order Value", "Paid", "Outstanding", "On-Time Rate", "Past Purchase History"],
        [
            [
                f"{v.vendor_name} ({v.vendor_id})",
                "; ".join(v.items_supplied),
                format_inr(v.total_po_value_inr),
                format_inr(v.paid_inr),
                format_inr(v.outstanding_inr),
                v.on_time_display,
                v.prior_history_note,
            ]
            for v in report.vendors.directory
        ],
        right_align_cols={2, 3, 4, 5},
    )

    # =========================================================================
    # SECTION 08 — NEXT FOLLOW-UPS & APPROVALS
    # =========================================================================
    _add_section_heading(doc, "08", "Next Follow-Ups & Approvals")
    _add_styled_table(
        doc,
        ["Pri", "Action", "Owner", "Deadline", "Days Recovered", "Cost Impact", "Approval Status"],
        [
            [
                f"P{a.priority}",
                a.title,
                a.owner,
                format_indian_date(a.deadline),
                f"+{a.expected_days_recovered}d",
                a.cost_impact_display,
                "Needs your approval" if a.approval_status == "PENDING" else a.approval_status.replace("_", " ").title(),
            ]
            for a in report.actions_and_approvals.recommended_actions
        ],
        right_align_cols={4},
    )
    if report.actions_and_approvals.waiting_vendor_replies:
        _add_subheading(doc, "Waiting for Vendor Reply")
        _add_styled_table(
            doc,
            ["Product Code", "Vendor", "Status", "Sent On"],
            [
                [w["material_id"], w["vendor_name"], w["status"], w["sent_day"]]
                for w in report.actions_and_approvals.waiting_vendor_replies
            ],
        )

    # =========================================================================
    # SECTION 09 — TOTAL PROJECT ANALYSIS
    # =========================================================================
    _add_section_heading(doc, "09", "Total Project Analysis")
    ff = report.finish_forecast
    _add_body(
        doc,
        f"{ff.direct_answer} — {ff.forecast_narrative}",
        bold_prefix="Will Project Alpha Finish on Time? ",
    )
    _add_subheading(doc, "What Has Gone Well")
    _add_bullets(doc, ff.what_went_well)
    _add_subheading(doc, "Main Project Risks")
    _add_bullets(doc, ff.main_risks)
    _add_subheading(doc, "Scenarios — Without vs. With Recommended Actions")
    _add_styled_table(
        doc,
        ["Scenario", "Actions & Assumptions", "Finish Range (Earliest / Likely / Latest)", "Days Saved", "Added Cost (INR)", "Confidence"],
        [
            [
                sc.name,
                sc.description,
                f"{format_indian_date(sc.finish_range.earliest)} / {format_indian_date(sc.finish_range.likely)} / {format_indian_date(sc.finish_range.latest)}",
                f"+{sc.recovered_days}d" if sc.recovered_days > 0 else "0d",
                format_inr(sc.incremental_cost_inr),
                f"{_confidence_word(sc.finish_range.confidence)} ({round(sc.finish_range.confidence * 100)}%)",
            ]
            for sc in ff.scenarios
        ],
        right_align_cols={3, 4},
        highlight_rows={1: WARN_HEX},
    )
    _add_subheading(doc, f"Conditions Required to Finish on Time ({format_indian_date(ff.contract_finish_date)})")
    _add_bullets(doc, ff.conditions_for_on_time)

    # =========================================================================
    # SECTION 10 — SOURCES, ASSUMPTIONS & LIMITATIONS
    # =========================================================================
    _add_section_heading(doc, "10", "Sources, Assumptions & Limitations")
    at = report.agent_trail
    _add_body(
        doc,
        f"{_confidence_word(at.overall_confidence.score)} ({round(at.overall_confidence.score * 100)}%) — {at.overall_confidence.rationale}",
        bold_prefix="Overall Report Confidence: ",
    )
    _add_subheading(doc, "Data Gaps & Limitations")
    _add_bullets(doc, at.limitations)
    _add_subheading(doc, "Assumptions")
    _add_bullets(doc, at.assumptions)
    _add_subheading(doc, f"Verified Sources Appendix ({len(at.sources_appendix)} Citations)")
    _add_styled_table(
        doc,
        ["#", "Source Document", "Locator", "Verified Excerpt"],
        [
            [f"[{idx}]", c.document, c.locator, c.excerpt]
            for idx, c in enumerate(at.sources_appendix, start=1)
        ],
    )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
