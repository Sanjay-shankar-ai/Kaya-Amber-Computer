"""Dedicated A4 PDF & Word DOCX renderer for Vendor Bid Comparison & Cost Leveling Reports (INR)."""
from __future__ import annotations

import io
from functools import lru_cache
from pathlib import Path

import docx
from docx.shared import Pt, RGBColor
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

from src.schemas.chat import BidLevelingComparisonPayload
from src.utils.formatting import format_indian_date, format_inr

FONTS_DIR = Path(__file__).parent / "fonts"

NAVY = colors.HexColor("#12263F")
GOLD = colors.HexColor("#C59A38")
PAPER = colors.HexColor("#FAF7F0")
BEIGE = colors.HexColor("#F2ECE0")
SAND = colors.HexColor("#E4DAC8")
INK = colors.HexColor("#1F2937")
MUTED = colors.HexColor("#5B6675")
GREEN_BG = colors.HexColor("#E9F5EE")
GREEN_TXT = colors.HexColor("#166534")
RED_BG = colors.HexColor("#FCEEEE")
RED_TXT = colors.HexColor("#991B1B")


@lru_cache(maxsize=1)
def _ensure_bid_pdf_fonts() -> tuple[str, str, str]:
    """Register local TrueType fonts with native ₹ (U+20B9) support once per process."""
    head, body, mono = "Helvetica-Bold", "Helvetica", "Courier"
    candidates = [
        ("PlusJakartaBold", "plus_jakarta_sans_700.ttf"),
        ("DMSansReg", "dm_sans_400.ttf"),
        ("DMSansBold", "dm_sans_600.ttf"),
        ("IBMPlexReg", "ibm_plex_mono_400.ttf"),
    ]
    registered: set[str] = set(pdfmetrics.getRegisteredFontNames())
    for name, fname in candidates:
        fp = FONTS_DIR / fname
        if name not in registered and fp.exists():
            pdfmetrics.registerFont(TTFont(name, str(fp)))
            registered.add(name)
    if "PlusJakartaBold" in registered:
        head = "PlusJakartaBold"
    if "DMSansReg" in registered:
        body = "DMSansReg"
    elif "DMSansBold" in registered:
        body = "DMSansBold"
    if "IBMPlexReg" in registered:
        mono = "IBMPlexReg"
    return head, body, mono


def _esc(raw: object) -> str:
    return (
        str(raw or "")
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def render_bid_comparison_pdf(
    comp: BidLevelingComparisonPayload,
    *,
    project_name: str,
    report_id: str,
    as_of_date: str,
) -> bytes:
    """Render an A4 executive Vendor Bid Comparison & Cost Leveling PDF with INR & per-number citations."""
    f_head, f_body, f_mono = _ensure_bid_pdf_fonts()
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=13 * mm,
        rightMargin=13 * mm,
        topMargin=14 * mm,
        bottomMargin=14 * mm,
        title=f"{project_name} — Vendor Bid Comparison ({comp.package_id})",
        author="Amber Computer",
    )

    s_kicker = ParagraphStyle("kicker", fontName=f_mono, fontSize=7.5, textColor=GOLD, leading=10)
    s_title = ParagraphStyle("title", fontName=f_head, fontSize=16, textColor=colors.white, leading=20)
    s_sub = ParagraphStyle("sub", fontName=f_body, fontSize=9, textColor=BEIGE, leading=13)
    s_h2 = ParagraphStyle("h2", fontName=f_head, fontSize=11, textColor=NAVY, leading=15, spaceBefore=10, spaceAfter=4)
    s_body = ParagraphStyle("body", fontName=f_body, fontSize=8.5, textColor=INK, leading=12)
    s_small = ParagraphStyle("small", fontName=f_body, fontSize=7.5, textColor=MUTED, leading=10.5)
    s_th = ParagraphStyle("th", fontName=f_head, fontSize=7.5, textColor=colors.white, leading=10)
    s_td = ParagraphStyle("td", fontName=f_body, fontSize=7.5, textColor=INK, leading=10)
    s_td_bold = ParagraphStyle("td_b", fontName=f_head, fontSize=7.5, textColor=NAVY, leading=10)

    story: list[object] = []

    # 1. Cover Header Banner
    banner = Table(
        [
            [
                Paragraph(
                    f"AMBER COMPUTER · {_esc(project_name).upper()} · {_esc(report_id)} · AS OF {_esc(format_indian_date(as_of_date))}",
                    s_kicker,
                )
            ],
            [Paragraph(f"Vendor Bid Comparison &amp; Cost Leveling ({_esc(comp.package_id)})", s_title)],
            [
                Paragraph(
                    f"Currency: INR (excl. GST) · Approved Budget Cap: {format_inr(comp.budget_limit_inr)} · "
                    f"Target Delivery: {format_indian_date(comp.target_date)} · {comp.bid_count} Bids Normalized",
                    s_sub,
                )
            ],
        ],
        colWidths=[184 * mm],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), NAVY),
                ("LEFTPADDING", (0, 0), (-1, -1), 10),
                ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                ("TOPPADDING", (0, 0), (0, 0), 8),
                ("BOTTOMPADDING", (0, -1), (0, -1), 9),
                ("LINEBELOW", (0, -1), (-1, -1), 2.5, GOLD),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 7))

    # 2. KPI Summary Cards
    winner_row = next((b for b in comp.bids if b.vendor_id == comp.recommended_vendor_id), None)
    win_price = format_inr(winner_row.leveled_price_inr) if winner_row and winner_row.leveled_price_inr else "Needs Review"
    max_leveled = max((b.leveled_price_inr or 0) for b in comp.bids) if comp.bids else 0
    savings = (
        max(0, max_leveled - winner_row.leveled_price_inr)
        if winner_row and winner_row.leveled_price_inr
        else 0
    )

    kpi_table = Table(
        [
            [
                Paragraph(f"<font size=7 color='#5B6675'>BIDS COMPARED</font><br/><b>{comp.bid_count} Bids</b>", s_td_bold),
                Paragraph(f"<font size=7 color='#5B6675'>APPROVED CAP (EXCL. GST)</font><br/><b>{format_inr(comp.budget_limit_inr)}</b>", s_td_bold),
                Paragraph(f"<font size=7 color='#5B6675'>RECOMMENDED VENDOR</font><br/><b>{_esc(comp.recommended_vendor_name or 'Human escalation')}</b>", s_td_bold),
                Paragraph(f"<font size=7 color='#5B6675'>LOWEST LEVELED TOTAL</font><br/><b>{win_price}</b>", s_td_bold),
            ]
        ],
        colWidths=[40 * mm, 46 * mm, 52 * mm, 46 * mm],
    )
    kpi_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), PAPER),
                ("BOX", (0, 0), (-1, -1), 0.75, SAND),
                ("INNERGRID", (0, 0), (-1, -1), 0.5, SAND),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 7),
                ("RIGHTPADDING", (0, 0), (-1, -1), 7),
            ]
        )
    )
    story.append(kpi_table)
    story.append(Spacer(1, 7))

    # Executive Recommendation Note
    if comp.rationale:
        rec_box = Paragraph(
            f"<b>Recommendation Summary:</b> {_esc(comp.rationale)}"
            + (f" <b>Savings vs highest leveled bid:</b> {format_inr(savings)}." if savings > 0 else ""),
            s_body,
        )
        story.append(rec_box)
        story.append(Spacer(1, 6))

    # 3. Ranked Leveled Bid Comparison Matrix
    story.append(Paragraph("01 · Ranked Commercial &amp; Scope Comparison Matrix (INR, excl. GST)", s_h2))
    matrix_rows: list[list[object]] = [
        [
            Paragraph("Rank / Bid", s_th),
            Paragraph("Vendor", s_th),
            Paragraph("Base Bid", s_th),
            Paragraph("Exclusions Add", s_th),
            Paragraph("Leveled Total", s_th),
            Paragraph("vs Cap", s_th),
            Paragraph("Delivery", s_th),
            Paragraph("Status", s_th),
        ]
    ]
    row_styles = [
        ("BACKGROUND", (0, 0), (-1, 0), NAVY),
        ("BOX", (0, 0), (-1, -1), 0.75, SAND),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, SAND),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
    ]
    for idx, b in enumerate(comp.bids, start=1):
        delta_str = format_inr(b.budget_delta_inr, signed=True) if b.budget_delta_inr is not None else "N/A"
        del_str = format_indian_date(b.quoted_delivery_date) if b.quoted_delivery_date else "Missing"
        excl_str = f"+{format_inr(b.total_exclusions_inr if hasattr(b, 'total_exclusions_inr') else b.exclusions_add_inr)}"
        excl_val = getattr(b, "exclusions_add_inr", 0)
        excl_str = f"+{format_inr(excl_val)}" if excl_val > 0 else "₹0"
        matrix_rows.append(
            [
                Paragraph(f"<b>#{b.rank}</b><br/>{_esc(b.bid_id)}", s_td),
                Paragraph(f"<b>{_esc(b.vendor_name)}</b><br/><font size=6.5 color='#5B6675'>{_esc(b.vendor_id)}</font>", s_td),
                Paragraph(format_inr(b.base_price_inr) if b.base_price_inr is not None else "N/A", s_td),
                Paragraph(excl_str, s_td),
                Paragraph(f"<b>{format_inr(b.leveled_price_inr) if b.leveled_price_inr is not None else 'N/A'}</b>", s_td_bold),
                Paragraph(delta_str, s_td),
                Paragraph(f"{del_str}<br/><font size=6.5 color='#5B6675'>{b.scope_completeness_pct:.0f}% scope</font>", s_td),
                Paragraph(_esc(b.status_label), s_td),
            ]
        )
        if b.vendor_id == comp.recommended_vendor_id and not b.spec_flags and not b.missing_fields:
            row_styles.append(("BACKGROUND", (0, idx), (-1, idx), GREEN_BG))
        elif b.spec_flags:
            row_styles.append(("BACKGROUND", (0, idx), (-1, idx), RED_BG))
        elif idx % 2 == 0:
            row_styles.append(("BACKGROUND", (0, idx), (-1, idx), PAPER))

    tbl = Table(
        matrix_rows,
        colWidths=[18 * mm, 34 * mm, 22 * mm, 21 * mm, 24 * mm, 21 * mm, 20 * mm, 24 * mm],
        repeatRows=1,
    )
    tbl.setStyle(TableStyle(row_styles))
    story.append(tbl)
    story.append(Spacer(1, 8))

    # 4. Mandatory Common Scope Baseline
    if comp.common_scope_items:
        story.append(Paragraph("02 · Mandatory Common Scope Baseline", s_h2))
        for item in comp.common_scope_items:
            story.append(Paragraph(f"• {_esc(item)}", s_body))
        story.append(Spacer(1, 6))

    # 5. Itemized Exclusions, Spec Deviations & Per-Number Source Citations
    story.append(Paragraph("03 · Itemized Exclusions, Spec Deviations &amp; Source Citations", s_h2))
    for b in comp.bids:
        story.append(
            Paragraph(
                f"<b>#{b.rank} · {_esc(b.bid_id)} — {_esc(b.vendor_name)}</b> "
                f"(Base: {format_inr(b.base_price_inr) if b.base_price_inr is not None else 'N/A'} | "
                f"Exclusions: +{format_inr(b.exclusions_add_inr)} | "
                f"Leveled: {format_inr(b.leveled_price_inr) if b.leveled_price_inr is not None else 'N/A'})",
                s_td_bold,
            )
        )
        for flg in b.spec_flags:
            story.append(Paragraph(f"&nbsp;&nbsp;• <font color='#991B1B'><b>Spec Deviation:</b> {_esc(flg)}</font>", s_small))
        for mf in b.missing_fields:
            story.append(Paragraph(f"&nbsp;&nbsp;• <font color='#84631B'><b>Missing Field:</b> {_esc(mf)}</font>", s_small))
        for ex in b.exclusions:
            add_s = f"+{format_inr(ex.estimated_add_cost_inr)}" if ex.estimated_add_cost_inr is not None else "Unpriced"
            cit_s = f"[{_esc(ex.citation.document)} { _esc(ex.citation.locator) }]"
            allow_s = f" + Allowance [{_esc(ex.allowance_citation.document)} {_esc(ex.allowance_citation.locator)}]" if ex.allowance_citation else ""
            story.append(Paragraph(f"&nbsp;&nbsp;• <b>{_esc(add_s)}</b>: {_esc(ex.item)} <font color='#5B6675'>{cit_s}{allow_s}</font>", s_small))
        for cn in b.cited_numbers:
            c_refs = ", ".join(f"{c.document} ({c.locator})" for c in cn.citations[:3])
            f_txt = f" — {_esc(cn.formula)}" if cn.formula else ""
            story.append(Paragraph(f"&nbsp;&nbsp;• {_esc(cn.label)}: <b>{_esc(cn.value_display)}</b>{f_txt} <font color='#5B6675'>[{_esc(c_refs)}]</font>", s_small))
        story.append(Spacer(1, 4))

    doc.build(story)
    return buf.getvalue()


def render_bid_comparison_docx(
    comp: BidLevelingComparisonPayload,
    *,
    project_name: str,
    report_id: str,
    as_of_date: str,
) -> bytes:
    """Render an editable Word (.docx) Vendor Bid Comparison & Cost Leveling Report."""
    d = docx.Document()
    title = d.add_heading(f"Vendor Bid Comparison & Cost Leveling — {comp.package_id}", level=0)
    for run in title.runs:
        run.font.color.rgb = RGBColor(0x12, 0x26, 0x3F)

    meta_p = d.add_paragraph()
    meta_p.add_run(
        f"{project_name} | Report {report_id} | As of {format_indian_date(as_of_date)} | "
        f"Currency: INR (excl. GST) | Cap: {format_inr(comp.budget_limit_inr)} | Target: {format_indian_date(comp.target_date)}"
    ).font.size = Pt(9.5)

    if comp.rationale:
        p_rec = d.add_paragraph()
        r_lbl = p_rec.add_run("Recommendation: ")
        r_lbl.bold = True
        p_rec.add_run(comp.rationale)

    d.add_heading("Ranked Leveled Bid Matrix", level=1)
    tbl = d.add_table(rows=1, cols=8)
    tbl.style = "Table Grid"
    headers = ["Rank", "Bid", "Vendor", "Base Bid", "Excl. Add", "Leveled Total", "vs Cap", "Status"]
    for i, h in enumerate(headers):
        tbl.rows[0].cells[i].text = h

    for b in comp.bids:
        row = tbl.add_row().cells
        row[0].text = f"#{b.rank}"
        row[1].text = b.bid_id
        row[2].text = b.vendor_name
        row[3].text = format_inr(b.base_price_inr) if b.base_price_inr is not None else "N/A"
        row[4].text = f"+{format_inr(b.exclusions_add_inr)}" if b.exclusions_add_inr > 0 else "₹0"
        row[5].text = format_inr(b.leveled_price_inr) if b.leveled_price_inr is not None else "N/A"
        row[6].text = format_inr(b.budget_delta_inr, signed=True) if b.budget_delta_inr is not None else "N/A"
        row[7].text = b.status_label

    d.add_heading("Exclusions, Deviations & Per-Number Citations", level=1)
    for b in comp.bids:
        p_b = d.add_paragraph()
        rb = p_b.add_run(f"#{b.rank} {b.bid_id} — {b.vendor_name}")
        rb.bold = True
        for flg in b.spec_flags:
            d.add_paragraph(f"Spec Deviation: {flg}", style="List Bullet")
        for mf in b.missing_fields:
            d.add_paragraph(f"Missing Field: {mf}", style="List Bullet")
        for ex in b.exclusions:
            add_s = f"+{format_inr(ex.estimated_add_cost_inr)}" if ex.estimated_add_cost_inr is not None else "Unpriced"
            d.add_paragraph(
                f"{add_s}: {ex.item} [{ex.citation.document} {ex.citation.locator}]",
                style="List Bullet",
            )
        for cn in b.cited_numbers:
            c_refs = ", ".join(f"{c.document} ({c.locator})" for c in cn.citations[:3])
            d.add_paragraph(
                f"{cn.label}: {cn.value_display}" + (f" ({cn.formula})" if cn.formula else "") + f" [{c_refs}]",
                style="List Bullet",
            )

    out = io.BytesIO()
    d.save(out)
    return out.getvalue()
