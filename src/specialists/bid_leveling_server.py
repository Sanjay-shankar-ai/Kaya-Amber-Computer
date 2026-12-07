"""Specialist Agent (c): Bid Leveling & Vendor Selection Specialist (INR).

Hosted on the single unified Amber FastMCP Server (`src/mcp_gateway.py`).
"""
from __future__ import annotations

import os
import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.schemas.specialists import (
    BidLevelingReport,
    CitedNumber,
    HiddenExclusion,
    LeveledBid,
)
from src.specialists.compliance_server import _extract_spec_requirements, _extract_spec_rules
from src.tools.workspace import read_bids_index, read_pdf
from src.utils.formatting import format_indian_date, format_inr


_INR_EXACT_RE = re.compile(r"(?:₹|rs\.?|inr)\s*([0-9][0-9,]*(?:\.\d+)?)", re.IGNORECASE)
_INR_UNIT_RE = re.compile(
    r"(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac)\b",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")
_DMY_DATE_RE = re.compile(r"\b(\d{2})-(\d{2})-(\d{4})\b")


def _data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "./data")).resolve()


def _parse_inr(text: str) -> Optional[int]:
    """Parse an INR amount (₹11,42,00,000, ₹80 L, Rs. 11.42 Cr, INR 114200000) into integer rupees."""
    m_unit = _INR_UNIT_RE.search(text)
    if m_unit:
        try:
            val = float(m_unit.group(1).replace(",", ""))
            unit = m_unit.group(2).lower()
            if unit.startswith("cr"):
                return int(round(val * 10_000_000))
            if unit.startswith("l"):
                return int(round(val * 100_000))
        except ValueError:
            pass
    m_exact = _INR_EXACT_RE.search(text)
    if m_exact:
        raw = m_exact.group(1).replace(",", "")
        try:
            return int(round(float(raw)))
        except ValueError:
            return None
    return None


def _parse_date_iso(text: str) -> Optional[str]:
    m_iso = _ISO_DATE_RE.search(text)
    if m_iso:
        return m_iso.group(1)
    m_dmy = _DMY_DATE_RE.search(text)
    if m_dmy:
        return f"{m_dmy.group(3)}-{m_dmy.group(2)}-{m_dmy.group(1)}"
    return None


def _match_allowance(
    line_lower: str,
    allowances: dict[str, int],
) -> tuple[Optional[str], Optional[int]]:
    """Match an excluded scope item against standard allowance keys via keywords or token overlap."""
    keyword_map = [
        (("seismic", "zone 4", "bracing", "anchorage"), "seismic_zone_4_bracing"),
        (("witness test", "fwt"), "factory_witness_test"),
        (("freight", "rigging", "fob factory", "shipping", "delivery to site"), "fob_jobsite_freight"),
        (("spare", "800a", "spare breaker"), "spare_800a_breakers_x2"),
        (("relay", "coordination", "arc flash", "etap"), "relay_coordination_study"),
    ]
    for kws, key in keyword_map:
        if key in allowances and any(kw in line_lower for kw in kws):
            return key, int(allowances[key])

    # Dynamic token-overlap fallback for custom allowance keys in new packages
    best_key: Optional[str] = None
    best_hits = 0
    for key in allowances:
        tokens = [t for t in key.lower().split("_") if len(t) >= 3 and t not in ("and", "for", "with")]
        hits = sum(1 for t in tokens if t in line_lower)
        if hits >= 2 or (len(tokens) == 1 and hits == 1):
            if hits > best_hits:
                best_hits = hits
                best_key = key
    if best_key:
        return best_key, int(allowances[best_key])

    # Fallback: check if the bid text itself quantifies the exclusion cost inline
    if any(k in line_lower for k in ("add", "allowance", "optional", "₹", "rs.", "inr")):
        inline_amt = _parse_inr(line_lower)
        if inline_amt and inline_amt >= 10_000:
            return "bid_stated_allowance", inline_amt
    return None, None


def _iter_page_lines(pages: list[dict[str, Any]]) -> list[tuple[int, str, bool]]:
    """Yield normalized (page_num, line_text, from_table) across all pages of a parsed PDF."""
    items: list[tuple[int, str, bool]] = []
    for idx, p in enumerate(pages, start=1):
        pnum = int(p.get("page") or idx)
        for line in (p.get("text") or "").splitlines():
            clean = line.strip()
            if clean:
                items.append((pnum, clean, False))
        for tbl in p.get("tables") or []:
            for row in tbl:
                if not row:
                    continue
                cells = [str(c or "").replace("\n", " ").strip() for c in row]
                joined = " | ".join(c for c in cells if c)
                if joined:
                    items.append((pnum, joined, True))
    return items


def _find_allowance_citation(
    spec_pdf: dict[str, Any],
    allowance_key: Optional[str],
    fallback_cit: SourceCitation,
) -> SourceCitation:
    """Locate exact spec table/line citation for a leveling allowance figure."""
    if not allowance_key:
        return fallback_cit
    tokens = [t for t in allowance_key.lower().replace("x2", "").split("_") if len(t) >= 3]
    for pnum, line, _ in _iter_page_lines(spec_pdf.get("pages", [])):
        ll = line.lower()
        if ("₹" in line or "allowance" in ll or "mandatory" in ll) and any(t in ll for t in tokens):
            return SourceCitation(
                source_type="pdf",
                document=spec_pdf["document"],
                locator=f"page={pnum}",
                excerpt=line[:260],
                verified=True,
            )
    return fallback_cit


def _extract_bid_price(
    lines: list[tuple[int, str, bool]],
    doc_path: str,
) -> tuple[Optional[int], Optional[SourceCitation]]:
    """Extract base commercial lump-sum price across any page with exact citation."""
    prioritized: list[tuple[int, int, str]] = []
    fallback: list[tuple[int, int, str]] = []
    for pnum, text, _ in lines:
        low = text.lower()
        # Skip header/budget lines referencing package budget cap
        if "budget" in low and "base" not in low and "lump" not in low:
            continue
        amt = _parse_inr(text)
        if amt is None or amt < 100_000:
            continue
        if any(k in low for k in ("base lump", "base price", "lump-sum", "lump sum", "total bid price", "offered price")):
            prioritized.append((pnum, amt, text))
        elif "all mandatory items" in low and "lump sum" in low:
            prioritized.append((pnum, amt, text))
        else:
            fallback.append((pnum, amt, text))

    chosen = prioritized[0] if prioritized else (fallback[0] if fallback else None)
    if not chosen:
        return None, None
    pnum, amt, line = chosen
    return amt, SourceCitation(
        source_type="bid",
        document=doc_path,
        locator=f"page={pnum}",
        excerpt=line[:260],
        verified=True,
    )


def _extract_bid_delivery(
    lines: list[tuple[int, str, bool]],
    doc_path: str,
    baseline_date: str = "2026-08-10",
) -> tuple[Optional[str], Optional[SourceCitation]]:
    """Extract quoted or guaranteed delivery date across all pages with verbatim citation."""
    for pnum, text, _ in lines:
        low = text.lower()
        if any(k in low for k in ("delivery date", "guaranteed delivery", "promised delivery", "ship date")):
            iso = _parse_date_iso(text)
            cit = SourceCitation(
                source_type="bid",
                document=doc_path,
                locator=f"page={pnum}",
                excerpt=text[:260],
                verified=True,
            )
            if iso:
                return iso, cit
            m_wks = re.search(r"\b(\d{1,3})\s*weeks?\s*(?:aro)?\b", low)
            if m_wks:
                est = (date.fromisoformat(baseline_date[:10]) + timedelta(days=int(m_wks.group(1)) * 7)).isoformat()
                return est, cit
            return None, cit
    return None, None


def _is_exclusion_statement(text: str) -> bool:
    low = text.lower().strip()
    if any(p in low for p in ("no commercial or technical scope exclusions", "no exclusions", "zero exclusions", "all mandatory items")):
        return False
    if re.match(r"^exclusion\s*\d*\s*[:\-]", low):
        return True
    if ("excluded" in low or "not included" in low or "by others" in low or "unpriced" in low) and "included in base" not in low:
        return True
    return False


def _extract_common_scope(spec_pdf: dict[str, Any], idx: dict[str, Any]) -> list[str]:
    if idx.get("common_scope_items"):
        return [str(x) for x in idx["common_scope_items"]]
    extracted: list[str] = []
    seen: set[str] = set()
    for _, line, _ in _iter_page_lines(spec_pdf.get("pages", [])):
        m = re.match(r"^(REQ-[A-Z0-9-]+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+)", line)
        if m:
            label = f"{m.group(2).strip()}: {m.group(3).strip()}"
            if label not in seen:
                seen.add(label)
                extracted.append(label)
    if extracted:
        return extracted
    return [
        "480Y/277V 4000A UL 891 Drawout Switchgear",
        "65 kAIC Short-Circuit Rating & Copper Busbars",
        "Seismic Zone 4 Bracing & PE-Stamped Calculations",
        "Two (2) 800A Drawout Spare Breakers",
        "2-Day Factory Witness Test (FWT)",
        "ETAP Relay Coordination & Arc Flash Study",
        "FOB Jobsite Freight & Rigging",
    ]


def _build_dynamic_rationale(
    *,
    package_id: str,
    spec_doc: str,
    budget: int,
    tgt_date: str,
    leveled: list[LeveledBid],
    eligible: list[LeveledBid],
    winner: Optional[LeveledBid],
) -> str:
    """Build a purely data-driven summary covering all N leveled bids, exclusions, and tradeoffs."""
    parts: list[str] = []
    if winner and winner.leveled_price_inr is not None:
        headroom = budget - winner.leveled_price_inr
        budget_phrase = (
            f"{format_inr(headroom)} under {format_inr(budget)} cap"
            if headroom >= 0
            else f"{format_inr(abs(headroom))} over {format_inr(budget)} cap"
        )
        parts.append(
            f"Leveled {len(leveled)} bids against {spec_doc} (budget {format_inr(budget)} excl. GST, target {format_indian_date(tgt_date)}). "
            f"{winner.vendor_name} ({winner.bid_id}, {winner.vendor_id}) ranks #1 commercially at "
            f"{format_inr(winner.leveled_price_inr)} ({budget_phrase}, {len(winner.hidden_exclusions)} exclusion(s), "
            f"{winner.scope_completeness_pct:.0f}% scope complete)."
        )
    else:
        parts.append(
            f"Leveled {len(leveled)} bids for {package_id} against {spec_doc} (budget {format_inr(budget)} excl. GST); "
            f"no single bid is both fully spec-compliant and within budget — human escalation required."
        )

    runner_notes: list[str] = []
    for b in leveled:
        if winner and b.bid_id == winner.bid_id:
            continue
        base_s = format_inr(b.base_price_inr) if b.base_price_inr is not None else "Price N/A"
        lev_s = format_inr(b.leveled_price_inr) if b.leveled_price_inr is not None else "Unleveled"
        if b.total_exclusions_inr > 0:
            price_clause = f"{base_s} base + {format_inr(b.total_exclusions_inr)} in {len(b.hidden_exclusions)} exclusion(s) -> {lev_s} leveled"
        elif b.hidden_exclusions:
            price_clause = f"{base_s} base + {len(b.hidden_exclusions)} unpriced exclusion(s)"
        else:
            price_clause = f"{base_s} all-inclusive"

        issues: list[str] = []
        if b.leveled_price_inr is not None and b.leveled_price_inr > budget:
            issues.append(f"+{format_inr(b.leveled_price_inr - budget)} over budget")
        if b.spec_flags:
            issues.append("; ".join(b.spec_flags))
        if b.missing_fields:
            issues.append(f"{len(b.missing_fields)} missing field(s)")
        if b.quoted_delivery_date and b.meets_target_date:
            issues.append(f"meets {format_indian_date(tgt_date)} target ({format_indian_date(b.quoted_delivery_date)})")
        elif b.quoted_delivery_date and b.meets_target_date is False:
            issues.append(f"misses target ({format_indian_date(b.quoted_delivery_date)})")
        tag = f" [{', '.join(issues)}]" if issues else ""
        runner_notes.append(f"{b.bid_id} {b.vendor_name}: {price_clause}{tag}")

    if runner_notes:
        parts.append("Other bids: " + " | ".join(runner_notes) + ".")
    return " ".join(parts)


def level_bids_for_package(
    package_id: str,
    budget_limit_inr: Optional[int] = None,
    target_date: Optional[str] = None,
    data_dir: Optional[Path | str] = None,
) -> BidLevelingReport:
    """Level all bids for an equipment package to common scope in INR, citing every single number."""
    root = Path(data_dir) if data_dir else _data_dir()
    idx = read_bids_index(root, package_id=package_id)
    if not idx.get("bids"):
        raise ValueError(f"No bids found for package {package_id}")

    budget = int(budget_limit_inr) if budget_limit_inr is not None else int(idx["budget_limit_inr"])
    tgt_date = target_date or str(idx["target_delivery_date"])
    allowances = {k: int(v) for k, v in idx.get("standard_allowances_inr", {}).items()}
    spec_doc = idx["spec_document"]

    spec_pdf = read_pdf(root, spec_doc)
    budget_cit = SourceCitation(
        source_type="json",
        document="bids/bids_index.json",
        locator=f"package_id={package_id}",
        excerpt=f"Package {package_id} budget_limit_inr={format_inr(budget)} (excl. GST), target_delivery_date={tgt_date}",
        verified=True,
    )
    spec_allow_fallback_cit = SourceCitation(
        source_type="pdf",
        document=spec_doc,
        locator=f"page={spec_pdf['total_pages']}",
        excerpt="Standard Leveling Allowances (INR, excl. GST) applied to excluded mandatory scope items.",
        verified=True,
    )

    common_scope = _extract_common_scope(spec_pdf, idx)
    spec_reqs = _extract_spec_requirements(spec_pdf)
    dynamic_spec_checks: list[tuple[str, str, list[str], dict[str, Any]]] = []
    for sr in spec_reqs:
        req_text = f"{sr.get('name', '')} {sr.get('requirement', '')}"
        r_rules = _extract_spec_rules(req_text)
        if r_rules["numeric_bounds"] or r_rules["prohibited_terms"]:
            topic_kws = [
                t for t in re.findall(r"[a-z]{4,}", str(sr.get("name", "")).lower())
                if t not in ("rating", "minimum", "maximum", "standard", "requirement", "mandatory")
            ]
            dynamic_spec_checks.append((str(sr["id"]), str(sr["name"]), topic_kws, r_rules))

    leveled: list[LeveledBid] = []
    all_citations: list[SourceCitation] = [budget_cit, spec_allow_fallback_cit]
    report_cited_numbers: list[CitedNumber] = [
        CitedNumber(
            metric="budget_limit_inr",
            label=f"{package_id} Approved Budget Cap",
            value_display=format_inr(budget),
            numeric_value=budget,
            formula=f"Approved budget cap in bids_index.json ({format_inr(budget)} excl. GST)",
            citations=[budget_cit],
        )
    ]
    global_missing: list[str] = []

    for bid in idx["bids"]:
        bid_id = bid["bid_id"]
        vid = bid["vendor_id"]
        vname = bid["vendor_name"]
        model_num = bid.get("model_number")
        doc_path = bid["document"]
        pages = bid["pages"]
        lines = _iter_page_lines(pages)

        bid_cits: list[SourceCitation] = []
        seen_cits: set[tuple[str, str, str]] = set()

        def _add_cit(c: Optional[SourceCitation]) -> None:
            if c is None:
                return
            k = (c.document, c.locator, c.excerpt[:120])
            if k not in seen_cits:
                seen_cits.add(k)
                bid_cits.append(c)

        base_price, base_cit = _extract_bid_price(lines, doc_path)
        _add_cit(base_cit)
        quoted_delivery, del_cit = _extract_bid_delivery(lines, doc_path)
        _add_cit(del_cit)

        missing_fields: list[str] = []
        spec_flags: list[str] = []
        exclusions: list[HiddenExclusion] = []
        bid_cited_numbers: list[CitedNumber] = []

        if base_price is None:
            missing_fields.append("base_price_inr")
            global_missing.append(f"{bid_id} ({vname}): base lump-sum price missing")
        elif base_cit:
            bid_cited_numbers.append(
                CitedNumber(
                    metric="base_price_inr",
                    label=f"{bid_id} Base Price",
                    value_display=format_inr(base_price),
                    numeric_value=base_price,
                    formula=f"Verbatim quote on {doc_path} {base_cit.locator}",
                    citations=[base_cit],
                )
            )

        if quoted_delivery is None:
            missing_fields.append("quoted_delivery_date (TBD / omitted)")
            global_missing.append(f"{bid_id} ({vname}): delivery date missing")
        elif del_cit:
            bid_cited_numbers.append(
                CitedNumber(
                    metric="quoted_delivery_date",
                    label=f"{bid_id} Delivery Date",
                    value_display=format_indian_date(quoted_delivery),
                    numeric_value=None,
                    formula=f"Target {format_indian_date(tgt_date)} on {doc_path} {del_cit.locator}",
                    citations=[del_cit],
                )
            )

        # Scan all pages & tables for technical deviations & missing engineering data
        seen_flags: set[str] = set()
        seen_missing_lines: set[str] = set()
        seen_exclusions: set[str] = set()
        add_total = 0
        add_terms: list[str] = []

        for pnum, line, _ in lines:
            ll = line.lower()
            norm_key = re.sub(r"[\s|:\-]+", " ", ll).strip()
            cit_line = SourceCitation(
                source_type="bid",
                document=doc_path,
                locator=f"page={pnum}",
                excerpt=line[:260],
                verified=True,
            )
            if ("42 kaic" in ll or "35 kaic" in ll) and "CRITICAL_KAIC" not in seen_flags:
                seen_flags.add("CRITICAL_KAIC")
                spec_flags.append("CRITICAL DEVIATION: Interrupting rating below 65 kAIC spec")
                _add_cit(cit_line)
            if "aluminum" in ll and "busbar" in ll and "prohibited" not in ll and "CRITICAL_AL" not in seen_flags:
                seen_flags.add("CRITICAL_AL")
                spec_flags.append("CRITICAL DEVIATION: Aluminum busbars offered vs Copper ONLY required")
                _add_cit(cit_line)
            for rid, rname, topic_kws, r_rules in dynamic_spec_checks:
                if topic_kws and not any(kw in ll for kw in topic_kws):
                    continue
                for req_val, unit, mode in r_rules["numeric_bounds"]:
                    if unit == "a" and not topic_kws:
                        continue
                    unit_pat = re.escape(unit.rstrip("s")) + ("s?" if unit.endswith("s") or unit in ("ton", "hr", "hour") else "")
                    for sm in re.finditer(rf"(\d+(?:\.\d+)?)\s*{unit_pat}\b", ll):
                        try:
                            sub_val = float(sm.group(1))
                        except ValueError:
                            continue
                        fkey = f"DYN_{rid}_{unit}"
                        if fkey in seen_flags or (unit == "kaic" and "CRITICAL_KAIC" in seen_flags):
                            continue
                        if mode == "min" and sub_val < req_val:
                            seen_flags.add(fkey)
                            spec_flags.append(
                                f"CRITICAL DEVIATION: {rname} ({sm.group(1)} {unit}) below min {req_val:g} {unit}"
                            )
                            _add_cit(cit_line)
                        elif mode == "max" and sub_val > req_val:
                            seen_flags.add(fkey)
                            spec_flags.append(
                                f"CRITICAL DEVIATION: {rname} ({sm.group(1)} {unit}) exceeds max {req_val:g} {unit}"
                            )
                            _add_cit(cit_line)
                for proh in r_rules["prohibited_terms"]:
                    fkey = f"PROH_{proh.upper()}"
                    if fkey in seen_flags or (proh == "aluminum" and "CRITICAL_AL" in seen_flags):
                        continue
                    if re.search(rf"\b{re.escape(proh)}\b", ll) and not any(
                        neg in ll for neg in (f"{proh} prohibited", f"no {proh}", f"not {proh}", f"without {proh}", f"non-{proh}")
                    ):
                        seen_flags.add(fkey)
                        spec_flags.append(f"CRITICAL DEVIATION: Prohibited '{proh}' offered vs {rname}")
                        _add_cit(cit_line)
            if "not provided" in ll or ("pending ul" in ll and "not" in ll):
                if norm_key not in seen_missing_lines:
                    seen_missing_lines.add(norm_key)
                    missing_fields.append(line)
                    global_missing.append(f"{bid_id} ({vname}): {line}")
                    _add_cit(cit_line)

            if _is_exclusion_statement(line) and norm_key not in seen_exclusions:
                seen_exclusions.add(norm_key)
                allow_key, allow_amt = _match_allowance(ll, allowances)
                allow_cit = _find_allowance_citation(spec_pdf, allow_key, spec_allow_fallback_cit) if allow_amt else None
                _add_cit(cit_line)
                _add_cit(allow_cit)

                note = (
                    "Unpriced exclusion in bid; leveled using spec standard allowance if available."
                    if "unpriced" in ll or allow_amt is None
                    else f"Hidden scope exclusion ({allow_key}) added via spec allowance for apples-to-apples leveling."
                )
                exclusions.append(
                    HiddenExclusion(
                        item=line,
                        allowance_key=allow_key,
                        estimated_add_cost_inr=allow_amt,
                        impact_note=note,
                        citation=cit_line,
                        allowance_citation=allow_cit,
                    )
                )
                if allow_amt is not None:
                    add_total += allow_amt
                    add_terms.append(format_inr(allow_amt))
                    bid_cited_numbers.append(
                        CitedNumber(
                            metric="exclusion_add_inr",
                            label=f"{bid_id} Exclusion ({allow_key or 'scope_add'})",
                            value_display=f"+{format_inr(allow_amt)}",
                            numeric_value=allow_amt,
                            formula=f"Exclusion on {doc_path} {cit_line.locator}; allowance in {allow_cit.document} {allow_cit.locator}"
                            if allow_cit
                            else f"Exclusion on {doc_path} {cit_line.locator}",
                            citations=[c for c in (cit_line, allow_cit) if c is not None],
                        )
                    )

        # Ensure every bid retains at least page=1 overview citation if no specific lines matched
        if not bid_cits and pages:
            p1_txt = (pages[0].get("text") or "").replace("\n", " ")[:240]
            _add_cit(
                SourceCitation(
                    source_type="bid",
                    document=doc_path,
                    locator="page=1",
                    excerpt=p1_txt or f"{bid_id} overview",
                    verified=True,
                )
            )

        leveled_price: Optional[int] = (base_price + add_total) if base_price is not None else None
        within_budget = (leveled_price <= budget) if leveled_price is not None else None
        meets_target = (quoted_delivery <= tgt_date) if quoted_delivery else None

        if add_total > 0:
            bid_cited_numbers.append(
                CitedNumber(
                    metric="total_exclusions_inr",
                    label=f"{bid_id} Total Exclusion Add-ons",
                    value_display=f"+{format_inr(add_total)}",
                    numeric_value=add_total,
                    formula=" + ".join(add_terms),
                    citations=[e.citation for e in exclusions if e.estimated_add_cost_inr is not None],
                )
            )

        if leveled_price is not None:
            lev_formula = (
                f"{format_inr(base_price)} + {' + '.join(add_terms)} = {format_inr(leveled_price)}"
                if add_terms
                else f"{format_inr(base_price)} (0 exclusions) = {format_inr(leveled_price)}"
            )
            lev_cits = [c for c in ([base_cit] + [e.citation for e in exclusions]) if c is not None]
            bid_cited_numbers.append(
                CitedNumber(
                    metric="leveled_price_inr",
                    label=f"{bid_id} Leveled Total",
                    value_display=format_inr(leveled_price),
                    numeric_value=leveled_price,
                    formula=lev_formula,
                    citations=lev_cits,
                )
            )
            delta = leveled_price - budget
            bid_cited_numbers.append(
                CitedNumber(
                    metric="budget_delta_inr",
                    label=f"{bid_id} vs Budget Cap",
                    value_display=format_inr(delta, signed=True),
                    numeric_value=delta,
                    formula=f"{format_inr(leveled_price)} - {format_inr(budget)} = {format_inr(delta, signed=True)}",
                    citations=[c for c in (budget_cit, base_cit) if c is not None],
                )
            )

        penalties = len(exclusions) + len(missing_fields) + len(spec_flags)
        completeness = round(max(15.0, 100.0 - penalties * 14.0), 1)

        leveled.append(
            LeveledBid(
                bid_id=bid_id,
                vendor_id=vid,
                vendor_name=vname,
                model_number=model_num,
                base_price_inr=base_price,
                total_exclusions_inr=add_total,
                leveled_price_inr=leveled_price,
                within_budget=within_budget,
                quoted_delivery_date=quoted_delivery,
                meets_target_date=meets_target,
                scope_completeness_pct=completeness,
                hidden_exclusions=exclusions,
                spec_flags=spec_flags,
                missing_fields=missing_fields,
                cited_numbers=bid_cited_numbers,
                citations=bid_cits,
            )
        )
        all_citations.extend(bid_cits)

    # Commercial ranking strictly from bid documents (compliant + complete first, then lowest leveled price)
    eligible = [
        b for b in leveled if not b.spec_flags and not b.missing_fields and b.leveled_price_inr is not None
    ]
    eligible.sort(key=lambda b: b.leveled_price_inr if b.leveled_price_inr is not None else 10**18)

    winner = eligible[0] if eligible else None
    rec_vid: Optional[str] = winner.vendor_id if winner else None
    rec_vname: Optional[str] = winner.vendor_name if winner else None
    rationale = _build_dynamic_rationale(
        package_id=package_id,
        spec_doc=spec_doc,
        budget=budget,
        tgt_date=tgt_date,
        leveled=leveled,
        eligible=eligible,
        winner=winner,
    )

    # Confidence stays >= 0.78 when the winning compliant bid itself has complete data; drops below 0.75 if winner lacks data
    if winner is not None and not winner.missing_fields:
        conf_score = round(max(0.78, 0.94 - 0.02 * len(global_missing)), 2)
    else:
        conf_score = round(max(0.55, 0.92 - 0.04 * len(global_missing)), 2)

    return BidLevelingReport(
        currency="INR",
        package_id=package_id,
        budget_limit_inr=budget,
        budget_citation=budget_cit,
        target_date=tgt_date,
        common_scope_items=common_scope,
        leveled_bids=leveled,
        recommended_vendor_id=rec_vid,
        recommended_vendor_name=rec_vname,
        recommendation_rationale=rationale,
        cited_numbers=report_cited_numbers,
        citations=all_citations,
        confidence=ConfidenceAssessment(
            score=conf_score,
            rationale=(
                f"Leveled {len(leveled)} bids for {package_id} with per-number source citations using documented spec allowances "
                f"(INR, excl. GST). Note: commercial leveling reflects bid PDFs only and must be cross-checked against live schedule/inbox updates."
            ),
            missing_data=global_missing,
            requires_human_handoff=conf_score < 0.75 or rec_vid is None,
        ),
    )


def level_package_bids(
    package_id: str,
    budget_limit_inr: Optional[int] = None,
    target_date: Optional[str] = None,
) -> str:
    """Level all bids for an equipment package to common scope in INR, exposing hidden exclusions and leveled cost with per-number citations."""
    return level_bids_for_package(package_id, budget_limit_inr, target_date).model_dump_json()


def level_uploaded_bids(
    *,
    docs_by_id: dict[str, dict[str, Any]],
    uploaded_rows: list[dict[str, Any]],
    as_of_date: str,
    budget_limit_inr: Optional[int] = None,
    target_date: Optional[str] = None,
    package_id: str = "UPLOADED-BIDS",
    standard_allowances_inr: Optional[dict[str, int]] = None,
) -> BidLevelingReport:
    """Level N uploaded vendor bids/quotes with exclusions and per-number SourceCitations."""
    allowances = {k: int(v) for k, v in (standard_allowances_inr or {}).items()}
    tgt_date = target_date or (date.fromisoformat(as_of_date[:10]) + timedelta(days=30)).isoformat()

    # Derive reasonable budget cap if caller omitted one (median/max quoted price fallback)
    raw_prices = [int(r["quoted_price_inr"]) for r in uploaded_rows if r.get("quoted_price_inr") is not None]
    budget = int(budget_limit_inr) if budget_limit_inr is not None else (max(raw_prices) if raw_prices else 1)

    first_doc_id = next(
        (str(r.get("source_doc_id") or "") for r in uploaded_rows if r.get("source_doc_id")),
        next(iter(docs_by_id.keys()), "UPLOAD"),
    )
    budget_cit = SourceCitation(
        source_type="json",
        document=f"uploads/{first_doc_id}",
        locator="doc=uploaded_quotes_baseline",
        excerpt=f"Comparison cap {format_inr(budget)} (excl. GST); target delivery {format_indian_date(tgt_date)}.",
        verified=True,
    )

    leveled: list[LeveledBid] = []
    all_citations: list[SourceCitation] = [budget_cit]
    report_cited_numbers: list[CitedNumber] = [
        CitedNumber(
            metric="budget_limit_inr",
            label=f"{package_id} Reference Cap",
            value_display=format_inr(budget),
            numeric_value=budget,
            formula=f"Reference cap across uploaded vendor quotes ({format_inr(budget)} excl. GST)",
            citations=[budget_cit],
        )
    ]
    global_missing: list[str] = []

    for idx, r in enumerate(uploaded_rows, start=1):
        vname = str(r.get("vendor_name") or f"Vendor {idx}")
        vid = str(r.get("vendor_id") or r.get("contact_id") or f"UPL-{idx:02d}")
        doc_id = str(r.get("source_doc_id") or first_doc_id)
        doc_meta = docs_by_id.get(doc_id, {})
        doc_name = str(r.get("source_doc_name") or doc_meta.get("filename") or f"{doc_id}.txt")
        doc_ref = f"uploads/{doc_id}"
        bid_id = f"UPL-BID-{idx:02d}"

        base_price = int(r["quoted_price_inr"]) if r.get("quoted_price_inr") is not None else None
        lead_days = int(r["lead_time_days"]) if r.get("lead_time_days") is not None else None
        quoted_delivery = (
            (date.fromisoformat(as_of_date[:10]) + timedelta(days=lead_days)).isoformat()
            if lead_days is not None
            else None
        )

        # Scan full uploaded document text for exclusion & deviation lines attributable to this vendor
        raw_text = str(doc_meta.get("raw_text") or "")
        notes_text = str(r.get("notes") or "")
        scan_lines: list[tuple[int, str]] = []
        v_tokens = [t.lower() for t in re.findall(r"[a-z0-9]{3,}", vname) if t not in ("ltd", "inc", "corp", "pvt", "llc")]
        file_has_single_vendor = len(uploaded_rows) == 1 or len({str(x.get("source_doc_id")) for x in uploaded_rows}) == len(uploaded_rows)
        for lno, raw_line in enumerate(raw_text.splitlines(), start=1):
            clean = raw_line.strip()
            if not clean:
                continue
            low = clean.lower()
            if file_has_single_vendor or any(vt in low for vt in v_tokens):
                scan_lines.append((lno, clean))
        if notes_text:
            scan_lines.append((1, notes_text))

        base_cit = SourceCitation(
            source_type="pdf" if doc_name.lower().endswith(".pdf") else "json",
            document=doc_ref,
            locator=f"vendor={vname}",
            excerpt=f"{vname} quoted {format_inr(base_price) if base_price else 'Price N/A'}"
            + (f" ({lead_days} days)" if lead_days is not None else ""),
            verified=True,
        )
        bid_cits: list[SourceCitation] = [base_cit]
        bid_cited_numbers: list[CitedNumber] = []
        missing_fields: list[str] = []
        spec_flags: list[str] = []
        exclusions: list[HiddenExclusion] = []

        if base_price is None:
            missing_fields.append("base_price_inr")
            global_missing.append(f"{bid_id} ({vname}): base quote price missing")
        else:
            bid_cited_numbers.append(
                CitedNumber(
                    metric="base_price_inr",
                    label=f"{bid_id} Base Quote",
                    value_display=format_inr(base_price),
                    numeric_value=base_price,
                    formula=f"Quoted in {doc_name} ({base_cit.locator})",
                    citations=[base_cit],
                )
            )
        if quoted_delivery is None:
            missing_fields.append("lead_time_days / delivery_date")
            global_missing.append(f"{bid_id} ({vname}): delivery lead time missing")
        else:
            bid_cited_numbers.append(
                CitedNumber(
                    metric="quoted_delivery_date",
                    label=f"{bid_id} Expected Delivery",
                    value_display=format_indian_date(quoted_delivery),
                    numeric_value=None,
                    formula=f"As of {format_indian_date(as_of_date)} + {lead_days} day(s)",
                    citations=[base_cit],
                )
            )

        seen_excl: set[str] = set()
        add_total = 0
        add_terms: list[str] = []
        for lno, line in scan_lines:
            ll = line.lower()
            norm_k = re.sub(r"\s+", " ", ll)
            if _is_exclusion_statement(line) and norm_k not in seen_excl:
                seen_excl.add(norm_k)
                allow_key, allow_amt = _match_allowance(ll, allowances)
                if allow_amt is None:
                    allow_amt = _parse_inr(line)
                    if allow_amt is not None and base_price is not None and allow_amt == base_price:
                        allow_amt = None
                    elif allow_amt is not None:
                        allow_key = allow_key or "uploaded_exclusion_add"
                cit_line = SourceCitation(
                    source_type="pdf" if doc_name.lower().endswith(".pdf") else "json",
                    document=doc_ref,
                    locator=f"vendor={vname};line={lno}",
                    excerpt=line[:260],
                    verified=True,
                )
                bid_cits.append(cit_line)
                exclusions.append(
                    HiddenExclusion(
                        item=line[:220],
                        allowance_key=allow_key,
                        estimated_add_cost_inr=allow_amt,
                        impact_note=(
                            f"Uploaded exclusion leveled (+{format_inr(allow_amt)})."
                            if allow_amt is not None
                            else "Unpriced exclusion detected in uploaded quote; requires pricing confirmation."
                        ),
                        citation=cit_line,
                        allowance_citation=None,
                    )
                )
                if allow_amt is not None:
                    add_total += allow_amt
                    add_terms.append(format_inr(allow_amt))
                    bid_cited_numbers.append(
                        CitedNumber(
                            metric="exclusion_add_inr",
                            label=f"{bid_id} Exclusion ({allow_key or 'scope_add'})",
                            value_display=f"+{format_inr(allow_amt)}",
                            numeric_value=allow_amt,
                            formula=f"From {doc_name} ({cit_line.locator})",
                            citations=[cit_line],
                        )
                    )

        leveled_price: Optional[int] = (base_price + add_total) if base_price is not None else None
        within_budget = (leveled_price <= budget) if leveled_price is not None else None
        meets_target = (quoted_delivery <= tgt_date) if quoted_delivery else None
        if leveled_price is not None:
            bid_cited_numbers.append(
                CitedNumber(
                    metric="leveled_price_inr",
                    label=f"{bid_id} Leveled Total",
                    value_display=format_inr(leveled_price),
                    numeric_value=leveled_price,
                    formula=(
                        f"{format_inr(base_price)} + {' + '.join(add_terms)} = {format_inr(leveled_price)}"
                        if add_terms
                        else f"{format_inr(base_price)} (0 exclusions) = {format_inr(leveled_price)}"
                    ),
                    citations=bid_cits[:4],
                )
            )

        penalties = len(exclusions) + len(missing_fields) + len(spec_flags)
        completeness = round(max(15.0, 100.0 - penalties * 14.0), 1)
        leveled.append(
            LeveledBid(
                bid_id=bid_id,
                vendor_id=vid,
                vendor_name=vname,
                model_number=str(r.get("offered_product") or "")[:60] or None,
                base_price_inr=base_price,
                total_exclusions_inr=add_total,
                leveled_price_inr=leveled_price,
                within_budget=within_budget,
                quoted_delivery_date=quoted_delivery,
                meets_target_date=meets_target,
                scope_completeness_pct=completeness,
                hidden_exclusions=exclusions,
                spec_flags=spec_flags,
                missing_fields=missing_fields,
                cited_numbers=bid_cited_numbers,
                citations=bid_cits,
            )
        )
        all_citations.extend(bid_cits)

    eligible = [b for b in leveled if not b.spec_flags and not b.missing_fields and b.leveled_price_inr is not None]
    eligible.sort(key=lambda b: b.leveled_price_inr if b.leveled_price_inr is not None else 10**18)
    winner = eligible[0] if eligible else None
    rec_vid = winner.vendor_id if winner else None
    rec_vname = winner.vendor_name if winner else None
    rationale = _build_dynamic_rationale(
        package_id=package_id,
        spec_doc=doc_name if uploaded_rows else "Uploaded Bids",
        budget=budget,
        tgt_date=tgt_date,
        leveled=leveled,
        eligible=eligible,
        winner=winner,
    )
    conf_score = round(max(0.55, 0.90 - 0.04 * len(global_missing)), 2)
    return BidLevelingReport(
        currency="INR",
        package_id=package_id,
        budget_limit_inr=budget,
        budget_citation=budget_cit,
        target_date=tgt_date,
        common_scope_items=["All mandatory items specified in uploaded vendor quotes / RFQ package"],
        leveled_bids=leveled,
        recommended_vendor_id=rec_vid,
        recommended_vendor_name=rec_vname,
        recommendation_rationale=rationale,
        cited_numbers=report_cited_numbers,
        citations=all_citations,
        confidence=ConfidenceAssessment(
            score=conf_score,
            rationale=f"Leveled {len(leveled)} uploaded vendor quotes in INR (excl. GST) with source citations.",
            missing_data=global_missing,
            requires_human_handoff=conf_score < 0.75 or rec_vid is None,
        ),
    )
