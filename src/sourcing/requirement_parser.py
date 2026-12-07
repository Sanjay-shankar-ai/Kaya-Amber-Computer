"""Natural-language and incremental client Purchase Requirement extractor."""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class PurchaseRequirement(BaseModel):
    product_name: str = ""
    category: Optional[str] = None
    material_id: Optional[str] = None
    quantity: Optional[int] = None
    unit: str = "unit"
    specs: dict[str, Any] = Field(default_factory=dict)
    material_grade: Optional[str] = None
    dimensions: Optional[str] = None
    required_standards: list[str] = Field(default_factory=list)
    required_certifications: list[str] = Field(default_factory=list)
    max_budget_inr: Optional[int] = None
    strict_budget: bool = True
    preferred_price_range: Optional[str] = None
    required_delivery_date: Optional[str] = None
    delivery_location: Optional[str] = None
    preferred_vendors: list[str] = Field(default_factory=list)
    payment_preference: Optional[str] = None
    min_warranty_months: Optional[int] = None
    urgency: Literal["NORMAL", "HIGH", "URGENT"] = "NORMAL"
    allow_alternatives: bool = True
    allow_partial_delivery: bool = True
    missing_essential_fields: list[str] = Field(default_factory=list)
    clarifying_question: Optional[str] = None


_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}


def _parse_inr_value(num_str: str, unit_str: Optional[str]) -> Optional[int]:
    try:
        v = float(num_str.replace(",", ""))
    except ValueError:
        return None
    u = (unit_str or "").lower().strip()
    if u.startswith("cr"):
        v *= 10_000_000
    elif u.startswith(("lakh", "lac")):
        v *= 100_000
    elif u == "k":
        v *= 1_000
    res = int(round(v))
    return res if res >= 100 else None


def _detect_category(low: str, existing_cat: Optional[str]) -> Optional[str]:
    if re.search(r"\b(motor|motors|tefc|ie2|ie3|ie4|induction motor|hp motor)\b", low):
        return "Industrial Motors"
    if re.search(r"\b(steel|plate|plates|beam|beams|rebar|tmt|ismb|ismc|ss\s*304|ss\s*316|e250|e350|a36|tensile)\b", low):
        return "Structural Steel"
    if re.search(r"\b(igbt|plc|relay|power supply|din[- ]?rail|sensor|transmitter|vfd|surge|switch|cable|electronic)\b", low) and "transfer switch" not in low:
        return "Electronic Components"
    if re.search(r"\b(pump|pumps|centrifugal|booster|dosing|sump|lph|m3/h|lpm)\b", low):
        return "Industrial Pumps"
    if re.search(r"\b(helmet|harness|arc[- ]?flash|ppe|gloves|boots|scba|goggles|gas detector|loto|aed|safety)\b", low):
        return "Safety Equipment"
    if re.search(r"\b(switchgear|480v|4000a|ats|transfer switch|transformer|busway|rmu|vcb|mccb|mcc\b|pdu)\b", low):
        return "Electrical Switchgear"
    return existing_cat


def _parse_delivery_date(low: str, as_of_date: str) -> tuple[Optional[str], bool]:
    """Return (ISO date, is_urgency_earlier_shift)."""
    try:
        base = date.fromisoformat(as_of_date[:10])
    except ValueError:
        base = date(2026, 8, 10)

    if re.search(r"\b(tomorrow)\b", low):
        return (base + timedelta(days=1)).isoformat(), True
    word_nums = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "ten": 10, "fourteen": 14}
    m_in = re.search(r"\bwithin\s+(\d{1,3}|one|two|three|four|five|six|seven|ten|fourteen)\s+days?\b", low)
    if m_in:
        raw_d = m_in.group(1)
        n_d = int(raw_d) if raw_d.isdigit() else word_nums.get(raw_d, 2)
        return (base + timedelta(days=n_d)).isoformat(), True
    weekdays = {"monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3, "friday": 4, "saturday": 5, "sunday": 6}
    m_wd = re.search(r"\b(?:before|by|on|this|next)\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", low)
    if m_wd:
        target_wd = weekdays[m_wd.group(1)]
        delta_wd = (target_wd - base.weekday()) % 7 or 7
        return (base + timedelta(days=delta_wd)).isoformat(), False
    m_iso = re.search(r"\b(202\d-\d{2}-\d{2})\b", low)
    if m_iso:
        return m_iso.group(1), False
    m_dmy = re.search(r"\b(\d{1,2})[-/](\d{1,2})[-/](202\d)\b", low)
    if m_dmy:
        d, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        if 1 <= mo <= 12 and 1 <= d <= 31:
            return f"{y:04d}-{mo:02d}-{d:02d}", False
    # e.g. "before December 15" / "by 15 Dec" / "Dec 15"
    m_mon1 = re.search(
        r"\b(?:before|by|on|till|until)?\s*(" + "|".join(_MONTHS.keys()) + r")\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s*(202\d))?\b",
        low,
    )
    if m_mon1:
        mo = _MONTHS[m_mon1.group(1)]
        day = int(m_mon1.group(2))
        yr = int(m_mon1.group(3)) if m_mon1.group(3) else (base.year if mo >= base.month else base.year + 1)
        return f"{yr:04d}-{mo:02d}-{day:02d}", False
    m_mon2 = re.search(
        r"\b(\d{1,2})(?:st|nd|rd|th)?\s+(" + "|".join(_MONTHS.keys()) + r")\.?(?:,?\s*(202\d))?\b",
        low,
    )
    if m_mon2:
        day = int(m_mon2.group(1))
        mo = _MONTHS[m_mon2.group(2)]
        yr = int(m_mon2.group(3)) if m_mon2.group(3) else (base.year if mo >= base.month else base.year + 1)
        return f"{yr:04d}-{mo:02d}-{day:02d}", False
    return None, False


def parse_purchase_requirement(
    query: str,
    *,
    existing: Optional[PurchaseRequirement | dict[str, Any]] = None,
    as_of_date: str = "2026-08-10",
) -> PurchaseRequirement:
    """Extract and incrementally merge client purchasing requirements from natural language."""
    if isinstance(existing, PurchaseRequirement):
        req = existing.model_copy(deep=True)
    elif isinstance(existing, dict):
        req = PurchaseRequirement.model_validate(existing)
    else:
        req = PurchaseRequirement()

    q = (query or "").strip()
    low = q.lower()

    # Category & Material ID
    req.category = _detect_category(low, req.category)
    m_mid = re.search(r"\b(ECO-MAT-\d{3}|MAT-\d{3})\b", q, re.IGNORECASE)
    if m_mid:
        req.material_id = m_mid.group(1).upper()

    # Quantity & UOM (allow up to 3 adjective/spec tokens before noun; do not misread voltage/HP/budget as quantity)
    m_qty = re.search(
        r"(?:\b(?:need|want|buy|purchase|procure|order|require|quote\s+for|get)\s+)?"
        r"(?<![₹\.,])(\d{1,5})\b(?!\s*(?:hp|kw|v|kv|volt|volts|a|amp|amps|rpm|bar|psi|mm|cm|m3|lpm|lph|ka|kaic|%|months?|mos?|years?|yrs?|days?)\b)"
        r"(?:\s+(?!\d)[a-z0-9-]+){0,3}\s+"
        r"(units?|pcs|pieces|nos|sets?|motors?|pumps?|plates?|beams?|tonnes?|tons?|kg|meters?|m\b|kits?|helmets?|gloves|boots)\b",
        low,
    )
    if m_qty:
        req.quantity = int(m_qty.group(1))
        u_raw = m_qty.group(2).rstrip("s")
        req.unit = "tonne" if u_raw in ("tonne", "ton") else ("m" if u_raw == "meter" else ("unit" if u_raw in ("motor", "pump", "plate", "beam", "pc", "piece", "no", "kit", "helmet", "boot", "glove") else u_raw))

    # Incremental budget adjustment ("increase the budget by ₹20,000" or "add 50000 to budget")
    m_inc = re.search(
        r"\b(?:increase|raise|bump|add)\s+(?:the\s+)?budget\s+by\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac|k)?",
        low,
    )
    if m_inc and req.max_budget_inr:
        delta = _parse_inr_value(m_inc.group(1), m_inc.group(2))
        if delta:
            req.max_budget_inr = int(req.max_budget_inr) + delta
    else:
        m_bud = re.search(
            r"(?:budget|within|under|max|at most|below|up to|limit)\s*(?:of|is|:)?\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac|k)?",
            low,
        )
        if not m_bud:
            m_bud = re.search(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac|k)?", low)
        if m_bud:
            val = _parse_inr_value(m_bud.group(1), m_bud.group(2))
            if val:
                req.max_budget_inr = val

    # Delivery date or "earlier" request
    dt_parsed, _ = _parse_delivery_date(low, as_of_date)
    if dt_parsed:
        req.required_delivery_date = dt_parsed
    elif re.search(r"\b(earlier|faster|sooner|expedite|urgent(?:ly)?|rush)\b", low):
        req.urgency = "URGENT" if "urgent" in low else "HIGH"
        if req.required_delivery_date:
            try:
                cur_dt = date.fromisoformat(req.required_delivery_date)
                asof_dt = date.fromisoformat(as_of_date[:10])
                shifted = max(asof_dt + timedelta(days=5), cur_dt - timedelta(days=7))
                req.required_delivery_date = shifted.isoformat()
            except ValueError:
                pass

    # Alternatives & partial delivery toggles
    if re.search(r"\b(no alternative|exact only|no substitute)\b", low):
        req.allow_alternatives = False
    elif re.search(r"\b(alternative|substitute|same specification)\b", low):
        req.allow_alternatives = True
    if re.search(r"\b(better price|cheaper|lower cost|most economical|lowest cost)\b", low):
        req.preferred_price_range = "Minimize total landed cost"
    if re.search(r"\b(partial|split)\b", low):
        req.allow_partial_delivery = True
    elif re.search(r"\b(single shipment|no partial|all at once)\b", low):
        req.allow_partial_delivery = False

    # Location & Warranty
    m_loc = re.search(r"\b(?:to|in|at|delivered to|location)\s+(Hyderabad|Pune|Chennai|Bengaluru|Bangalore|Ahmedabad|Mumbai)\b", q, re.IGNORECASE)
    if m_loc:
        req.delivery_location = m_loc.group(1).title()
    m_war = re.search(r"\b(\d{1,2})\s*(?:months?|mos?|years?|yrs?)\s+warrant", low)
    if m_war:
        n_w = int(m_war.group(1))
        req.min_warranty_months = n_w * 12 if "year" in m_war.group(0) or "yr" in m_war.group(0) else n_w

    # Category-specific technical specs extraction
    specs = dict(req.specs)
    m_hp = re.search(r"\b(\d+(?:\.\d+)?)\s*hp\b", low)
    if m_hp:
        specs["power_hp"] = float(m_hp.group(1))
    m_kw = re.search(r"\b(\d+(?:\.\d+)?)\s*kw\b", low)
    if m_kw:
        specs["power_kw"] = float(m_kw.group(1))
    m_v = re.search(r"\b(\d+(?:\.\d+)?)\s*(kv|v|volt|volts)\b", low)
    if m_v:
        v_num = float(m_v.group(1))
        specs["voltage_v"] = v_num * 1000.0 if m_v.group(2) == "kv" else v_num
    m_a = re.search(r"\b(\d+(?:\.\d+)?)\s*(?:a|amp|amps)\b", low)
    if m_a:
        specs["current_a"] = float(m_a.group(1))
    if re.search(r"\b(three[- ]?phase|3[- ]?phase|3ph)\b", low):
        specs["phase"] = "three-phase"
    elif re.search(r"\b(single[- ]?phase|1[- ]?phase|1ph)\b", low):
        specs["phase"] = "single-phase"
    m_rpm = re.search(r"\b(\d{3,4})\s*rpm\b", low)
    if m_rpm:
        specs["rpm"] = int(m_rpm.group(1))
    m_ie = re.search(r"\b(ie[234])\b", low)
    if m_ie:
        specs["efficiency_class"] = m_ie.group(1).upper()
    m_ip = re.search(r"\b(ip\d{2})\b", low)
    if m_ip:
        specs["ip_rating"] = m_ip.group(1).upper()
    m_flow = re.search(r"\b(\d+(?:\.\d+)?)\s*(m3/h|m\^3/h|lpm)\b", low)
    if m_flow:
        if "lpm" in m_flow.group(2):
            specs["flow_rate_lpm"] = float(m_flow.group(1))
        else:
            specs["flow_rate_m3h"] = float(m_flow.group(1))
    m_bar = re.search(r"\b(\d+(?:\.\d+)?)\s*(bar|psi)\b", low)
    if m_bar:
        specs["pressure_bar"] = round(float(m_bar.group(1)) * 0.0689476, 2) if m_bar.group(2) == "psi" else float(m_bar.group(1))
    m_thk = re.search(r"\b(\d+(?:\.\d+)?)\s*(mm|cm)\s*(?:thick|plate|steel)?\b", low)
    if m_thk and req.category == "Structural Steel":
        val_mm = float(m_thk.group(1)) * 10.0 if m_thk.group(2) == "cm" else float(m_thk.group(1))
        specs["thickness_mm"] = val_mm
    m_grade = re.search(r"\b(E250[AB]?|E350BR|ASTM A36|Fe 550D|SS ?304L?|SS ?316L?|A516 Gr ?70)\b", q, re.IGNORECASE)
    if m_grade:
        req.material_grade = m_grade.group(1).upper()
        specs["grade"] = req.material_grade
    m_kaic = re.search(r"\b(\d{2,3})\s*ka(?:ic)?\b", low)
    if m_kaic:
        specs["kaic"] = int(m_kaic.group(1))

    req.specs = specs

    # Certifications & Standards (strict word-boundary matching so "should" != "UL", "price" != "CE", etc.)
    for cert in ("IE3", "IE4", "CE", "UL", "ISI", "ISO 9001", "ROHS", "ATEX", "NFPA 70E", "TUV", "CPRI"):
        if re.search(rf"\b{re.escape(cert.lower())}\b", low) and cert not in req.required_certifications:
            req.required_certifications.append(cert)
    for std in ("IS 12615", "IEC 60034", "IS 2062", "ASTM A36", "EN 397", "EN 361", "ISO 5199", "API 610", "IEC 61439"):
        if re.search(rf"\b{re.escape(std.lower())}\b", low) and std not in req.required_standards:
            req.required_standards.append(std)

    if not req.product_name:
        if req.category == "Industrial Motors" and specs.get("power_hp"):
            req.product_name = f"{specs['power_hp']:g} HP Industrial Motor"
        elif req.category:
            req.product_name = req.category
        else:
            req.product_name = q[:80]

    # Essential field completeness check (asks clarification ONLY when essential attributes are genuinely missing)
    missing: list[str] = []
    if req.category == "Industrial Motors" and not req.material_id:
        if not (specs.get("power_hp") or specs.get("power_kw")):
            missing.append("motor power rating (HP or kW)")
        if not specs.get("phase"):
            missing.append("phase (single-phase or three-phase)")
        if not specs.get("efficiency_class") and "IE3" not in req.required_certifications and "IE4" not in req.required_certifications:
            missing.append("efficiency class (e.g., IE3)")
    elif req.category == "Industrial Pumps" and not req.material_id:
        if not (specs.get("flow_rate_m3h") or specs.get("flow_rate_lpm")):
            missing.append("required flow rate (m3/h or LPM)")
        if not specs.get("pressure_bar"):
            missing.append("head/pressure (bar)")
    elif req.category == "Structural Steel" and not req.material_id:
        if not (specs.get("grade") or req.material_grade):
            missing.append("material grade (e.g., E250B, E350BR, ASTM A36, SS 316L)")

    req.missing_essential_fields = missing
    if missing and not req.material_id and req.quantity is not None:
        req.clarifying_question = (
            f"I've noted **{req.quantity} {req.unit}(s)** of **{req.category or req.product_name}**"
            + (f" within **₹{req.max_budget_inr:,}**" if req.max_budget_inr else "")
            + (f" delivered before **{req.required_delivery_date}**" if req.required_delivery_date else "")
            + f". Before I search and rank vendors accurately, could you confirm the essential **{', '.join(missing)}**?"
        )
    else:
        req.clarifying_question = None

    return req
