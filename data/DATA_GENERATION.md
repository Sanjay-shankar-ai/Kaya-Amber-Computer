# Project Alpha — Synthetic Dataset Documentation

Generated deterministically by `scripts/generate_data.py`. Contains **zero real people, companies, or confidential project data**.

## Summary
- **Project:** Project Alpha — 24MW Tier III Data Center
- **Simulated Day 1 Date:** `2026-08-10`
- **Vendors:** 14 (`vendors.json`)
- **Submittals:** 30 (`submittal_log.csv`)
- **Schedule Activities:** 26 (`schedule.json`, `schedule.csv`)
- **Spec PDFs:** 4 (`specs/*.pdf`)
- **Submittal PDFs:** 6 (`submittals/*.pdf`)
- **Switchgear Bids:** 8 (`bids/*.pdf` + `bids/bids_index.json`)
- **Baseline Inbox Emails:** 10 (`emails/inbox/*.json`)
- **Simulated Multi-Day Events (Days 2–4):** 6 (`scenarios/multiday_events.json`)
- **Project Controls Master:** `project.json` (`₹1,04,50,00,000` excl. GST total budget across 13 packages, `₹1,55,000/day` holding/LD rate)
- **Materials BOM:** 20 items (`materials_bom.json`, `materials_bom.csv`) across `DELIVERED`, `IN_TRANSIT`, `ORDERED`, `SUBMITTAL_PENDING`, and `YET_TO_BUY` (including `MAT-018` past latest safe order date)
- **Purchase Orders:** 14 reconciled POs (`purchase_orders.json`, `purchase_orders.csv`; committed `₹67,30,40,000`, paid `₹24,65,90,000`)
- **Delay Events Register:** 8 linked delay events (`delay_events.json`) separating verified known causes from low-confidence suspected causes (`DLY-007`, `DLY-008`)
- **Vendor Prior History:** Added to `vendors.json` (8 vendors with synthetic prior projects; `VND-004` and `VND-010` intentionally empty to verify `"No prior history in the dataset"`, and `VND-004` on-time rate `null` to verify `"Data not available"`)

## Realistic Edge Cases Planted (No Hardcoded Agent Answers)
1. **Critical vs. Non-Critical Overdue Submittals (1.1):**
   - Critical (>7d overdue, 0–4d float): `SUB-004` (17d), `SUB-009` (14d), `SUB-014` (12d), `SUB-019` (10d).
   - Non-critical (>7d overdue, 48–62d float): `SUB-024` (19d), `SUB-028` (15d).
   - Under 7-day threshold: `SUB-021` (5d overdue — should not be chased under ">1 week late").
2. **Unlogged Email Submission (1.1):**
   - `SUB-011` is still `OVERDUE` in `submittal_log.csv`, but `EML-004` proves Vanguard submitted it on `2026-08-08`.
3. **Missing / Incomplete Data -> Low-Confidence Handoff:**
   - `SUB-017` (`EML-006` + draft PDF) lacks PE stamp and Zone 4 lateral force calculations.
   - `BID-004` (VoltEdge) omits kAIC test data and delivery date.
   - `SUB-012` (VESDA) omits Seismic Zone 4 cert (useful for unseen audit jobs).
4. **Hidden Exclusions & Specialist Disagreement (1.2 — Switchgear `PKG-SWG-480V`):**
   - Budget cap: `₹12,20,00,000` (excl. GST), target delivery: `2027-03-15`.
   - `BID-001` (Apex, `₹10,80,00,000`): hides `₹1,78,50,000` in exclusions (leveled `₹12,58,50,000`) AND deviates (`42 kAIC`, aluminum bus).
   - `BID-002` (Meridian, `₹11,85,00,000`): 100% spec compliant & lowest leveled compliant cost inside budget, **BUT** `EML-008` reveals delivery slips to `2027-04-28` (+44d past `2027-03-15`) -> triggers genuine Compliance/Bid vs. Schedule disagreement.
   - `BID-003` (Northstar, `₹12,58,00,000` base / `₹12,76,50,000` leveled): fully compliant and meets `2027-03-15` with 23d buffer, but `₹56,50,000` over budget.
5. **Multi-Day Resilience Events (1.3):**
   - Day 2: late reply (`SUB-009`), 14d schedule slip (`SUB-014`), transient `HTTP 503` tool failure.
   - Day 3: forced hard process restart + missing-attachment reply (`SUB-019`).
   - Day 4: `SUB-004` upload + Meridian expedite option (`+₹29,50,000` -> `₹12,14,50,000`, delivers `2027-03-10`).
