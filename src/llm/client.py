"""Gemini-first, provider-agnostic LLM layer (#5C):
- Startup model availability check via google-genai models.list()
- Native Pydantic response_schema structured output + 1 repair retry + human escalation error
- Exponential backoff on 429/5xx + concurrency semaphore + on-disk deterministic response cache
- Explicit strong->cheap fallback with confidence penalty & mandatory ActionLogger audit record
- Multimodal Gemini PDF page extraction fallback for pages where local pdfplumber fails
"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Any, Literal, Optional, Type, TypeVar

from pydantic import BaseModel, ValidationError

from src.config import Settings
from src.llm.cache import DiskResponseCache
from src.llm.pricing import estimate_cost_usd
from src.schemas.common import LLMCallTelemetry
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore

T = TypeVar("T", bound=BaseModel)
Tier = Literal["strong", "cheap"]


class ModelUnavailableError(RuntimeError):
    """Raised on startup if configured LLM_STRONG_MODEL or LLM_CHEAP_MODEL is unavailable to the API key."""


class StructuredOutputEscalationError(RuntimeError):
    """Raised after Pydantic structured validation fails twice (initial + 1 repair retry) -> escalate to human."""

    def __init__(self, schema_name: str, error_detail: str, raw_output: str) -> None:
        super().__init__(f"Structured output validation failed for {schema_name} after repair retry: {error_detail}")
        self.schema_name = schema_name
        self.error_detail = error_detail
        self.raw_output = raw_output[:1200]


def _extract_json_block(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        m = re.search(r"```(?:json)?\s*([\s\S]*?)```", stripped)
        if m:
            return m.group(1).strip()
    first_obj = stripped.find("{")
    first_arr = stripped.find("[")
    starts = [i for i in (first_obj, first_arr) if i != -1]
    if not starts:
        return stripped
    start = min(starts)
    end_char = "}" if stripped[start] == "{" else "]"
    end = stripped.rfind(end_char)
    if end > start:
        return stripped[start : end + 1]
    return stripped


def _is_retryable_status(err_str: str) -> bool:
    low = err_str.lower()
    return any(
        tok in low
        for tok in (
            "429",
            "500",
            "502",
            "503",
            "504",
            "resource_exhausted",
            "unavailable",
            "rate limit",
            "quota",
            "timeout",
            "timed out",
            "overloaded",
        )
    )


def _schema_has_freeform_dict(schema_dict: Any) -> bool:
    """Gemini native response_schema rejects open untyped `object` without `properties` (e.g. dict[str, Any])."""
    if isinstance(schema_dict, dict):
        if schema_dict.get("type") == "object" and "properties" not in schema_dict:
            return True
        if schema_dict.get("additionalProperties") is True:
            return True
        return any(_schema_has_freeform_dict(v) for v in schema_dict.values())
    if isinstance(schema_dict, list):
        return any(_schema_has_freeform_dict(v) for v in schema_dict)
    return False


class BaseLLMClient(ABC):
    """Protocol implemented by LLMRouter (and test doubles in pytest)."""

    @abstractmethod
    def call_structured(
        self,
        *,
        schema: Type[T],
        system_prompt: str,
        user_prompt: str,
        tier: Tier,
        job_id: str,
        node_name: str,
        step_id: Optional[str] = None,
        temperature: float = 0.1,
    ) -> T:
        ...

    @abstractmethod
    def call_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: Tier,
        job_id: str,
        node_name: str,
        step_id: Optional[str] = None,
        temperature: float = 0.2,
    ) -> str:
        ...

    def consume_degradation_penalty(self, job_id: str) -> tuple[float, list[str]]:
        """Return (confidence_penalty, reasons) accumulated for job_id if strong->cheap fallback occurred."""
        return 0.0, []

    def extract_pdf_page_multimodal(
        self,
        *,
        image_bytes: bytes,
        document: str,
        page_num: int,
        job_id: str = "pdf-fallback",
    ) -> str:
        """Optional multimodal PDF page extraction for pages where local pdfplumber fails."""
        return ""


class LLMRouter(BaseLLMClient):
    """Gemini-first LLM router with startup model checks, cache, backoff, concurrency cap, and non-silent fallback."""

    def __init__(
        self,
        settings: Settings,
        store: Optional[StateStore] = None,
        action_logger: Optional[ActionLogger] = None,
        cache: Optional[DiskResponseCache] = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self.action_logger = action_logger
        self.cache = cache or DiskResponseCache(
            settings.llm_cache_dir, enabled=settings.llm_cache_enabled
        )
        self._semaphore = threading.BoundedSemaphore(settings.llm_max_concurrency)
        self._google_client: Any = None
        self._lc_clients: dict[tuple[str, float], Any] = {}
        self._degradations: dict[str, list[dict[str, Any]]] = {}
        self._degradation_lock = threading.Lock()
        self._provider_cooldown_until: dict[str, float] = {}
        self._validated_models: Optional[list[str]] = None

    @staticmethod
    def _is_quota_exhausted(err_s: str) -> bool:
        """True only for daily quota exhaustion (retrying within seconds cannot succeed)."""
        low = err_s.lower()
        return any(
            tok in low
            for tok in (
                "tokens per day",
                "(tpd)",
                "requests per day",
                "(rpd)",
                "per day",
                "daily quota",
            )
        )

    def _set_provider_cooldown(self, provider: str, seconds: float = 60.0) -> None:
        with self._degradation_lock:
            self._provider_cooldown_until[provider] = max(
                self._provider_cooldown_until.get(provider, 0.0),
                time.monotonic() + seconds,
            )

    def _is_provider_cooled_down(self, provider: str) -> bool:
        with self._degradation_lock:
            return self._provider_cooldown_until.get(provider, 0.0) > time.monotonic()

    def model_for_tier(self, tier: Tier) -> str:
        return self.settings.strong_model if tier == "strong" else self.settings.cheap_model

    def _sanitize_error(self, msg: str) -> str:
        """Ensure API keys NEVER leak into logs or exception messages."""
        out = msg
        for k, tag in (
            (self.settings.google_api_key or "", "[REDACTED_GEMINI_KEY]"),
            (self.settings.groq_api_key or "", "[REDACTED_GROQ_KEY]"),
            (self.settings.openai_api_key or "", "[REDACTED_OPENAI_KEY]"),
        ):
            if k and len(k) > 6 and k in out:
                out = out.replace(k, tag)
        return out

    def _get_google_client(self) -> Any:
        if self._google_client is None:
            from google import genai
            from google.genai import types

            api_key = self.settings.google_api_key
            if not api_key:
                raise RuntimeError("GEMINI_API_KEY is not set in environment/.env.")
            retry_opts = (
                types.HttpRetryOptions(attempts=1)
                if hasattr(types, "HttpRetryOptions")
                else None
            )
            http_opts = (
                types.HttpOptions(timeout=12000, retry_options=retry_opts)
                if retry_opts is not None
                else types.HttpOptions(timeout=12000)
            )
            use_vertex = os.getenv("GOOGLE_USE_VERTEXAI", "").lower() in ("1", "true", "yes")
            if use_vertex:
                self._google_client = genai.Client(vertexai=True, api_key=api_key, http_options=http_opts)
            else:
                self._google_client = genai.Client(api_key=api_key, http_options=http_opts)
        return self._google_client

    def validate_configured_models(self) -> list[str]:
        """List models available to the active provider key on startup; fail clearly if configured model is unavailable."""
        if self.settings.llm_provider == "groq":
            if self._validated_models is not None:
                return self._validated_models
            api_key = self.settings.groq_api_key
            if not api_key:
                raise ModelUnavailableError("GROQ_API_KEY is not set in environment/.env.")
            req = urllib.request.Request(
                "https://api.groq.com/openai/v1/models",
                headers={"Authorization": f"Bearer {api_key}", "User-Agent": "amber-client/1.0"},
            )
            try:
                with urllib.request.urlopen(req, timeout=10) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
            except Exception as exc:
                raise ModelUnavailableError(
                    f"Failed to list Groq models on startup: {self._sanitize_error(str(exc))}"
                ) from exc
            available = sorted({str(m.get("id", "")) for m in (payload.get("data") or []) if m.get("id")})
            missing = [
                (env_name, model_id)
                for env_name, model_id in (
                    ("LLM_STRONG_MODEL", self.settings.strong_model),
                    ("LLM_CHEAP_MODEL", self.settings.cheap_model),
                )
                if model_id not in available
            ]
            if missing:
                details = ", ".join(f"{env}='{mid}'" for env, mid in missing)
                raise ModelUnavailableError(
                    f"Configured Groq model(s) unavailable for this API key: {details}. "
                    f"Available Groq models: {available[:15]}"
                )
            self._validated_models = available
            return available

        if self.settings.llm_provider != "google":
            return [self.settings.strong_model, self.settings.cheap_model]
        if self._validated_models is not None:
            return self._validated_models

        client = self._get_google_client()
        try:
            raw_models = list(client.models.list())
        except Exception as exc:
            raise ModelUnavailableError(
                f"Failed to list Gemini models on startup: {self._sanitize_error(str(exc))}"
            ) from exc

        available = sorted(
            {
                str(getattr(m, "name", "")).removeprefix("models/")
                for m in raw_models
                if getattr(m, "name", None)
            }
        )
        missing = [
            (env_name, model_id)
            for env_name, model_id in (
                ("LLM_STRONG_MODEL", self.settings.strong_model),
                ("LLM_CHEAP_MODEL", self.settings.cheap_model),
            )
            if model_id.removeprefix("models/") not in available
        ]
        if missing:
            gemini_choices = [m for m in available if "gemini" in m.lower()][:15]
            details = ", ".join(f"{env}='{mid}'" for env, mid in missing)
            raise ModelUnavailableError(
                f"Configured Gemini model(s) unavailable for this API key: {details}. "
                f"Available Gemini models: {gemini_choices}"
            )

        self._validated_models = available
        return available

    def _get_langchain_model(self, model_name: str, temperature: float) -> Any:
        cache_key = (model_name, temperature)
        if cache_key in self._lc_clients:
            return self._lc_clients[cache_key]

        provider = self.settings.llm_provider
        if provider == "openai":
            from langchain_openai import ChatOpenAI

            if not self.settings.openai_api_key:
                raise RuntimeError("OPENAI_API_KEY is not set in environment/.env.")
            client = ChatOpenAI(
                model=model_name,
                api_key=self.settings.openai_api_key,
                base_url=self.settings.llm_base_url or None,
                temperature=temperature,
            )
        elif provider == "openrouter":
            from langchain_openai import ChatOpenAI

            if not self.settings.openrouter_api_key:
                raise RuntimeError("OPENROUTER_API_KEY is not set in environment/.env.")
            client = ChatOpenAI(
                model=model_name,
                api_key=self.settings.openrouter_api_key,
                base_url=self.settings.llm_base_url or "https://openrouter.ai/api/v1",
                temperature=temperature,
            )
        elif provider == "openai_compatible":
            from langchain_openai import ChatOpenAI

            client = ChatOpenAI(
                model=model_name,
                api_key=self.settings.openai_api_key or "not-required",
                base_url=self.settings.llm_base_url,
                temperature=temperature,
            )
        elif provider == "anthropic":
            from langchain_anthropic import ChatAnthropic

            if not self.settings.anthropic_api_key:
                raise RuntimeError("ANTHROPIC_API_KEY is not set in environment/.env.")
            client = ChatAnthropic(
                model=model_name,
                api_key=self.settings.anthropic_api_key,
                temperature=temperature,
            )
        else:
            raise ValueError(f"Unsupported provider: {provider}")

        self._lc_clients[cache_key] = client
        return client

    def _call_groq_single(
        self,
        *,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        json_mode: bool,
    ) -> tuple[str, int, int, int]:
        api_key = self.settings.groq_api_key
        if not api_key:
            raise RuntimeError("GROQ_API_KEY is not set in environment/.env.")
        base = (self.settings.llm_base_url or "https://api.groq.com/openai/v1").rstrip("/")
        url = f"{base}/chat/completions"
        payload: dict[str, Any] = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            "temperature": temperature,
            "max_tokens": 2048,
        }
        if "gpt-oss" in model_name.lower():
            payload["reasoning_effort"] = "low"
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {api_key}",
                "Content-Type": "application/json",
                "User-Agent": "amber-client/1.0",
            },
        )
        t0 = time.perf_counter()
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="ignore")
            raise RuntimeError(f"Groq HTTP {exc.code}: {self._sanitize_error(err_body[:400])}") from exc
        elapsed_ms = int((time.perf_counter() - t0) * 1000)
        choices = body.get("choices") or []
        msg = (choices[0].get("message") or {}) if choices else {}
        text = str(msg.get("content") or "")
        usage = body.get("usage") or {}
        p_tok = int(usage.get("prompt_tokens", 0) or 0)
        c_tok = int(usage.get("completion_tokens", 0) or 0)
        return text, p_tok, c_tok, elapsed_ms

    def _single_provider_call(
        self,
        *,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        json_mode: bool,
        response_schema: Optional[Type[BaseModel]] = None,
        provider_override: Optional[str] = None,
    ) -> tuple[str, int, int, int]:
        """Perform one semaphore-bounded live API call and return (text, prompt_toks, comp_toks, latency_ms)."""
        provider = provider_override or self.settings.llm_provider

        with self._semaphore:
            t0 = time.perf_counter()
            if provider == "groq":
                return self._call_groq_single(
                    model_name=model_name,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=temperature,
                    json_mode=json_mode,
                )
            if provider == "google":
                from google.genai import types

                client = self._get_google_client()
                cfg_kwargs: dict[str, Any] = {
                    "system_instruction": system_prompt,
                    "temperature": temperature,
                }
                if json_mode:
                    cfg_kwargs["response_mime_type"] = "application/json"
                    if response_schema is not None and not _schema_has_freeform_dict(
                        response_schema.model_json_schema()
                    ):
                        cfg_kwargs["response_schema"] = response_schema

                resp = client.models.generate_content(
                    model=model_name,
                    contents=user_prompt,
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                elapsed_ms = int((time.perf_counter() - t0) * 1000)
                text = resp.text or ""
                usage = getattr(resp, "usage_metadata", None)
                p_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
                c_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
                return text, p_tok, c_tok, elapsed_ms

            from langchain_core.messages import HumanMessage, SystemMessage

            model = self._get_langchain_model(model_name, temperature)
            if json_mode and provider in ("openai", "openrouter", "openai_compatible"):
                model = model.bind(response_format={"type": "json_object"})
            resp = model.invoke([SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)])
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            text = resp.content if isinstance(resp.content, str) else json.dumps(resp.content)
            usage_meta = getattr(resp, "usage_metadata", None) or {}
            p_tok = int(usage_meta.get("input_tokens", 0) or 0)
            c_tok = int(usage_meta.get("output_tokens", 0) or 0)
            if p_tok == 0 and c_tok == 0:
                rm = getattr(resp, "response_metadata", {}) or {}
                tu = rm.get("token_usage") or rm.get("usage") or {}
                p_tok = int(tu.get("prompt_tokens", tu.get("input_tokens", 0)) or 0)
                c_tok = int(tu.get("completion_tokens", tu.get("output_tokens", 0)) or 0)
            return text, p_tok, c_tok, elapsed_ms

    def _call_with_backoff(
        self,
        *,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        json_mode: bool,
        response_schema: Optional[Type[BaseModel]] = None,
        provider_override: Optional[str] = None,
    ) -> tuple[str, int, int, int]:
        """Wrap provider call with exponential backoff + jitter on 429/5xx."""
        max_retries = self.settings.llm_max_retries
        last_exc: Optional[Exception] = None
        for attempt in range(max_retries + 1):
            try:
                kwargs: dict[str, Any] = {
                    "model_name": model_name,
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                    "temperature": temperature,
                    "json_mode": json_mode,
                    "response_schema": response_schema,
                }
                if provider_override is not None:
                    kwargs["provider_override"] = provider_override
                return self._single_provider_call(**kwargs)
            except Exception as exc:
                last_exc = exc
                err_s = self._sanitize_error(str(exc))
                active_provider = provider_override or self.settings.llm_provider
                if self._is_quota_exhausted(err_s):
                    self._set_provider_cooldown(active_provider, 60.0)
                    raise
                if attempt < max_retries and _is_retryable_status(err_s):
                    delay = min(8.0, (0.6 * (2**attempt)) + random.uniform(0.05, 0.25))
                    time.sleep(delay)
                    continue
                raise
        assert last_exc is not None
        raise last_exc

    def _record_degradation(
        self,
        *,
        job_id: str,
        step_id: Optional[str],
        node_name: str,
        requested_model: str,
        fallback_model: str,
        reason: str,
    ) -> None:
        """Record strong->cheap degradation visibly in ActionLogger + confidence penalty queue."""
        penalty = self.settings.llm_degraded_confidence_penalty
        event = {
            "requested_model": requested_model,
            "fallback_model": fallback_model,
            "confidence_penalty": penalty,
            "reason": self._sanitize_error(reason)[:240],
        }
        with self._degradation_lock:
            self._degradations.setdefault(job_id, []).append(event)

        if self.action_logger is not None:
            sim_day = 1
            if self.store is not None:
                job = self.store.get_job(job_id)
                if job:
                    sim_day = int(job["current_sim_day"])
            self.action_logger.log(
                job_id=job_id,
                step_id=step_id,
                simulated_day=sim_day,
                actor=f"llm:{node_name}",
                action_type="llm_fallback_degraded",
                status="EXECUTED",
                request={"requested_model": requested_model, "tier": "strong"},
                response=event,
            )

    def consume_degradation_penalty(self, job_id: str) -> tuple[float, list[str]]:
        with self._degradation_lock:
            events = self._degradations.pop(job_id, [])
        if not events:
            return 0.0, []
        total_penalty = min(0.35, sum(float(e["confidence_penalty"]) for e in events))
        reasons = [
            f"Degraded from {e['requested_model']} to {e['fallback_model']} (-{e['confidence_penalty']:.2f} conf): {e['reason']}"
            for e in events
        ]
        return total_penalty, reasons

    def _invoke_with_cache_and_fallback(
        self,
        *,
        tier: Tier,
        job_id: str,
        step_id: Optional[str],
        node_name: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        json_mode: bool,
        schema: Optional[Type[BaseModel]] = None,
    ) -> tuple[str, str, int, int, int, bool, Optional[str]]:
        """Execute cached/retried call with explicit strong->cheap fallback if strong is rate-limited/unavailable."""
        primary_model = self.model_for_tier(tier)
        schema_name = schema.__name__ if schema else ""
        cache_key = DiskResponseCache.build_key(
            provider=self.settings.llm_provider,
            model_name=primary_model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            schema_name=schema_name,
            temperature=temperature,
            json_mode=json_mode,
        )

        # 1. Check deterministic on-disk response cache first (free & instant in dev/demo mode)
        cached = self.cache.get(cache_key)
        if cached is not None:
            return (
                cached["text"],
                cached["actual_model"],
                int(cached.get("prompt_tokens", 0)),
                int(cached.get("completion_tokens", 0)),
                1,  # 1ms local disk read
                True,
                None,
            )

        # 2. If primary provider is in 429 quota cooldown, fail over immediately without wasting retry sleeps
        if self._is_provider_cooled_down(self.settings.llm_provider):
            fallback_model_cd: Optional[str] = None
            fallback_provider_cd: Optional[str] = None
            if self.settings.llm_provider == "groq" and self.settings.google_api_key:
                fallback_provider_cd = "google"
                fallback_model_cd = self.settings.fallback_model or "gemini-3.5-flash-lite"
            elif self.settings.llm_provider == "google" and self.settings.groq_api_key:
                fallback_provider_cd = "groq"
                fallback_model_cd = "openai/gpt-oss-120b"
            if fallback_model_cd is not None:
                text, p_tok, c_tok, lat_ms = self._call_with_backoff(
                    model_name=fallback_model_cd,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=temperature,
                    json_mode=json_mode,
                    response_schema=schema,
                    provider_override=fallback_provider_cd,
                )
                self._record_degradation(
                    job_id=job_id,
                    step_id=step_id,
                    node_name=node_name,
                    requested_model=primary_model,
                    fallback_model=fallback_model_cd,
                    reason=f"Provider '{self.settings.llm_provider}' in 429 rate-limit cooldown",
                )
                return text, fallback_model_cd, p_tok, c_tok, lat_ms, False, primary_model

        # 3. Primary model with exponential backoff on 5xx/timeouts (instant failover on 429)
        try:
            text, p_tok, c_tok, lat_ms = self._call_with_backoff(
                model_name=primary_model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                json_mode=json_mode,
                response_schema=schema,
            )
            self.cache.set(
                cache_key,
                text=text,
                actual_model=primary_model,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
            )
            return text, primary_model, p_tok, c_tok, lat_ms, False, None
        except Exception as exc:
            err_s = self._sanitize_error(str(exc))
            # 3. Same-provider alternate-tier failover OR cross-provider Groq <-> Gemini failover (NEVER silent!)
            alt_model = self.settings.cheap_model if tier == "strong" else self.settings.strong_model
            fallback_model: Optional[str] = None
            fallback_provider: Optional[str] = None
            if _is_retryable_status(err_s) and alt_model != primary_model:
                fallback_model = alt_model
            elif _is_retryable_status(err_s):
                if self.settings.llm_provider == "groq" and self.settings.google_api_key:
                    fallback_provider = "google"
                    fallback_model = self.settings.fallback_model or "gemini-3.5-flash-lite"
                elif self.settings.llm_provider == "google" and self.settings.groq_api_key:
                    fallback_provider = "groq"
                    fallback_model = "openai/gpt-oss-120b"

            if fallback_model is not None:
                text, p_tok, c_tok, lat_ms = self._call_with_backoff(
                    model_name=fallback_model,
                    system_prompt=system_prompt,
                    user_prompt=user_prompt,
                    temperature=temperature,
                    json_mode=json_mode,
                    response_schema=schema,
                    provider_override=fallback_provider,
                )
                self._record_degradation(
                    job_id=job_id,
                    step_id=step_id,
                    node_name=node_name,
                    requested_model=primary_model,
                    fallback_model=fallback_model,
                    reason=err_s,
                )
                return text, fallback_model, p_tok, c_tok, lat_ms, False, primary_model
            raise

    def _record_telemetry(
        self,
        *,
        job_id: str,
        step_id: Optional[str],
        node_name: str,
        model_name: str,
        tier: Tier,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: int,
        cache_hit: bool = False,
        degraded_from_model: Optional[str] = None,
    ) -> None:
        if self.store is None:
            return
        cost = 0.0 if cache_hit else estimate_cost_usd(model_name, prompt_tokens, completion_tokens)
        self.store.record_llm_run(
            LLMCallTelemetry(
                job_id=job_id,
                step_id=step_id,
                node_name=node_name,
                provider=self.settings.llm_provider,
                model_name=model_name,
                tier=tier,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=latency_ms,
                cost_usd=cost,
                cache_hit=cache_hit,
                degraded_from_model=degraded_from_model,
            )
        )

    def call_structured(
        self,
        *,
        schema: Type[T],
        system_prompt: str,
        user_prompt: str,
        tier: Tier,
        job_id: str,
        node_name: str,
        step_id: Optional[str] = None,
        temperature: float = 0.1,
    ) -> T:
        schema_json = json.dumps(schema.model_json_schema(), indent=2)
        strict_system = (
            f"{system_prompt}\n\n"
            "OUTPUT CONTRACT:\n"
            "Return ONLY a single valid JSON object conforming strictly to this JSON Schema. "
            "No markdown fences, no commentary, no invented facts.\n"
            f"JSON_SCHEMA:\n{schema_json}"
        )

        last_err: Optional[Exception] = None
        last_candidate = ""
        current_prompt = user_prompt
        for attempt in range(2):
            raw_text, actual_model, p_tok, c_tok, lat_ms, cache_hit, degraded_from = (
                self._invoke_with_cache_and_fallback(
                    tier=tier,
                    job_id=job_id,
                    step_id=step_id,
                    node_name=f"{node_name}{'' if attempt == 0 else '_repair'}",
                    system_prompt=strict_system,
                    user_prompt=current_prompt,
                    temperature=temperature,
                    json_mode=True,
                    schema=schema,
                )
            )
            self._record_telemetry(
                job_id=job_id,
                step_id=step_id,
                node_name=f"{node_name}{'' if attempt == 0 else '_repair'}",
                model_name=actual_model,
                tier=tier,
                prompt_tokens=p_tok,
                completion_tokens=c_tok,
                latency_ms=lat_ms,
                cache_hit=cache_hit,
                degraded_from_model=degraded_from,
            )
            last_candidate = _extract_json_block(raw_text)
            try:
                return schema.model_validate_json(last_candidate)
            except (ValidationError, ValueError) as exc:
                last_err = exc
                current_prompt = (
                    f"{user_prompt}\n\n"
                    f"PREVIOUS OUTPUT FAILED PYDANTIC VALIDATION:\n{exc}\n\n"
                    f"PREVIOUS OUTPUT WAS:\n{last_candidate[:2500]}\n\n"
                    "Return a corrected JSON object strictly matching JSON_SCHEMA."
                )

        raise StructuredOutputEscalationError(
            schema_name=schema.__name__,
            error_detail=str(last_err),
            raw_output=last_candidate,
        )

    def call_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: Tier,
        job_id: str,
        node_name: str,
        step_id: Optional[str] = None,
        temperature: float = 0.2,
    ) -> str:
        text, actual_model, p_tok, c_tok, lat_ms, cache_hit, degraded_from = (
            self._invoke_with_cache_and_fallback(
                tier=tier,
                job_id=job_id,
                step_id=step_id,
                node_name=node_name,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                json_mode=False,
            )
        )
        self._record_telemetry(
            job_id=job_id,
            step_id=step_id,
            node_name=node_name,
            model_name=actual_model,
            tier=tier,
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            latency_ms=lat_ms,
            cache_hit=cache_hit,
            degraded_from_model=degraded_from,
        )
        return text.strip()

    def extract_media_multimodal(
        self,
        *,
        media_bytes: bytes,
        mime_type: str,
        filename: str,
        prompt: str,
        job_id: str = "media-ingest",
        node_name: str = "media_multimodal",
    ) -> str:
        """Multimodal Gemini analysis for images (site photos / scanned PDFs) and audio recordings."""
        if not self.settings.google_api_key:
            return ""
        from google.genai import types

        model_name = (
            self.settings.cheap_model
            if self.settings.llm_provider == "google"
            else (self.settings.fallback_model or "gemini-3.5-flash-lite")
        )
        client = self._get_google_client()
        with self._semaphore:
            t0 = time.perf_counter()
            resp = client.models.generate_content(
                model=model_name,
                contents=[
                    types.Part.from_bytes(data=media_bytes, mime_type=mime_type),
                    prompt,
                ],
                config=types.GenerateContentConfig(temperature=0.0),
            )
            elapsed_ms = int((time.perf_counter() - t0) * 1000)

        text = (resp.text or "").strip()
        usage = getattr(resp, "usage_metadata", None)
        p_tok = int(getattr(usage, "prompt_token_count", 0) or 0)
        c_tok = int(getattr(usage, "candidates_token_count", 0) or 0)
        self._record_telemetry(
            job_id=job_id,
            step_id=None,
            node_name=node_name,
            model_name=model_name,
            tier="cheap",
            prompt_tokens=p_tok,
            completion_tokens=c_tok,
            latency_ms=elapsed_ms,
            cache_hit=False,
        )
        return text

    def extract_pdf_page_multimodal(
        self,
        *,
        image_bytes: bytes,
        document: str,
        page_num: int,
        job_id: str = "pdf-fallback",
    ) -> str:
        """Multimodal Gemini PDF/page OCR fallback used ONLY on pages where local pdfplumber fails."""
        prompt = (
            f"Extract ALL visible text, tables, ratings, model numbers, exclusions, and stamps verbatim "
            f"from page {page_num} of construction document '{document}'. "
            "Do NOT invent any illegible or missing values — write '[ILLEGIBLE]' if unreadable."
        )
        return self.extract_media_multimodal(
            media_bytes=image_bytes,
            mime_type="image/png",
            filename=document,
            prompt=prompt,
            job_id=job_id,
            node_name=f"pdf_multimodal_p{page_num}",
        )
