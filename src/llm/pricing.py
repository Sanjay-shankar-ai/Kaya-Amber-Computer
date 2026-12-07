"""Model token pricing lookup (USD per 1M tokens) for run cost accounting."""
from __future__ import annotations

# (input_usd_per_1m, output_usd_per_1m)
MODEL_PRICING_PER_1M: dict[str, tuple[float, float]] = {
    # Google Gemini
    "gemini-4-neon": (2.50, 12.00),
    "gemini-4-argon": (1.50, 8.00),
    "gemini-4-carbon": (1.25, 6.00),
    "gemini-4-hydrogen": (0.40, 1.60),
    "gemini-3.8-flash": (0.30, 1.20),
    "gemini-3.7-flash": (0.25, 1.00),
    "gemini-3.6-flash": (0.20, 0.80),
    "gemini-3.5-flash": (0.20, 0.80),
    "gemini-3.5-flash-lite": (0.075, 0.30),
    "gemini-3.1-flash-lite": (0.075, 0.30),
    "gemini-2.5-pro": (1.25, 10.00),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-flash-lite": (0.10, 0.40),
    "gemini-2.0-flash": (0.10, 0.40),
    "gemini-2.0-flash-lite": (0.075, 0.30),
    "gemini-1.5-pro": (1.25, 5.00),
    "gemini-1.5-flash": (0.075, 0.30),
    # OpenAI & Groq Open-Weight
    "gpt-oss-120b": (0.15, 0.75),
    "gpt-oss-20b": (0.10, 0.50),
    "gpt-4.1": (2.00, 8.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1-nano": (0.10, 0.40),
    "gpt-4o": (2.50, 10.00),
    "gpt-4o-mini": (0.15, 0.60),
    "o3-mini": (1.10, 4.40),
    # Anthropic
    "claude-sonnet-4-5": (3.00, 15.00),
    "claude-sonnet-4-20250514": (3.00, 15.00),
    "claude-3-7-sonnet-latest": (3.00, 15.00),
    "claude-3-5-sonnet-latest": (3.00, 15.00),
    "claude-haiku-4-5": (0.80, 4.00),
    "claude-3-5-haiku-latest": (0.80, 4.00),
}

DEFAULT_PRICING_PER_1M = (1.00, 4.00)


def estimate_cost_usd(model_name: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Compute estimated USD cost from token counts using normalized model matching."""
    key = model_name.strip().lower()
    # Strip provider prefixes like 'google/' or 'openai/' used by OpenRouter
    if "/" in key:
        key = key.split("/", 1)[1]
    pricing = MODEL_PRICING_PER_1M.get(key)
    if pricing is None:
        for known, rates in MODEL_PRICING_PER_1M.items():
            if known in key:
                pricing = rates
                break
    if pricing is None:
        pricing = DEFAULT_PRICING_PER_1M
    in_rate, out_rate = pricing
    cost = (prompt_tokens / 1_000_000.0) * in_rate + (completion_tokens / 1_000_000.0) * out_rate
    return round(cost, 6)


def estimate_cost_inr(
    model_name: str,
    prompt_tokens: int,
    completion_tokens: int,
    usd_inr_rate: float = 84.0,
) -> float:
    """Convert estimated LLM API token billing cost to INR at the configured USD_INR_RATE."""
    return round(estimate_cost_usd(model_name, prompt_tokens, completion_tokens) * float(usd_inr_rate), 4)
