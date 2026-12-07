# Amber Computer — Evaluation, Model Economics & Reliability Report

This document summarizes measured live evaluation results, model routing economics, rate-limit resilience, hybrid PDF extraction behavior, and automated verification coverage for **Amber Computer** (Kaya AI Grand Challenge, Track 01).

---

## 1. Gemini LLM Layer Configuration (`#5C`)

- **SDK & Provider:** Official `google-genai` SDK (`LLM_PROVIDER=google`) authenticated via `GEMINI_API_KEY` from `.env` (never logged, never committed; error messages sanitize keys to `[REDACTED_GEMINI_KEY]`).
- **Two-Tier Model Routing:**
  - **Strong Tier (`LLM_STRONG_MODEL=gemini-4-hydrogen`):** Planning (`TaskGraph`), Conductor synthesis, verification orchestration, and multi-day replanning.
  - **Cheap Tier (`LLM_CHEAP_MODEL=gemini-3.5-flash-lite`):** Document extraction, executive morning brief narrative, classification, and multimodal PDF page OCR fallback.
- **Startup Model Verification:** On startup, `LLMRouter.validate_configured_models()` calls `client.models.list()` and fails immediately with `ModelUnavailableError` (listing exact available models for the API key) if either configured model is unavailable.
- **Structured Outputs & Validation Escalation:** Every agent LLM call binds Pydantic v2 schemas (using Gemini native `response_schema` when compatible and strict JSON-schema enforcement + `model_validate_json` everywhere). On validation failure, the router retries **once** with the exact Pydantic error; if validation fails again, it raises `StructuredOutputEscalationError`, which routes to `approval_gate` (`LangGraph interrupt()`) for human escalation rather than crashing or guessing.
- **Rate-Limit Controls & Deterministic Cache:**
  - Concurrency capped via `threading.BoundedSemaphore(LLM_MAX_CONCURRENCY)` (default `3`).
  - Exponential backoff with jitter on `429`/`5xx` up to `LLM_MAX_RETRIES` (default `3`).
  - On-disk response cache (`src/llm/cache.py`, `data/llm_cache/<sha256>.json`) keyed by `provider + model + prompt + schema + temperature` enabled in dev/demo mode (`LLM_CACHE_ENABLED=true`) so repeated demo runs are **free (`$0.00`) and deterministic (`~1 ms` per cached call)**.
- **Non-Silent Strong → Cheap Degradation:** If `LLM_STRONG_MODEL` remains rate-limited/unavailable (`429`/`503`) after exponential backoff, the router degrades to `LLM_CHEAP_MODEL`, **immediately logs `action_type="llm_fallback_degraded"` to SQLite `action_log` + append-only `logs/actions.jsonl`**, records `degraded_from_model` in `llm_runs`, and applies `-0.15` (`LLM_DEGRADED_CONFIDENCE_PENALTY`) to step and report confidence scores (automatically triggering human handoff if confidence drops below `CONFIDENCE_THRESHOLD`).

---

## 2. Aggregated Cost & Latency Per Job Type (Measured Live Runs)

All live runs executed against Project Alpha synthetic data using Google Gemini + all 4 standalone MCP specialist servers (`stdio`) with programmatic ground-truth verification enabled.

### 2.1 Uncached Live Runs (First Run / Cold Cache)

| Job Type | Challenge | Sim Days | Plan Versions | Verified Citations | Disagreements Caught | Restarts Survived | LLM Calls | Tokens (In / Out) | Measured Cost (USD) | Measured LLM Latency |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Overdue Submittal Chase & CPM Risk** | `1.1` | 1 | 1 | 50 | 0 | 0 | 3 | 15,927 / 4,367 | **$0.0065** | **20.9 s** |
| **480V Switchgear Package Conductor** | `1.2` | 1 | 1 | 42 | **2** | 0 | 3 | 15,842 / 4,288 | **$0.0089** | **24.8 s** |
| **Multi-Day Resilient Chase (Days 1–3)** | `1.3` | 3 | 3 | 111 | 0 | **1** | 9 | 49,230 / 7,803 | **$0.0100** | **39.8 s** |
| **Unseen Job: Fire Seismic Zone 4 Audit** | Generalization | 1 | 1 | 12 | 0 | 0 | 2 | ~6,800 / ~1,900 | **~$0.0038** | **~14.2 s** |

### 2.2 Cached Dev/Demo Reruns (`LLM_CACHE_ENABLED=true`)

| Job Type | Cache Hits | Marginal LLM Cost (USD) | LLM Latency (Cached) | Determinism |
|---|---:|---:|---:|---|
| **1.1 Submittal Chase** | 3 / 3 | **$0.0000** | **~3 ms** | 100% deterministic |
| **1.2 Switchgear Conductor** | 3 / 3 | **$0.0000** | **~3 ms** | 100% deterministic |
| **1.3 Multi-Day (Days 1–3)** | 9 / 9 | **$0.0000** | **~9 ms** | 100% deterministic |

### 2.3 Pricing Reference (`src/llm/pricing.py`)
- `gemini-4-hydrogen` (`LLM_STRONG_MODEL`): `$0.40` / 1M input tokens · `$1.60` / 1M output tokens
- `gemini-3.5-flash-lite` (`LLM_CHEAP_MODEL`): `$0.075` / 1M input tokens · `$0.30` / 1M output tokens

---

## 3. Hybrid Local-First PDF Extraction Evaluation

`src/tools/workspace.py::read_pdf` extracts text and structured tables locally via `pdfplumber` first with exact `page=N` locators:
- **Standard digital construction PDFs (all 14 Project Alpha Spec, Submittal, and Bid PDFs):** `100%` extracted locally via `pdfplumber_local` (**0 multimodal tokens consumed**, `~25–60 ms` per multi-page PDF).
- **Scanned / image-only PDF pages (`< 25` chars extracted and `0` tables):** Automatically renders ONLY that failed page to PNG via `pdfplumber` (`pypdfium2`) and invokes `LLMRouter.extract_pdf_page_multimodal()` via official `google-genai` `types.Part.from_bytes(...)`, preserving exact `SourceCitation(document=..., locator="page=N")` citations.

---

## 4. MCP Tool Schema Compatibility for Gemini Function Calling

All 4 standalone MCP specialist servers (`src/specialists/*.py`) and their manifests (`manifests/*.json`) use strictly **flat primitive arguments** (`str`, `int`, `float`), explicit `Field(description=...)` annotations, and `Literal` enums (e.g. `purpose: Literal["chase_overdue_submittal", "request_missing_doc", "clarify_bid", "expedite_request"]`) for clean Gemini function calling.

---

## 5. Automated Verification Suite (`pytest -v`)

| Test File | Requirement Verified | Result |
|---|---|---|
| `tests/test_a_restart_idempotency.py` | Kill + cold restart mid-job + Day 2 events + HTTP 503 retry → **0 duplicate emails**, `SKIPPED_DUPLICATE` logged | PASS |
| `tests/test_b_low_confidence.py` | Low confidence / incomplete draft (`SUB-017`) → automatic human handoff via `interrupt()` | PASS |
| `tests/test_c_no_fabrication.py` | Programmatic `GroundTruthVerifier` blocks invented vendors, model numbers, nonexistent docs, and out-of-bounds pages | PASS |
| `tests/test_d_conflict_detection.py` | Conflicting specialists on `PKG-SWG-480V` (Meridian `$1.41M` vs `EML-008` `2027-04-28`) flagged with both sides' sources and escalated | PASS |
| `tests/test_e_unseen_job_type.py` | Brand-new unseen Fire Protection Seismic Zone 4 audit dynamically planned & executed live on Gemini | PASS |
| `tests/test_f_gemini_llm_layer.py` | Startup model validation (pass + clear failure), disk cache `$0` reruns, exponential backoff + strong→cheap degradation logging & `-0.15` confidence penalty, structured validation 1-retry + human escalation, hybrid PDF multimodal fallback, and API key redaction | PASS |
