"""Shared Indian Rupee (INR) and DD-MM-YYYY formatting utilities.

All monetary values in the backend are stored as integer rupees (never floats for
project/PO/BOM/bid amounts). LLM API billing estimates (in USD) are converted to
INR via the configurable USD_INR_RATE environment variable.
"""
from __future__ import annotations

import math
import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Optional, Union

NumberLike = Union[int, float, Decimal]

_ISO_DATE_RE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")


def _group_indian_integer(int_str: str) -> str:
    """Format a non-negative integer digit string with Indian grouping (3,2,2,...)."""
    if len(int_str) <= 3:
        return int_str
    last3 = int_str[-3:]
    rest = int_str[:-3]
    groups: list[str] = []
    while len(rest) > 2:
        groups.append(rest[-2:])
        rest = rest[:-2]
    if rest:
        groups.append(rest)
    groups.reverse()
    return ",".join(groups) + "," + last3


def _strip_trailing_zeros(val: float, max_decimals: int = 2) -> str:
    s = f"{val:.{max_decimals}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s


def format_inr(
    amount: Optional[NumberLike],
    *,
    compact: bool = False,
    decimals: int = 0,
    signed: bool = False,
) -> str:
    """Format an INR amount with Indian digit grouping or compact Indian units (L / Cr).

    Examples:
      format_inr(0) -> "₹0"
      format_inr(145000000) -> "₹14,50,00,000"
      format_inr(1250000, compact=True) -> "₹12.5 L"
      format_inr(145000000, compact=True) -> "₹14.5 Cr"
      format_inr(-1250000) -> "-₹12,50,000"
      format_inr(-1250000, compact=True) -> "-₹12.5 L"
      format_inr(125000.5, decimals=2) -> "₹1,25,000.50"
    """
    if amount is None:
        return "Data not available"
    if isinstance(amount, float) and (math.isnan(amount) or math.isinf(amount)):
        return "Data not available"

    dec = Decimal(str(amount))
    is_neg = dec < 0
    abs_dec = abs(dec)

    prefix = "-" if is_neg else ("+" if (signed and abs_dec > 0) else "")

    if compact:
        abs_val = float(abs_dec)
        if abs_val >= 1e7:
            cr = abs_val / 1e7
            return f"{prefix}₹{_strip_trailing_zeros(cr, max_decimals=2)} Cr"
        if abs_val >= 1e5:
            lakh = abs_val / 1e5
            return f"{prefix}₹{_strip_trailing_zeros(lakh, max_decimals=2)} L"
        # Below 1 lakh: show full Indian-grouped rupees
        return format_inr(amount, compact=False, decimals=decimals, signed=signed)

    if decimals > 0:
        quant = Decimal("1." + ("0" * decimals))
        rounded = abs_dec.quantize(quant, rounding=ROUND_HALF_UP)
        int_part, frac_part = f"{rounded:.{decimals}f}".split(".")
        grouped = _group_indian_integer(int_part)
        return f"{prefix}₹{grouped}.{frac_part}"

    rounded_int = int(abs_dec.quantize(Decimal("1"), rounding=ROUND_HALF_UP))
    grouped = _group_indian_integer(str(rounded_int))
    return f"{prefix}₹{grouped}"


def format_inr_compact(amount: Optional[NumberLike], *, signed: bool = False) -> str:
    """Convenience wrapper for compact Indian rupee labels (Lakh / Crore)."""
    return format_inr(amount, compact=True, signed=signed)


def format_indian_date(value: Optional[str]) -> str:
    """Convert any ISO YYYY-MM-DD date(s) inside a string to Indian DD-MM-YYYY format.

    Leaves non-ISO values (e.g. 'Data not available', 'Not ordered', 'TBD') untouched.
    """
    if not value:
        return "Data not available"
    return _ISO_DATE_RE.sub(lambda m: f"{m.group(3)}-{m.group(2)}-{m.group(1)}", str(value))


def format_date_range_indian(earliest: str, likely: str, latest: str) -> str:
    """Format an earliest/likely/latest range in DD-MM-YYYY."""
    return (
        f"{format_indian_date(earliest)} to {format_indian_date(latest)} "
        f"(likely {format_indian_date(likely)})"
    )


def usd_to_inr(usd_amount: float, usd_inr_rate: float = 84.0) -> float:
    """Convert an external USD LLM billing figure to INR at the configured rate."""
    return round(float(usd_amount) * float(usd_inr_rate), 4)
