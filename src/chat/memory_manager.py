"""Persistent user- & conversation-scoped memory manager for Amber Computer.

Ensures Amber preserves business context across multi-turn follow-ups, MCP/backend
restarts, browser refreshes, and Gemini <-> Groq provider fallbacks without leaking
memory across users or conversations.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any, Optional

from src.schemas.chat import ChatQueryResponse, ConversationMemoryState
from src.schemas.common import utc_now_iso
from src.storage.db import StateStore

_FOLLOWUP_PRONOUN_RE = re.compile(
    r"\b(it|its|this|that|them|they|their|these|those|this vendor|this supplier|this material|that vendor|that material|"
    r"affected\s+material|the\s+material|delayed\s+material|this\s+risk|recommended\s+(?:vendor|supplier|option|alternative)|"
    r"these\s+(?:two|2|three|3)?\s*(?:vendors?|suppliers?|options?|recommendations?|offers?)|"
    r"those\s+(?:two|2|three|3)?\s*(?:vendors?|suppliers?|options?|recommendations?|offers?)|"
    r"the\s+two\s+(?:vendors?|suppliers?|options?|recommendations?)|"
    r"this\s+(?:offer|order|po|recommendation|option)|selected\s+(?:vendor|offer|po)|"
    r"(?:first|1st|second|2nd|third|3rd)\s+(?:recommendation|option|offer|vendor)|"
    r"(?:previous|prior)\s+material|same\s+specifications?|"
    r"(?:meet|satisfy|comply\s+with).{0,25}(?:project\s+)?(?:criteria|requirements?|specs?)|"
    r"on\s+time|deliver\s+on\s+time|provide\s+the\s+materials|exceeding\s+(?:the\s+)?budget|"
    r"another way|other way|alternative|alternatives|other vendors?|better vendor|which one|which vendor|which risk|"
    r"missing approvals?|resolve first|without increasing|budget[- ]?neutral|"
    r"mitigat(?:e|ion|ions|ing)|remediat(?:e|ion)|countermeasures?|"
    r"(?:first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+risk|"
    r"first vendor|last vendor|top vendor|lowest|worst|poorest|bottom|performing poorly|lowest-performing|"
    r"prioritize|caused|why is|compare them|compare|same material|what about|earlier|tomorrow|sooner|faster|"
    r"within (?:our )?budget|cheaper|better\s+price|recommend|recommendation|send it|send them|approve it|yes send)\b",
    re.IGNORECASE,
)

_ID_RE = re.compile(
    r"\b((?:MAT|VND|PKG|FLR|DLY|SUB|APR)-\d{3,4}|FLR-ROOF|PO-\d{4}-\d{3,4}|PKG-[A-Z0-9-]+|RFQ-[A-Z0-9]+)\b",
    re.IGNORECASE,
)

_INR_BUDGET_RE = re.compile(
    r"(?:budget|under|within|cap|max|below|at most|limit)\s*(?:of|is|:)?\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac|k)?",
    re.IGNORECASE,
)


def _dedup_tail(seq: list[str], additions: list[str], limit: int = 8) -> list[str]:
    """Keep order with most-recent additions prioritized (for pronoun/context resolution)."""
    out: list[str] = []
    for item in additions + seq:
        clean = str(item or "").strip()
        if clean and clean not in out:
            out.append(clean)
        if len(out) >= limit:
            break
    return out


def _parse_inr_match(num_str: str, unit_str: Optional[str]) -> Optional[int]:
    try:
        val = float(num_str.replace(",", ""))
    except ValueError:
        return None
    u = (unit_str or "").lower()
    if u.startswith("cr"):
        val *= 10_000_000
    elif u.startswith(("lakh", "lac")):
        val *= 100_000
    elif u == "k":
        val *= 1_000
    res = int(round(val))
    return res if res >= 1000 else None


_NUMBER_WORDS: dict[str, int] = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "thirteen": 13, "fourteen": 14, "fifteen": 15,
    "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19, "twenty": 20,
    "twenty-one": 21, "twenty-five": 25, "thirty": 30,
}

_PLURAL_CONTEXT_RE = re.compile(
    r"\b(?:all\s+of\s+them|both\s+of\s+them|these\s+(?:materials?|items?|products?|vendors?|suppliers?|ones?)|"
    r"those\s+(?:materials?|items?|products?|vendors?|suppliers?|ones?)|"
    r"them|they|their\s+(?:vendors?|suppliers?|materials?|delays?))\b",
    re.IGNORECASE,
)

_SINGULAR_CONTEXT_RE = re.compile(
    r"\b(?:this\s+(?:material|item|product|vendor|supplier|po|order|offer)|"
    r"that\s+(?:material|item|product|vendor|supplier|po|order|offer|one)|"
    r"(?:the\s+)?(?:affected|delayed|referenced|same)\s+material|"
    r"its?\b|it\b)\b",
    re.IGNORECASE,
)


def _parse_word_or_int(tok: str) -> Optional[int]:
    t = (tok or "").strip().lower()
    if t.isdigit():
        return int(t)
    return _NUMBER_WORDS.get(t)


@dataclass
class DelayScopeSpec:
    scope_mode: str  # "single" | "plural_context" | "global_filtered" | "all_delayed"
    ranking_metric: str = "days_late"  # "days_late" | "critical_path_impact" | "financial_exposure" | "lowest_float" | "overall_risk"
    most_extreme_only: bool = False
    top_n: Optional[int] = None
    min_delay_gt_days: Optional[int] = None
    min_delay_ge_days: Optional[int] = None
    critical_path_only: bool = False
    target_unit: str = "materials"  # "materials" | "vendors"
    is_plural_target: bool = False
    has_explicit_entity: bool = False


def parse_delay_scope(
    query: str,
    *,
    explicit_mats: Optional[list[str]] = None,
    explicit_vids: Optional[list[str]] = None,
    explicit_pos: Optional[list[str]] = None,
) -> DelayScopeSpec:
    """Dynamically parse entity cardinality, ranking criterion, threshold, and count from a user query."""
    low = (query or "").strip().lower()
    has_explicit = bool((explicit_mats or []) or (explicit_vids or []) or (explicit_pos or []))

    num_alt = "|".join(sorted(_NUMBER_WORDS.keys(), key=len, reverse=True)) + r"|\d+"
    gt_days: Optional[int] = None
    ge_days: Optional[int] = None
    m_gt = re.search(
        rf"\b(?:more\s+than|over|greater\s+than|exceeding|above)\s+({num_alt})\s+days?\b|>\s*(\d+)\s*days?",
        low,
    )
    if m_gt:
        gt_days = _parse_word_or_int(m_gt.group(1) or m_gt.group(2) or "")
    elif re.search(r"\b(?:more\s+than|over)\s+(?:a|one)\s+week\b", low):
        gt_days = 7

    m_ge = re.search(rf"\b(?:at\s+least|minimum\s+(?:of\s+)?)\s*({num_alt})\s+days?\b|>=\s*(\d+)\s*days?", low)
    if m_ge:
        ge_days = _parse_word_or_int(m_ge.group(1) or m_ge.group(2) or "")

    top_n: Optional[int] = None
    m_top = re.search(
        rf"\b(?:top|first)\s+({num_alt})\s+(?:most\s+)?(?:delayed|late|overdue|critical|critical[- ]?path|highest|worst|materials?|products?|items?|vendors?|suppliers?)\b"
        rf"|\b({num_alt})\s+(?:most\s+(?:delayed|late|overdue|critical|expensive)|longest[- ]+delayed|highest[- ]+(?:delay|impact))\b",
        low,
    )
    if m_top:
        top_n = _parse_word_or_int(m_top.group(1) or m_top.group(2) or "")
    elif re.search(r"\b(?:top)\s+(\d+|two|three|four|five|six|seven)\b", low):
        m_t2 = re.search(r"\b(?:top)\s+(\d+|two|three|four|five|six|seven)\b", low)
        if m_t2:
            top_n = _parse_word_or_int(m_t2.group(1))

    critical_path_only = bool(
        re.search(
            r"\b(?:critical[- ]?path\s+(?:delays?|materials?|items?|vendors?|suppliers?)|"
            r"responsible\s+for\s+(?:the\s+)?critical[- ]?path|on\s+(?:the\s+)?critical[- ]?path|"
            r"critical[- ]?path\s+only)\b",
            low,
        )
    )

    if critical_path_only or re.search(
        r"\b(?:critical[- ]?path\s+impact|schedule\s+impact|finish\s+(?:date\s+)?impact|driving\s+(?:the\s+)?finish|most\s+critical\s+(?:to\s+)?(?:finish|schedule))\b",
        low,
    ):
        ranking_metric = "critical_path_impact"
    elif re.search(
        r"\b(?:financial\s+exposure|highest\s+(?:cost|value|financial|exposure)|most\s+expensive|costliest|budget\s+exposure)\b",
        low,
    ):
        ranking_metric = "financial_exposure"
    elif re.search(r"\b(?:lowest\s+float|least\s+float|remaining\s+(?:schedule\s+)?float|smallest\s+float|zero\s+float)\b", low):
        ranking_metric = "lowest_float"
    elif re.search(r"\b(?:overall\s+(?:project\s+)?risk|highest\s+(?:project\s+)?risk)\b", low) and "most delayed" not in low:
        ranking_metric = "overall_risk"
    else:
        ranking_metric = "days_late"

    has_superlative = bool(
        re.search(
            r"\b(?:most\s+delayed|longest\s+(?:delay|delayed)|highest\s+(?:delay|days\s+late|impact|exposure)|"
            r"worst\s+delayed|furthest\s+behind)\b",
            low,
        )
    )
    most_extreme_only = bool(has_superlative and top_n is None and gt_days is None and ge_days is None)

    target_unit = (
        "vendors"
        if (
            re.search(r"\b(?:vendors?|suppliers?)\b", low)
            and (
                re.search(r"\b(?:most\s+delayed|three\s+most|top\s+\d+|all)\s+(?:vendors?|suppliers?)\b", low)
                or re.search(r"\b(?:vendors?|suppliers?)\s+(?:responsible|whose|with\s+delayed)\b", low)
                or not re.search(r"\b(?:materials?|products?|items?)\b", low)
            )
        )
        else "materials"
    )
    is_plural_target = bool(
        re.search(r"\b(?:materials|products|items|vendors|suppliers|emails|mails|drafts|them|these|those|all|every|which\s+(?:materials|items|vendors))\b", low)
        or has_superlative
        or top_n is not None
        or gt_days is not None
        or ge_days is not None
        or critical_path_only
    )

    has_global_all = bool(
        re.search(
            r"\b(?:all\s+(?:the\s+)?(?:delayed\s+)?(?:materials?|products?|items?|vendors?|suppliers?)|"
            r"every\s+(?:delayed\s+)?(?:material|product|item|vendor|supplier)|"
            r"all\s+vendors?\s+whose|which\s+(?:materials?|products?|items?|vendors?)\s+are\s+delayed|"
            r"delayed\s+(?:materials?|products?|items?|vendors?|suppliers?)|"
            r"get\s+(?:the\s+)?delayed\s+(?:materials?|products?|items?|vendors?))\b",
            low,
        )
    )

    if has_explicit and not (has_superlative or top_n is not None or gt_days is not None or ge_days is not None or critical_path_only):
        scope_mode = "single"
    elif most_extreme_only or top_n is not None or gt_days is not None or ge_days is not None or critical_path_only:
        scope_mode = "global_filtered"
    elif has_global_all:
        scope_mode = "all_delayed"
    elif _PLURAL_CONTEXT_RE.search(low) and not _SINGULAR_CONTEXT_RE.search(low):
        scope_mode = "plural_context"
    elif _SINGULAR_CONTEXT_RE.search(low):
        scope_mode = "single"
    elif is_plural_target:
        scope_mode = "all_delayed"
    else:
        scope_mode = "single"

    return DelayScopeSpec(
        scope_mode=scope_mode,
        ranking_metric=ranking_metric,
        most_extreme_only=most_extreme_only,
        top_n=top_n,
        min_delay_gt_days=gt_days,
        min_delay_ge_days=ge_days,
        critical_path_only=critical_path_only,
        target_unit=target_unit,
        is_plural_target=is_plural_target,
        has_explicit_entity=has_explicit,
    )


@dataclass
class ResolvedFollowUpContext:
    memory: ConversationMemoryState
    recent_messages: list[dict[str, Any]]
    is_followup: bool
    resolved_material_id: Optional[str]
    resolved_vendor_id: Optional[str]
    resolved_vendor_name: Optional[str]
    resolved_po_number: Optional[str]
    resolved_package_id: Optional[str]
    budget_limit_inr: Optional[int]
    target_delivery_date: Optional[str]
    urgency_days: Optional[int]
    wants_send_pending: bool
    prompt_context_summary: str
    resolved_offer: Optional[dict[str, Any]] = None
    resolved_offers_ordered: Optional[list[dict[str, Any]]] = None
    resolved_po_preview: Optional[dict[str, Any]] = None
    reference_role: Optional[str] = None
    resolved_material_ids: list[str] = None  # type: ignore[assignment]
    resolved_vendor_ids: list[str] = None  # type: ignore[assignment]
    delay_scope: Optional[DelayScopeSpec] = None

    def __post_init__(self) -> None:
        if self.resolved_material_ids is None:
            self.resolved_material_ids = []
        if self.resolved_vendor_ids is None:
            self.resolved_vendor_ids = []


def load_conversation_context(
    store: StateStore,
    *,
    conversation_id: Optional[str],
    user_id: Optional[str],
    session_id: str,
    as_of_date: str = "2026-08-10",
) -> tuple[ConversationMemoryState, list[dict[str, Any]]]:
    """Load persisted ConversationMemoryState and recent turns strictly scoped to user & conversation."""
    uid = (user_id or "guest").strip() or "guest"
    if not conversation_id:
        return (
            ConversationMemoryState(
                conversation_id="__ephemeral__",
                user_id=uid,
                session_id=session_id,
            ),
            [],
        )

    conv = store.get_conversation(conversation_id, user_id=uid)
    if conv is None:
        # Check if conversation exists under another user -> refuse cross-user read!
        any_conv = store.get_conversation(conversation_id)
        if any_conv is not None:
            raise PermissionError(
                f"Conversation '{conversation_id}' belongs to a different user and cannot be accessed."
            )
        return (
            ConversationMemoryState(
                conversation_id=conversation_id,
                user_id=uid,
                session_id=session_id,
            ),
            [],
        )

    msgs = store.list_messages(conversation_id)[-12:]
    raw_mem = store.get_conversation_memory(conversation_id, user_id=uid)
    if raw_mem:
        mem = ConversationMemoryState.model_validate(raw_mem)
        mem.user_id = uid
        # Backfill newer out-of-band action payloads (PO preview / sourcing / risk / ranking) from recent messages if memory lags
        for m in reversed(msgs):
            payload = m.get("payload") or {}
            if not isinstance(payload, dict):
                continue
            if payload.get("po_preview") and not mem.last_po_preview:
                pp = payload["po_preview"]
                mem.last_po_preview = pp
                mem.selected_offer = {
                    "vendor_id": pp.get("vendor_id"),
                    "vendor_name": pp.get("vendor_name"),
                    "material_id": pp.get("material_id"),
                    "sku_id": pp.get("sku_id"),
                    "product_name": pp.get("product_name"),
                    "quantity": pp.get("quantity"),
                    "unit": pp.get("unit"),
                    "promised_delivery_date": pp.get("promised_delivery_date"),
                    "delivery_date_source": pp.get("delivery_date_source"),
                    "pre_tax_total_inr": pp.get("pre_tax_total_inr"),
                    "total_landed_cost_inr": pp.get("total_landed_cost_inr"),
                    "net_free_stock": pp.get("net_free_stock"),
                    "spec_classification_label": pp.get("spec_classification_label"),
                    "approval_id": pp.get("approval_id"),
                }
                if pp.get("vendor_id"):
                    mem.active_vendor_ids = _dedup_tail(mem.active_vendor_ids, [str(pp["vendor_id"]).upper()], limit=6)
                if pp.get("vendor_name"):
                    mem.active_vendor_names = _dedup_tail(mem.active_vendor_names, [str(pp["vendor_name"])], limit=6)
                if pp.get("material_id"):
                    mem.active_material_ids = _dedup_tail(mem.active_material_ids, [str(pp["material_id"]).upper()], limit=6)
            if isinstance(payload.get("sourcing_result"), dict) and payload["sourcing_result"].get("options") and not mem.last_sourcing_evaluation:
                sr_p = payload["sourcing_result"]
                mem.last_sourcing_evaluation = sr_p
                if isinstance(sr_p.get("requirement"), dict) and not mem.active_sourcing_req:
                    mem.active_sourcing_req = sr_p["requirement"]
            if isinstance(payload.get("risk_assessment"), dict) and payload["risk_assessment"].get("prioritized_risks") and not mem.last_risk_assessment:
                mem.last_risk_assessment = payload["risk_assessment"]
            if isinstance(payload.get("vendor_ranking"), dict) and payload["vendor_ranking"].get("ranked_vendors") and not mem.last_vendor_ranking:
                mem.last_vendor_ranking = payload["vendor_ranking"]
        return mem, msgs

    # Bootstrap memory gracefully from existing persisted messages if memory table wasn't populated yet
    mem = ConversationMemoryState(
        conversation_id=conversation_id,
        user_id=uid,
        session_id=session_id,
    )
    for m in msgs:
        payload = m.get("payload") or {}
        text = str(m.get("content") or "")
        for tok in _ID_RE.findall(text):
            up = tok.upper()
            if up.startswith("MAT-"):
                mem.active_material_ids = _dedup_tail(mem.active_material_ids, [up])
            elif up.startswith("VND-"):
                mem.active_vendor_ids = _dedup_tail(mem.active_vendor_ids, [up])
            elif up.startswith("PO-"):
                mem.active_po_numbers = _dedup_tail(mem.active_po_numbers, [up])
            elif up.startswith("PKG-"):
                mem.active_package_ids = _dedup_tail(mem.active_package_ids, [up])
        if isinstance(payload, dict):
            for row in payload.get("materials_table") or []:
                if isinstance(row, dict):
                    if row.get("material_id"):
                        mem.active_material_ids = _dedup_tail(mem.active_material_ids, [str(row["material_id"]).upper()])
                    if row.get("vendor_id"):
                        mem.active_vendor_ids = _dedup_tail(mem.active_vendor_ids, [str(row["vendor_id"]).upper()])
                    if row.get("vendor_name"):
                        mem.active_vendor_names = _dedup_tail(mem.active_vendor_names, [str(row["vendor_name"])])
                    if row.get("po_number"):
                        mem.active_po_numbers = _dedup_tail(mem.active_po_numbers, [str(row["po_number"]).upper()])
            for d in payload.get("email_drafts") or []:
                if isinstance(d, dict) and d.get("approval_id") and d.get("status") == "PENDING":
                    mem.pending_approval_ids = _dedup_tail(mem.pending_approval_ids, [str(d["approval_id"])])
            if isinstance(payload.get("vendor_ranking"), dict) and payload["vendor_ranking"].get("ranked_vendors"):
                mem.last_vendor_ranking = payload["vendor_ranking"]
            if isinstance(payload.get("risk_assessment"), dict) and payload["risk_assessment"].get("prioritized_risks"):
                mem.last_risk_assessment = payload["risk_assessment"]
    return mem, msgs


def resolve_follow_up_context(
    query: str,
    memory: ConversationMemoryState,
    recent_messages: list[dict[str, Any]],
    *,
    as_of_date: str = "2026-08-10",
    known_vendors: Optional[list[dict[str, Any]]] = None,
    known_materials: Optional[list[dict[str, Any]]] = None,
) -> ResolvedFollowUpContext:
    """Resolve explicit & implicit business entities, constraints, and confirmation intents from query + memory."""
    q = (query or "").strip()
    low = q.lower()

    explicit_mats: list[str] = []
    explicit_vids: list[str] = []
    explicit_vnames: list[str] = []
    explicit_pos: list[str] = []
    explicit_pkgs: list[str] = []

    for tok in _ID_RE.findall(q):
        up = tok.upper()
        if up.startswith("MAT-"):
            explicit_mats.append(up)
        elif up.startswith("VND-"):
            explicit_vids.append(up)
        elif up.startswith("PO-"):
            explicit_pos.append(up)
        elif up.startswith("PKG-"):
            explicit_pkgs.append(up)

    if known_vendors:
        for kv in known_vendors:
            vname = str(kv.get("vendor_name") or "").strip()
            vid = str(kv.get("vendor_id") or "").strip().upper()
            if vname and (vname.lower() in low or any(w in low for w in vname.lower().split() if len(w) >= 5)):
                if vid and vid not in explicit_vids:
                    explicit_vids.append(vid)
                if vname not in explicit_vnames:
                    explicit_vnames.append(vname)

    if known_materials and not explicit_mats:
        scored_mats: list[tuple[int, dict[str, Any]]] = []
        for km in known_materials:
            item = str(km.get("item") or "").lower()
            tokens = [
                t for t in re.split(r"[^a-z0-9]+", item)
                if len(t) >= 5 or (len(t) >= 3 and any(ch.isdigit() for ch in t))
            ]
            hits = sum(1 for t in tokens if t in low)
            if hits > 0:
                scored_mats.append((hits, km))
        if scored_mats:
            max_hits = max(h for h, _ in scored_mats)
            # Keep highest-scoring match first, plus ties so shared tokens (e.g. rating "4000A") stay visible
            for hits, km in scored_mats:
                if hits < max_hits:
                    continue
                mid = str(km.get("material_id") or "").upper()
                if mid and mid not in explicit_mats:
                    explicit_mats.append(mid)
                if km.get("vendor_id") and str(km["vendor_id"]).upper() not in explicit_vids:
                    explicit_vids.append(str(km["vendor_id"]).upper())
                if km.get("po_number") and str(km["po_number"]).upper() not in explicit_pos:
                    explicit_pos.append(str(km["po_number"]).upper())

    delay_scope = parse_delay_scope(
        q,
        explicit_mats=explicit_mats,
        explicit_vids=explicit_vids,
        explicit_pos=explicit_pos,
    )

    # Extract explicit budget constraint or incremental increase from current turn (else preserve memory!)
    budget_limit = memory.budget_limit_inr
    m_inc_b = re.search(
        r"\b(?:increase|raise|bump|add)\s+(?:the\s+)?budget\s+by\s*(?:₹|rs\.?|inr)?\s*([\d,]+(?:\.\d+)?)\s*(cr(?:ore)?s?|lakh?s?|lac|k)?",
        low,
    )
    if m_inc_b and memory.budget_limit_inr:
        delta_b = _parse_inr_match(m_inc_b.group(1), m_inc_b.group(2))
        if delta_b:
            budget_limit = int(memory.budget_limit_inr) + delta_b
    else:
        m_b = _INR_BUDGET_RE.search(q)
        if m_b:
            parsed_b = _parse_inr_match(m_b.group(1), m_b.group(2))
            if parsed_b:
                budget_limit = parsed_b

    target_date = memory.delivery_deadline
    urgency_days = memory.urgency_days
    try:
        base_dt = date.fromisoformat(as_of_date[:10])
    except ValueError:
        base_dt = date(2026, 8, 10)

    if re.search(r"\btomorrow\b", low):
        target_date = (base_dt + timedelta(days=1)).isoformat()
        urgency_days = 1
    elif re.search(r"\btoday\b|\bimmediately\b|\burgent(?:ly)?\b", low) and "report" not in low:
        target_date = base_dt.isoformat()
        urgency_days = 0
    else:
        m_days = re.search(r"\bwithin\s+(\d{1,3})\s+days?\b", low)
        if m_days:
            d_n = int(m_days.group(1))
            target_date = (base_dt + timedelta(days=d_n)).isoformat()
            urgency_days = d_n

    if explicit_vids and not explicit_mats and known_materials:
        v_matches = [
            km for km in known_materials
            if str(km.get("vendor_id") or "").upper() == explicit_vids[0].upper()
        ]
        if v_matches:
            v_matches.sort(key=lambda x: (x.get("status") == "DELIVERED", x.get("float_days", 999)))
            explicit_mats.append(str(v_matches[0]["material_id"]).upper())

    is_followup = bool(_FOLLOWUP_PRONOUN_RE.search(low)) and bool(
        memory.active_material_ids
        or memory.active_vendor_ids
        or memory.recommended_vendor_ids
        or memory.recommended_offers
        or memory.selected_offer
        or memory.last_po_preview
        or memory.pending_approval_ids
        or memory.last_sourcing_evaluation
        or memory.last_vendor_ranking
        or memory.last_risk_assessment
        or recent_messages
    )

    # Resolve referenced offers/PO previews using displayed recommendation order (never conflate with original delayed vendors)
    ordered_offers: list[dict[str, Any]] = list(memory.recommended_offers or [])
    if not ordered_offers and isinstance(memory.last_sourcing_evaluation, dict):
        for idx_o, opt in enumerate(memory.last_sourcing_evaluation.get("options") or [], start=1):
            c = opt.get("candidate") if isinstance(opt, dict) else None
            if isinstance(c, dict):
                ordered_offers.append(
                    {
                        "rank": idx_o,
                        "title": opt.get("title"),
                        "vendor_id": c.get("vendor_id"),
                        "vendor_name": c.get("vendor_name"),
                        "material_id": c.get("material_id"),
                        "sku_id": c.get("sku_id"),
                        "product_name": c.get("product_name"),
                        "total_landed_cost_inr": (c.get("cost") or {}).get("total_landed_cost_inr"),
                        "estimated_delivery_date": (c.get("delivery") or {}).get("estimated_delivery_date"),
                        "delivery_date_source": (c.get("delivery") or {}).get("delivery_date_source"),
                        "meets_deadline": (c.get("delivery") or {}).get("meets_deadline"),
                        "spec_classification_label": (c.get("spec_match") or {}).get("classification_label"),
                        "mandatory_passed": c.get("mandatory_passed"),
                        "on_time_delivery_pct": c.get("on_time_delivery_pct"),
                        "role": "recommended",
                    }
                )

    active_po_prv = dict(memory.last_po_preview) if isinstance(memory.last_po_preview, dict) else None
    active_sel_offer = dict(memory.selected_offer) if isinstance(memory.selected_offer, dict) else active_po_prv
    resolved_offer: Optional[dict[str, Any]] = None
    resolved_offers_subset: Optional[list[dict[str, Any]]] = None
    ref_role: Optional[str] = None

    if not (explicit_mats or explicit_vids):
        if re.search(
            r"\b(these\s+(?:two|2)|those\s+(?:two|2)|the\s+two)\b.{0,20}\b(vendors?|suppliers?|options?|recommendations?)\b"
            r"|\b(?:meet|satisfy|pass|comply\s+with)\s+(?:all\s+(?:our\s+|the\s+)?)?(?:project\s+)?(?:criteria|requirements?|specs?|specifications?)\b",
            low,
        ):
            if ordered_offers:
                resolved_offers_subset = ordered_offers[:2] if re.search(r"\b(two|2|these|those|both)\b", low) else ordered_offers[:3]
                resolved_offer = ordered_offers[0]
                ref_role = "recommended"
        elif re.search(r"\b(second|2nd|option\s*2)\b", low) and len(ordered_offers) >= 2:
            resolved_offer = ordered_offers[1]
            resolved_offers_subset = [ordered_offers[1]]
            ref_role = "recommended"
        elif re.search(r"\b(third|3rd|option\s*3)\b", low) and len(ordered_offers) >= 3:
            resolved_offer = ordered_offers[2]
            resolved_offers_subset = [ordered_offers[2]]
            ref_role = "recommended"
        elif re.search(r"\b(first|1st|option\s*1|cheaper\s+alternative|recommended\s+(?:vendor|supplier|option)|your\s+recommended)\b", low) and ordered_offers:
            resolved_offer = ordered_offers[0]
            resolved_offers_subset = [ordered_offers[0]]
            ref_role = "recommended"
        elif re.search(r"\b(this|that|selected|above|current)\b", low) and (active_sel_offer or ordered_offers):
            resolved_offer = active_sel_offer or ordered_offers[0]
            resolved_offers_subset = [resolved_offer]
            ref_role = "selected" if active_sel_offer else "recommended"

    allow_single_mem_fallback = delay_scope.scope_mode == "single"
    recent_focus_mid: Optional[str] = None
    if allow_single_mem_fallback and not explicit_mats and is_followup:
        for rm in reversed(recent_messages[-4:]):
            pl = rm.get("payload") or {}
            if isinstance(pl, dict):
                sr_p = pl.get("sourcing_result") or {}
                sr_mid = (sr_p.get("requirement") or {}).get("material_id") if isinstance(sr_p, dict) else None
                if sr_mid and str(sr_mid).upper().startswith(("MAT-", "ECO-MAT-")):
                    recent_focus_mid = str(sr_mid).upper()
                    break
            txt = str(rm.get("content") or "")
            found_m = [t.upper() for t in _ID_RE.findall(txt) if t.upper().startswith(("MAT-", "ECO-MAT-"))]
            uniq_m = list(dict.fromkeys(found_m))
            if len(uniq_m) == 1:
                recent_focus_mid = uniq_m[0]
                break
        if recent_focus_mid is None and isinstance(memory.last_risk_assessment, dict):
            pr_top = (memory.last_risk_assessment.get("prioritized_risks") or [None])[0]
            if isinstance(pr_top, dict) and str(pr_top.get("entity_id") or "").upper().startswith(("MAT-", "ECO-MAT-")):
                recent_focus_mid = str(pr_top["entity_id"]).upper()

    fallback_vid = (
        (resolved_offer.get("vendor_id") if resolved_offer else None)
        or (memory.recommended_vendor_ids[0] if (memory.recommended_vendor_ids and ref_role == "recommended") else None)
        or (memory.active_vendor_ids[0] if (allow_single_mem_fallback and memory.active_vendor_ids) else None)
    )
    fallback_vname = (
        (resolved_offer.get("vendor_name") if resolved_offer else None)
        or (memory.active_vendor_names[0] if (allow_single_mem_fallback and memory.active_vendor_names) else None)
    )
    fallback_mid = (
        (resolved_offer.get("material_id") if resolved_offer else None)
        or recent_focus_mid
        or (memory.active_material_ids[0] if (allow_single_mem_fallback and memory.active_material_ids) else None)
    )

    resolved_mat = explicit_mats[0] if explicit_mats else fallback_mid
    resolved_vid = explicit_vids[0] if explicit_vids else fallback_vid
    resolved_vname = explicit_vnames[0] if explicit_vnames else fallback_vname
    resolved_po = (
        explicit_pos[0]
        if explicit_pos
        else (memory.active_po_numbers[0] if (allow_single_mem_fallback and memory.active_po_numbers) else None)
    )
    resolved_pkg = (
        explicit_pkgs[0]
        if explicit_pkgs
        else (memory.active_package_ids[0] if (allow_single_mem_fallback and memory.active_package_ids) else None)
    )
    if explicit_mats:
        resolved_mats_list = list(explicit_mats)
    elif delay_scope.scope_mode == "plural_context":
        resolved_mats_list = list(memory.active_material_ids)
    elif resolved_mat:
        resolved_mats_list = [resolved_mat]
    else:
        resolved_mats_list = []

    if explicit_vids:
        resolved_vids_list = list(explicit_vids)
    elif delay_scope.scope_mode == "plural_context":
        resolved_vids_list = list(memory.active_vendor_ids)
    elif resolved_vid:
        resolved_vids_list = [resolved_vid]
    else:
        resolved_vids_list = []

    wants_send_pending = bool(
        re.match(
            r"^\s*(?:please\s+|yes[,.\s]+)?(?:send|approve(?:\s+and\s+send)?|confirm\s+(?:and\s+)?send|go\s+ahead(?:\s+and\s+send)?)(?:\s+(?:it|them|that|the\s+email|the\s+draft|now))?[\s!.]*$",
            low,
        )
    )

    lines: list[str] = []
    if resolved_mat or resolved_vid or resolved_po:
        lines.append(
            f"ACTIVE ENTITY CONTEXT: material={resolved_mat or 'None'}, vendor={resolved_vname or ''} ({resolved_vid or 'None'}), "
            f"PO={resolved_po or 'None'}, package={resolved_pkg or 'None'}"
        )
    if budget_limit:
        lines.append(f"BUDGET CONSTRAINT: ₹{budget_limit:,} (excl. GST)")
    if target_date:
        lines.append(f"DELIVERY DEADLINE CONSTRAINT: {target_date}" + (f" ({urgency_days}d urgency)" if urgency_days is not None else ""))
    if active_po_prv:
        lines.append(
            f"ACTIVE SELECTED PO PREVIEW: vendor={active_po_prv.get('vendor_name')} ({active_po_prv.get('vendor_id')}), "
            f"sku={active_po_prv.get('sku_id')}, material={active_po_prv.get('material_id')}, "
            f"qty={active_po_prv.get('quantity')}, promised_delivery={active_po_prv.get('promised_delivery_date')}, "
            f"landed_inr={active_po_prv.get('total_landed_cost_inr')}"
        )
    if ordered_offers:
        off_str = "; ".join(
            f"#{o.get('rank') or idx+1}={o.get('vendor_name')} ({o.get('vendor_id')}, {o.get('sku_id') or o.get('material_id')})"
            for idx, o in enumerate(ordered_offers[:3])
        )
        lines.append(f"RECOMMENDED OFFERS ORDER: {off_str}")
    if memory.original_vendor_ids:
        lines.append(f"ORIGINAL/DELAYED VENDORS: {', '.join(memory.original_vendor_names[:4] or memory.original_vendor_ids[:4])}")
    if memory.active_sourcing_req:
        sr = memory.active_sourcing_req
        lines.append(
            f"ACTIVE SOURCING REQUIREMENT: product={sr.get('product_name') or sr.get('category')}, "
            f"qty={sr.get('quantity')}, specs={sr.get('specs')}, max_budget_inr={sr.get('max_budget_inr')}, "
            f"deadline={sr.get('required_delivery_date')}"
        )
    if memory.active_daily_report:
        dr = memory.active_daily_report
        lines.append(
            f"ACTIVE DAILY REPORT: report_id={dr.get('report_id')}, project={dr.get('project_id')}, "
            f"date={dr.get('reporting_date')}, completion={dr.get('overall_completion_pct')}%, "
            f"issues={[i.get('issue_id') for i in (dr.get('issues') or [])]}"
        )
    if memory.last_vendor_ranking and memory.last_vendor_ranking.get("ranked_vendors"):
        vr_list = memory.last_vendor_ranking["ranked_vendors"]
        vr_top = vr_list[0]
        vr_bot = vr_list[-1]
        lines.append(
            f"ACTIVE VENDOR RANKING ({len(vr_list)} vendors): "
            f"#1={vr_top.get('vendor_name')} ({vr_top.get('vendor_id')}, {vr_top.get('overall_score')}/100); "
            f"#{vr_bot.get('rank')} lowest={vr_bot.get('vendor_name')} ({vr_bot.get('vendor_id')}, {vr_bot.get('overall_score')}/100)"
        )
    if memory.last_risk_assessment and memory.last_risk_assessment.get("prioritized_risks"):
        pr_list = memory.last_risk_assessment["prioritized_risks"]
        r0 = pr_list[0]
        lines.append(
            f"ACTIVE RISK ASSESSMENT ({len(pr_list)} prioritized): "
            f"#1=[{r0.get('severity')}] {r0.get('title')} ({r0.get('entity_id')}, +{r0.get('schedule_impact_days')}d)"
        )
    if memory.last_recommendation:
        lines.append(f"PRIOR RECOMMENDATION: {memory.last_recommendation[:280]}")
    if memory.pending_approval_ids:
        lines.append(f"PENDING DRAFT APPROVAL IDS: {', '.join(memory.pending_approval_ids[:4])}")
    if recent_messages:
        turns_txt = " | ".join(
            f"{m.get('role', 'user')}: {str(m.get('content') or '')[:140]}"
            for m in recent_messages[-4:]
        )
        lines.append(f"RECENT TURNS: {turns_txt}")

    return ResolvedFollowUpContext(
        memory=memory,
        recent_messages=recent_messages,
        is_followup=is_followup,
        resolved_material_id=resolved_mat,
        resolved_vendor_id=resolved_vid,
        resolved_vendor_name=resolved_vname,
        resolved_po_number=resolved_po,
        resolved_package_id=resolved_pkg,
        budget_limit_inr=budget_limit,
        target_delivery_date=target_date,
        urgency_days=urgency_days,
        wants_send_pending=wants_send_pending,
        prompt_context_summary="\n".join(lines),
        resolved_offer=resolved_offer,
        resolved_offers_ordered=resolved_offers_subset or (ordered_offers if ordered_offers else None),
        resolved_po_preview=active_po_prv,
        reference_role=ref_role,
        resolved_material_ids=resolved_mats_list,
        resolved_vendor_ids=resolved_vids_list,
        delay_scope=delay_scope,
    )


def persist_turn_memory(
    store: StateStore,
    *,
    memory: ConversationMemoryState,
    resolved: ResolvedFollowUpContext,
    query: str,
    resp: ChatQueryResponse,
    tool_results: Optional[list[dict[str, Any]]] = None,
    alternatives: Optional[list[dict[str, Any]]] = None,
    recommendation: Optional[str] = None,
    provider_name: Optional[str] = None,
    model_name: Optional[str] = None,
) -> ConversationMemoryState:
    """Update structured memory from query, resolved context, MCP results & response and persist to DB."""
    mats: list[str] = []
    vids: list[str] = []
    vnames: list[str] = []
    orig_vids: list[str] = []
    orig_vnames: list[str] = []
    rec_vids: list[str] = []
    rec_offers: list[dict[str, Any]] = []
    rec_order: list[str] = []
    pos: list[str] = []
    pkgs: list[str] = []
    pending_ids: list[str] = []

    if resolved.resolved_material_id:
        mats.append(resolved.resolved_material_id)
    if resolved.resolved_vendor_id:
        vids.append(resolved.resolved_vendor_id)
    if resolved.resolved_vendor_name:
        vnames.append(resolved.resolved_vendor_name)
    if resolved.resolved_po_number:
        pos.append(resolved.resolved_po_number)
    if resolved.resolved_package_id:
        pkgs.append(resolved.resolved_package_id)

    for row in resp.materials_table or []:
        if row.material_id:
            mats.append(row.material_id.upper())
        if row.vendor_id:
            uv = row.vendor_id.upper()
            vids.append(uv)
            if getattr(row, "is_delayed_or_at_risk", False):
                orig_vids.append(uv)
                if row.vendor_name:
                    orig_vnames.append(row.vendor_name)
        if row.vendor_name:
            vnames.append(row.vendor_name)
        if row.po_number:
            pos.append(row.po_number.upper())
        if row.package_name and row.package_name.upper().startswith("PKG-"):
            pkgs.append(row.package_name.upper())
        if row.material_id:
            memory.delivery_schedules[row.material_id.upper()] = {
                "promised_date": row.required_on_site_date,
                "expected_range": row.expected_delivery_range,
                "days_late": row.days_late,
                "status": row.plain_status,
            }

    # Separate role-tagged offers when sourcing_result, po_preview, or vendor_decision candidates are returned
    sr_payload = getattr(resp, "sourcing_result", None)
    if isinstance(sr_payload, dict) and isinstance(sr_payload.get("requirement"), dict):
        memory.active_sourcing_req = sr_payload["requirement"]
        if sr_payload["requirement"].get("material_id"):
            mats.append(str(sr_payload["requirement"]["material_id"]).upper())
    if isinstance(sr_payload, dict) and sr_payload.get("total_catalog_skus_evaluated", 0) > 0:
        memory.last_sourcing_evaluation = sr_payload
    if isinstance(sr_payload, dict) and sr_payload.get("options"):
        for idx_o, opt in enumerate(sr_payload.get("options") or [], start=1):
            c = opt.get("candidate") if isinstance(opt, dict) else None
            if not isinstance(c, dict):
                continue
            cvid = str(c.get("vendor_id") or "").upper()
            if cvid:
                rec_vids.append(cvid)
                rec_order.append(cvid)
                vids.append(cvid)
            if c.get("vendor_name"):
                vnames.append(str(c["vendor_name"]))
            if c.get("material_id"):
                mats.append(str(c["material_id"]).upper())
            rec_offers.append(
                {
                    "rank": idx_o,
                    "title": opt.get("title"),
                    "vendor_id": cvid,
                    "vendor_name": c.get("vendor_name"),
                    "material_id": c.get("material_id"),
                    "sku_id": c.get("sku_id"),
                    "product_name": c.get("product_name"),
                    "pre_tax_total_inr": (c.get("cost") or {}).get("pre_tax_total_inr"),
                    "total_landed_cost_inr": (c.get("cost") or {}).get("total_landed_cost_inr"),
                    "budget_excludes_tax": (c.get("cost") or {}).get("budget_excludes_tax"),
                    "estimated_delivery_date": (c.get("delivery") or {}).get("estimated_delivery_date"),
                    "delivery_date_source": (c.get("delivery") or {}).get("delivery_date_source"),
                    "supplier_confirmed": (c.get("delivery") or {}).get("supplier_confirmed"),
                    "meets_deadline": (c.get("delivery") or {}).get("meets_deadline"),
                    "spec_classification": (c.get("spec_match") or {}).get("classification"),
                    "spec_classification_label": (c.get("spec_match") or {}).get("classification_label"),
                    "unverified_specs": (c.get("spec_match") or {}).get("unverified_specs") or [],
                    "mandatory_passed": c.get("mandatory_passed"),
                    "on_time_delivery_pct": c.get("on_time_delivery_pct"),
                    "role": "recommended",
                }
            )
        for ex in (sr_payload.get("excluded_candidates") or []) + (sr_payload.get("unverified_candidates") or []):
            if isinstance(ex, dict) and ex.get("vendor_id"):
                evid = str(ex["vendor_id"]).upper()
                orig_vids.append(evid)
                if ex.get("vendor_name"):
                    orig_vnames.append(str(ex["vendor_name"]))
    elif resp.intent == "vendor_decision":
        for idx_v, vrow in enumerate(resp.vendors_table or [], start=1):
            if not isinstance(vrow, dict):
                continue
            uv = str(vrow.get("vendor_id") or "").upper()
            vn = str(vrow.get("vendor_name") or "")
            if vrow.get("material_id"):
                mats.append(str(vrow["material_id"]).upper())
            if vrow.get("is_current_vendor") or vrow.get("role") == "original":
                if uv:
                    orig_vids.append(uv)
                if vn:
                    orig_vnames.append(vn)
            elif vrow.get("mandatory_passed") is True or vrow.get("role") == "recommended":
                if uv:
                    rec_vids.append(uv)
                    rec_order.append(uv)
                if vn:
                    vnames.append(vn)
                rec_offers.append(
                    {
                        "rank": len(rec_offers) + 1,
                        "vendor_id": uv,
                        "vendor_name": vn,
                        "material_id": vrow.get("material_id"),
                        "sku_id": vrow.get("sku_id"),
                        "product_name": vrow.get("product_name") or vrow.get("material_name"),
                        "pre_tax_total_inr": vrow.get("pre_tax_total_inr") or vrow.get("base_cost_inr"),
                        "total_landed_cost_inr": vrow.get("total_landed_cost_inr") or vrow.get("estimated_landed_cost_inr"),
                        "budget_excludes_tax": vrow.get("budget_excludes_tax"),
                        "estimated_delivery_date": vrow.get("estimated_delivery_date"),
                        "delivery_date_source": vrow.get("delivery_date_source"),
                        "supplier_confirmed": vrow.get("supplier_confirmed"),
                        "meets_deadline": vrow.get("meets_deadline"),
                        "spec_classification": vrow.get("spec_classification"),
                        "spec_classification_label": vrow.get("spec_notes") or vrow.get("spec_classification"),
                        "unverified_specs": vrow.get("unverified_specs") or [],
                        "mandatory_passed": vrow.get("mandatory_passed"),
                        "on_time_delivery_pct": vrow.get("on_time_delivery_pct") or (int(float(vrow["on_time_rate"]) * 100) if vrow.get("on_time_rate") is not None else None),
                        "failed_constraints": vrow.get("failed_constraints") or [],
                        "role": "recommended",
                    }
                )
            if uv:
                vids.append(uv)
            if vn:
                vnames.append(vn)

        # Also harvest focused entity_id from risk_assessment or single-target follow-up citations/text
        ra_p = getattr(resp, "risk_assessment", None)
        if isinstance(ra_p, dict) and ra_p.get("prioritized_risks"):
            r0 = ra_p["prioritized_risks"][0]
            if isinstance(r0, dict):
                r_eid = str(r0.get("entity_id") or "").upper()
                if r_eid.startswith("MAT-"):
                    mats.append(r_eid)
                for cr in r0.get("correlated_records") or []:
                    cru = str(cr).upper()
                    if cru.startswith("VND-"):
                        orig_vids.append(cru)
        if not mats:
            for c_obj in resp.citations or []:
                loc = str(getattr(c_obj, "locator", None) or (c_obj.get("locator") if isinstance(c_obj, dict) else "") or "")
                for tok in _ID_RE.findall(loc):
                    tu = tok.upper()
                    if tu.startswith("MAT-") and tu not in mats:
                        mats.append(tu)
                    elif tu.startswith("VND-") and tu not in orig_vids and "vendor" in loc.lower():
                        orig_vids.append(tu)
    elif resp.intent != "vendor_info":
        for vrow in resp.vendors_table or []:
            if isinstance(vrow, dict):
                if vrow.get("vendor_id"):
                    vids.append(str(vrow["vendor_id"]).upper())
                if vrow.get("vendor_name"):
                    vnames.append(str(vrow["vendor_name"]))

    for d in resp.email_drafts or []:
        if d.material_id:
            for tok in _ID_RE.findall(d.material_id):
                up_tok = tok.upper()
                if up_tok.startswith("MAT-") and up_tok not in mats:
                    mats.append(up_tok)
        if d.vendor_id:
            vids.append(d.vendor_id.upper())
        if d.vendor_name:
            vnames.append(d.vendor_name)
        if d.po_number:
            for tok in _ID_RE.findall(d.po_number):
                up_po = tok.upper()
                if up_po.startswith("PO-") and up_po not in pos:
                    pos.append(up_po)
        if d.status == "PENDING":
            pending_ids.append(d.approval_id)

    # Clear sent/rejected approval IDs from pending memory
    done_ap_ids = {d.approval_id for d in (resp.email_drafts or []) if d.status != "PENDING"}
    existing_pending = [pid for pid in memory.pending_approval_ids if pid not in done_ap_ids]

    memory.active_material_ids = _dedup_tail(memory.active_material_ids, mats, limit=15)
    memory.active_vendor_ids = _dedup_tail(memory.active_vendor_ids, vids, limit=15)
    memory.active_vendor_names = _dedup_tail(memory.active_vendor_names, vnames, limit=15)
    if orig_vids:
        memory.original_vendor_ids = _dedup_tail(memory.original_vendor_ids, orig_vids, limit=6)
    if orig_vnames:
        memory.original_vendor_names = _dedup_tail(memory.original_vendor_names, orig_vnames, limit=6)
    if rec_offers:
        memory.recommended_offers = rec_offers[:6]
        memory.recommended_vendor_ids = _dedup_tail([], rec_vids, limit=6)
        memory.recommendation_order = rec_order[:6]
    if getattr(resp, "po_preview", None):
        pp = dict(resp.po_preview)
        memory.last_po_preview = pp
        memory.selected_offer = pp
    elif rec_offers and resp.intent in ("product_sourcing", "vendor_decision"):
        memory.selected_offer = rec_offers[0]
    if getattr(resp, "citations", None):
        memory.last_citations = [
            c.model_dump() if hasattr(c, "model_dump") else dict(c)
            for c in (resp.citations or [])[:8]
        ]
    memory.active_po_numbers = _dedup_tail(memory.active_po_numbers, pos, limit=6)
    memory.active_package_ids = _dedup_tail(memory.active_package_ids, pkgs, limit=4)
    memory.pending_approval_ids = _dedup_tail(existing_pending, pending_ids, limit=6)

    if isinstance(memory.active_sourcing_req, dict) and resp.intent in ("product_sourcing", "vendor_decision"):
        if memory.active_sourcing_req.get("max_budget_inr") is not None:
            memory.budget_limit_inr = int(memory.active_sourcing_req["max_budget_inr"])
        if memory.active_sourcing_req.get("required_delivery_date"):
            memory.delivery_deadline = str(memory.active_sourcing_req["required_delivery_date"])
    else:
        if resolved.budget_limit_inr is not None:
            memory.budget_limit_inr = resolved.budget_limit_inr
        if resolved.target_delivery_date is not None:
            memory.delivery_deadline = resolved.target_delivery_date
    if resolved.urgency_days is not None:
        memory.urgency_days = resolved.urgency_days

    memory.last_intent = resp.intent
    memory.last_topic = query[:160]
    if recommendation:
        memory.last_recommendation = recommendation[:600]
    elif resp.answer_text and resp.intent in ("vendor_decision", "delay_analysis", "cost_budget"):
        memory.last_recommendation = resp.answer_text[:500]
    if alternatives is not None and resp.intent not in ("vendor_info", "materials_status"):
        memory.last_alternatives = alternatives[:5]
    if getattr(resp, "vendor_ranking", None):
        memory.last_vendor_ranking = resp.vendor_ranking
    if getattr(resp, "risk_assessment", None):
        memory.last_risk_assessment = resp.risk_assessment
    if tool_results:
        merged = tool_results[:4] + memory.last_tool_results
        memory.last_tool_results = merged[:6]
    if provider_name:
        memory.last_provider = provider_name
    if model_name:
        memory.last_model = model_name
    memory.updated_at = utc_now_iso()

    if memory.conversation_id and memory.conversation_id != "__ephemeral__":
        conv = store.get_conversation(memory.conversation_id, user_id=memory.user_id)
        if conv is not None:
            store.upsert_conversation_memory(
                memory.conversation_id,
                user_id=memory.user_id,
                session_id=memory.session_id,
                state=memory.model_dump(),
            )
    return memory
