"""Strict Number-Consistency, Currency (INR-only), Citation, and Confidence Validator.

Enforces zero-hallucination and strict INR-only compliance:
  - Every numeric value in LLM-authored narrative prose MUST match a computed number or
    date in the verified ExecutiveReport JSON. Any ungrounded figure raises
    NumericConsistencyError and fails the report build.
  - Any USD / '$' token in narrative prose fails immediately.
  - Supports Indian digit grouping (₹14,50,00,000), compact Indian units (₹12.5 L, ₹104.5 Cr),
    and both DD-MM-YYYY and YYYY-MM-DD dates.
  - Every finding with confidence < threshold MUST be flagged `needs_human_review = True`.
  - Every KPI, delay item, material row, vendor row, and action MUST cite at least one source.
"""
from __future__ import annotations

import re
from typing import Any

from src.schemas.executive_report import ExecutiveReport


class NumericConsistencyError(ValueError):
    """Raised when LLM-authored narrative text contains an ungrounded number or forbidden USD token."""

    def __init__(self, message: str, offending_tokens: list[str]) -> None:
        super().__init__(message)
        self.offending_tokens = offending_tokens


_IDENTIFIER_RE = re.compile(
    r"\b(?:SUB|ACT|PO|MAT|VND|BID|EML|DLY|EVT|PKG|RPT|SPEC|JOB|PA|CONF|REV|L\d|Zone)\s*[-_:#]?\s*[A-Z0-9-]+\b",
    re.IGNORECASE,
)
_EQUIPMENT_SPEC_RE = re.compile(
    r"\b\d+(?:\.\d+)?\s*(?:V|kV|MW|kW|kVA|A|kAIC|Ton|Inch|in)\b",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_IND_DATE_RE = re.compile(r"\b(\d{2})-(\d{2})-(\d{4})\b")
# Forbidden legacy USD patterns
_FORBIDDEN_USD_RE = re.compile(r"[-+]?\$\d[\d,]*(?:\.\d+)?\s*[kKmM]?\b|\bUSD\b", re.IGNORECASE)
# Valid INR currency patterns: ₹104,50,00,000 | ₹104.5 Cr | ₹29.5 L | -₹35,00,000 | +₹29.5 L
_INR_CURRENCY_RE = re.compile(r"[-+]?₹\s*\d[\d,]*(?:\.\d+)?(?:\s*(?:Cr|L|lakh|lakhs|crore|crores)\b)?", re.IGNORECASE)
_PERCENT_RE = re.compile(r"[-+]?\d+(?:\.\d+)?%")
_NUMBER_RE = re.compile(r"(?<![A-Za-z0-9_₹$-])[-+]?\d[\d,]*(?:\.\d+)?(?![A-Za-z0-9_%])")


def _normalize_numeric_variants(val: float) -> set[str]:
    """Generate exact canonical formatting variants (rupees, Lakhs, Crores) for a verified figure."""
    out: set[str] = set()
    av = abs(val)
    for num in (val, av):
        out.add(f"{num:.0f}")
        out.add(f"{num:.1f}")
        out.add(f"{num:.2f}")
        out.add(f"{int(round(num))}")
        if av >= 1e7:
            out.add(f"{num / 1e7:.2f}cr")
            out.add(f"{num / 1e7:.1f}cr")
            out.add(f"{num / 1e7:.0f}cr")
        if av >= 1e5:
            out.add(f"{num / 1e5:.2f}l")
            out.add(f"{num / 1e5:.1f}l")
            out.add(f"{num / 1e5:.0f}l")
    return out


def _add_parsed_inr(token: str, target: set[str]) -> None:
    clean = token.strip().replace("₹", "").replace(",", "").strip().lower()
    mult = 1.0
    for suffix, factor in (("crores", 1e7), ("crore", 1e7), ("cr", 1e7), ("lakhs", 1e5), ("lakh", 1e5), ("l", 1e5)):
        if clean.endswith(suffix):
            mult = factor
            clean = clean[: -len(suffix)].strip()
            break
    try:
        val = float(clean) * mult
        target.update(_normalize_numeric_variants(val))
    except ValueError:
        pass


def _walk_values(obj: Any, nums: set[str], dates: set[str]) -> None:
    if isinstance(obj, bool) or obj is None:
        return
    if hasattr(obj, "model_dump") and callable(obj.model_dump):
        _walk_values(obj.model_dump(), nums, dates)
        return
    if isinstance(obj, (int, float)):
        nums.update(_normalize_numeric_variants(float(obj)))
        if 0.0 <= float(obj) <= 1.0:
            nums.update(_normalize_numeric_variants(round(float(obj) * 100.0, 1)))
        return
    if isinstance(obj, str):
        for y, m, d in _ISO_DATE_RE.findall(obj):
            iso = f"{y}-{m}-{d}"
            dates.add(iso)
            nums.add(y)
        for d, m, y in _IND_DATE_RE.findall(obj):
            iso = f"{y}-{m}-{d}"
            dates.add(iso)
            nums.add(y)
        for cur in _INR_CURRENCY_RE.findall(obj):
            _add_parsed_inr(cur, nums)
        for pct in _PERCENT_RE.findall(obj):
            try:
                nums.update(_normalize_numeric_variants(float(pct.rstrip("%"))))
            except ValueError:
                pass
        scrubbed = _ISO_DATE_RE.sub(" ", _IND_DATE_RE.sub(" ", _IDENTIFIER_RE.sub(" ", obj)))
        for raw_n in _NUMBER_RE.findall(scrubbed):
            try:
                nums.update(_normalize_numeric_variants(float(raw_n.replace(",", ""))))
            except ValueError:
                pass
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k in (
                "executive_summary_narrative",
                "delay_narrative",
                "forecast_narrative",
            ):
                continue
            _walk_values(v, nums, dates)
        return
    if isinstance(obj, (list, tuple)):
        for item in obj:
            _walk_values(item, nums, dates)


def collect_facts_from_data(data: Any) -> tuple[set[str], set[str]]:
    """Collect every verified numeric value and ISO date from an arbitrary payload."""
    nums: set[str] = set()
    dates: set[str] = set()
    _walk_values(data, nums, dates)
    for n in (0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 24, 48, 72):
        nums.add(str(n))
        nums.add(f"{n:.1f}")
        nums.add(f"{n:.2f}")
    return nums, dates


def collect_allowed_facts(report: ExecutiveReport) -> tuple[set[str], set[str]]:
    """Collect every verified numeric value and ISO date computed in ExecutiveReport (excluding narrative prose)."""
    return collect_facts_from_data(report.model_dump())


def _parse_inr_candidates(token: str) -> list[str]:
    clean = token.strip().replace("₹", "").replace(",", "").strip().lower()
    mult = 1.0
    unit = ""
    for suffix, factor, key in (
        ("crores", 1e7, "cr"),
        ("crore", 1e7, "cr"),
        ("cr", 1e7, "cr"),
        ("lakhs", 1e5, "l"),
        ("lakh", 1e5, "l"),
        ("l", 1e5, "l"),
    ):
        if clean.endswith(suffix):
            mult = factor
            unit = key
            clean = clean[: -len(suffix)].strip()
            break
    base = abs(float(clean))
    val = base * mult
    cands = [f"{val:.0f}", f"{val:.1f}", f"{val:.2f}", f"{int(round(val))}"]
    if unit:
        cands.extend([f"{base:.2f}{unit}", f"{base:.1f}{unit}", f"{base:.0f}{unit}"])
    return cands


def _find_ungrounded_tokens_against(
    text: str,
    allowed_nums: set[str],
    allowed_dates: set[str],
) -> list[str]:
    if not text or not text.strip():
        return []
    offending: list[str] = []

    # 0. Reject any USD / '$' tokens immediately
    for bad_usd in _FORBIDDEN_USD_RE.findall(text):
        offending.append(bad_usd)

    # 1. Check ISO dates (YYYY-MM-DD) and Indian dates (DD-MM-YYYY)
    for y, m, d in _ISO_DATE_RE.findall(text):
        iso = f"{y}-{m}-{d}"
        if iso not in allowed_dates:
            offending.append(iso)
    for d, m, y in _IND_DATE_RE.findall(text):
        iso = f"{y}-{m}-{d}"
        if iso not in allowed_dates:
            offending.append(f"{d}-{m}-{y}")

    scrubbed = _FORBIDDEN_USD_RE.sub(" ", text)
    scrubbed = _ISO_DATE_RE.sub(" ", scrubbed)
    scrubbed = _IND_DATE_RE.sub(" ", scrubbed)
    scrubbed = _IDENTIFIER_RE.sub(" ", scrubbed)
    scrubbed = _EQUIPMENT_SPEC_RE.sub(" ", scrubbed)

    # 2. Check INR currency tokens
    for cur in _INR_CURRENCY_RE.findall(scrubbed):
        cands = _parse_inr_candidates(cur)
        if not any(c in allowed_nums for c in cands):
            offending.append(cur)
    scrubbed = _INR_CURRENCY_RE.sub(" ", scrubbed)

    # 3. Check percentages
    for pct in _PERCENT_RE.findall(scrubbed):
        val = abs(float(pct.rstrip("%")))
        cands = [f"{val:.0f}", f"{val:.1f}", f"{val:.2f}", f"{int(round(val))}"]
        if not any(c in allowed_nums for c in cands):
            offending.append(pct)
    scrubbed = _PERCENT_RE.sub(" ", scrubbed)

    # 4. Check remaining standalone numbers
    for num in _NUMBER_RE.findall(scrubbed):
        val = abs(float(num.replace(",", "")))
        cands = [f"{val:.0f}", f"{val:.1f}", f"{val:.2f}", f"{int(round(val))}"]
        if not any(c in allowed_nums for c in cands):
            offending.append(num)

    return list(dict.fromkeys(offending))


def find_ungrounded_tokens(text: str, *, allowed_data: Any) -> list[str]:
    """Return any unverified USD token, date, INR figure, percentage, or number relative to `allowed_data`."""
    allowed_nums, allowed_dates = collect_facts_from_data(allowed_data)
    return _find_ungrounded_tokens_against(text, allowed_nums, allowed_dates)


def find_ungrounded_numbers(text: str, report: ExecutiveReport) -> list[str]:
    """Return every forbidden USD token, unverified date, rupee amount, percentage, or number in `text`."""
    allowed_nums, allowed_dates = collect_allowed_facts(report)
    return _find_ungrounded_tokens_against(text, allowed_nums, allowed_dates)


def assert_report_consistent(
    report: ExecutiveReport,
    *,
    confidence_threshold: float = 0.75,
) -> None:
    """Validate numerical consistency, INR-only compliance, source traceability, and confidence labeling."""
    narrative_fields = [
        ("cover.executive_summary_narrative", report.cover.executive_summary_narrative),
        ("delay_analysis.delay_narrative", report.delay_analysis.delay_narrative),
        ("finish_forecast.forecast_narrative", report.finish_forecast.forecast_narrative),
    ]
    all_offending: list[str] = []
    for field_name, prose in narrative_fields:
        bad = find_ungrounded_numbers(prose, report)
        if bad:
            all_offending.extend(f"{field_name}:{tok}" for tok in bad)
    if all_offending:
        raise NumericConsistencyError(
            f"Narrative contains numbers/dates not found in computed report data: {all_offending}",
            offending_tokens=all_offending,
        )

    for item in report.delay_analysis.known_causes + report.delay_analysis.suspected_causes:
        if item.confidence < confidence_threshold and not item.needs_human_review:
            raise ValueError(
                f"Delay item {item.delay_id} has confidence {item.confidence} < {confidence_threshold} "
                f"but needs_human_review is False."
            )
        if not item.citations:
            raise ValueError(f"Delay item {item.delay_id} has no source citations.")

    for kpi in report.cover.kpis:
        if not kpi.citations:
            raise ValueError(f"KPI {kpi.key} is missing source citations.")
    for m in (
        report.materials_status.delivered
        + report.materials_status.in_transit
        + report.materials_status.ordered
        + report.materials_status.submittal_pending
        + report.materials_status.yet_to_buy
    ):
        if not m.citations:
            raise ValueError(f"Material {m.material_id} is missing source citations.")
    for v in report.vendors.directory:
        if not v.citations:
            raise ValueError(f"Vendor {v.vendor_id} is missing source citations.")
    for a in report.actions_and_approvals.recommended_actions:
        if not a.citations:
            raise ValueError(f"Recommended action {a.action_id} is missing source citations.")

    if not report.cost_and_budget.reconciliation_verified:
        raise ValueError("Cost & Budget reconciliation check failed: package sums do not match project totals.")
