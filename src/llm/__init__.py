"""Gemini-first, provider-agnostic LLM layer with caching, backoff, concurrency, and telemetry."""
from src.llm.cache import DiskResponseCache
from src.llm.client import (
    BaseLLMClient,
    LLMRouter,
    ModelUnavailableError,
    StructuredOutputEscalationError,
)
from src.llm.pricing import MODEL_PRICING_PER_1M, estimate_cost_usd

__all__ = [
    "BaseLLMClient",
    "DiskResponseCache",
    "LLMRouter",
    "MODEL_PRICING_PER_1M",
    "ModelUnavailableError",
    "StructuredOutputEscalationError",
    "estimate_cost_usd",
]
