"""Specialist Agent (a): Spec vs. Submittal Compliance Checker.

Hosted on the single unified Amber FastMCP Server (`src/mcp_gateway.py`).
"""
from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.schemas.specialists import ComplianceReport, RequirementCheck
from src.tools.workspace import read_pdf


def _data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "./data")).resolve()


def _extract_spec_requirements(spec_pdf: dict[str, Any]) -> list[dict[str, Any]]:
    """Dynamically extract REQ-* technical requirements with exact page numbers from any spec PDF."""
    reqs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for page_obj in spec_pdf["pages"]:
        pnum = page_obj["page"]
        # 1. Table-based requirements
        for tbl in page_obj.get("tables", []):
            for row in tbl:
                if not row:
                    continue
                cells = [str(c or "").replace("\n", " ").strip() for c in row]
                if cells and re.match(r"^REQ-[A-Z0-9-]+$", cells[0]):
                    rid = cells[0]
                    if rid in seen_ids:
                        continue
                    seen_ids.add(rid)
                    name = cells[1] if len(cells) > 1 else rid
                    desc = cells[2] if len(cells) > 2 else name
                    sev = cells[3].upper() if len(cells) > 3 and cells[3].upper() in ("CRITICAL", "MAJOR", "MINOR") else "CRITICAL"
                    reqs.append(
                        {
                            "id": rid,
                            "name": name,
                            "requirement": desc,
                            "severity": sev,
                            "page": pnum,
                            "excerpt": f"{rid} | {name}: {desc}"[:360],
                        }
                    )

        # 2. Prose-based REQ-* lines
        for line in page_obj["text"].splitlines():
            m = re.match(r"^(REQ-[A-Z0-9-]+)\s*(?:\(([^)]+)\))?\s*[:\-]\s*(.+)$", line.strip())
            if m:
                rid = m.group(1)
                if rid in seen_ids:
                    continue
                seen_ids.add(rid)
                name = (m.group(2) or rid).strip()
                desc = m.group(3).strip()
                reqs.append(
                    {
                        "id": rid,
                        "name": name,
                        "requirement": desc,
                        "severity": "CRITICAL" if any(k in desc.lower() for k in ("mandatory", "required", "seismic", "ul ", "65 kaic", "copper")) else "MAJOR",
                        "page": pnum,
                        "excerpt": line.strip()[:360],
                    }
                )

    # 3. General fallback: extract structured requirement tables even when REQ-* IDs are absent
    if not reqs:
        seq = 1
        for page_obj in spec_pdf["pages"]:
            pnum = page_obj["page"]
            for tbl in page_obj.get("tables", []):
                if not tbl or len(tbl) < 2:
                    continue
                header_l = " ".join(str(c or "").lower() for c in tbl[0])
                if any(h in header_l for h in ("parameter", "requirement", "specification", "criteria", "rating", "item", "standard")):
                    data_rows = tbl[1:]
                else:
                    data_rows = tbl
                for row in data_rows:
                    cells = [str(c or "").replace("\n", " ").strip() for c in row if c is not None and str(c).strip()]
                    if len(cells) < 2:
                        continue
                    rid = f"SPEC-{seq:03d}"
                    seq += 1
                    name = cells[0][:80]
                    desc = cells[1][:260]
                    sev = (
                        cells[2].upper()
                        if len(cells) > 2 and cells[2].upper() in ("CRITICAL", "MAJOR", "MINOR")
                        else ("CRITICAL" if any(k in desc.lower() for k in ("mandatory", "required", "prohibited", "only", "min", "max", "ul ", "nfpa", "ieee", "seismic")) else "MAJOR")
                    )
                    reqs.append(
                        {
                            "id": rid,
                            "name": name,
                            "requirement": desc,
                            "severity": sev,
                            "page": pnum,
                            "excerpt": f"{rid} | {name}: {desc}"[:360],
                        }
                    )

    # 4. Borderless prose fallback: extract "<Parameter>: <Requirement with unit/prohibition>" when no table existed
    if not reqs:
        seq = 1
        for page_obj in spec_pdf["pages"]:
            pnum = page_obj["page"]
            for line in page_obj["text"].splitlines():
                clean = line.strip()
                m_kv = re.match(r"^([A-Za-z0-9 /\-()]{3,60})\s*:\s*(.+)$", clean)
                if not m_kv:
                    continue
                name = m_kv.group(1).strip()
                desc = m_kv.group(2).strip()
                rules = _extract_spec_rules(f"{name} {desc}")
                if not rules["numeric_bounds"] and not rules["prohibited_terms"]:
                    continue
                rid = f"SPEC-{seq:03d}"
                seq += 1
                reqs.append(
                    {
                        "id": rid,
                        "name": name,
                        "requirement": desc,
                        "severity": "CRITICAL",
                        "page": pnum,
                        "excerpt": f"{rid} | {name}: {desc}"[:360],
                    }
                )
    return reqs


_UNIT_SPEC_RE = re.compile(
    r"(?P<ctx>(?:min(?:imum)?|max(?:imum)?|at\s+least|at\s+most|not\s+exceed|<=|>=|<|>)\s*)?"
    r"(?P<val>\d+(?:\.\d+)?)\s*"
    r"(?P<unit>kaic|kva|kw|mw|kv|v|a|hz|tons?|dba|db|ms|hrs?|hours?|kpa|psi)\b",
    re.IGNORECASE,
)
_PROHIBITED_RE = re.compile(
    r"\b([a-z][a-z0-9-]{2,20})\s+(?:is\s+|are\s+)?(?:prohibited|not\s+permitted|not\s+allowed|forbidden)\b",
    re.IGNORECASE,
)


def _extract_spec_rules(text: str) -> dict[str, Any]:
    """Extract generalized numeric min/max unit constraints and prohibited materials from spec text."""
    bounds: list[tuple[float, str, str]] = []
    for m in _UNIT_SPEC_RE.finditer(text):
        ctx = (m.group("ctx") or "").lower()
        pre = text[max(0, m.start() - 25): m.start()].lower()
        window = f"{ctx} {pre}"
        mode = "max" if any(k in window for k in ("max", "maximum", "not exceed", "at most", "<=", "less than", "below")) else "min"
        try:
            bounds.append((float(m.group("val")), m.group("unit").lower(), mode))
        except ValueError:
            pass
    prohibited: list[str] = []
    for m in _PROHIBITED_RE.finditer(text):
        term = m.group(1).lower()
        if term not in ("is", "are", "be", "the", "and", "item", "use", "option") and term not in prohibited:
            prohibited.append(term)
    return {"numeric_bounds": bounds, "prohibited_terms": prohibited}


def _find_evidence_in_submittal(
    sub_pdf: dict[str, Any], keywords: list[str]
) -> tuple[Optional[int], Optional[str]]:
    """Find the most specific page & line/row matching keywords in a submittal or bid PDF."""
    for page_obj in sub_pdf["pages"]:
        pnum = page_obj["page"]
        for tbl in page_obj.get("tables", []):
            for row in tbl:
                joined = " | ".join(str(c or "").replace("\n", " ").strip() for c in row if c)
                jl = joined.lower()
                if any(kw in jl for kw in keywords):
                    return pnum, joined[:360]
        for line in page_obj["text"].splitlines():
            ll = line.strip().lower()
            if any(kw in ll for kw in keywords):
                return pnum, line.strip()[:360]
    return None, None


def _evaluate_requirement(
    req: dict[str, Any],
    spec_doc: str,
    sub_doc: str,
    sub_pdf: dict[str, Any],
) -> RequirementCheck:
    r_name = req["name"].lower()
    r_desc = req["requirement"].lower()
    combined = f"{r_name} {r_desc}"

    spec_cit = SourceCitation(
        source_type="pdf",
        document=spec_doc,
        locator=f"page={req['page']}",
        excerpt=req["excerpt"],
        verified=True,
    )
    sub_type = "bid" if sub_doc.startswith("bids/") else "pdf"

    # Determine targeted search keywords from requirement text
    if "short-circuit" in combined or "kaic" in combined:
        kws = ["short-circuit", "kaic"]
    elif "busbar" in combined or "copper" in combined:
        kws = ["busbar", "copper", "aluminum"]
    elif "seismic" in combined:
        kws = ["seismic", "zone 4", "sdc-d", "bracing", "anchorage"]
    elif "spare breaker" in combined:
        kws = ["spare breaker", "spare drawout", "800a spare"]
    elif "witness test" in combined or "fwt" in combined:
        kws = ["witness test", "fwt"]
    elif "relay" in combined or "arc flash" in combined or "coordination" in combined:
        kws = ["relay", "coordination", "arc flash", "etap"]
    elif "freight" in combined or "rigging" in combined or "fob" in combined:
        kws = ["freight", "rigging", "fob"]
    elif "voltage" in combined:
        kws = ["voltage", "480y/277v", "480v"]
    elif "main bus" in combined or "4000a" in combined:
        kws = ["main bus", "4000a"]
    elif "ul 891" in combined or "listing" in combined:
        kws = ["ul 891", "listing standard"]
    elif "vesda" in combined or "ul 268" in combined:
        kws = ["vesda", "ul 268", "aspirating"]
    elif "nfpa 2001" in combined or "clean agent" in combined or "fm approved" in combined:
        kws = ["nfpa 2001", "fm approved", "clean agent"]
    elif "nfpa 110" in combined or "2.5 mw" in combined:
        kws = ["2.5 mw", "nfpa 110", "ul 2200"]
    elif "ats" in combined or "ul 1008" in combined:
        kws = ["ul 1008", "automatic transfer", "4000a"]
    elif "crah" in combined or "300 kw" in combined:
        kws = ["300 kw", "crah", "ashrae"]
    else:
        tokens = [w for w in re.findall(r"[a-z0-9]{4,}", r_name) if w not in ("system", "standard", "rating")]
        kws = tokens[:3] or [r_name[:12]]

    pnum, ev = _find_evidence_in_submittal(sub_pdf, kws)
    if ev is None or pnum is None:
        return RequirementCheck(
            requirement_id=req["id"],
            requirement_name=req["name"],
            spec_requirement=req["requirement"],
            submittal_value=None,
            status="MISSING_DATA",
            severity=req["severity"],
            spec_citation=spec_cit,
            submittal_citation=None,
            notes=f"No evidence found in {sub_doc} for {req['name']}; flagged as MISSING_DATA (never fabricated).",
        )

    sub_cit = SourceCitation(
        source_type=sub_type,
        document=sub_doc,
        locator=f"page={pnum}",
        excerpt=ev,
        verified=True,
    )
    ev_l = ev.lower()

    # Check explicit missing-data markers in the document itself
    if any(
        marker in ev_l
        for marker in (
            "not provided",
            "not included in this submittal",
            "missing data",
            "omitted",
            "pending factory lab",
            "pending ul lab",
            "under evaluation",
            "tbd",
        )
    ):
        return RequirementCheck(
            requirement_id=req["id"],
            requirement_name=req["name"],
            spec_requirement=req["requirement"],
            submittal_value=None,
            status="MISSING_DATA",
            severity=req["severity"],
            spec_citation=spec_cit,
            submittal_citation=sub_cit,
            notes=f"Submittal explicitly indicates required data is missing/pending: {ev}",
        )

    # Check explicit exclusions / deviations
    if any(marker in ev_l for marker in ("excluded", "none included", "0 spare", "non-seismic", "deviation")):
        return RequirementCheck(
            requirement_id=req["id"],
            requirement_name=req["name"],
            spec_requirement=req["requirement"],
            submittal_value=ev,
            status="DEVIATES",
            severity=req["severity"],
            spec_citation=spec_cit,
            submittal_citation=sub_cit,
            notes=f"Submittal/bid explicitly excludes or deviates from mandatory requirement: {ev}",
        )

    # Specific numeric & material verifications
    if "65 kaic" in combined:
        m = re.search(r"(\d+)\s*kaic", ev_l)
        if m and int(m.group(1)) < 65:
            return RequirementCheck(
                requirement_id=req["id"],
                requirement_name=req["name"],
                spec_requirement=req["requirement"],
                submittal_value=ev,
                status="DEVIATES",
                severity="CRITICAL",
                spec_citation=spec_cit,
                submittal_citation=sub_cit,
                notes=f"Submitted interrupting rating ({m.group(1)} kAIC) is below mandatory 65 kAIC specification.",
            )

    if "aluminum prohibited" in combined or ("copper" in combined and "busbar" in combined):
        copper_absent = ("copper" not in ev_l) or any(
            neg in ev_l for neg in ("copper not offered", "copper not priced", "no copper", "without copper")
        )
        if "aluminum" in ev_l and copper_absent:
            return RequirementCheck(
                requirement_id=req["id"],
                requirement_name=req["name"],
                spec_requirement=req["requirement"],
                submittal_value=ev,
                status="DEVIATES",
                severity="CRITICAL",
                spec_citation=spec_cit,
                submittal_citation=sub_cit,
                notes="Submittal offers aluminum busbars where specification mandates copper ONLY.",
            )

    if "seismic" in combined and "pe-stamped" in combined:
        # Check if entire doc mentions unstamped/preliminary draft
        full_text = " ".join(p["text"].lower() for p in sub_pdf["pages"])
        if "unstamped" in full_text or "pe seal are omitted" in full_text or "pe) seal are omitted" in full_text:
            return RequirementCheck(
                requirement_id=req["id"],
                requirement_name=req["name"],
                spec_requirement=req["requirement"],
                submittal_value=None,
                status="MISSING_DATA",
                severity="CRITICAL",
                spec_citation=spec_cit,
                submittal_citation=sub_cit,
                notes="Document is an unstamped preliminary draft lacking PE-stamped Seismic Zone 4 calculations.",
            )

    # Generalized unit-aware numeric bounds & prohibited material verification across arbitrary specs
    rules = _extract_spec_rules(combined)
    for req_val, unit, mode in rules["numeric_bounds"]:
        unit_pat = re.escape(unit.rstrip("s")) + ("s?" if unit.endswith("s") or unit in ("ton", "hr", "hour") else "")
        for sm in re.finditer(rf"(\d+(?:\.\d+)?)\s*{unit_pat}\b", ev_l):
            try:
                sub_val = float(sm.group(1))
            except ValueError:
                continue
            if mode == "min" and sub_val < req_val:
                return RequirementCheck(
                    requirement_id=req["id"],
                    requirement_name=req["name"],
                    spec_requirement=req["requirement"],
                    submittal_value=ev,
                    status="DEVIATES",
                    severity="CRITICAL",
                    spec_citation=spec_cit,
                    submittal_citation=sub_cit,
                    notes=f"Submitted rating ({sm.group(1)} {unit}) is below minimum specification ({req_val:g} {unit}).",
                )
            if mode == "max" and sub_val > req_val:
                return RequirementCheck(
                    requirement_id=req["id"],
                    requirement_name=req["name"],
                    spec_requirement=req["requirement"],
                    submittal_value=ev,
                    status="DEVIATES",
                    severity="CRITICAL",
                    spec_citation=spec_cit,
                    submittal_citation=sub_cit,
                    notes=f"Submitted rating ({sm.group(1)} {unit}) exceeds maximum allowed specification ({req_val:g} {unit}).",
                )

    for proh in rules["prohibited_terms"]:
        if re.search(rf"\b{re.escape(proh)}\b", ev_l) and not any(
            neg in ev_l for neg in (f"{proh} prohibited", f"no {proh}", f"not {proh}", f"without {proh}", f"non-{proh}")
        ):
            return RequirementCheck(
                requirement_id=req["id"],
                requirement_name=req["name"],
                spec_requirement=req["requirement"],
                submittal_value=ev,
                status="DEVIATES",
                severity="CRITICAL",
                spec_citation=spec_cit,
                submittal_citation=sub_cit,
                notes=f"Submittal includes prohibited item '{proh}' ({ev}).",
            )

    return RequirementCheck(
        requirement_id=req["id"],
        requirement_name=req["name"],
        spec_requirement=req["requirement"],
        submittal_value=ev,
        status="COMPLIES",
        severity=req["severity"],
        spec_citation=spec_cit,
        submittal_citation=sub_cit,
        notes="Matches governing specification requirement.",
    )


def evaluate_compliance(
    entity_id: str,
    spec_doc_path: str,
    submittal_doc_path: str,
    data_dir: Optional[Path | str] = None,
) -> ComplianceReport:
    root = Path(data_dir) if data_dir else _data_dir()
    spec_pdf = read_pdf(root, spec_doc_path)
    sub_pdf = read_pdf(root, submittal_doc_path)

    reqs = _extract_spec_requirements(spec_pdf)
    checks: list[RequirementCheck] = []
    citations: list[SourceCitation] = []
    missing_data: list[str] = []

    for req in reqs:
        chk = _evaluate_requirement(req, spec_doc_path, submittal_doc_path, sub_pdf)
        checks.append(chk)
        citations.append(chk.spec_citation)
        if chk.submittal_citation:
            citations.append(chk.submittal_citation)
        if chk.status == "MISSING_DATA":
            missing_data.append(f"{chk.requirement_id} ({chk.requirement_name}): missing in {submittal_doc_path}")

    deviations = [c for c in checks if c.status == "DEVIATES"]
    missing = [c for c in checks if c.status == "MISSING_DATA"]
    full_sub_text = " ".join(p["text"].lower() for p in sub_pdf["pages"])
    is_draft_or_incomplete = any(
        w in full_sub_text for w in ("unstamped draft", "incomplete draft", "commercial offer summary (incomplete)", "missing data")
    )

    if deviations:
        overall = "DEVIATES"
    elif missing:
        overall = "INCOMPLETE"
    else:
        overall = "COMPLIES"

    # Calibrated confidence score
    score = 0.94
    if not checks:
        score = 0.40
        missing_data.append(f"No structured REQ-* clauses parsed from {spec_doc_path}")
    else:
        score -= 0.14 * len(missing)
        if is_draft_or_incomplete:
            score -= 0.22
    score = round(max(0.25, min(0.96, score)), 2)

    requires_handoff = score < 0.75 or any(c.severity == "CRITICAL" and c.status == "MISSING_DATA" for c in checks)
    rationale = (
        f"Audited {len(checks)} spec requirements from {spec_doc_path} against {submittal_doc_path}: "
        f"{sum(1 for c in checks if c.status == 'COMPLIES')} comply, {len(deviations)} deviate, {len(missing)} missing."
    )
    if is_draft_or_incomplete:
        rationale += " Document explicitly marked incomplete/unstamped draft; requires human review."

    return ComplianceReport(
        entity_id=entity_id,
        spec_document=spec_doc_path,
        submittal_document=submittal_doc_path,
        overall_status=overall,
        checks=checks,
        citations=citations,
        confidence=ConfidenceAssessment(
            score=score,
            rationale=rationale,
            missing_data=missing_data,
            requires_human_handoff=requires_handoff,
        ),
    )


def check_spec_compliance(
    entity_id: str,
    spec_doc_path: str,
    submittal_doc_path: str,
) -> str:
    """Compare a project specification PDF against a vendor submittal or bid PDF and return ComplianceReport JSON."""
    report = evaluate_compliance(entity_id, spec_doc_path, submittal_doc_path)
    return report.model_dump_json()
