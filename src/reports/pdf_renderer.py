"""2-Pass HTML -> PDF renderer using Jinja2 + Chromium headless (Playwright) or WeasyPrint fallback.

Embeds verified Plus Jakarta Sans (600-800), DM Sans (400-600), and IBM Plex Mono (400-600)
TTF fonts (all verified for native U+20B9 ₹ glyph support) directly into the PDF.
"""
from __future__ import annotations

import base64
import concurrent.futures
import io
import os
import re
import shutil
from functools import lru_cache
from pathlib import Path
from typing import Optional

import pdfplumber
from jinja2 import Environment, FileSystemLoader, select_autoescape

from src.schemas.executive_report import ExecutiveReport, TocEntry
from src.utils.formatting import format_indian_date, format_inr, format_inr_compact

TEMPLATE_DIR = Path(__file__).parent / "templates"
FONTS_DIR = Path(__file__).parent / "fonts"

SECTION_CATALOG = [
    ("01", "Cover & Executive Summary"),
    ("02", "Today and To Date"),
    ("03", "Completion & Building Progress"),
    ("04", "Products & Supply Pipeline"),
    ("05", "Budget & Cost Exposure"),
    ("06", "Delay Analysis (By Vendor & Cause)"),
    ("07", "Vendors & Past Purchase History"),
    ("08", "Next Follow-Ups & Approvals"),
    ("09", "Total Project Analysis"),
    ("10", "Sources, Assumptions & Limitations"),
]

_EMBED_FONT_SPECS = [
    ("Plus Jakarta Sans", 600, "plus_jakarta_sans_600.ttf"),
    ("Plus Jakarta Sans", 700, "plus_jakarta_sans_700.ttf"),
    ("Plus Jakarta Sans", 800, "plus_jakarta_sans_800.ttf"),
    ("DM Sans", 400, "dm_sans_400.ttf"),
    ("DM Sans", 500, "dm_sans_500.ttf"),
    ("DM Sans", 600, "dm_sans_600.ttf"),
    ("IBM Plex Mono", 400, "ibm_plex_mono_400.ttf"),
    ("IBM Plex Mono", 500, "ibm_plex_mono_500.ttf"),
    ("IBM Plex Mono", 600, "ibm_plex_mono_600.ttf"),
]


@lru_cache(maxsize=1)
def build_embedded_fonts_css() -> str:
    """Embed local verified TTF files as base64 @font-face rules so PDF embeds exact glyphs (incl. ₹)."""
    rules: list[str] = []
    for family, weight, filename in _EMBED_FONT_SPECS:
        fp = FONTS_DIR / filename
        if not fp.exists():
            continue
        b64 = base64.b64encode(fp.read_bytes()).decode("ascii")
        rules.append(
            f"@font-face {{\n"
            f"  font-family: '{family}';\n"
            f"  font-style: normal;\n"
            f"  font-weight: {weight};\n"
            f"  font-display: block;\n"
            f"  src: url('data:font/ttf;base64,{b64}') format('truetype');\n"
            f"}}"
        )
    return "\n".join(rules)


def _find_chromium_executable() -> Optional[str]:
    env_bin = os.getenv("AMBER_PDF_BROWSER_PATH")
    if env_bin and Path(env_bin).exists():
        return env_bin
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
        "/usr/bin/google-chrome",
    ]
    for c in candidates:
        if Path(c).exists():
            return c
    for name in ("google-chrome", "chromium", "chromium-browser", "chrome", "msedge"):
        found = shutil.which(name)
        if found:
            return found
    return None


def render_report_html(report: ExecutiveReport, charts: dict[str, str]) -> str:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATE_DIR)),
        autoescape=select_autoescape(["html", "xml"]),
    )
    env.filters["inr"] = lambda v: format_inr(v)
    env.filters["inr_compact"] = lambda v: format_inr_compact(v)
    env.filters["inr_signed"] = lambda v: format_inr(v, signed=True)
    env.filters["inr_dec"] = lambda v: format_inr(v, decimals=2)
    env.filters["ind_date"] = lambda v: format_indian_date(v)

    tpl = env.get_template("executive_report.html.j2")
    return tpl.render(
        report=report,
        charts=charts,
        embedded_fonts_css=build_embedded_fonts_css(),
    )


def _header_footer_templates(report: ExecutiveReport) -> tuple[str, str]:
    project_safe = report.meta.project_name.replace("&", "&amp;").replace("<", "&lt;")
    ind_date = format_indian_date(report.meta.report_date)
    header_html = f"""
    <div style="width:100%; font-family:'IBM Plex Mono',ui-monospace,monospace; font-size:7px; color:#5B6675;
                border-bottom:1px solid #12263F; padding:0 36px 4px 36px;
                display:flex; justify-content:space-between; align-items:center;">
      <span><strong style="color:#12263F;">{project_safe}</strong> &nbsp;|&nbsp; PROJECT {report.meta.project_id}</span>
      <span><strong style="color:#84631B;">AMBER COMPUTER</strong> &nbsp;|&nbsp; {report.meta.report_id} &nbsp;|&nbsp; {report.meta.revision}</span>
    </div>
    """
    footer_html = f"""
    <div style="width:100%; font-family:'IBM Plex Mono',ui-monospace,monospace; font-size:7px; color:#5B6675;
                border-top:1px solid #E4DAC8; padding:4px 36px 0 36px;
                display:flex; justify-content:space-between; align-items:center;">
      <span>PREPARED BY AMBER COMPUTER · AS OF {ind_date} ({report.meta.simulated_day_range}) · INR (EXCL. GST) · SOURCE-VERIFIED</span>
      <span><strong style="color:#12263F;">PAGE <span class="pageNumber"></span> OF <span class="totalPages"></span></strong></span>
    </div>
    """
    return header_html, footer_html


def _render_two_pass_pdf_playwright_sync(
    report: ExecutiveReport,
    charts: dict[str, str],
) -> tuple[bytes, ExecutiveReport]:
    """Render Pass 1 + Pass 2 in a single Chromium browser session to avoid double startup cost."""
    from playwright.sync_api import sync_playwright

    header_html, footer_html = _header_footer_templates(report)
    pdf_opts = {
        "format": "A4",
        "print_background": True,
        "display_header_footer": True,
        "header_template": header_html,
        "footer_template": footer_html,
        "margin": {"top": "18mm", "bottom": "17mm", "left": "13mm", "right": "13mm"},
    }

    report.cover.toc = [
        TocEntry(section_num=num, title=title, page_num=i)
        for i, (num, title) in enumerate(SECTION_CATALOG, start=1)
    ]
    html_pass1 = render_report_html(report, charts)

    exe = _find_chromium_executable()
    with sync_playwright() as p:
        launch_kwargs = {"headless": True, "args": ["--no-sandbox", "--disable-gpu"]}
        if exe:
            launch_kwargs["executable_path"] = exe
        browser = p.chromium.launch(**launch_kwargs)
        try:
            page = browser.new_page(viewport={"width": 1024, "height": 1320})
            page.set_content(html_pass1, wait_until="load")
            page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
            pdf_pass1 = page.pdf(**pdf_opts)

            page_map = _detect_section_pages(pdf_pass1)
            report.cover.toc = [
                TocEntry(section_num=num, title=title, page_num=page_map.get(num, 1))
                for num, title in SECTION_CATALOG
            ]
            html_pass2 = render_report_html(report, charts)
            page.set_content(html_pass2, wait_until="load")
            page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
            pdf_pass2 = page.pdf(**pdf_opts)
            return pdf_pass2, report
        finally:
            browser.close()


def _render_html_to_pdf_bytes(html: str, report: ExecutiveReport) -> bytes:
    header_html, footer_html = _header_footer_templates(report)
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            from playwright.sync_api import sync_playwright

            def _single() -> bytes:
                exe = _find_chromium_executable()
                with sync_playwright() as p:
                    launch_kwargs = {"headless": True, "args": ["--no-sandbox", "--disable-gpu"]}
                    if exe:
                        launch_kwargs["executable_path"] = exe
                    browser = p.chromium.launch(**launch_kwargs)
                    try:
                        page = browser.new_page(viewport={"width": 1024, "height": 1320})
                        page.set_content(html, wait_until="load")
                        page.evaluate("() => document.fonts ? document.fonts.ready : Promise.resolve()")
                        return page.pdf(
                            format="A4",
                            print_background=True,
                            display_header_footer=True,
                            header_template=header_html,
                            footer_template=footer_html,
                            margin={"top": "18mm", "bottom": "17mm", "left": "13mm", "right": "13mm"},
                        )
                    finally:
                        browser.close()

            fut = pool.submit(_single)
            return fut.result(timeout=90)
    except Exception as pw_exc:
        try:
            import weasyprint  # type: ignore

            return weasyprint.HTML(string=html).write_pdf()
        except Exception:
            raise RuntimeError(
                f"PDF rendering failed via Playwright/Chromium ({pw_exc}) and WeasyPrint is unavailable."
            ) from pw_exc


def _detect_section_pages(pdf_bytes: bytes) -> dict[str, int]:
    """Inspect Pass-1 PDF pages via pdfplumber to find exact 1-based page number of each section."""
    found: dict[str, int] = {"01": 1}
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        for page_num, page in enumerate(pdf.pages, start=1):
            text = page.extract_text() or ""
            for sec_num, _ in SECTION_CATALOG:
                if sec_num in found:
                    continue
                if re.search(rf"\bSECTION\s+{sec_num}\b", text):
                    found[sec_num] = page_num
    return found


def render_executive_pdf(report: ExecutiveReport, charts: dict[str, str]) -> tuple[bytes, ExecutiveReport]:
    """Render ExecutiveReport to multi-page print PDF with embedded fonts and accurate 2-pass TOC page numbers.

    Uses Playwright/Chromium when installed locally, falls back to WeasyPrint if present,
    and falls back natively to pure-ReportLab (A4, embedded TTF ₹ fonts + Matplotlib charts)
    in serverless environments without a headless browser.
    """
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
            fut = pool.submit(_render_two_pass_pdf_playwright_sync, report, charts)
            return fut.result(timeout=90)
    except Exception:
        pass

    try:
        import weasyprint  # type: ignore  # noqa: F401

        report.cover.toc = [
            TocEntry(section_num=num, title=title, page_num=i)
            for i, (num, title) in enumerate(SECTION_CATALOG, start=1)
        ]
        html_pass1 = render_report_html(report, charts)
        pdf_pass1 = _render_html_to_pdf_bytes(html_pass1, report)
        page_map = _detect_section_pages(pdf_pass1)
        report.cover.toc = [
            TocEntry(section_num=num, title=title, page_num=page_map.get(num, 1))
            for num, title in SECTION_CATALOG
        ]
        html_pass2 = render_report_html(report, charts)
        pdf_pass2 = _render_html_to_pdf_bytes(html_pass2, report)
        return pdf_pass2, report
    except Exception:
        from src.reports.reportlab_executive_renderer import render_executive_pdf_reportlab

        return render_executive_pdf_reportlab(report, charts)
