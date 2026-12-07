"""Grounded Gemini LLM answer enhancer with strict zero-hallucination & INR-only guardrails.

Takes deterministic, code-fetched VERIFIED_PROJECT_DATA and produces a natural,
helpful plain-English response via our centralized prompt template. Validates the
LLM output against strict currency, jargon, and entity-ID checks; if any check
fails or LLM is disabled/unavailable, falls back cleanly to the deterministic answer.
"""
from __future__ import annotations

import json
import re
from typing import Any, Optional

from src.llm.client import BaseLLMClient
from src.llm.prompt_templates import (
    CHAT_ANSWER_SYSTEM_PROMPT,
    render_chat_answer_user_prompt,
)
from src.reports.validator import find_ungrounded_tokens
from src.schemas.chat import GroundedChatAnswer

_FORBIDDEN_USD_RE = re.compile(r"\$\s*\d|\bUSD\b", re.IGNORECASE)
_FORBIDDEN_JARGON_RE = re.compile(
    r"\b(idempotency|orchestrator|PostgresSaver|WAITING_HUMAN|YET_TO_BUY|SUBMITTAL_PENDING|IN_TRANSIT)\b"
    r"|(?:\bS\d+\s*(?::|·|-|—)\s*(?:read_|query_|synthesize))",
    re.IGNORECASE,
)
_ENTITY_ID_RE = re.compile(r"\b(?:MAT|VND|FLR|DLY|SUB|ACT|EML|PO)-\d{3,4}(?:-\d{3})?\b|\bFLR-ROOF\b", re.IGNORECASE)


def _passes_guardrails(
    answer: GroundedChatAnswer,
    verified_data: dict[str, Any],
    fallback_answer: str = "",
    fallback_details: Optional[str] = None,
    conversation_context: Optional[str] = None,
) -> bool:
    combined = f"{answer.answer_text}\n{answer.details_text or ''}"
    # 1. Strict INR-only compliance (ZERO '$' or 'USD')
    if _FORBIDDEN_USD_RE.search(combined):
        return False
    # 2. Plain-language rule (no internal software jargon or raw enum codes)
    if _FORBIDDEN_JARGON_RE.search(combined):
        return False
    # 3. Never allow invented entity IDs absent from the verified payload or active conversation context
    allowed_payload = {
        "verified_data": verified_data,
        "fallback_answer": fallback_answer,
        "fallback_details": fallback_details or "",
        "conversation_context": conversation_context or "",
    }
    blob_upper = json.dumps(allowed_payload, default=str).upper()
    for found_id in _ENTITY_ID_RE.findall(combined):
        if found_id.upper() not in blob_upper:
            return False
    # 4. Reject ungrounded INR amounts, percentages, numbers, or dates
    if find_ungrounded_tokens(combined, allowed_data=allowed_payload):
        return False
    return True


def enhance_answer_with_llm(
    *,
    query: str,
    intent: str,
    verified_data: dict[str, Any],
    fallback_answer: str,
    fallback_details: Optional[str] = None,
    product_filter: Optional[str] = None,
    conversation_context: Optional[str] = None,
    llm_client: Optional[BaseLLMClient] = None,
    use_llm: bool = True,
    job_id: str = "CHAT-ALPHA-MAIN",
) -> tuple[str, Optional[str]]:
    """Synthesize a crisp, natural, data-grounded answer with Gemini/Groq; falls back safely on any violation."""
    if not use_llm or llm_client is None:
        return fallback_answer, fallback_details

    user_prompt = render_chat_answer_user_prompt(
        query=query,
        intent=intent,
        verified_data=verified_data,
        product_filter=product_filter,
        conversation_context=conversation_context,
    )
    try:
        res = llm_client.call_structured(
            schema=GroundedChatAnswer,
            system_prompt=CHAT_ANSWER_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            tier="cheap",
            job_id=job_id,
            node_name="chat_answer_synthesizer",
            temperature=0.15,
        )
        if not _passes_guardrails(res, verified_data, fallback_answer, fallback_details, conversation_context):
            return fallback_answer, fallback_details
        clean_answer = _normalize_bullets(res.answer_text.strip())
        raw_details = (res.details_text or "").strip()
        clean_details = _normalize_bullets(raw_details) if raw_details else fallback_details
        return (clean_answer or fallback_answer), clean_details
    except Exception:
        return fallback_answer, fallback_details


def _normalize_bullets(text: str) -> str:
    """Ensure inline '- ' bullet lists emitted by an LLM render on crisp separate lines."""
    if not text:
        return text
    # Convert "...: - Item 1 - Item 2" or "...) - Item 2" into clean newline-separated bullets
    return re.sub(r"(?<=[:.)])\s+-\s+(?=[A-Z0-9₹])", "\n- ", text)
