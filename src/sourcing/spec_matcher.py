"""Deterministic unit-normalized Technical Specification Matching engine.

Classifications:
  - EXACT_MATCH: satisfies every mandatory technical requirement
  - COMPATIBLE_MATCH: satisfies mandatory constraints (including via exact unit conversions e.g. 3.73 kW == 5 HP) with minor optional diffs
  - ALTERNATIVE_PRODUCT: approved/category alternative requiring client technical review
  - INCOMPATIBLE: fails one or more mandatory technical constraints
Never assumes missing specs match (tracks `unverified_specs`) or recommends incompatible items.
"""
from __future__ import annotations

import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from src.sourcing.requirement_parser import PurchaseRequirement


class SpecMatchResult(BaseModel):
    classification: Literal["EXACT_MATCH", "COMPATIBLE_MATCH", "ALTERNATIVE_PRODUCT", "INCOMPATIBLE"]
    classification_label: str = "Compatible match"
    explanation_summary: str = ""
    spec_score_pct: float = Field(..., ge=0.0, le=100.0)
    matched_specs: list[str] = Field(default_factory=list)
    optional_differences: list[str] = Field(default_factory=list)
    failed_mandatory_specs: list[str] = Field(default_factory=list)
    unverified_specs: list[str] = Field(default_factory=list)


def format_spec_classification_label(classification: str, unverified_specs: Optional[list[str]] = None) -> str:
    """Map internal classification enum to human-readable UI procurement label."""
    if classification == "INCOMPATIBLE":
        return "Does not meet requirements"
    if classification == "ALTERNATIVE_PRODUCT":
        return "Compatible alternative"
    if classification == "EXACT_MATCH":
        return "Exact match"
    if unverified_specs:
        return "Specification needs confirmation"
    return "Compatible match"


def normalize_quantity_unit(value: float, unit: str) -> tuple[float, str]:
    """Normalize physical engineering units cleanly before comparison."""
    u = (unit or "").strip().lower()
    if u == "hp":
        return round(value * 0.7457, 3), "kw"
    if u == "kw":
        return round(value, 3), "kw"
    if u == "w":
        return round(value / 1000.0, 4), "kw"
    if u == "kv":
        return round(value * 1000.0, 2), "v"
    if u == "v":
        return round(value, 2), "v"
    if u == "mm":
        return round(value, 3), "mm"
    if u == "cm":
        return round(value * 10.0, 3), "mm"
    if u == "m":
        return round(value * 1000.0, 3), "mm"
    if u == "g":
        return round(value / 1000.0, 4), "kg"
    if u == "kg":
        return round(value, 3), "kg"
    if u in ("tonne", "ton", "tonnes", "tons"):
        return round(value * 1000.0, 3), "kg"
    if u == "lpm":
        return round(value * 0.06, 3), "m3h"
    if u == "m3h":
        return round(value, 3), "m3h"
    if u == "psi":
        return round(value * 0.0689476, 3), "bar"
    if u == "kpa":
        return round(value * 0.01, 3), "bar"
    if u == "bar":
        return round(value, 3), "bar"
    return value, u


def _extract_power_kw(specs: dict[str, Any]) -> Optional[float]:
    if "power_kw" in specs and specs["power_kw"] is not None:
        return float(specs["power_kw"])
    if "power_hp" in specs and specs["power_hp"] is not None:
        return round(float(specs["power_hp"]) * 0.7457, 3)
    return None


def _norm_str(val: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(val or "").lower())


def match_sku_specifications(
    req: PurchaseRequirement,
    sku: dict[str, Any],
    *,
    is_substitute_material: bool = False,
) -> SpecMatchResult:
    """Compare client requirement specs against a vendor SKU with unit conversion & strict gate enforcement."""
    sku_specs = dict(sku.get("specifications") or {})
    matched: list[str] = []
    opt_diffs: list[str] = []
    failed: list[str] = []
    unverified: list[str] = []

    req_specs = dict(req.specs or {})

    # 0. Direct category guard (never mix unrelated product names/categories)
    if req.category and sku.get("category") and req.category.lower() != str(sku.get("category")).lower():
        failed.append(f"Category mismatch ({sku.get('category')} != required {req.category})")
        return SpecMatchResult(
            classification="INCOMPATIBLE",
            spec_score_pct=0.0,
            failed_mandatory_specs=failed,
        )

    # 1. Power equivalence check (HP <-> kW <-> W with +-3% nominal industrial rating tolerance, e.g. 5 HP ~= 3.7-3.73 kW)
    req_kw = _extract_power_kw(req_specs)
    sku_kw = _extract_power_kw(sku_specs)
    if req_kw is not None:
        if sku_kw is None:
            unverified.append("power rating (HP/kW) missing in vendor catalog")
        else:
            rel_diff = abs(sku_kw - req_kw) / max(0.1, req_kw)
            if rel_diff <= 0.035:
                matched.append(f"power (~{req_kw:.2f} kW / {sku_kw:.2f} kW)")
                if "power_hp" in req_specs and "power_hp" not in sku_specs:
                    opt_diffs.append(f"Vendor states {sku_kw} kW (unit-converted match to {req_specs['power_hp']} HP)")
            else:
                failed.append(f"Power mismatch: vendor supplies {sku_kw} kW (~{sku_kw/0.7457:.1f} HP) vs required {req_kw:.2f} kW (~{req_kw/0.7457:.1f} HP)")

    # 2. Voltage / Current / Flow / Pressure / Thickness / Tolerance / Tensile numeric checks
    if req_specs.get("voltage_v") is not None:
        rv = float(req_specs["voltage_v"])
        sv = sku_specs.get("voltage_v")
        if sv is None:
            unverified.append("voltage rating")
        elif abs(float(sv) - rv) / max(1.0, rv) <= 0.05:
            matched.append(f"voltage ({sv}V)")
        else:
            failed.append(f"Voltage mismatch: vendor {sv}V vs required {rv:g}V")

    if req_specs.get("current_a") is not None:
        ra = float(req_specs["current_a"])
        sa = sku_specs.get("current_a")
        if sa is None:
            unverified.append("current rating (A)")
        elif float(sa) >= ra:
            matched.append(f"current ({sa}A >= {ra:g}A)")
        else:
            failed.append(f"Current capacity too low: {sa}A < {ra:g}A")

    if req_specs.get("kaic") is not None:
        rk = int(req_specs["kaic"])
        sk = sku_specs.get("kaic")
        if sk is None:
            unverified.append("kAIC fault interrupting rating")
        elif int(sk) >= rk:
            matched.append(f"interrupting rating ({sk} kAIC >= {rk} kAIC)")
        else:
            failed.append(f"Short-circuit kAIC rating {sk} < required {rk} kAIC")

    if req_specs.get("flow_rate_m3h") is not None or req_specs.get("flow_rate_lpm") is not None:
        rf = float(req_specs["flow_rate_m3h"]) if req_specs.get("flow_rate_m3h") is not None else round(float(req_specs["flow_rate_lpm"]) * 0.06, 3)
        sf = sku_specs.get("flow_rate_m3h")
        if sf is None and sku_specs.get("flow_rate_lpm") is not None:
            sf = round(float(sku_specs["flow_rate_lpm"]) * 0.06, 3)
        if sf is None:
            unverified.append("flow rate")
        elif float(sf) >= rf * 0.95:
            matched.append(f"flow rate ({sf} m3/h)")
        else:
            failed.append(f"Insufficient flow rate: {sf} m3/h < required {rf} m3/h")

    if req_specs.get("pressure_bar") is not None:
        rp = float(req_specs["pressure_bar"])
        sp = sku_specs.get("pressure_bar")
        if sp is None:
            unverified.append("pressure rating (bar)")
        elif float(sp) >= rp * 0.95:
            matched.append(f"pressure ({sp} bar)")
        else:
            failed.append(f"Insufficient pressure rating: {sp} bar < required {rp} bar")

    if req_specs.get("thickness_mm") is not None:
        rt = float(req_specs["thickness_mm"])
        st = sku_specs.get("thickness_mm")
        if st is None:
            unverified.append("thickness (mm)")
        elif abs(float(st) - rt) <= 0.5:
            matched.append(f"thickness ({st}mm)")
        else:
            failed.append(f"Thickness mismatch: {st}mm vs required {rt}mm")

    if req_specs.get("tensile_mpa_min") is not None:
        rtm = float(req_specs["tensile_mpa_min"])
        stm = sku_specs.get("tensile_mpa_min")
        if stm is None:
            unverified.append("minimum tensile strength (MPa)")
        elif float(stm) >= rtm:
            matched.append(f"tensile strength ({stm} MPa >= {rtm:g} MPa)")
        else:
            failed.append(f"Tensile strength {stm} MPa below required {rtm:g} MPa")

    if req_specs.get("tolerance_pct") is not None:
        rtol = float(req_specs["tolerance_pct"])
        stol = sku_specs.get("tolerance_pct")
        if stol is None:
            unverified.append("tolerance (%)")
        elif float(stol) <= rtol:
            matched.append(f"tolerance (±{stol}% <= ±{rtol}%)")
        else:
            failed.append(f"Tolerance ±{stol}% looser than required ±{rtol}%")

    # 3. Categorical & Efficiency Checks (IE4 strictly exceeds IE3, E350 exceeds E250 if compatible)
    if req_specs.get("phase"):
        sph = sku_specs.get("phase")
        if not sph:
            unverified.append("phase")
        elif _norm_str(sph) == _norm_str(req_specs["phase"]):
            matched.append(f"phase ({sph})")
        else:
            failed.append(f"Phase mismatch: {sph} vs required {req_specs['phase']}")

    eff_rank = {"IE1": 1, "IE2": 2, "IE3": 3, "IE4": 4}
    if req_specs.get("efficiency_class"):
        req_eff = str(req_specs["efficiency_class"]).upper()
        sku_eff = str(sku_specs.get("efficiency_class") or "").upper()
        if not sku_eff:
            unverified.append("efficiency class")
        elif sku_eff == req_eff:
            matched.append(f"efficiency ({sku_eff})")
        elif eff_rank.get(sku_eff, 0) > eff_rank.get(req_eff, 0):
            matched.append(f"efficiency ({sku_eff} exceeds {req_eff})")
            opt_diffs.append(f"Higher efficiency tier {sku_eff} vs required {req_eff}")
        else:
            failed.append(f"Efficiency {sku_eff} below mandatory {req_eff}")

    if req_specs.get("bus_material"):
        s_bus = sku_specs.get("bus_material")
        if not s_bus:
            unverified.append("bus material")
        elif _norm_str(s_bus) == _norm_str(req_specs["bus_material"]):
            matched.append(f"bus material ({s_bus})")
        else:
            failed.append(f"Bus material mismatch: {s_bus} vs required {req_specs['bus_material']}")

    if req_specs.get("grade") or req.material_grade:
        rg = req_specs.get("grade") or req.material_grade
        sg = sku_specs.get("grade") or sku.get("material_grade")
        if not sg:
            unverified.append("material grade")
        elif _norm_str(sg) == _norm_str(rg):
            matched.append(f"grade ({sg})")
        elif is_substitute_material:
            opt_diffs.append(f"Alternative grade {sg} vs requested {rg}")
        else:
            failed.append(f"Material grade mismatch: {sg} vs required {rg}")

    # 4. Certifications & Standards checks
    sku_certs_norm = {_norm_str(c) for c in (sku.get("certifications") or [])}
    for rc in req.required_certifications:
        if _norm_str(rc) in sku_certs_norm:
            matched.append(f"cert:{rc}")
        elif rc.upper() in ("IE3", "IE4") and eff_rank.get(str(sku_specs.get("efficiency_class") or "").upper(), 0) >= eff_rank.get(rc.upper(), 0):
            matched.append(f"cert:{rc}")
        else:
            if not sku_certs_norm:
                unverified.append(f"certification {rc}")
            else:
                failed.append(f"Missing required certification: {rc}")

    # 5. Optional attribute differences (RPM / mounting) when non-failing
    if req_specs.get("rpm") and sku_specs.get("rpm") and abs(int(sku_specs["rpm"]) - int(req_specs["rpm"])) > 100:
        opt_diffs.append(f"RPM {sku_specs['rpm']} vs {req_specs['rpm']}")

    if failed:
        return SpecMatchResult(
            classification="INCOMPATIBLE",
            classification_label=format_spec_classification_label("INCOMPATIBLE"),
            explanation_summary="; ".join(failed),
            spec_score_pct=max(0.0, round(100.0 * len(matched) / max(1, len(matched) + len(failed) + len(unverified)), 1)),
            matched_specs=matched,
            optional_differences=opt_diffs,
            failed_mandatory_specs=failed,
            unverified_specs=unverified,
        )

    if not req.category and not req.material_id and not req_specs:
        failed.append("No target product category, material ID, or technical specifications provided")
        return SpecMatchResult(
            classification="INCOMPATIBLE",
            classification_label=format_spec_classification_label("INCOMPATIBLE"),
            explanation_summary="; ".join(failed),
            spec_score_pct=0.0,
            failed_mandatory_specs=failed,
        )

    total_checks = max(1, len(matched) + len(unverified))
    score = round(100.0 * len(matched) / total_checks, 1) if (matched or unverified) else 0.0
    if is_substitute_material:
        cls = "ALTERNATIVE_PRODUCT"
    elif opt_diffs or unverified or not matched:
        if not matched and not unverified:
            unverified.append("detailed technical specifications not specified in request")
        cls = "COMPATIBLE_MATCH"
    else:
        cls = "EXACT_MATCH"

    cls_lbl = format_spec_classification_label(cls, unverified)
    exp_bits: list[str] = []
    if matched:
        exp_bits.append(f"Matches: {', '.join(matched[:4])}")
    if opt_diffs:
        exp_bits.append(f"Differences: {', '.join(opt_diffs[:2])}")
    if unverified:
        exp_bits.append(f"Needs confirmation: {', '.join(unverified[:2])}")

    return SpecMatchResult(
        classification=cls,
        classification_label=cls_lbl,
        explanation_summary=" | ".join(exp_bits),
        spec_score_pct=score,
        matched_specs=matched,
        optional_differences=opt_diffs,
        failed_mandatory_specs=[],
        unverified_specs=unverified,
    )
