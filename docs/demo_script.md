# Amber Computer — 5-Minute Live Demo Script
**Kaya AI Grand Challenge | Track 01: Amber General Intelligence (1.1 · 1.2 · 1.3)**

> **Pre-Demo Prep (30 seconds before going on stage):**
> 1. Run `.\run.ps1` (Windows) or `./run.sh` (macOS/Linux) — or `docker compose up --build`.
> 2. Open `http://localhost:8000` in browser and click **Reset Dataset** so outbox & orders are spotless.
> 3. Keep a terminal tab open tailing `logs/actions.jsonl` (optional visual proof of append-only logging).

---

## 0:00 – 0:35 | Framing: One Unified Agent, Not a Chatbot Wrapper
- **Say:** *"Construction procurement breaks agents because real jobs span messy PDFs, spreadsheets, and email threads, take days of late replies and restarts, and carry million-dollar mistakes if an agent hallucinates a model number or double-emails a vendor."*
- **Point to Dashboard Top Bar:** Show the **4 dynamically discovered MCP specialist servers** (`spec-compliance-checker`, `schedule-risk-scorer`, `bid-leveling-specialist`, `vendor-comms-drafter`) loaded purely from `manifests/*.json`, and the two-tier LLM routing (**Strong model** for planning/orchestration, **Cheap model** for drafting/briefing).
- **Key Line:** *"Everything runs on one custom LangGraph `StateGraph` with SQLite as the durable source of truth — never chat history — and every specialist is an independent MCP server connected via `langchain-mcp-adapters`."*

---

## 0:35 – 1:50 | Act 1 — Challenge 1.1: Plain-English Job End-to-End
- **Action:** Click preset **`1.1 Submittal Chase & Schedule Risk`** → click **Launch Amber Computer**.
- **Show while running / paused:**
  1. **Dynamic Plan (`Plan v1`):** Amber Computer discovers workspace files and builds a multi-step DAG itself (reads submittal log & inbox, calls `schedule-risk-scorer` MCP server, calls `vendor-comms-drafter`, stages irreversible `update_submittal_log` and `send_email` steps).
  2. **Smart Messy-Source Reconciliation:** Highlight in the findings that `SUB-011` is marked `OVERDUE` in `submittal_log.csv`, **but** Amber caught email `EML-004` proving Vanguard already submitted it 2 days ago — so it proposes updating the log instead of embarrassing the PM by chasing them. Meanwhile `SUB-024` (48d float) and `SUB-028` (62d float) are ranked `LOW` risk, separating true critical-path threats (`SUB-004`, `SUB-009`, `SUB-014`, `SUB-019`) from noise.
  3. **Human-in-the-Loop Gate (`LangGraph interrupt()`):** Point to the red **Human Approval Queue** banner: *"Notice zero emails have left the outbox. Before anything irreversible happens, Amber pauses via LangGraph `interrupt()`, shows exact verified source citations, confidence score, and deterministic idempotency key."*
- **Action:** Enter note `"Approved for Day 1 chase"` → click **Approve** on the first chase email (`SUB-004`). Show status turning **`EXECUTED`** in the Task Graph and appearing in **Live Action & Specialist Log**.

---

## 1:50 – 3:05 | Act 2 — Challenge 1.3: Days, Not Minutes (Slips, Outages, Cold Restart, Zero Duplicates)
- **Say:** *"Real procurement takes days, not minutes. Let's fast-forward simulated project days with late vendor replies, a 14-day factory slip, a transient mailbox outage, and a hard process restart."*
- **Action 1:** Click **Simulate Cold Restart** (destroys the Python orchestrator & SQLite checkpoint handle in memory, cold-boots a brand-new instance from SQLite, and resumes).
  - **Point out:** *"Exact checkpoint resumed. Zero duplicate emails sent."*
- **Action 2:** Click **Advance Sim Day (+1)** to move from Day 1 (`2026-08-10`) → Day 2 (`2026-08-11`), then Day 3 (`2026-08-12`).
- **Show in Simulated-Day Events & Action Log:**
  - `EVT-D2-01`: Helios replies (`EML-101`) submitting `SUB-009` → Amber **replans (`Plan v2`)** to update the submittal log instead of chasing Helios again.
  - `EVT-D2-02`: Cascade Cooling reports a **14-day slip** on `SUB-014` (`ACT-112` float drops from `+3d` to `-11d`).
  - `EVT-D2-03`: Injected **`HTTP 503 Mailbox Gateway Unavailable`** → show `FAILED` followed by automatic bounded-retry `EXECUTED` recovery in the Action Log!
  - `EVT-D3-01`: **Forced Cold Restart** + `EVT-D3-02` missing-attachment reply on `SUB-019`.
  - **Idempotency Proof:** Point to **`SKIPPED_DUPLICATE`** in the table / JSON report: *"Even across cold restarts and replans, our code-level SQLite `BEGIN IMMEDIATE` idempotency guard guarantees `SUB-004` is never emailed twice."*

---

## 3:05 – 4:25 | Act 3 — Challenge 1.2: The Conductor (480V Switchgear & Caught Disagreement)
- **Action:** Click preset **`1.2 The Conductor — 480V Switchgear Package`** (`PKG-SWG-480V`, budget `$1,450,000`, hard delivery `2027-03-15`) → click **Launch Amber Computer**.
- **Show the Conductor decomposing across 3 independent MCP specialists:**
  1. **`bid-leveling-specialist`**: Uncovers **Apex Power Systems' `$212,000` in hidden Page 3 exclusions** (seismic bracing, factory witness test, freight, spare breakers — jumping from `$1,285,000` headline to `$1,497,000` over budget!) and flags VoltEdge (`BID-004`) as incomplete (`MISSING_DATA`, never fabricated!). Ranks **Meridian (`BID-002`, `$1,410,000`) #1 commercially** within budget.
  2. **`spec-compliance-checker`**: Audits `BID-002` against `SPEC-26-24-13` → **`COMPLIES`** (65 kAIC, tin-plated copper bus, UL 891, Seismic Zone 4, citing exact PDF pages).
  3. **`schedule-risk-scorer`**: Cross-references `schedule.json` (`ACT-105`) AND urgent inbox email `EML-008` → flags **Meridian (`BID-002`) as `CRITICAL` SCHEDULE BREACH** (delivery slipped to `2027-04-28`, 44 days late!).
- **Highlight the Amber Disagreements Panel:**
  - *"Instead of silently merging these outputs or blindly issuing a PO, the Verifier caught the exact contradiction between `bid-leveling-specialist` / `spec-compliance-checker` and `schedule-risk-scorer` on Meridian, displayed BOTH specialists' verified citations side-by-side, and escalated the CapEx (`$70k` over budget for on-time Northstar) vs. Schedule (`44d` slip on under-budget Meridian) trade-off to a human via `interrupt()`."*
- **Action:** Enter note `"Hold PO; request written $35k expedite quote from Meridian vs Executive Change Order for Northstar"` → click **Approve w/ Override**.

---

## 4:25 – 5:00 | Final Structured Report, Citations & Run Economics
- **Switch Tabs:**
  1. **PM Report & Brief:** Read the 3-line actionable next-morning brief & prioritized checklist.
  2. **Verified Sources:** Point to green `✅` ground-truth-verified citations (`document`, `page=N`, `row=N`, `email_id=`, `activity_id=`). Mention programmatic anti-hallucination verification blocks any fake vendor/model/page in code.
  3. **Structured JSON:** Show strict Pydantic `JobReport` JSON + **KPI strip** showing exact models used, token counts, total USD cost (pennies per run!), and latency.
- **Close:** *"One LangGraph runtime, four plug-and-play MCP specialist servers, zero fabricated data, zero duplicate side effects, and a trail any Project Manager can trust tomorrow morning."*
