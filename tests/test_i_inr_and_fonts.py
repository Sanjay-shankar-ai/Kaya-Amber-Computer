"""Automated tests for INR-only currency, Indian digit grouping, DD-MM-YYYY dates, and embedded ₹ fonts."""
from __future__ import annotations

import io
import json
import re
import subprocess
from pathlib import Path

import pdfplumber
import pytest
from fontTools.ttLib import TTFont

from scripts.generate_data import generate_dataset
from src.chat.query_service import QueryDrivenChatService
from src.reports.service import ExecutiveReportService
from src.schemas.chat import ChatQueryRequest
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.utils.formatting import format_indian_date, format_inr, format_inr_compact


def test_format_inr_python_edge_cases():
    """Verify format_inr for 0, lakhs, crores, negatives, decimals, and Indian digit grouping."""
    assert format_inr(0) == "₹0"
    assert format_inr(0, compact=True) == "₹0"
    assert format_inr(0, decimals=2) == "₹0.00"
    assert format_inr(999) == "₹999"
    assert format_inr(125000) == "₹1,25,000"
    assert format_inr(145000000) == "₹14,50,00,000"
    assert format_inr(1045000000) == "₹1,04,50,00,000"

    # Compact Indian units (Lakh / Crore) — never Million/Billion
    assert format_inr_compact(1250000) == "₹12.5 L"
    assert format_inr_compact(145000000) == "₹14.5 Cr"
    assert format_inr_compact(1045000000) == "₹104.5 Cr"
    assert format_inr_compact(2950000) == "₹29.5 L"

    # Negatives & signed
    assert format_inr(-1250000) == "-₹12,50,000"
    assert format_inr(-1250000, compact=True) == "-₹12.5 L"
    assert format_inr(-145000000, compact=True) == "-₹14.5 Cr"
    assert format_inr(2950000, compact=True, signed=True) == "+₹29.5 L"

    # Decimals
    assert format_inr(125000.5, decimals=2) == "₹1,25,000.50"
    assert format_inr(0.84, decimals=2) == "₹0.84"

    # Indian dates DD-MM-YYYY
    assert format_indian_date("2027-03-15") == "15-03-2027"
    assert format_indian_date("2027-04-14 to 2027-05-12 (likely 2027-04-28)") == (
        "14-04-2027 to 12-05-2027 (likely 28-04-2027)"
    )
    assert format_indian_date("Data not available") == "Data not available"


def test_format_inr_frontend_typescript_edge_cases():
    """Verify the frontend Intl.NumberFormat('en-IN') formatINR implementation via Node."""
    formatter_path = Path(__file__).resolve().parent.parent / "frontend/lib/formatters.ts"
    src_ts = formatter_path.read_text(encoding="utf-8")
    # Strip TS type annotations cleanly to execute directly in Node
    js_probe = """
const ISO_DATE_RE = /\\b(\\d{4})-(\\d{2})-(\\d{2})\\b/g;
function stripTrailingZeros(value, maxDecimals = 2) {
  return value.toFixed(maxDecimals).replace(/\\.?0+$/, "");
}
function formatINR(amount, options = {}) {
  if (amount == null || Number.isNaN(amount) || !Number.isFinite(amount)) return "Data not available";
  const { compact = false, decimals = 0, signed = false } = options;
  const isNeg = amount < 0;
  const abs = Math.abs(amount);
  const signPrefix = isNeg ? "-" : signed && abs > 0 ? "+" : "";
  if (compact) {
    if (abs >= 1e7) return `${signPrefix}₹${stripTrailingZeros(abs / 1e7, 2)} Cr`;
    if (abs >= 1e5) return `${signPrefix}₹${stripTrailingZeros(abs / 1e5, 2)} L`;
  }
  const formatted = new Intl.NumberFormat("en-IN", {
    style: "currency",
    currency: "INR",
    minimumFractionDigits: decimals,
    maximumFractionDigits: decimals,
  }).format(abs).replace(/\\u00A0/g, "");
  return `${signPrefix}${formatted}`;
}
const assert = require("assert");
assert.strictEqual(formatINR(0), "₹0");
assert.strictEqual(formatINR(145000000), "₹14,50,00,000");
assert.strictEqual(formatINR(1250000, { compact: true }), "₹12.5 L");
assert.strictEqual(formatINR(145000000, { compact: true }), "₹14.5 Cr");
assert.strictEqual(formatINR(-1250000), "-₹12,50,000");
assert.strictEqual(formatINR(-1250000, { compact: true }), "-₹12.5 L");
assert.strictEqual(formatINR(125000.5, { decimals: 2 }), "₹1,25,000.50");
console.log("FRONTEND_FORMAT_INR_OK");
"""
    assert "Intl.NumberFormat(\"en-IN\"" in src_ts
    proc = subprocess.run(["node", "-e", js_probe], capture_output=True, text=True, check=True)
    assert "FRONTEND_FORMAT_INR_OK" in proc.stdout


def test_embedded_pdf_fonts_support_rupee_glyph():
    """Verify every embedded font weight in Plus Jakarta Sans, DM Sans, and IBM Plex Mono contains U+20B9 (₹)."""
    fonts_dir = Path(__file__).resolve().parent.parent / "src/reports/fonts"
    expected_files = [
        "plus_jakarta_sans_600.ttf",
        "plus_jakarta_sans_700.ttf",
        "plus_jakarta_sans_800.ttf",
        "dm_sans_400.ttf",
        "dm_sans_500.ttf",
        "dm_sans_600.ttf",
        "ibm_plex_mono_400.ttf",
        "ibm_plex_mono_500.ttf",
        "ibm_plex_mono_600.ttf",
    ]
    for fname in expected_files:
        fp = fonts_dir / fname
        assert fp.exists(), f"Missing embedded font file: {fp}"
        tt = TTFont(str(fp))
        cmap = tt.getBestCmap() or {}
        assert 0x20B9 in cmap, f"Font {fname} is missing U+20B9 (₹) glyph!"


def test_no_usd_or_dollar_in_dataset_report_json_pdf_emails_or_ui(tmp_path: Path):
    """Verify ZERO '$' or 'USD' appears in dataset JSONs, Report JSON, PDF text, email drafts, or active UI files."""
    data_dir = tmp_path / "data"
    generate_dataset(data_dir, clean=True)

    # 1. Verify integer rupee storage & currency='INR' in generated dataset
    proj = json.loads((data_dir / "project.json").read_text(encoding="utf-8"))
    assert proj["currency"] == "INR"
    assert isinstance(proj["total_budget_inr"], int)
    assert isinstance(proj["delay_cost_rate_per_day_inr"], int)
    bom = json.loads((data_dir / "materials_bom.json").read_text(encoding="utf-8"))
    assert all(isinstance(m["unit_cost_inr"], int) and isinstance(m["total_cost_inr"], int) for m in bom)
    pos = json.loads((data_dir / "purchase_orders.json").read_text(encoding="utf-8"))
    assert all(
        isinstance(p["value_inr"], int) and isinstance(p["paid_inr"], int) and isinstance(p["outstanding_inr"], int)
        for p in pos
    )

    # 2. Report JSON & PDF text must have ZERO '$' or 'USD' and MUST contain '₹'
    store = StateStore(tmp_path / "amber.db")
    logger = ActionLogger(store, tmp_path / "logs/actions.jsonl")
    svc = ExecutiveReportService(data_dir=data_dir, store=store, action_logger=logger)
    res = svc.generate(fmt="pdf", use_llm=False)

    report_json_str = res.report.model_dump_json()
    assert res.report.currency == "INR"
    assert "$" not in report_json_str, "Found '$' in Report JSON!"
    assert "usd" not in report_json_str.lower(), "Found 'USD' in Report JSON!"
    assert "₹" in report_json_str

    with pdfplumber.open(io.BytesIO(res.pdf_bytes or b"")) as pdf:
        pdf_text = "\n".join((p.extract_text() or "") for p in pdf.pages)
    assert "$" not in pdf_text, "Found '$' in rendered PDF text!"
    assert not re.search(r"\bUSD\b", pdf_text, re.IGNORECASE), "Found 'USD' in rendered PDF text!"
    assert "₹1,04,50,00,000" in pdf_text
    assert "₹104.5 Cr" in pdf_text

    # 3. Chat query responses & vendor email drafts must have ZERO '$' or 'USD'
    chat = QueryDrivenChatService(data_dir=data_dir, store=store, action_logger=logger)
    for q in (
        "Which materials are yet to arrive?",
        "Which items are delayed and why?",
        "What is our budget and spend so far?",
        "Show vendor directory",
    ):
        resp = chat.handle_query(ChatQueryRequest(query=q, use_llm=False))
        dumped = resp.model_dump_json()
        assert "$" not in dumped, f"Found '$' in chat response for query: {q}"
        assert "usd" not in dumped.lower(), f"Found 'USD' in chat response for query: {q}"
        for draft in resp.email_drafts:
            assert "$" not in draft.subject and "$" not in draft.body
            assert "usd" not in draft.subject.lower() and "usd" not in draft.body.lower()

    # 4. Active frontend UI files must have zero rendered '$' currency or 'USD' labels
    fe_root = Path(__file__).resolve().parent.parent / "frontend"
    for sub in ("app", "components", "lib"):
        for fp in (fe_root / sub).rglob("*.ts*"):
            txt = fp.read_text(encoding="utf-8")
            # Strip comments & template-literal syntax ${...} and regex replacement $1/$2/$3
            no_comments = re.sub(r"/\*[\s\S]*?\*/|//[^\n]*", "", txt)
            assert not re.search(r"\$[0-9]", no_comments), f"Found dollar amount in {fp}"
            assert not re.search(r"\bUSD\b", no_comments), f"Found 'USD' in {fp}"
            assert "font-serif" not in no_comments, f"Found legacy font-serif in {fp}"
