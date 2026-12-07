"""Natural-language floor completion parser and SQLite-backed progress updater."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

from src.storage.db import StateStore
from src.storage.pg_workspace import ws_read_json

_ORDINAL_WORDS = {
    "first": 1,
    "1st": 1,
    "ground": 1,
    "second": 2,
    "2nd": 2,
    "third": 3,
    "3rd": 3,
    "fourth": 4,
    "4th": 4,
    "fifth": 5,
    "5th": 5,
    "sixth": 6,
    "6th": 6,
    "seventh": 7,
    "7th": 7,
}

_FLOOR_CODE_RE = re.compile(r"\bflr[-_ ]?(0?\d{1,2}|roof)\b", re.IGNORECASE)
_FLOOR_NUM_BEFORE_RE = re.compile(r"\b(\d{1,2})(?:st|nd|rd|th)?\s+floor\b", re.IGNORECASE)
_FLOOR_NUM_AFTER_RE = re.compile(r"\bfloor\s*(?:#|no\.?\s*)?(\d{1,2})\b", re.IGNORECASE)
_FLOOR_WORD_BEFORE_RE = re.compile(
    r"\b(first|second|third|fourth|fifth|sixth|seventh|ground)\s+floor\b",
    re.IGNORECASE,
)
_ROOF_RE = re.compile(r"\b(roof(?:top)?|flr[-_ ]?roof)\b", re.IGNORECASE)

_PCT_RE = re.compile(r"(-?\d+(?:\.\d+)?)\s*(?:%|percent(?:age)?\b)", re.IGNORECASE)
_TO_NUM_PCT_RE = re.compile(
    r"\b(?:till|to|at|until|upto|up\s+to|by)\s+(-?\d+(?:\.\d+)?)\s*(?:%|percent)?\b",
    re.IGNORECASE,
)

_UPDATE_VERB_RE = re.compile(
    r"\b(update|set|mark|record|log|make|change|revise|completed|complete|finished|done|built|reached)\b",
    re.IGNORECASE,
)
_FULL_COMPLETE_RE = re.compile(
    r"\b(completed?\s+fully|fully\s+completed?|100\s*%|100\s+percent|completely\s+done|"
    r"totally\s+completed?|all\s+done|fully\s+built|is\s+finished|is\s+completed?|has\s+been\s+completed|"
    r"mark\s+(?:as\s+)?(?:complete|completed|done|built|finished))\b",
    re.IGNORECASE,
)
_QUESTION_PREFIX_RE = re.compile(
    r"^\s*(?:is|are|was|were|what|which|how|why|when|where|who|can|could|does|do|did|tell\s+me|show\s+me|check)\b",
    re.IGNORECASE,
)
_IMPERATIVE_UPDATE_RE = re.compile(
    r"\b(update|set|mark|record|log|make\s+it|change)\b",
    re.IGNORECASE,
)


@dataclass
class FloorProgressCommand:
    floor_id: Optional[str]
    raw_floor_label: str
    pct_complete: Optional[float]
    is_valid: bool
    error_message: Optional[str] = None


def extract_floor_id_from_text(text: str) -> tuple[Optional[str], str]:
    """Extract canonical floor_id (FLR-01..FLR-06, FLR-ROOF) or out-of-range label."""
    if not text:
        return None, ""
    mc = _FLOOR_CODE_RE.search(text)
    if mc:
        tok = mc.group(1).upper()
        if tok == "ROOF":
            return "FLR-ROOF", "Roof"
        num = int(tok)
        if 1 <= num <= 6:
            return f"FLR-{num:02d}", f"Floor {num}"
        if num == 7:
            return "FLR-ROOF", "Roof"
        return None, f"Floor {num}"

    if _ROOF_RE.search(text):
        return "FLR-ROOF", "Roof"

    mw = _FLOOR_WORD_BEFORE_RE.search(text)
    if mw:
        num = _ORDINAL_WORDS[mw.group(1).lower()]
        if 1 <= num <= 6:
            return f"FLR-{num:02d}", f"Floor {num}"
        return "FLR-ROOF", "Roof"

    mb = _FLOOR_NUM_BEFORE_RE.search(text)
    if mb:
        num = int(mb.group(1))
        if 1 <= num <= 6:
            return f"FLR-{num:02d}", f"Floor {num}"
        if num == 7:
            return "FLR-ROOF", "Roof"
        return None, f"Floor {num}"

    ma = _FLOOR_NUM_AFTER_RE.search(text)
    if ma:
        num = int(ma.group(1))
        if 1 <= num <= 6:
            return f"FLR-{num:02d}", f"Floor {num}"
        if num == 7:
            return "FLR-ROOF", "Roof"
        return None, f"Floor {num}"

    return None, ""


def parse_floor_progress_update(text: str) -> Optional[FloorProgressCommand]:
    """Detect whether the user is instructing Amber to update a floor's completion %."""
    clean = (text or "").strip()
    if not clean:
        return None

    low = clean.lower()
    # Ignore unrelated reports, budget alerts, vendor quotes, or multi-floor queries
    if re.search(r"\b(report|pdf|docx|bid|bids|budget|quote|price|compare|cost|rupee|inr)\b", low):
        return None
    if re.search(r"\b(which floors?|how many floors?|all floors?)\b", low):
        return None

    floor_id, floor_label = extract_floor_id_from_text(clean)
    if not floor_label:
        return None

    # Ignore genuine questions unless explicit imperative update verb is present ("... update it")
    has_imperative = bool(_IMPERATIVE_UPDATE_RE.search(clean))
    if ("?" in clean or _QUESTION_PREFIX_RE.match(clean)) and not has_imperative:
        return None

    if not _UPDATE_VERB_RE.search(clean):
        return None

    pct: Optional[float] = None
    pct_match = _PCT_RE.search(clean)
    if pct_match:
        pct = float(pct_match.group(1))
    else:
        to_match = _TO_NUM_PCT_RE.search(clean)
        if to_match:
            pct = float(to_match.group(1))
        elif _FULL_COMPLETE_RE.search(clean):
            pct = 100.0

    # Handle imperative phrases without an explicit %, e.g. "3rd floor is completed" -> 100%
    if pct is None:
        if re.search(r"\b(is|was|been|mark\s+(?:as\s+)?)\s+(?:completed|complete|done|finished|built)\b", low):
            pct = 100.0
        else:
            return None

    if floor_id is None:
        return FloorProgressCommand(
            floor_id=None,
            raw_floor_label=floor_label,
            pct_complete=pct,
            is_valid=False,
            error_message=(
                f"{floor_label} is not in Project Alpha. Available levels are Floor 1 to Floor 6 "
                f"(FLR-01 to FLR-06) and Roof (FLR-ROOF)."
            ),
        )

    if pct < 0.0 or pct > 100.0:
        return FloorProgressCommand(
            floor_id=floor_id,
            raw_floor_label=floor_label,
            pct_complete=pct,
            is_valid=False,
            error_message="Completion percentage must be between 0% and 100%.",
        )

    return FloorProgressCommand(
        floor_id=floor_id,
        raw_floor_label=floor_label,
        pct_complete=round(pct, 1),
        is_valid=True,
    )


def _derive_floor_status(pct_complete: float) -> tuple[str, str]:
    if pct_complete >= 100.0:
        return "BUILT", "Built"
    if pct_complete > 0.0:
        return "IN_PROGRESS", "In progress"
    return "REMAINING", "Remaining"


def merge_floors_with_updates(
    base_floors: list[dict[str, Any]],
    updates: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Overlay persisted SQLite floor updates onto baseline `floors.json` records."""
    by_id = {str(u["floor_id"]).upper(): u for u in (updates or []) if u.get("floor_id")}
    if not by_id:
        return [dict(f) for f in base_floors]

    merged: list[dict[str, Any]] = []
    for f in base_floors:
        item = dict(f)
        fid = str(item.get("floor_id", "")).upper()
        ov = by_id.get(fid)
        if ov:
            pct = float(ov.get("pct_complete", item.get("pct_complete", 0.0)))
            status, plain_status = _derive_floor_status(pct)
            item["pct_complete"] = pct
            item["status"] = status
            item["plain_status"] = plain_status
            if "work_done" in ov and ov["work_done"]:
                item["work_done"] = list(ov["work_done"])
            if "work_remaining" in ov:
                item["work_remaining"] = list(ov["work_remaining"])
            if pct >= 100.0:
                item["work_remaining"] = []
                item["linked_delay_ids"] = []
        merged.append(item)
    return merged


def apply_floor_progress_update(
    *,
    store: StateStore,
    data_dir: Path,
    session_id: str,
    floor_id: str,
    pct_complete: float,
    note: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Persist a floor completion update in SQLite and return (previous_floor, updated_floor)."""
    base_floors: list[dict[str, Any]] = ws_read_json(data_dir, "floors.json", []) or []
    existing_updates = store.list_floor_progress_updates(session_id)
    current_floors = merge_floors_with_updates(base_floors, existing_updates)

    norm_fid = floor_id.strip().upper()
    prev_floor = next((f for f in current_floors if str(f.get("floor_id", "")).upper() == norm_fid), None)
    if not prev_floor:
        raise ValueError(f"Unknown floor {floor_id}")

    pct = round(max(0.0, min(100.0, float(pct_complete))), 1)
    status, plain_status = _derive_floor_status(pct)
    base_floor = next((f for f in base_floors if str(f.get("floor_id", "")).upper() == norm_fid), prev_floor)

    work_done = list(prev_floor.get("work_done") or [])
    update_line = f"User progress update recorded: {prev_floor['short_label']} completion set to {pct:.0f}% ({plain_status})."
    work_done = [w for w in work_done if not w.startswith("User progress update recorded:")]
    work_done.append(update_line)

    if pct >= 100.0:
        work_remaining: list[str] = []
    else:
        work_remaining = list(base_floor.get("work_remaining") or prev_floor.get("work_remaining") or [])
        if not work_remaining:
            rem_pct = max(0.0, 100.0 - pct)
            work_remaining = [f"Complete remaining {rem_pct:.0f}% scope and closeout checks"]

    store.upsert_floor_progress_update(
        session_id=session_id,
        floor_id=norm_fid,
        pct_complete=pct,
        status=status,
        plain_status=plain_status,
        work_done=work_done,
        work_remaining=work_remaining,
        note=note,
    )

    updated_floors = merge_floors_with_updates(base_floors, store.list_floor_progress_updates(session_id))
    updated_floor = next(f for f in updated_floors if str(f.get("floor_id", "")).upper() == norm_fid)
    return prev_floor, updated_floor


def adjust_overall_pct_for_floor_updates(
    *,
    base_overall_pct: float,
    base_floors: list[dict[str, Any]],
    merged_floors: list[dict[str, Any]],
) -> float:
    """Proportionally shift overall project completion when floor updates differ from baseline."""
    if not base_floors or not merged_floors:
        return base_overall_pct
    base_avg = sum(float(f.get("pct_complete", 0.0)) for f in base_floors) / len(base_floors)
    curr_avg = sum(float(f.get("pct_complete", 0.0)) for f in merged_floors) / len(merged_floors)
    if abs(curr_avg - base_avg) < 1e-6:
        return base_overall_pct
    if curr_avg > base_avg:
        denom = max(1e-6, 100.0 - base_avg)
        ratio = min(1.0, (curr_avg - base_avg) / denom)
        return round(min(100.0, base_overall_pct + (100.0 - base_overall_pct) * ratio), 1)
    denom = max(1e-6, base_avg)
    ratio = max(0.0, curr_avg / denom)
    return round(max(0.0, base_overall_pct * ratio), 1)


def summarize_floor_levels_phrase(floor_rows: list[Any]) -> str:
    """Summarize built and active in-progress floors concisely from merged floor rows."""
    built = [f.short_label for f in floor_rows if not getattr(f, "is_roof", False) and f.status == "BUILT"]
    in_prog = [
        f"{f.short_label} at {f.pct_complete:.0f}%"
        for f in floor_rows
        if f.status == "IN_PROGRESS"
    ]
    built_part = ", ".join(built) if built else "no floors"
    if in_prog:
        return f"{built_part} built; {', '.join(in_prog)} in progress"
    return f"{built_part} built; no floors currently in progress"

