"""Natural-language and incremental client Purchase Requirement extractor."""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


class PurchaseRequirement(BaseModel):
    product_name: str = ""
    category: Optional[str] = None
    equipment_type: Optional[str] = None
    equipment_sub_category: Optional[str] = None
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
    budget_excludes_tax: bool = False
    preferred_price_range: Optional[str] = None
    required_delivery_date: Optional[str] = None
    deadline_mandatory: bool = True
    delivery_location: Optional[str] = None
    preferred_vendors: list[str] = Field(default_factory=list)
    payment_preference: Optional[str] = None
    min_warranty_months: Optional[int] = None
    urgency: Literal["NORMAL", "HIGH", "URGENT"] = "NORMAL"
    allow_alternatives: bool = True
    allow_partial_delivery: bool = True
    explicit_quantity_unrecognized: bool = False
    missing_essential_fields: list[str] = Field(default_factory=list)
    clarifying_question: Optional[str] = None


_MONTHS = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6,
    "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

# Ordered functional equipment taxonomy shared across parser, matcher, and decision engine.
# Specific sub-types are checked before broader patterns to prevent cross-equipment mismatches.
_EQUIPMENT_TAXONOMY: tuple[tuple[str, str], ...] = (
    ("automatic_transfer_switch", r"\b(automatic\s+transfer\s+switch(?:es)?|paralleling\s+ats|transfer\s+switch(?:es)?|\bats\b)\b"),
    ("load_bank", r"\b(load\s*bank(?:\s+connection)?(?:\s+cabinet)?)\b"),
    ("busway", r"\b(busway|busduct|bus\s+duct)\b"),
    ("remote_power_panel", r"\b(remote\s+power\s+panel(?:s)?|\brpp\b|panelboards?)\b"),
    ("power_distribution_unit", r"\b(power\s+distribution\s+unit(?:s)?|\bpdu\b)\b"),
    ("transformer", r"\b(cast\s+resin.{0,20}transformer|distribution\s+transformer|\btransformers?\b)\b"),
    ("motor_control_center", r"\b(motor\s+control\s+center|\bmcc\b)\b"),
    ("rmu_panel", r"\b(ring\s+main\s+unit|\brmu\b|vacuum\s+circuit\s+breaker|\bvcb\b)\b"),
    ("circuit_breaker", r"\b(molded\s+case\s+circuit\s+breaker|\bmccb\b|circuit\s+breakers?)\b"),
    ("harmonic_filter", r"\b(harmonic\s+filter|\bapfc\b)\b"),
    ("distribution_board", r"\b(distribution\s+board|double[- ]door\s+.*board)\b"),
    ("main_switchgear", r"\b(main\s+switchgear(?:\s+lineup)?|switchgear\s+lineup|lv\s+switchgear|480v\s+switchgear)\b"),
    ("crah_unit", r"\b(crah|computer\s+room\s+air|precision\s+cooling\s+unit)\b"),
    ("chiller", r"\b(magnetic\s+bearing\s+chiller|screw\s+chiller|chillers?)\b"),
    ("diesel_generator", r"\b(diesel\s+generator|standby\s+generator|gensets?|tier\s*4f\s+generator)\b"),
    ("fire_suppression", r"\b(fm[- ]?200|vesda|clean\s+agent|fire\s+suppression|co2\s+.*cylinder)\b"),
    ("seismic_bracing", r"\b(seismic\s+(?:zone\s*4\s+)?bracing|seismic\s+restraint|anchor\s*&\s*strut|steel\s+brackets?)\b"),
    ("industrial_motor", r"\b(induction\s+motor|tefc\s+.*motor|blower\s+motor|conveyor\s+motor|drive\s+motor|flameproof\s+.*motor|industrial\s+motors?|\bmotors?\b)\b"),
    ("industrial_pump", r"\b(centrifugal\s+pump|booster\s+pump|dosing\s+pump|sump\s+pump|feed\s+pump|circulation\s+pump|acid\s+transfer\s+pump|lube\s+oil\s+.*pump|lobe\s+pump|fire\s+fighting\s+.*pump|industrial\s+pumps?|\bpumps?\b)\b"),
    ("structural_plate", r"\b(steel\s+plate|structural\s+plate|vessel\s+plate|process\s+plate|tmt\s+rebar|i-beam|ismb|ismc|wide\s+flange\s+beam|channel\s+section|square\s+section|seamless\s+pipe)\b"),
)

_CATEGORY_DEFAULT_EQ_TYPE: dict[str, str] = {
    "Industrial Motors": "industrial_motor",
    "Industrial Pumps": "industrial_pump",
    "Standby Power Systems": "diesel_generator",
    "Fire & Life Safety": "fire_suppression",
    "Structural & Seismic Bracing": "seismic_bracing",
}

_KNOWN_UOM_MAP: dict[str, str] = {
    "unit": "unit", "units": "unit",
    "pc": "unit", "pcs": "unit", "piece": "unit", "pieces": "unit", "no": "unit", "nos": "unit",
    "set": "set", "sets": "set",
    "section": "section", "sections": "section",
    "panel": "panel", "panels": "panel",
    "assembly": "assembly", "assemblies": "assembly",
    "run": "run", "runs": "run",
    "cabinet": "cabinet", "cabinets": "cabinet",
    "lineup": "lineup", "lineups": "lineup",
    "zone": "zone", "zones": "zone",
    "skid": "skid", "skids": "skid",
    "breaker": "breaker", "breakers": "breaker",
    "transformer": "transformer", "transformers": "transformer",
    "motor": "unit", "motors": "unit",
    "pump": "unit", "pumps": "unit",
    "plate": "unit", "plates": "unit",
    "beam": "unit", "beams": "unit",
    "kit": "unit", "kits": "unit",
    "helmet": "unit", "helmets": "unit",
    "glove": "unit", "gloves": "unit",
    "boot": "unit", "boots": "unit",
    "tonne": "tonne", "tonnes": "tonne", "ton": "tonne", "tons": "tonne",
    "kg": "kg", "kgs": "kg",
    "meter": "m", "meters": "m", "m": "m",
}

_UOM_REGEX_ALT = "|".join(sorted((re.escape(k) for k in _KNOWN_UOM_MAP), key=len, reverse=True))


def infer_equipment_type(
    text: Optional[str],
    *,
    category: Optional[str] = None,
    sub_category: Optional[str] = None,
) -> Optional[str]:
    """Infer canonical functional equipment type, preferring authoritative sub_category metadata."""
    for candidate_txt in (sub_category, text):
        low = (candidate_txt or "").strip().lower()
        if not low:
            continue
        for eq_type, pattern in _EQUIPMENT_TAXONOMY:
            if re.search(pattern, low):
                return eq_type
    if category and category in _CATEGORY_DEFAULT_EQ_TYPE:
        return _CATEGORY_DEFAULT_EQ_TYPE[category]
    return None


def extract_product_description(query: str, *, category: Optional[str] = None) -> str:
    """Extract concise client-specified equipment description without discarding it for broad category."""
    q = " ".join((query or "").strip().split())
    if not q:
        return category or ""

    # Stop before multi-line or structured trailing constraint clauses
    head = re.split(
        r"\b(?:quantity|qty|maximum\s+total\s+budget|maximum\s+budget|max\s+budget|budget\s*(?:cap|limit|of|:)?|required\s+delivery|delivered\s+(?:before|by|on)|delivery\s*(?:deadline|date)|within\s+₹|under\s+₹|before\s+(?:202\d|\d{1,2}\s+[a-z]+|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|monday|tuesday|wednesday|thursday|friday))\b|evaluate\s+all\s+matching|this\s+is\s+a\s+read-only",
        q,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0]
    cleaned = re.sub(
        r"^(?:please\s+|can\s+you\s+)?(?:search\s+(?:the\s+)?(?:supabase\s+)?(?:ecosystem\s+)?(?:vendor\s+)?catalog\s+for\s+(?:alternative\s+)?(?:vendors?|suppliers?)\s+(?:of|for)\s+|"
        r"(?:find|source|need|want|buy|purchase|procure|order|require|quote\s+for|get)\s+(?:alternative\s+(?:vendors?|suppliers?)\s+(?:of|for)\s+|me\s+)?)"
        r"(?:\d{1,5}\s+(?:" + _UOM_REGEX_ALT + r")\s+(?:of\s+)?)?",
        "",
        head,
        flags=re.IGNORECASE,
    ).strip(" .,:;-")
    # Remove leading standalone numeric rating confusion only if left empty
    if cleaned and 3 <= len(cleaned) <= 120:
        # Take leading equipment noun phrase before dense comma-separated spec list if very long
        first_seg = cleaned.split(",")[0].strip(" .,:;-")
        if 4 <= len(first_seg) <= 90 and (
            infer_equipment_type(first_seg, category=category)
            or re.search(r"\b(motor|pump|steel|plate|switchgear|ats|transfer\s+switch|load\s+bank|busway|pdu|rpp|panel|chiller|crah|generator|suppression|bracing|helmet|harness|relay|plc|igbt)\b", first_seg.lower())
        ):
            return first_seg
        return cleaned[:90]
    return category or q[:80]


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
    has_switchgear_family = bool(
        re.search(
            r"\b(switchgear|main\s+switchgear|480v|4000a|3200a|ats|transfer\s+switch|load\s*bank|busway|busduct|panelboard|\brpp\b|rmu|vcb|mccb|\bmcc\b|\bpdu\b|distribution\s+board|transformer)\b",
            low,
        )
    )
    if re.search(r"\b(crah|magnetic\s+bearing\s+chiller|chillers?|hvac|cooling\s+unit)\b", low):
        return "Thermal & HVAC Cooling"
    if re.search(r"\b(diesel\s+generator|standby\s+generator|gensets?|standby\s+power)\b", low):
        return "Standby Power Systems"
    if re.search(r"\b(fm[- ]?200|vesda|clean\s+agent|fire\s+suppression)\b", low):
        return "Fire & Life Safety"
    if re.search(r"\b(seismic\s+(?:zone\s*4\s+)?bracing|seismic\s+restraint|anchor\s*&\s*strut)\b", low):
        return "Structural & Seismic Bracing"
    if re.search(r"\b(motor|motors|tefc|ie2|ie3|ie4|induction motor|hp motor)\b", low) and "motor control center" not in low:
        return "Industrial Motors"
    if re.search(r"\b(steel|plate|plates|beam|beams|rebar|tmt|ismb|ismc|ss\s*304|ss\s*316|e250|e350|a36|tensile)\b", low):
        return "Structural Steel"
    if re.search(r"\b(igbt|plc|relay|power supply|din[- ]?rail|sensor|transmitter|vfd|surge|switch|cable|electronic)\b", low) and not has_switchgear_family:
        return "Electronic Components"
    if re.search(r"\b(pump|pumps|centrifugal|booster|dosing|sump|lph|m3/h|lpm)\b", low):
        return "Industrial Pumps"
    if re.search(r"\b(helmet|harness|arc[- ]?flash|ppe|gloves|boots|scba|goggles|gas detector|loto|aed|safety)\b", low) and not has_switchgear_family:
        return "Safety Equipment"
    if has_switchgear_family:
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
    # e.g. "before December 15" / "by 15 Dec" / "15 March 2027"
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

    # Category, Equipment Type & Material ID
    new_cat = _detect_category(low, req.category)
    cat_changed = bool(req.category and new_cat and new_cat != req.category)
    req.category = new_cat

    m_mid = re.search(r"\b(ECO-MAT-\d{3}|MAT-\d{3})\b", q, re.IGNORECASE)
    if m_mid:
        req.material_id = m_mid.group(1).upper()

    q_eq_type = infer_equipment_type(q, category=req.category)
    if q_eq_type and (not req.equipment_type or q_eq_type != req.equipment_type):
        # Update only when query explicitly specifies a concrete equipment phrase (do not overwrite follow-ups with broad category fallback)
        explicit_phrase_eq = infer_equipment_type(q, category=None)
        if explicit_phrase_eq:
            req.equipment_type = explicit_phrase_eq
        elif not req.equipment_type:
            req.equipment_type = q_eq_type

    # Preserve client-specified product description separately from broad category
    if not req.product_name or cat_changed or infer_equipment_type(q, category=None):
        desc = extract_product_description(q, category=req.category)
        if desc:
            req.product_name = desc

    # Quantity & UOM: handle labeled ("Quantity: 4 sections") and inline ("4 sections of ...", "50 industrial motors")
    req.explicit_quantity_unrecognized = False
    m_qty_labeled = re.search(
        r"\b(?:required\s+)?(?:quantity|qty)\s*[:=-]\s*(\d{1,5})(?:\s+([a-z]+))?\b",
        low,
    )
    m_qty = re.search(
        r"(?:\b(?:need|want|buy|purchase|procure|order|require|quote\s+for|get)\s+)?"
        r"(?<![₹\.,])(\d{1,5})\b(?!\s*(?:hp|kw|v|kv|volt|volts|a|amp|amps|rpm|bar|psi|mm|cm|m3|lpm|lph|ka|kaic|%|months?|mos?|years?|yrs?|days?|cr(?:ore)?s?|lakh?s?|lac|k)\b)"
        r"(?:\s+(?!\d)[a-z0-9-]+){0,3}\s+"
        r"(" + _UOM_REGEX_ALT + r")\b",
        low,
    )
    if m_qty_labeled:
        q_num = int(m_qty_labeled.group(1))
        u_lbl = (m_qty_labeled.group(2) or "").strip()
        if u_lbl in _KNOWN_UOM_MAP:
            req.quantity = q_num
            req.unit = _KNOWN_UOM_MAP[u_lbl]
        elif not u_lbl:
            req.quantity = q_num
        else:
            # Explicit quantity stated with an unrecognized UOM -> never silently coerce to 1 unit
            req.quantity = None
            req.unit = u_lbl
            req.explicit_quantity_unrecognized = True
    elif m_qty:
        req.quantity = int(m_qty.group(1))
        u_raw = m_qty.group(2).lower()
        req.unit = _KNOWN_UOM_MAP.get(u_raw, u_raw.rstrip("s"))
    else:
        # Check for explicit numeric order with unknown trailing noun ("need 4 widgets", "procure 5 frobnitzes")
        m_unk_qty = re.search(
            r"\b(?:need|want|buy|purchase|procure|order|require)\s+(\d{1,5})\s+([a-z]{3,})\b",
            low,
        )
        if m_unk_qty and m_unk_qty.group(2) not in _KNOWN_UOM_MAP and m_unk_qty.group(2) not in (
            "alternative", "alternatives", "vendor", "vendors", "supplier", "suppliers", "industrial", "copper", "stainless", "mild",
            "sections", "panels", "units", "pcs", "pieces",
        ):
            # Ignore leading adjective + spec pattern like "need 50 415v" or "need 4 480v" unless followed by non-spec unknown UOM
            tok_after = m_unk_qty.group(2)
            if not re.match(r"^(?:hp|kw|kva|volt|amp|kaic|phase|inch|ton|tonne|kg|day|days|week|month|crore|lakh|three|single|heavy|high)$", tok_after):
                after_tok = low[m_unk_qty.end():]
                tail_slice = low[m_unk_qty.start():m_unk_qty.start() + 60]
                if after_tok.startswith(" of ") or not re.search(r"\b(" + _UOM_REGEX_ALT + r")\b", tail_slice):
                    req.quantity = None
                    req.unit = tok_after
                    req.explicit_quantity_unrecognized = True

    # Budget & Tax Basis (excl. GST vs incl. GST)
    if re.search(r"\b(?:excl(?:uding|\.)?|without|before|plus|ex[- ]?)\s*gst\b|\bgst\s+extra\b", low):
        req.budget_excludes_tax = True
    elif re.search(r"\b(?:incl(?:uding|\.)?|with)\s*gst\b", low):
        req.budget_excludes_tax = False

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
            r"(?:maximum\s+(?:total\s+)?budget|budget|within|under|max|at most|below|up to|limit)\s*(?:of|is|:)?\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac|k)?",
            low,
        )
        if not m_bud:
            m_bud = re.search(r"(?:₹|rs\.?|inr)\s*([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac|k)?", low)
        if m_bud:
            val = _parse_inr_value(m_bud.group(1), m_bud.group(2))
            if val:
                req.max_budget_inr = val

    # Delivery date or "earlier" request
    if re.search(r"\b(?:delivery|schedule)\b.{0,20}\bflexible\b|\bflexible\s+delivery\b", low):
        req.deadline_mandatory = False
    dt_parsed, _ = _parse_delivery_date(low, as_of_date)
    if dt_parsed:
        req.required_delivery_date = dt_parsed
        req.deadline_mandatory = True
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
    m_grade = re.search(r"\b(E250[AB]?|E350BR|E350|ASTM A36|Fe 550D|SS ?304L?|SS ?316L?|A516 Gr ?70)\b", q, re.IGNORECASE)
    if m_grade:
        req.material_grade = m_grade.group(1).upper()
        specs["grade"] = req.material_grade
    m_kaic = re.search(r"\b(\d{2,3})\s*ka(?:ic)?\b", low)
    if m_kaic:
        specs["kaic"] = int(m_kaic.group(1))

    # Extract bus material explicitly stated in technical requirements
    if re.search(r"\b(?:copper|cu)\s+(?:bus(?:bar)?|winding)\b|\bbus(?:\s+material)?\s*[:=-]?\s*copper\b", low):
        specs["bus_material"] = "copper"
    elif re.search(r"\balumin(?:u|i)um\s+(?:bus(?:bar)?|winding)\b|\bbus(?:\s+material)?\s*[:=-]?\s*alumin(?:u|i)um\b", low):
        specs["bus_material"] = "aluminum"

    req.specs = specs

    # Certifications & Compliance Standards
    if re.search(r"\bseismic(?:\s+zone)?\s*4\b|\bzone[- ]?4\s*(?:seismic|compliant|compliance)\b", low):
        if "Seismic Zone 4" not in req.required_certifications:
            req.required_certifications.append("Seismic Zone 4")
    for cert in (
        "UL 891", "UL 1008", "UL 1561", "UL 67", "UL 2200", "UL 268", "UL Listed", "FM Approved",
        "NFPA 110 Level 1", "NFPA 110", "NFPA 2001", "NFPA 70E",
        "ASHRAE 90.1", "AHRI 550/590", "IBC SDC-D", "PE Stamped", "Tier 4F",
        "IE3", "IE4", "CE", "UL", "ISI", "ISO 9001", "ROHS", "ATEX", "TUV", "CPRI",
    ):
        if cert == "UL" and any(c.startswith("UL ") for c in req.required_certifications):
            continue
        if cert == "NFPA 110" and "NFPA 110 Level 1" in req.required_certifications:
            continue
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

    # Essential field completeness check (asks clarification ONLY when essential attributes or quantity units cannot be resolved)
    missing: list[str] = []
    if req.explicit_quantity_unrecognized:
        missing.append(f"recognized quantity unit (received '{req.unit}')")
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
    if missing and (req.explicit_quantity_unrecognized or (not req.material_id and req.quantity is not None)):
        qty_desc = (
            f"**unrecognized quantity unit `{req.unit}`**"
            if req.explicit_quantity_unrecognized
            else f"**{req.quantity} {req.unit}(s)**"
        )
        req.clarifying_question = (
            f"I've noted {qty_desc} of **{req.product_name or req.category}**"
            + (f" within **₹{req.max_budget_inr:,}**" if req.max_budget_inr else "")
            + (f" delivered before **{req.required_delivery_date}**" if req.required_delivery_date else "")
            + f". Before I search and rank vendors accurately, could you confirm the essential **{', '.join(missing)}**?"
        )
    else:
        req.clarifying_question = None

    return req
