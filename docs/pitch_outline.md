# Amber Computer — Pitch Deck Outline (9 Slides)
**Kaya AI Grand Challenge | Track 01: Amber General Intelligence**

---

### Slide 1 — Title: Amber Computer
- **Headline:** *Amber Computer: Durable General Intelligence for Construction Procurement*
- **Subtitle:** One unified LangGraph + MCP agent covering End-to-End Jobs (1.1), Multi-Specialist Conducting (1.2), and Multi-Day Resilience (1.3).
- **Visual:** Clean hero screenshot of the Amber Computer Operator Dashboard showing a live task DAG, specialist disagreement card, and human approval queue.

### Slide 2 — Why Construction Procurement Breaks Ordinary AI Agents
- **The Field Reality on a 24MW Data Center (`Project Alpha`):**
  - Critical decisions live scattered across 30-row submittal CSVs, multi-page PDF specs, buried Page 3 bid exclusions, CPM schedules, and messy vendor emails.
  - Work takes **days**, not 30-second chat turns (late vendor replies, factory slips, flaky gateways, server restarts).
  - **Failure is expensive:** A fabricated kAIC rating fails inspection; a duplicate vendor email damages relationships; a silent 44-day switchgear slip delays data center energization.
- **Takeaway:** Amber doesn't need another chatbot wrapper — Amber needs a **verifiable, resumable execution engine**.

### Slide 3 — Solution: One Unified Architecture for 1.1, 1.2 & 1.3
- **Diagram:** Embed `docs/architecture.mmd` (simplified executive view).
- **Three Integrated Pillars:**
  1. **Dynamic Planner & Grounded Tools (1.1):** Turns any unseen plain-English procurement job into a SQLite-persisted task DAG over real emails, CSVs, schedules, and PDFs.
  2. **The Conductor + Disagreement Engine (1.2):** Manifest-driven routing across independent MCP specialist servers; Verifier catches contradictions between specialists instead of hiding them.
  3. **Multi-Day Durable Runtime (1.3):** LangGraph `SqliteSaver` checkpoints + SQLite source-of-truth state + database-enforced `BEGIN IMMEDIATE` idempotency keys.

### Slide 4 — Plug-and-Play MCP Specialist Ecosystem
- **Architecture Principle:** Every specialist is a standalone MCP server (official `mcp` SDK, connected via `langchain-mcp-adapters`), discovered purely from `manifests/*.json` — **zero orchestrator code edits to add new specialists**.
- **4 Production Specialists:**
  - `spec-compliance-checker`: Spec PDF vs. Submittal/Bid PDF (`COMPLIES / DEVIATES / MISSING_DATA` + page citations).
  - `schedule-risk-scorer`: CPM critical-path float + inbox reconciliation (`submittal` & `package delivery` risk).
  - `bid-leveling-specialist`: Normalizes 4 switchgear bids using spec allowances, exposing `$212k` in hidden exclusions.
  - `vendor-comms-drafter`: Drafts zero-hallucination vendor follow-ups strictly from verified records.
- **Bonus Interoperability:** Thin `mcp_gateway.py` also exposes Amber Computer itself as an MCP server callable by Kaya's Amber host.

### Slide 5 — Challenge 1.1 Demo: Submittal Chase & Schedule Risk
- **Plain-English Job:** *"Chase every submittal >1 week late and tell me which ones put Project Alpha's schedule at risk."*
- **What Amber Computer Catches Automatically:**
  - Separates true critical-path threats (`SUB-004`, `SUB-009`, `SUB-014`, `SUB-019`) from high-float noise (`SUB-024` 48d float, `SUB-028` 62d float).
  - Catches `SUB-011` already submitted in `EML-004` despite stale CSV → updates log instead of sending a wrong chase email.
  - Flags `SUB-017` unstamped draft / missing attachment → **confidence drops below `0.75` → automatic human handoff**.
  - Pauses via LangGraph `interrupt()` before every outgoing email.

### Slide 6 — Challenge 1.2 Demo: The Conductor & Caught Disagreements
- **Big Goal:** *"Order the 480V Main Switchgear package (`PKG-SWG-480V`) by `2027-03-15` within `$1,450,000`."*
- **Side-by-Side Conflict Card (Visual Highlight):**
  - **`bid-leveling-specialist` + `spec-compliance-checker`:** Meridian (`BID-002`) is 100% spec compliant (`65 kAIC`, copper bus, UL 891) and #1 commercially at `$1,410,000` (while Apex hides `$212k` exclusions + aluminum bus, Northstar is `$70k` over budget, VoltEdge is incomplete).
  - **`schedule-risk-scorer`:** Urgent inbox notice `EML-008` reveals Meridian's breaker backlog slips delivery to **`2027-04-28`** (+44 days past hard milestone!).
- **Outcome:** Disagreement logged to SQLite with both sides' exact verified citations and escalated to human PM — **never silently merged**.

### Slide 7 — Challenge 1.3 Demo: Multi-Day Resilience & Zero Duplicates
- **Simulated 4-Day Timeline (`Day 1 → Day 4`):**
  - Day 2: Late vendor reply (`SUB-009`), 14-day fabrication slip (`SUB-014`), injected `HTTP 503` mailbox outage (auto-retried and recovered).
  - Day 3: **Hard process kill & cold restart** from SQLite + missing-attachment vendor reply (`SUB-019`).
  - Day 4: Expedite quote arrives (`EML-104`, `+$35k` pulls Meridian to `2027-03-10` inside budget!).
- **Engineering Proof:**
  - SQLite partial unique index + `BEGIN IMMEDIATE` idempotency guard guarantees **strictly 0 duplicate emails/orders** across crashes, restarts, and replans (`SKIPPED_DUPLICATE` audit trail).

### Slide 8 — Trust, Governance & Verified Run Economics
- **Zero-Trust Verification Layer (Enforced in Code, Not Prompt Hope):**
  - Programmatic `GroundTruthVerifier` checks every cited document, PDF page bound, CSV row, email ID, activity ID, vendor, and model number against disk — blocking fabrications before output.
  - Append-only `logs/actions.jsonl` + SQLite `action_log` + `llm_runs` telemetry.
- **Automated Test Suite (5/5 Passing):** `(a)` Kill/restart zero duplicates, `(b)` Low-confidence handoff, `(c)` Anti-fabrication block, `(d)` Specialist conflict escalation, `(e)` Brand-new unseen job type on live LLM.
- **Measured Model Economics (Live Gemini + Real MCP Servers):**
  - Two-tier routing (`gemini-4-hydrogen` planner/conductor + `gemini-3.5-flash-lite` briefing, with automatic 503 failover to `gemini-3.1-flash-lite`).
  - **1.1 Submittal Chase:** `$0.0065`, `20.9 s` LLM latency, 50 verified citations.
  - **1.2 Switchgear Conductor:** `$0.0089`, `24.8 s` LLM latency, 42 verified citations, **2 real disagreements caught**.
  - **1.3 Multi-Day (3 days + cold restart + 3 replans):** `$0.0100`, `39.8 s` total LLM latency, 111 verified citations, **0 duplicate emails**.

### Slide 9 — Next-Day Site Value & Production Roadmap
- **Tomorrow Morning for a Project Manager:** Structured Pydantic `JobReport` JSON for Amber + a 30-second PM Morning Action Brief with verified citations, staged approvals, and surfaced trade-offs.
- **Ready to Plug Into Kaya AI:** Swap mock file connectors for Kaya Procore / Outlook / Primavera P6 / ERP MCP servers with **zero changes** to the LangGraph orchestrator, Verifier, or Idempotency Engine.
- **Call to Action:** Live repo + Docker Compose + 5-minute reproducible demo ready today.
