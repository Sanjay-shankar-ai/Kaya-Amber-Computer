"""Pydantic-validated LLM Intent Router for query-driven Amber Computer chat.

Classifies every user prompt into exactly one of 9 strict intents:
  - materials_status
  - delay_analysis
  - vendor_followup_email
  - generate_report
  - vendor_info
  - cost_budget
  - floor_product_question
  - general_project_question
  - out_of_scope

Uses centralized templates from `src/llm/prompt_templates.py` and enforces
self-healing routing guardrails so plural inventory queries ("what are the
products available", "list all products") always fetch reconciled inventory.
"""
from __future__ import annotations

import difflib
import re
from typing import Any, Optional

from src.chat.floor_progress import extract_floor_id_from_text
from src.llm.client import BaseLLMClient
from src.llm.prompt_templates import (
    INTENT_ROUTER_SYSTEM_PROMPT,
    render_intent_router_user_prompt,
)
from src.schemas.chat import IntentClassification, ProductFilter


PRODUCT_KEYWORDS = (
    r"\bmat-\d{3}\b|\bswg[- ]?480\b|\b480v\b|\b4000a\b|\b400kva\b|\b300kw\b|\b3200a\b|\b800a\b|\b225a\b|"
    r"\bswitchgear\b|\bchiller[s]?\b|\bgenerator[s]?\b|\bcrah\b|\bpdu[s]?\b|\brpp[s]?\b|\bpanelboard[s]?\b|"
    r"\bpower\s+distribution\b|\bbusway\b|\btransformer[s]?\b|\bseismic\b|\bdunnage\b|"
    r"\bconcrete\b|\brebar\b|\banchor bolt\b|\bembed\b|\bconduit\b|\bductbank\b|\bcable tray\b|"
    r"\bmantrap\b|\baccess control\b|\bfm-?200\b|\bvesda\b|\bfire suppression\b|\bsuppression\b|"
    r"\bpump skid[s]?\b|\bchilled water\b|\bload bank\b|\btransfer switch\b|\bats\b|\bstructural steel\b"
)

FLOOR_KEYWORDS = (
    r"\bfloor\s*\d{1,2}\b|\b(?:\d{1,2}(?:st|nd|rd|th)|first|second|third|fourth|fifth|sixth|seventh|ground)\s+floor\b|"
    r"\bflr-(?:0?\d+|roof)\b|\broof(?:top)?\b|"
    r"\bwhich floors?\b|\bfloors? built\b|\bhow many floors?\b|\ball floors?\b"
)


_SHORTHAND_TYPOS: dict[str, str] = {
    "helo": "hello",
    "hllo": "hello",
    "hii": "hi",
    "wat": "what",
    "wht": "what",
    "wats": "what is",
    "whr": "where",
    "whch": "which",
    "shw": "show",
    "tdy": "today",
    "tday": "today",
    "rprt": "report",
    "rport": "report",
    "reprot": "report",
    "budjet": "budget",
    "buget": "budget",
    "bgdet": "budget",
    "remndr": "reminder",
    "rminder": "reminder",
    "rmindr": "reminder",
    "remaindr": "reminder",
    "remainder": "reminder",
    "remainders": "reminders",
    "matirial": "material",
    "matirials": "materials",
    "materals": "materials",
    "matrials": "materials",
    "delivry": "delivery",
    "delvery": "delivery",
    "dely": "delay",
    "dlay": "delay",
    "dlayed": "delayed",
    "vndor": "vendor",
    "vendr": "vendor",
    "flr": "floor",
    "flors": "floors",
    "flooors": "floors",
    "swichgear": "switchgear",
    "swtchgear": "switchgear",
    "sumary": "summary",
    "sumry": "summary",
    "staus": "status",
    "statu": "status",
    "stats": "status",
    "cmplete": "complete",
    "complte": "complete",
    "cmpleted": "completed",
    "qoute": "quote",
    "qoutes": "quotes",
    "qoutation": "quotation",
    "qoutations": "quotations",
    "thnx": "thanks",
    "thnks": "thanks",
    "thanx": "thanks",
    "plz": "please",
    "pls": "please",
    "currnt": "current",
    "curnt": "current",
    "mony": "money",
    "spnt": "spent",
    "fethc": "fetch",
    "hw": "how",
    "u": "you",
    "r": "are",
    "updte": "update",
    "updat": "update",
    "pnding": "pending",
    "pendng": "pending",
    "waitng": "waiting",
    "wating": "waiting",
    "documnt": "document",
    "docmnt": "document",
}

_DOMAIN_LEXICON = (
    "reminder", "reminders", "budget", "report", "reports", "delay", "delayed", "delays",
    "delivery", "material", "materials", "product", "products", "floor", "floors",
    "vendor", "vendors", "supplier", "suppliers", "switchgear", "chiller", "chillers",
    "generator", "generators", "schedule", "status", "progress", "summary", "overview",
    "uploaded", "document", "documents", "quote", "quotes", "quotation", "quotations",
    "pending", "waiting", "complete", "completed", "submittal", "available", "installed",
    "ordered", "approve", "approval", "hello", "thanks", "purchase", "compare", "cheapest",
)

_PROTECTED_WORDS = {
    "weather", "forecast", "stock", "stocks", "bitcoin", "crypto", "recipe", "joke",
    "poem", "president", "football", "cricket", "movie", "movies", "capital", "tokyo",
    "london", "paris", "translate", "python", "hospital", "airport", "mars", "flower",
    "salary", "dinner", "music", "remaining",
}


def normalize_user_query(query: str) -> str:
    """Normalize shorthand, spelling errors, and noisy casing without altering IDs or exact code numbers."""
    raw = (query or "").strip()
    if not raw:
        return ""
    tokens = re.findall(r"[A-Za-z0-9_'-]+|\s+|[^\w\s]", raw)
    out: list[str] = []
    for tok in tokens:
        if not tok.isalpha() or len(tok) > 22:
            out.append(tok)
            continue
        low = tok.lower()
        if low in _SHORTHAND_TYPOS:
            # Keep "remainder" untouched if explicitly paired with arithmetic words
            if low in ("remainder", "remainders") and any(
                w in raw.lower() for w in ("divide", "divided", "modulo", "math")
            ):
                out.append(tok)
            else:
                out.append(_SHORTHAND_TYPOS[low])
            continue
        if (
            len(low) >= 5
            and low not in _PROTECTED_WORDS
            and low not in _DOMAIN_LEXICON
        ):
            match = difflib.get_close_matches(low, _DOMAIN_LEXICON, n=1, cutoff=0.84)
            if match:
                out.append(match[0])
                continue
        out.append(tok)
    return "".join(out)


def _extract_target(q: str) -> Optional[str]:
    m = re.search(r"\b(mat-\d+|flr-(?:0?\d+|roof)|vnd-\d+|po-\d{4}-\d+)\b", q, re.IGNORECASE)
    if m:
        return m.group(1).upper()
    floor_id, _ = extract_floor_id_from_text(q)
    if floor_id:
        return floor_id
    for kw in (
        "switchgear", "480v", "4000a", "400kva", "300kw", "3200a", "800a", "225a",
        "transformer", "generator", "chiller", "crah", "pdu", "power distribution",
        "rpp", "panelboard", "busway", "seismic", "dunnage", "cable tray", "mantrap", "access control",
        "fm-200", "vesda", "fire suppression", "suppression", "pump", "chilled water",
        "load bank", "transfer switch", "concrete", "conduit", "ductbank", "structural steel",
        "meridian", "northstar", "apex", "voltedge", "helios", "cascade", "ironclad",
        "crestline", "vanguard", "summit",
    ):
        if kw in q.lower():
            return kw
    return None


def infer_product_filter(query: str) -> Optional[ProductFilter]:
    """Deterministically infer the requested product inventory slice from natural language."""
    q = query.strip().lower()
    if re.search(r"\b(available|on[- ]?site|in stock|staged|ready to use|delivered|we have)\b", q):
        return "available_on_site"
    if re.search(r"\b(installed|already used|used so far)\b", q):
        return "installed"
    if re.search(r"\b(yet to arrive|not arrived|haven'?t arrived|pending arrival|missing)\b", q):
        return "yet_to_arrive"
    if re.search(r"\b(on the way|in transit|shipped|en route)\b", q):
        return "in_transit"
    if re.search(r"\b(not ordered|yet to buy|still to buy|unbought|need to buy|to order)\b", q):
        return "yet_to_buy"
    if re.search(r"\b(ordered|purchase order|po status)\b", q):
        return "ordered"
    if re.search(r"\b(delayed|late|overdue|at risk)\b", q):
        return "delayed"
    if re.search(r"\b(all products|all materials|list.{0,12}products|list.{0,12}materials|what products|which products|show products|products list|bom)\b", q):
        return "all"
    return None


def _heuristic_classify(
    query: str,
    resolved_context: Optional[Any] = None,
) -> IntentClassification:
    """Fast deterministic fallback classifier used in offline tests or if LLM is disabled/unavailable."""
    norm_query = normalize_user_query(query)
    q = norm_query.strip().lower()
    target = _extract_target(norm_query)
    pfilter = infer_product_filter(norm_query)
    ctx_target = None
    ctx_vendor_or_mat = None
    wants_send_pending = False
    has_ctx = False
    delay_scope = getattr(resolved_context, "delay_scope", None) if resolved_context is not None else None
    is_multi_or_global_scope = bool(
        delay_scope is not None
        and getattr(delay_scope, "scope_mode", None) in ("plural_context", "global_filtered", "all_delayed")
    )
    if resolved_context is not None:
        if not is_multi_or_global_scope:
            ctx_target = (
                getattr(resolved_context, "resolved_material_id", None)
                or getattr(resolved_context, "resolved_vendor_id", None)
                or getattr(resolved_context, "resolved_po_number", None)
            )
            ctx_vendor_or_mat = (
                getattr(resolved_context, "resolved_vendor_id", None)
                or getattr(resolved_context, "resolved_material_id", None)
            )
        wants_send_pending = bool(getattr(resolved_context, "wants_send_pending", False))
        has_ctx = bool(ctx_target or getattr(resolved_context, "is_followup", False))

    # 0a. Conversational greetings, polite check-ins, thanks, farewells, and capability questions
    # Only treat as purely conversational when NO construction/project/entity/task keywords appear.
    _PROJECT_TASK_RE = (
        r"\b(floor|floors|material|materials|product|products|delay|delayed|delays|late|overdue|"
        r"vendor|vendors|supplier|suppliers|rfq|quote|quotes|quotation|quotations|budget|cost|"
        r"spent|spend|po\b|purchase|report|pdf|docx|upload|document|documents|project\s*alpha|"
        r"status|progress|schedule|completion|variance|submittal|switchgear|chiller|chillers|"
        r"generator|generators|crah|pdu|pdus|busway|transformer|concrete|rebar|conduit|"
        r"compare|cheapest|alternate|email|mail|chase|follow[- ]?up|audit|summary|overview)\b"
    )
    _GREETING_OR_CHITCHAT_RE = (
        r"^(?:hi+|hello+|hey+|helo+|hii+|yo+|hiya|namaste|greetings|"
        r"good\s+(?:morning|afternoon|evening|night|day)|"
        r"how\s+(?:are\s+you|r\s+u|is\s+it\s+going|are\s+things)|what'?s\s+up|whats\s+up|"
        r"are\s+you\s+there|you\s+there|"
        r"thanks?(?:\s+you|\s+a\s+lot|\s+so\s+much)?|thx|ty|"
        r"ok(?:ay)?|got\s+it|sounds?\s+good|cool|great|nice|awesome|perfect|"
        r"bye+|goodbye|see\s+you(?:\s+later)?|"
        r"who\s+are\s+you|what\s+are\s+you|what\s+can\s+you\s+do|how\s+can\s+you\s+help(?:\s+me)?|introduce\s+yourself)"
        r"(?:\s+(?:amber|assistant|bro|bot|mate|there|please))?[\s!?.]*$"
    )
    if (re.match(_GREETING_OR_CHITCHAT_RE, q) or (
        re.search(r"\b(hello|hi|hey|thanks|thank you|good morning|good evening|who are you|what can you do)\b", q)
        and len(q.split()) <= 7
        and not re.search(_PROJECT_TASK_RE, q)
    )):
        return IntentClassification(
            intent="conversational",
            confidence=0.98,
            scope_summary="Conversational greeting, check-in, or assistant capability inquiry",
        )

    # 0. Confirmed send of pending email/action ("send it", "yes send it", "approve and send")
    if wants_send_pending:
        return IntentClassification(
            intent="vendor_followup_email",
            confidence=0.98,
            scope_summary="Confirm and send pending vendor follow-up email idempotently",
            target_entity=target or ctx_vendor_or_mat,
            normalized_query=norm_query,
        )

    # 0c. Genuinely ambiguous ultra-short prompt -> resolve from active context if present, else clarify
    if q in ("check it", "status", "help", "update", "what about that", "how is it", "check that", "tell me more", "details"):
        if ctx_target and q in ("what about that", "check that", "tell me more", "details", "check it", "update"):
            return IntentClassification(
                intent="delay_analysis",
                confidence=0.88,
                scope_summary="Continue analysis for active material or vendor in conversation memory",
                target_entity=ctx_target,
                normalized_query=norm_query,
            )
        return IntentClassification(
            intent="general_project_question",
            confidence=0.68,
            scope_summary="Ambiguous request requiring brief clarification",
            needs_clarification=True,
            clarifying_question=(
                "Which part of Project Alpha would you like me to check — a specific floor or product, "
                "current delays, materials yet to arrive, or the budget?"
            ),
        )

    mem_obj = getattr(resolved_context, "memory", None) if resolved_context is not None else None
    has_offer_or_po_ctx = bool(
        (resolved_context is not None and getattr(resolved_context, "resolved_offer", None))
        or (resolved_context is not None and getattr(resolved_context, "resolved_po_preview", None))
        or (mem_obj is not None and (getattr(mem_obj, "selected_offer", None) or getattr(mem_obj, "last_po_preview", None) or getattr(mem_obj, "recommended_offers", None)))
    )
    is_offer_delivery_q = bool(
        re.search(
            r"\b(will\s+(?:this|that|it|they|the\s+(?:vendor|supplier|offer|order|po))\s+(?:provide|deliver|arrive|ship)|"
            r"(?:provide|deliver)\s+(?:the\s+)?materials?\s+on\s+time|arrive\s+on\s+time|deliver\s+on\s+time|meet\s+(?:the\s+)?deadline)\b",
            q,
        )
    )
    is_criteria_followup_q = bool(
        re.search(
            r"\b(did\s+(?:these|those|the)\s+(?:two|2|three|3)?\s*(?:vendors?|suppliers?|options?|recommendations?)\s+(?:meet|pass|satisfy)|"
            r"(?:these|those|the)\s+(?:two|2)\s+(?:vendors?|suppliers?|options?).{0,20}\b(?:criteria|requirements?|eligible|qualify)|"
            r"(?:does|do)\s+(?:your|the|this|that)\s+recommended\s+(?:vendor|supplier|option)\s+(?:meet|satisfy|pass).{0,25}(?:criteria|requirements?)|"
            r"meet\s+(?:all\s+(?:our\s+|the\s+)?)?(?:project\s+)?(?:criteria|requirements?)|meets?\s+(?:project\s+)?(?:criteria|requirements?))\b",
            q,
        )
    )
    if is_offer_delivery_q and not target and not ctx_target and not has_offer_or_po_ctx:
        return IntentClassification(
            intent="vendor_decision",
            confidence=0.88,
            scope_summary="Request clarification for ambiguous vendor/offer on-time delivery question",
            needs_clarification=True,
            clarifying_question=(
                "Which vendor, recommendation, or Purchase Order would you like me to check for on-time delivery? "
                "Please select an option, open its PO preview, or name the vendor and material."
            ),
            normalized_query=norm_query,
        )

    # 0b. Direct reminder / waiting-item recall (reminders, pending items, missed while away)
    if (
        re.search(
            r"\b(reminder|reminders|pending\s+items?|waiting\s+for\s+me|while\s+(?:i|you)\s+were\s+away|what\s+did\s+i\s+miss|missed\s+while|fetch\s+(?:the\s+)?reminder)\b",
            q,
        )
        and not re.search(r"\b(compare|cheaper|alternate|draft|report|pdf|docx|quotation|wait\s+till|resume\s+work)\b", q)
    ):
        return IntentClassification(
            intent="reminders",
            confidence=0.96,
            scope_summary="Fetch active reminders, open RFQs, pending approvals & alerts",
            normalized_query=norm_query,
        )

    # 0e. Intelligent Daily Project Progress Reporting ("What happened yesterday?") & Report Follow-ups
    has_daily_rpt_ctx = bool(
        resolved_context is not None
        and getattr(getattr(resolved_context, "memory", None), "active_daily_report", None)
    )
    is_daily_yesterday = bool(
        re.search(
            r"\b(what\s+happened\s+yesterday|yesterday'?s?\s+(?:project\s+|progress\s+|daily\s+)?(?:report|progress|update|work|summary)"
            r"|absent\s+yesterday|what\s+did\s+i\s+miss|how\s+much\s+work\s+was\s+completed\s+yesterday"
            r"|problems?\s+yesterday|issues?\s+yesterday|focus\s+on\s+today\s+based\s+on\s+yesterday"
            r"|generate\s+yesterday'?s?\s+(?:progress\s+|daily\s+)?report|daily\s+(?:project\s+)?report)\b",
            q,
        )
    )
    is_daily_followup = bool(
        has_daily_rpt_ctx
        and not re.search(r"\b(motor|motors|hp\b|ie3|tefc|pump|steel\s+plate|eco-mat-)\b", q)
        and re.search(
            r"\b(that\s+task|which\s+vendor|another\s+way\s+to\s+complete|additional\s+budget|draft\s+(?:an?\s+)?email\s+to\s+that|compare\s+yesterday|previous\s+day|prior\s+day|resolve\s+first|which\s+issue)\b",
            q,
        )
    )
    if is_daily_yesterday or is_daily_followup:
        return IntentClassification(
            intent="generate_report",
            confidence=0.96,
            scope_summary="Generate dated daily progress report (PDF + executive summary) or resolve report follow-up",
            report_period="daily_yesterday",
            normalized_query=norm_query,
        )

    # 1. Explicit report request ONLY (distinguishing bid/vendor comparison reports vs overall project report)
    if re.search(
        r"\b(want|need|get|send|make|generate|create|build|prepare|export|download|show|give me)\b.{0,35}\b(reports?|brief|pdf|docx|word|summary report)\b"
        r"|\btoday'?s?\s+reports?\b|\bexecutive\s+reports?\b|\bproject\s+reports?\b|\b(?:bid|vendor|comparison).{0,15}\b(?:pdf|reports?|docx)\b",
        q,
    ):
        wants_bids = bool(
            re.search(r"\b(bid|bids|vendor|vendors|quote|quotes|comparison|compare|leveling|exclusion)\b", q)
        )
        period = "bids" if wants_bids else ("today" if "today" in q else None)
        return IntentClassification(
            intent="generate_report",
            confidence=0.95,
            scope_summary=(
                "Generate leveled Vendor Bid Comparison & Cost Leveling report (PDF and Word DOCX)"
                if wants_bids
                else "Generate structured Project Alpha report (PDF and Word DOCX)"
            ),
            report_period=period,
        )

    # 2. Clearly out-of-scope domains
    if re.search(
        r"\b(weather|forecast in|stock price|bitcoin|crypto|recipe|joke|poem|president|football|cricket|movie|capital of|translate|write a python|solar panel|hospital|airport|mars)\b",
        q,
    ) and not re.search(
        r"\b(switchgear|submittal|vendor|po\b|material|product|budget|project alpha|schedule|crah|generator|pdu|busway|floor|motor|motors|pump|pumps|steel|plate|rebar|igbt|plc|relay|helmet|harness|ppe|eco-mat-)\b",
        q,
    ):
        return IntentClassification(
            intent="out_of_scope",
            confidence=0.92,
            scope_summary="Request outside Project Alpha records",
        )

    # 2r. Multi-domain Risk Assessment & Active Risk/Approval/Mitigation Follow-ups (do NOT reduce to delay_analysis or floor_product_question)
    has_risk_ctx = bool(
        resolved_context is not None
        and getattr(getattr(resolved_context, "memory", None), "last_risk_assessment", None)
    )
    is_mitigation_request = bool(
        re.search(
            r"\b(mitigat(?:e|ion|ions|ing)|remediat(?:e|ion)|countermeasures?|action\s+plan|"
            r"how\s+(?:do\s+we|can\s+we|to)\s+(?:resolve|fix|mitigate|recover))\b",
            q,
        )
    )
    is_ordinal_risk_ref = bool(
        re.search(r"\b(?:first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+risk\b|\brisk\s*#?\s*[1-5]\b", q)
    )
    from src.chat.risk_intelligence import is_project_risk_assessment_query

    is_proj_risk_q = is_project_risk_assessment_query(q)
    if (
        is_proj_risk_q
        or (
            re.search(r"\brisks?\b", q)
            and re.search(r"\b(missing\s+approvals?|budget\s+overruns?|schedule\s+dependenc|mitigat)\b", q)
        )
        or (
            has_risk_ctx
            and (
                re.search(
                    r"\b(missing\s+approvals?|which\s+risk|resolve\s+first|without\s+increasing|budget[- ]?neutral)\b",
                    q,
                )
                or is_mitigation_request
                or is_ordinal_risk_ref
            )
        )
    ):
        return IntentClassification(
            intent="vendor_decision",
            confidence=0.96,
            scope_summary="Coordinate multi-agent project risk, approval, budget, and schedule dependency intelligence",
            target_entity=target if is_proj_risk_q else (target or ctx_target),
            normalized_query=norm_query,
        )

    # 2v. Active Vendor Ranking follow-up questions -> stay in vendor_decision / vendor_followup_email
    has_ranking_ctx = bool(
        resolved_context is not None
        and getattr(getattr(resolved_context, "memory", None), "last_vendor_ranking", None)
    )
    if has_ranking_ctx and re.search(
        r"\b(first\s+vendor|last\s+vendor|lowest[- ]?performing|lowest\s+ranked|worst\s+vendor|top\s+vendor|"
        r"why\s+is\s+(?:the\s+)?(?:first|last|top|lowest)|performing\s+poorly|prioritize|"
        r"caused\s+their|their\s+delivery\s+delays?|better\s+alternative|draft.{0,25}lowest)\b",
        q,
    ):
        is_draft_q = bool(re.search(r"\b(draft|write|send.{0,15}email|follow[- ]?up\s+email)\b", q)) and not re.search(
            r"\bwhy\b|\bcause\b", q
        )
        return IntentClassification(
            intent="vendor_followup_email" if is_draft_q else "vendor_decision",
            confidence=0.96,
            scope_summary="Resolve vendor ranking follow-up using persisted project vendor performance metrics",
            target_entity=target or ctx_vendor_or_mat,
            normalized_query=norm_query,
        )

    # 2s. Intelligent Product Sourcing & Multi-Category Purchase Evaluation (and its incremental follow-ups)
    has_sourcing_ctx = bool(
        resolved_context is not None
        and (
            getattr(mem_obj, "active_sourcing_req", None)
            or getattr(mem_obj, "last_sourcing_evaluation", None)
            or getattr(mem_obj, "last_po_preview", None)
        )
    )
    has_sourcing_product_tok = bool(
        re.search(
            r"\b(motor|motors|tefc|ie2|ie3|ie4|industrial\s+pumps?|centrifugal\s+pumps?|booster\s+pumps?|dosing\s+pumps?|steel\s+plates?|structural\s+steel|i-beams?|tmt\s+rebar|igbt|plc\s+controller|safety\s+relays?|arc[- ]?flash|fall\s+arrest|scba|safety\s+helmets?|ppe\s+kits?|main\s+switchgear|switchgear\s+lineup|automatic\s+transfer\s+switch|transfer\s+switch|load\s*bank|busway|busduct|panelboard|\brpp\b|\bpdu\b|crah|chiller|chillers|diesel\s+generator|fm[- ]?200|vesda|fire\s+suppression|seismic\s+bracing|eco-mat-\d+)\b",
            q,
        )
    )
    is_comparative_project_sourcing = bool(
        re.search(r"\b(existing\s+(?:supplier|vendor)|current\s+(?:supplier|vendor)|compare\s+(?:them|alternative|alternate).{0,25}(?:existing|current))\b", q)
    )
    is_unresolved_material_ref_q = bool(
        re.search(r"\b(alternative\s+(?:vendors?|suppliers?)|alternatives?|other\s+(?:vendors?|suppliers?)|source|find\s+vendors?)\b", q)
        and re.search(r"\b(affected\s+material|the\s+material|this\s+material|that\s+material|delayed\s+material)\b", q)
        and not target
        and not ctx_target
        and not has_sourcing_product_tok
        and not (
            resolved_context is not None
            and getattr(resolved_context, "resolved_material_id", None)
        )
        and not has_risk_ctx
        and not has_sourcing_ctx
    )
    if is_unresolved_material_ref_q:
        return IntentClassification(
            intent="vendor_decision",
            confidence=0.68,
            scope_summary="Unresolved material reference in sourcing request — ask targeted clarification",
            needs_clarification=True,
            clarifying_question=(
                "Which specific material or equipment would you like me to find alternative vendors for? "
                "Please provide the Material ID (e.g., `MAT-013`, `MAT-014`), equipment type (e.g., `480V Main Switchgear Lineup`), or key technical requirements."
            ),
            normalized_query=norm_query,
        )
    is_delayed_vendor_cmp = bool(
        re.search(r"\b(compare\s+(?:the\s+)?delayed|delayed\s+(?:vendors?|suppliers?))\b", q)
        and not has_sourcing_product_tok
    )
    is_explicit_sourcing = bool(
        has_sourcing_product_tok
        or (
            not is_delayed_vendor_cmp
            and re.search(r"\b(find|source|buy|purchase(?!\s+history)|procure|order|want\s+to\s+purchase)\b", q)
            and re.search(r"\b(vendors?|suppliers?|alternative\s+product|same\s+specifications?|within\s+₹|within\s+\d+\s+lakhs?|before\s+(?:monday|tuesday|wednesday|thursday|friday))\b", q)
        )
        or (
            re.search(r"\b(need|buy|purchase|procure|source|order)\s+\d{1,5}\s+", q)
            and re.search(r"\b(hp|kw|volt|415v|480v|three[- ]?phase|single[- ]?phase|rpm|bar|m3/h|lpm|grade|mpa|certif|warranty|delivered\s+before)\b", q)
        )
    )
    is_sourcing_followup = bool(
        has_sourcing_ctx
        and (
            is_offer_delivery_q
            or is_criteria_followup_q
            or re.search(
                r"\b(they\s+should\s+be|hp\b|kw\b|phase|ie[234]|volt|rpm|certif|which\s+(?:one|vendor|supplier)|"
                r"better\s+price|cheaper|lower\s+cost|less\s+expensive|best\s+supplier|is\s+the\s+best|earlier|sooner|faster|"
                r"within\s+(?:two|2|three|3|\d+)\s+days?|before\s+friday|increase.{0,15}budget|budget\s+by|"
                r"first\s+vendor|second\s+vendor|third\s+vendor|1st\s+vendor|2nd\s+vendor|3rd\s+vendor|option\s+[123]|"
                r"(?:first|1st|second|2nd|third|3rd)\s+(?:recommendation|offer)|these\s+(?:two|2)\s+vendors?|those\s+(?:two|2)\s+vendors?|"
                r"this\s+(?:offer|order|po|vendor)|selected\s+(?:offer|vendor|po)|"
                r"draft|email|rfq|compare|alternative|same\s+material|same\s+specifications?|what\s+about|why\s+did\s+you\s+recommend)\b",
                q,
            )
        )
    )
    # Route to product_sourcing ONLY when current sourcing targets an ECO catalog query (never hijacking Project Alpha incumbent comparison)
    sourcing_is_project_alpha = bool(
        is_comparative_project_sourcing
        or (has_risk_ctx and re.search(r"\b(affected\s+material|this\s+material|delayed\s+material)\b", q))
        or (
            mem_obj is not None
            and getattr(mem_obj, "last_intent", None) == "vendor_decision"
            and not getattr(mem_obj, "last_sourcing_evaluation", None)
            and not getattr(mem_obj, "last_po_preview", None)
        )
    )
    if (
        (is_explicit_sourcing or is_sourcing_followup)
        and not sourcing_is_project_alpha
        and not (is_criteria_followup_q and has_offer_or_po_ctx)
    ) and not re.search(r"\b(project\s+alpha|submittal|delay\s+delivery|why\s+is\s+the\s+project|mat-\d+|purchase\s+history|vendor\s+reliability)\b", q):
        return IntentClassification(
            intent="product_sourcing",
            confidence=0.96,
            scope_summary="Extract client purchase requirements, match specs/budget/delivery, and rank catalog vendors",
            target_entity=target or ctx_target,
            normalized_query=norm_query,
        )

    # 2a. Context-aware procurement alternatives, eligibility criteria, offer delivery feasibility, budget-constrained sourcing, or mitigation strategy
    if (
        re.search(
            r"\b(another\s+way|other\s+way|other\s+options?|alternatives?|alternative\s+(?:vendors?|suppliers?)|any\s+other\s+(?:way|vendor|supplier|option)|"
            r"which\s+(?:one|vendor|supplier|option)\s+(?:is|would\s+be)\s+better|which\s+is\s+better|"
            r"what\s+would\s+you\s+recommend|within\s+(?:our\s+|the\s+)?budget|under\s+(?:our\s+)?budget|"
            r"need\s+it\s+tomorrow|by\s+tomorrow|get\s+it\s+earlier|earlier\s+delivery|faster\s+delivery|expedite\s+(?:it|delivery|this))\b",
            q,
        )
        or is_comparative_project_sourcing
        or is_mitigation_request
        or (has_offer_or_po_ctx and (is_offer_delivery_q or is_criteria_followup_q))
    ) and not re.search(r"\b(reports?|pdf|docx|word)\b", q):
        return IntentClassification(
            intent="vendor_decision",
            confidence=0.95,
            scope_summary="Compare compatible vendors and actionable mitigation options against budget and deadline constraints",
            target_entity=target or ctx_target,
            normalized_query=norm_query,
        )

    # 2b. Vendor Decision & Commercial Bid Leveling (cheapest / lowest cost / compare bids / exclusions)
    if re.search(
        r"\b(make\s+(?:a\s+)?decision|decide|choose|select|pick|recommend|compare|level|leveling|normalize|evaluate|rank|switch|alternate|cheapest|lowest\s+(?:cost|price)|less\s+(?:in\s+)?money|lower\s+(?:cost|price)|save\s+money|best\s+vendor|who\s+should\s+we\s+(?:buy|contact|award|choose))\b",
        q,
    ) and (
        re.search(
            r"\b(vendor|vendors|supplier|suppliers|bid|bids|quote|quotes|exclusion|exclusions|scope|scopes|list|document|delay|delayed|product|material|price|money|cost|contact|switchgear|crah|generator|pdu)\b",
            q,
        )
        or has_ctx
        or re.search(r"\b(them|this|that|both|options?)\b", q)
    ):
        return IntentClassification(
            intent="vendor_decision",
            confidence=0.94,
            scope_summary="Analyze vendor offers by cost & lead time, recommend best vendor, and draft approval email",
            target_entity=target or ctx_target,
            normalized_query=norm_query,
        )

    # 3. Explicit vendor follow-up / email drafting action (NOT asking for a vendor's email ID / phone number)
    if re.search(
        r"\b(draft|write\s+to|write\s+(?:a\s+|an\s+)?(?:follow[- ]?up\s+)?(?:emails?|mails?)|"
        r"prepare\s+(?:a\s+|an\s+)?(?:follow[- ]?up\s+)?(?:emails?|mails?)|"
        r"send.{0,25}(?:emails?|mails?|follow[- ]?up)|"
        r"follow[- ]?up.{0,20}(?:emails?|mails?|with)|contact.{0,30}(?:vendors?|suppliers?)|chase|remind)\b",
        q,
    ) and not re.search(r"\b(email id|email address|mail id|phone|mobile|contact number)\b", q):
        eff_target = target or (None if is_multi_or_global_scope else ctx_vendor_or_mat)
        return IntentClassification(
            intent="vendor_followup_email",
            confidence=0.91,
            scope_summary="Draft vendor follow-up emails for delayed or overdue items",
            target_entity=eff_target,
            normalized_query=norm_query,
        )

    # 4. Delay analysis (general project delays, why delayed, late items, plus compound project overview + delay queries)
    if re.search(
        r"\b(delay|delayed|delays|taking too long|behind|slip|slipping|late|overdue|holding up|bottleneck|why is|why are|critical path|finish on time)\b",
        q,
    ) and not re.search(r"\bfloor\s*[1-6]\b|\bflr-0?[1-6]\b|\bflr-roof\b", q):
        is_compound_overview = (
            not target
            and not ctx_target
            and bool(
                re.search(
                    r"\b(explain|overview|summary|tell\s+me\s+about|what\s+is|describe)\b.{0,35}\b(this\s+project|project(?:\s+alpha)?)\b",
                    q,
                )
            )
        )
        effective_target = "OVERVIEW_AND_DELAY" if is_compound_overview else (target or ctx_target)
        return IntentClassification(
            intent="delay_analysis",
            confidence=0.93,
            scope_summary=(
                "Explain Project Alpha overview and analyze root causes of project delays"
                if is_compound_overview
                else "Analyze delayed and at-risk items with root causes and vendor follow-ups"
            ),
            target_entity=effective_target,
            product_filter="delayed",
            normalized_query=norm_query,
        )

    # 5. Specific Floor or Single Specific Product question
    if re.search(FLOOR_KEYWORDS, q) or (
        re.search(PRODUCT_KEYWORDS, q)
        and not re.search(r"\b(yet to arrive|all materials|which materials|every material|all products|what products|bom)\b", q)
    ):
        return IntentClassification(
            intent="floor_product_question",
            confidence=0.92,
            scope_summary="Answer specific building floor or product question from reconciled project records",
            target_entity=target,
        )

    # 6. Materials / Products status & inventory (available on site, yet to arrive, all products, ordered, yet to buy)
    if re.search(
        r"\b(yet to arrive|not arrived|haven'?t arrived|materials?|products?|equipment|in transit|on the way|delivered|available|on[- ]?site|in stock|yet to buy|still to buy|bom|purchase order|po status|unbought|submittal pending|inventory)\b",
        q,
    ):
        return IntentClassification(
            intent="materials_status",
            confidence=0.93,
            scope_summary="List reconciled products and materials inventory status",
            target_entity=target,
            product_filter=pfilter or "yet_to_arrive",
        )

    # 7. Cost & budget
    if re.search(
        r"\b(budget|cost|spent|spend|committed|invoiced|paid|variance|capex|money|price|how much|delay cost|financial)\b",
        q,
    ):
        return IntentClassification(
            intent="cost_budget",
            confidence=0.92,
            scope_summary="Summarize Project Alpha budget, committed POs, paid spend, and variance",
            target_entity=target or ctx_target,
            normalized_query=norm_query,
        )

    # 8. Uploaded document & saved contact memory questions
    if re.search(
        r"\b(uploaded|upload|document|documents|attached|memorized|memory|phone|mobile|cell|telephone|contact number|mail id|email id|brochure|contract|clause)\b",
        q,
    ) and not re.search(r"\b(report|pdf report|generate)\b", q):
        return IntentClassification(
            intent="document_memory_question",
            confidence=0.92,
            scope_summary="Answer from memorized uploaded documents and saved vendor contact details",
            target_entity=target,
        )

    # 9. Vendor info / history
    if re.search(
        r"\b(vendor|vendors|supplier|suppliers|contractor|meridian|northstar|apex|voltedge|helios|cascade|ironclad|crestline|vanguard|summit|lead time|on-time|purchase history|reliability|email|mail|phone|contact)\b",
        q,
    ):
        return IntentClassification(
            intent="vendor_info",
            confidence=0.90,
            scope_summary="Provide verified vendor directory, contact details, reliability, and prior purchase history",
            target_entity=target,
        )

    # 10. General project question (including 'tell me the current status', 'any idea to complete in time', reminders / pending items)
    if re.search(
        r"\b(project alpha|progress|complete|completion|milestone|schedule|spec|submittal|data center|overview|summary|current status|idea|ideas|finish in time|on time|reminder|reminders|remainder|remainders|pending|waiting for me|while i was away|what did i miss)\b",
        q,
    ):
        return IntentClassification(
            intent="general_project_question",
            confidence=0.84,
            scope_summary="Answer general factual question about Project Alpha from verified records",
            target_entity=target,
        )

    return IntentClassification(
        intent="out_of_scope",
        confidence=0.80,
        scope_summary="Query does not map to available Project Alpha records",
    )


def classify_intent(
    query: str,
    *,
    llm_client: Optional[BaseLLMClient] = None,
    use_llm: bool = True,
    job_id: str = "CHAT-ALPHA-MAIN",
    conversation_context: Optional[str] = None,
    resolved_context: Optional[Any] = None,
) -> IntentClassification:
    """Classify user query via structured LLM output (Pydantic enum), with safe deterministic guardrails."""
    norm_query = normalize_user_query(query)
    fallback = _heuristic_classify(norm_query, resolved_context=resolved_context)
    if not fallback.normalized_query and norm_query != query.strip():
        fallback.normalized_query = norm_query
    if not use_llm or llm_client is None or fallback.needs_clarification:
        return fallback
    if fallback.intent != "out_of_scope" and fallback.confidence >= 0.85:
        return fallback

    try:
        prompt_q = query if norm_query.lower() == query.strip().lower() else f"{query}\n(Possible typo cleanup: {norm_query})"
        res = llm_client.call_structured(
            schema=IntentClassification,
            system_prompt=INTENT_ROUTER_SYSTEM_PROMPT,
            user_prompt=render_intent_router_user_prompt(
                prompt_q,
                conversation_context=conversation_context or "",
            ),
            tier="cheap",
            job_id=job_id,
            node_name="chat_intent_router",
            temperature=0.0,
        )
        # Guardrail 0: conversational or reminders intents stay direct — never force into report/product tables
        if res.intent in ("conversational", "reminders"):
            res.needs_clarification = False
            res.clarifying_question = None
            return res

        # Hard guardrail 1: never allow accidental generate_report unless prompt explicitly mentions report/brief/pdf/docx
        if res.intent == "generate_report" and not re.search(r"\b(reports?|brief|pdf|docx|word)\b", query.lower()):
            return fallback

        # Hard guardrail 2: if LLM chose floor_product_question without any specific target on a plural product query
        # (e.g. "what are the products available"), route cleanly to materials_status with the inferred filter!
        if not res.target_entity and fallback.target_entity:
            res.target_entity = fallback.target_entity
        if not res.product_filter and fallback.product_filter:
            res.product_filter = fallback.product_filter
        if (
            res.intent == "floor_product_question"
            and not res.target_entity
            and not re.search(FLOOR_KEYWORDS, query.lower())
            and re.search(r"\b(products?|materials?|items?|equipment|available|inventory|stock|delivered)\b", query.lower())
        ):
            res.intent = "materials_status"
            res.product_filter = res.product_filter or infer_product_filter(query) or "all"

        # Hard guardrail 3: explicit report/PDF request (especially bid comparison PDFs)
        if fallback.intent == "generate_report" and re.search(r"\b(reports?|brief|pdf|docx|word)\b", query.lower()):
            res.intent = "generate_report"
            if fallback.report_period:
                res.report_period = fallback.report_period

        # Hard guardrail 4: if user explicitly asks to compare/decide/choose cheapest or alternate vendor
        if fallback.intent == "vendor_decision" and res.intent in (
            "document_memory_question",
            "vendor_info",
            "vendor_followup_email",
            "delay_analysis",
            "cost_budget",
            "general_project_question",
        ):
            res.intent = "vendor_decision"

        # Hard guardrail 5: only ask clarification if deterministic heuristic also considers it ultra-vague
        if res.needs_clarification and not fallback.needs_clarification:
            res.needs_clarification = False
            res.clarifying_question = None

        return res
    except Exception:
        return fallback
