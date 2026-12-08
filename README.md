# Amber Computer — Unified Construction Procurement Agent
**Kaya AI Grand Challenge | Track 01: Amber General Intelligence (1.1 + 1.2 + 1.3 Unified)**

Amber Computer is a durable, verifiable construction procurement agent built as **one custom LangGraph `StateGraph` orchestrator** backed by **SQLite as the source of truth** and **independent MCP specialist servers** (official `mcp` SDK + `langchain-mcp-adapters`).

It delivers all three Track 1 capabilities inside a single unified system:

## Web Application Access (Demo Login)
- **Live Vercel App:** `https://kaya-amber-computer.vercel.app`
- **Username:** `ProjectManager` *(or email `coordinator@carebridge.com`)*
- **Password:** `CoordinatorPass123!`

---

- **1.1 Any Job End-to-End:** Accepts any plain-English construction procurement job, discovers workspace files & specialist manifests dynamically (zero built-in answers), executes across messy emails/CSVs/PDFs/schedules, gates irreversible actions behind human approval, and emits a strict Pydantic `JobReport` JSON + next-morning PM brief.
- **1.2 The Conductor:** Decomposes complex goals (such as ordering the 480V Main Switchgear package `PKG-SWG-480V` by `15-03-2027` within `₹12,20,00,000` excl. GST) across plug-and-play MCP specialists, programmatically verifies every citation and entity, **catches disagreements between specialists instead of silently merging them**, and preserves a complete followable audit trail.
- **1.3 Days, Not Minutes:** Persists durable job state in SQLite (`amber_state.db`) + LangGraph `SqliteSaver` checkpoints (`langgraph_checkpoints.db`), survives simulated multi-day events (late replies, slipped dates, missing documents, transient `HTTP 503` tool failures, and forced cold process restarts), replans dynamically, and **guarantees zero duplicate emails or orders** via code-enforced `BEGIN IMMEDIATE` idempotency locking.

---

## Architecture

```mermaid
flowchart TD
    USER["Site PM / Procurement Lead / Kaya Amber Host"] --> UI["Operator Dashboard (HTML/JS)"]
    USER --> MCP_GW["Amber MCP Gateway (src/mcp_gateway.py)"]
    UI --> API["FastAPI Orchestration API"]
    MCP_GW --> API
    SIM["Multi-Day Event Simulator"] --> API
    API --> LG

    subgraph LG["LangGraph Custom StateGraph (SqliteSaver Checkpointer)"]
        INTAKE["intake_and_sync (State Digest + Trim)"] --> EVENT["event_handler"]
        INTAKE --> PLAN["planner (Strong LLM -> TaskGraph DAG)"]
        INTAKE --> ROUTE["router / conductor (Manifest Matcher)"]
        EVENT --> PLAN
        PLAN --> ROUTE
        ROUTE -->|"read_tool / synthesis"| TOOL["tool_executor (Bounded Retry)"]
        ROUTE -->|"specialist MCP"| SPEC["specialist_caller (MCP Client)"]
        ROUTE -->|"irreversible action"| GATE["approval_gate (interrupt)"]
        ROUTE -->|"all done"| REPORT["reporter (JobReport JSON)"]
        TOOL --> VERIFY["verifier (Schema + Source + Anti-Hallucination + Conflict)"]
        SPEC --> VERIFY
        VERIFY -->|"low confidence / fabrication / conflict"| GATE
        VERIFY -->|"verified OK"| ROUTE
        GATE -->|"approved side effect"| EXEC["side_effect_executor (Idempotency Lock)"]
        GATE -->|"rejected / override"| PLAN
        EXEC --> ROUTE
    end

    SPEC -->|"MCP (stdio / HTTP)"| S1["spec-compliance-checker"]
    SPEC -->|"MCP (stdio / HTTP)"| S2["schedule-risk-scorer"]
    SPEC -->|"MCP (stdio / HTTP)"| S3["bid-leveling-specialist"]
    SPEC -->|"MCP (stdio / HTTP)"| S4["vendor-comms-drafter"]

    LG <--> DB["SQLite Source of Truth (amber_state.db)"]
    EXEC --> JSONL["Append-Only logs/actions.jsonl"]
```

Full standalone diagram: [`docs/architecture.mmd`](docs/architecture.mmd).

---

## Quick Start (One-Command Setup)

### Option A — Local (Windows PowerShell)
```powershell
# 1. Copy .env.example -> .env and add your LLM API key (Google, OpenAI, Anthropic, or OpenRouter)
Copy-Item .env.example .env

# 2. One-command venv install + synthetic dataset generation + launch dashboard at http://localhost:8000
.\run.ps1
```

### Option B — Local (macOS / Linux)
```bash
cp .env.example .env   # add your API key
chmod +x run.sh
./run.sh
```

### Option C — Docker Compose (Independent MCP Specialist Containers over Streamable HTTP)
```bash
cp .env.example .env   # add your API key
docker compose up --build
```
- **Operator Dashboard & FastAPI API:** `http://localhost:8000`
- **Independent MCP Specialist Servers:** ports `8101` (`spec-compliance`), `8102` (`schedule-risk`), `8103` (`bid-leveling`), `8104` (`vendor-comms`).

### Option D — Mission-Control Next.js Frontend ("Blueprint Meets Mission Control")
```bash
# Terminal 1: FastAPI + LangGraph + MCP backend (http://localhost:8000)
.\run.ps1            # or ./run.sh

# Terminal 2: Next.js + Tailwind + Framer Motion + Recharts frontend (http://localhost:3000)
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000` for the full Blueprint landing page (`/`), 3-pane mission chat & Job Replay (`/chat`), Critical-Path Gantt Schedule (`/schedule`), Source Viewer Drawer, Demo Mode, and 10-section Paper Report (`/report/sample`) with PDF, DOCX, and JSON export. Toggle **FIXTURES / LIVE API** in the header anytime.

### Calling Amber Computer as an MCP Server
In addition to every specialist running as an independent MCP server (orchestrator as MCP client), Amber Computer itself can also be invoked as an MCP server by Kaya's Amber host:
```bash
python -m src.mcp_gateway                        # stdio transport
python -m src.mcp_gateway --transport http --port 8100
```
Exposes: `submit_procurement_job`, `get_job_report`, `resolve_human_approval`, `advance_simulated_day`, and `list_specialist_manifests`.

---

## Plug-and-Play Specialist Manifests (`manifests/*.json`)

Adding a new specialist requires **zero orchestrator code changes**:
1. Add an MCP server implementing your tool(s) returning structured JSON with `citations` and `confidence`.
2. Drop a JSON manifest file in `manifests/` defining `specialist_id`, `transport`, `mcp_tools`, and `conflict_dimensions`.
3. `SpecialistRegistry` (`src/specialists/manifest_loader.py`) automatically discovers it and injects its contract into the Planner and Router.

Included independent MCP servers:
| Specialist ID | Module | Purpose |
|---|---|---|
| `spec-compliance-checker` | `src/specialists/compliance_server.py` | Audits spec PDFs vs. submittal/bid PDFs (`COMPLIES`, `DEVIATES`, `MISSING_DATA`) with exact page citations. |
| `schedule-risk-scorer` | `src/specialists/risk_scorer_server.py` | Ranks overdue submittals & bid delivery dates against CPM float, critical path, milestones, and live inbox emails. |
| `bid-leveling-specialist` | `src/specialists/bid_leveling_server.py` | Levels multi-vendor switchgear bids using spec allowances, uncovering hidden exclusions and total leveled cost. |
| `vendor-comms-drafter` | `src/specialists/comms_drafter_server.py` | Drafts grounded, zero-fabrication vendor follow-up emails from verified records. |

---

## Hard Requirements Compliance Matrix

| Requirement | Implementation |
|---|---|
| **Structured JSON Output** | Strict Pydantic v2 schemas (`src/schemas/`): `JobReport`, `ComplianceReport`, `ScheduleRiskReport`, `BidLevelingReport`, `DisagreementRecord`, `ApprovalRequest`. |
| **Specialists as MCP Servers** | 4 standalone FastMCP servers (`stdio` & `streamable-http`), invoked by LangGraph via `langchain-mcp-adapters` `MultiServerMCPClient`. |
| **Sources Cited Everywhere** | Every claim carries `SourceCitation(source_type, document, locator, excerpt, verified)` pointing to exact PDF page, CSV row, email ID, or schedule activity ID. |
| **Confidence + Human Handoff** | Every specialist/verifier output carries `ConfidenceAssessment`; scores `< CONFIDENCE_THRESHOLD` (`0.75`) or missing critical data trigger LangGraph `interrupt()` human handoff. |
| **Zero Fabrication** | Programmatic `GroundTruthVerifier` (`src/tools/ground_truth.py`) validates every cited file, PDF page bound, CSV row bound, vendor ID/name, model number, email ID, and activity ID against disk in code. |
| **Approval Before Irreversible Actions** | `send_email`, `update_submittal_log`, and `place_order` always route through `approval_gate` (`langgraph.types.interrupt()`). |
| **Full Action & Specialist Logging** | Every plan, tool, specialist call, verification, conflict, approval, and side effect written to SQLite `action_log` + append-only `logs/actions.jsonl`. |
| **Durable State & Restart Safety** | SQLite job state (`jobs`, `task_steps`, `approvals`, `disagreements`, `processed_events`, `vendor_notes`) + LangGraph `SqliteSaver` checkpointer + SQLite partial unique index & `BEGIN IMMEDIATE` idempotency guard (`src/storage/idempotency.py`). |
| **No Built-In Answers** | Dynamic workspace discovery + manifest-driven LLM planner works on brand-new unseen construction jobs (verified in `tests/test_e_unseen_job_type.py`). |

---

## Models Used, Cost & Latency Per Run (`#5C` Gemini LLM Layer)

Powered by the official **`google-genai`** SDK (`GEMINI_API_KEY` from `.env`, never logged or committed; provider-agnostic wrapper also supports `openai`, `anthropic`, `openrouter`, and `openai_compatible`). See full methodology and cached vs. uncached analysis in [`EVALUATION.md`](EVALUATION.md).

- **Strong Tier (`LLM_STRONG_MODEL=gemini-4-hydrogen`):** Planning, Conductor orchestration, verification, synthesis, and report narrative (`₹33.60 / ₹134.40` per 1M in/out tokens at `USD_INR_RATE=84.0`; original API billing `$0.40 / $1.60`).
- **Cheap Tier (`LLM_CHEAP_MODEL=gemini-3.5-flash-lite`):** Extraction, drafting, classification, executive briefing, and multimodal PDF page fallback (`₹6.30 / ₹25.20` per 1M in/out tokens at `USD_INR_RATE=84.0`; original API billing `$0.075 / $0.30`).
- **Guardrails Built Into `src/llm/client.py`:**
  - **Startup validation:** Lists models available to `GEMINI_API_KEY` via `client.models.list()` and fails with a clear `ModelUnavailableError` if a configured model is unavailable.
  - **Structured output + escalation:** Binds Pydantic `response_schema` where supported + validates every output; on failure, retries **once** with the validation error, then escalates cleanly to a human via `approval_gate` (`interrupt()`).
  - **Rate limits & deterministic cache:** Bounded concurrency semaphore (`LLM_MAX_CONCURRENCY=3`), exponential backoff with jitter on `429`/`5xx`, and on-disk response cache (`data/llm_cache/`) for free (`₹0.00` / `$0.00`), deterministic dev/demo reruns.
  - **Non-silent fallback:** If `LLM_STRONG_MODEL` is rate-limited after retries, degrades to `LLM_CHEAP_MODEL`, logs `llm_fallback_degraded` to SQLite `action_log` + `logs/actions.jsonl`, and lowers confidence scores by `-0.15`.
  - **Hybrid PDF extraction:** Extracts text/tables locally first with `pdfplumber` + `page=N` citations; invokes Gemini multimodal (`types.Part.from_bytes`) ONLY for pages where local extraction fails.

### Measured End-to-End Benchmarks (`python -m scripts.run_demo_scenarios`)

All runs executed live against Google Gemini + all 4 real standalone MCP specialist servers (`stdio`), with programmatic ground-truth verification enabled. App displays INR converted via `USD_INR_RATE=84.0` (original provider USD billing listed alongside for transparency):

| Job Type | Challenge | Sim Days | Plan Versions | Verified Citations | Disagreements Caught | Cold Restarts Survived | LLM Calls | Tokens (In / Out) | Uncached Cost (INR @ ₹84) | Original Billing (USD) | Uncached LLM Latency | Cached Rerun Cost |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| **Overdue Submittal Chase & CPM Risk** | `1.1` | 1 | 1 | 50 | 0 | 0 | 3 | 15,927 / 4,367 | **₹0.55** | `$0.0065` | **20.9 s** | **₹0.00** |
| **480V Switchgear Conductor** | `1.2` | 1 | 1 | 42 | **2** | 0 | 3 | 15,842 / 4,288 | **₹0.75** | `$0.0089` | **24.8 s** | **₹0.00** |
| **Multi-Day Resilience (Days 1–3)** | `1.3` | 3 | 3 | 111 | 0 | **1** | 9 | 49,230 / 7,803 | **₹0.84** | `$0.0100` | **39.8 s** | **₹0.00** |
| **Unseen Fire Seismic Zone 4 Audit** | General | 1 | 1 | 12 | 0 | 0 | 2 | ~6,800 / ~1,900 | **~₹0.32** | `~$0.0038` | **~14.2 s** | **₹0.00** |

- Raw benchmark ledger saved in [`data/benchmark_results.json`](data/benchmark_results.json); full evaluation report in [`EVALUATION.md`](EVALUATION.md). Re-run anytime with `python -m scripts.run_demo_scenarios` or inspect SQLite via `python -m scripts.benchmark_report`.

---

## Synthetic Dataset (`Project Alpha — 24MW Tier III Data Center`)

Generated deterministically by `scripts/generate_data.py` (documented in `data/DATA_GENERATION.md`):
- **10 synthetic vendors** (`data/vendors.json`) with approved model catalogs (zero real people or confidential data).
- **30 submittals** (`data/submittal_log.csv`) with critical overdue items, non-critical high-float items, an unlogged email submission (`SUB-011` in `EML-004`), and an incomplete unstamped seismic draft (`SUB-017` in `EML-006`).
- **26 CPM schedule activities** (`data/schedule.json`, `data/schedule.csv`) with critical path, total float, and hard `2027-03-15` switchgear milestone.
- **Multi-page Spec, Submittal & Bid PDFs** (`data/specs/`, `data/submittals/`, `data/bids/`), including 4 switchgear bids with hidden exclusions and a live inbox slip (`EML-008`) producing a genuine specialist disagreement.
- **Multi-Day Simulated Events** (`data/scenarios/multiday_events.json`): Days 2–4 late replies, 14-day fabrication slip, injected `HTTP 503` tool failure, forced cold restart, and missing attachment.

---

## Verification Test Suite

Run all 5 mandatory verification tests:
```bash
pytest -v
```
- `tests/test_a_restart_idempotency.py`: Hard kill + cold restart mid-job + Day 2 event injection + transient `HTTP 503` retry recovery → **0 duplicate emails**, `SKIPPED_DUPLICATE` logged, exact resume.
- `tests/test_b_low_confidence.py`: Incomplete unstamped draft (`SUB-017`) → confidence `< 0.75` → automatic human handoff via `interrupt()`.
- `tests/test_c_no_fabrication.py`: Programmatic `GroundTruthVerifier` + live Verifier node block invented vendors, model numbers, nonexistent files, and out-of-bounds PDF pages.
- `tests/test_d_conflict_detection.py`: 480V Switchgear (`PKG-SWG-480V`) across all 3 MCP specialists → Meridian commercial/compliance vs. schedule-breach disagreement caught with both sides' verified citations and escalated to human.
- `tests/test_e_unseen_job_type.py`: Brand-new unseen Fire Protection Seismic Zone 4 audit executed live on Gemini LLM → dynamic plan, verified citations, human handoff on missing cert, valid `JobReport` JSON.

---

## Submission Assets
- Architecture Diagram: [`docs/architecture.mmd`](docs/architecture.mmd)
- 5-Minute Live Demo Script: [`docs/demo_script.md`](docs/demo_script.md)
- 9-Slide Pitch Deck Outline: [`docs/pitch_outline.md`](docs/pitch_outline.md)
- Synthetic Dataset Documentation: [`data/DATA_GENERATION.md`](data/DATA_GENERATION.md)
