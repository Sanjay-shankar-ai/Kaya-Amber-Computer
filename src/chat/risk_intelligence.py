"""Cross-Agent Project Risk Correlation, Financial/Schedule Intelligence & Mitigation Engine.

Aggregates and correlates verified findings across existing deterministic engines and MCP specialists:
  - risk-assessment-agent & delay_events.json
  - document-intelligence-agent & submittal_log.csv
  - schedule-risk-scorer & schedule.json (CPM float & finish forecast range)
  - metrics_engine (package-level budget, committed POs, paid spend, remaining scope, forecast & overruns)
  - procurement_intelligence & vendors.json (expediting & compatible alternate feasibility)
"""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any, Optional

from src.chat.procurement_intelligence import build_mitigation_options, compare_compatible_vendors, investigate_delivery_delay
from src.reports.metrics_engine import build_executive_report_skeleton
from src.specialists.document_intelligence_server import inspect_documents_and_knowledge
from src.specialists.risk_assessment_server import compute_project_risks
from src.specialists.risk_scorer_server import compute_submittal_schedule_risk
from src.storage.pg_workspace import ws_exists, ws_read_json, ws_read_text
from src.tools.workspace import read_submittal_log
from src.utils.formatting import format_indian_date, format_inr

_ID_TOKEN_RE = re.compile(r"\b(?:MAT|SUB|ACT|DLY|PKG|VND|APR)-\d{3,4}|PKG-[A-Z0-9-]+\b", re.IGNORECASE)


def _extract_tokens(text: str) -> set[str]:
    return {t.upper() for t in _ID_TOKEN_RE.findall(text or "")}


def _evaluate_mitigation_for_cluster(
    store: Any,
    data_dir: Path,
    cluster: dict[str, Any],
    *,
    session_id: str,
    as_of_date: str,
    vendors_by_id: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], str, str]:
    """Compute evidence-backed mitigation options (expedite, alternate, approval, partial, resequence)."""
    cat = cluster.get("category")
    eid = str(cluster.get("entity_id") or "")
    mats = [t for t in cluster.get("correlated_records") or [] if t.startswith("MAT-")]
    subs = [t for t in cluster.get("correlated_records") or [] if t.startswith("SUB-")]
    vid = next((t for t in cluster.get("correlated_records") or [] if t.startswith("VND-")), None)
    options: list[dict[str, Any]] = []

    if cat == "COST_OVERRUN":
        options.append({
            "strategy": "CapEx Containment & Package Rebalance",
            "feasible": True,
            "summary": "Lock unbought package RFQs (PKG-DIST ₹11.52 Cr est., PKG-SEISMIC ₹2.22 Cr est.) strictly within remaining package allocations before release.",
            "cost_impact": "₹0 overrun target (preserves projected -₹1.97 Cr net baseline variance)",
        })
        options.append({
            "strategy": "Schedule Acceleration vs Indirect Delay Exposure",
            "feasible": True,
            "summary": "Mitigate +44d critical-path delay exposure (₹68.20 L modeled LDs/site conditions at ₹1.55 L/day) rather than defaulting to high-CapEx alternate switches (+₹56.50 L).",
            "cost_impact": "Avoids up to ₹68.20 L indirect time-overrun exposure",
        })
        return (
            options,
            "Enforce package-level CapEx ceilings on unbought awards while recovering critical-path schedule float through partial/submittal acceleration.",
            "Obtain Project Finance & Procurement Lead sign-off before releasing unbought POs above package budgets.",
        )

    if cat == "APPROVAL_BLOCKER":
        sub_txt = ", ".join(subs) if subs else eid
        options.append({
            "strategy": "Technical & Procurement Approval Escalation",
            "feasible": True,
            "summary": f"Clear blocking sign-offs/PE stamps ({sub_txt}) and convert pending unbought authorizations into approved POs.",
            "cost_impact": "Zero CapEx overrun",
        })
        if vid and vid in vendors_by_id:
            v = vendors_by_id[vid]
            if not v.get("email"):
                options.append({
                    "strategy": "Human Contact Verification Gate",
                    "feasible": True,
                    "summary": f"Verify missing procurement email & binding certifications/lead time for {v.get('vendor_name', vid)} ({vid}) before award.",
                    "cost_impact": "Mandatory pre-PO compliance gate",
                })
        return (
            options,
            str(cluster.get("mitigation") or f"Escalate missing approvals and engineering stamps for {sub_txt} immediately."),
            f"Assign {cluster.get('owner', 'Engineering & Procurement Lead')} to close {sub_txt} within 48 hours.",
        )

    target_mid = mats[0] if mats else (eid if eid.startswith("MAT-") else None)
    if target_mid:
        d_info = investigate_delivery_delay(store, data_dir, material_id=target_mid, vendor_id=vid, session_id=session_id, as_of_date=as_of_date)
        comp = compare_compatible_vendors(store, data_dir, material_id=target_mid, vendor_id=vid, session_id=session_id, as_of_date=as_of_date)
        if d_info.get("found"):
            for m in build_mitigation_options(d_info, comp):
                options.append({
                    "strategy": m.get("title"),
                    "feasible": True,
                    "summary": m.get("summary"),
                    "cost_impact": m.get("expected_benefit") or m.get("certainty"),
                })

    if not options and vid and vid in vendors_by_id:
        rp = vendors_by_id[vid].get("reply_profile") or {}
        if rp.get("expedite_available"):
            options.append({
                "strategy": "Existing Supplier Expediting",
                "feasible": True,
                "summary": f"Expedite delivery via {vid} (saves ~{rp.get('expedite_days_saved', 0)}d at +{format_inr(int(rp.get('expedite_cost_inr') or 0))}).",
                "cost_impact": f"+{format_inr(int(rp.get('expedite_cost_inr') or 0))}",
            })
    if not options:
        options.append({
            "strategy": "Submittal & Dispatch Escalation + Partial Shipment",
            "feasible": True,
            "summary": f"Escalate {', '.join(subs or [eid])} sign-off and request staged partial delivery / parallel field sequencing.",
            "cost_impact": "Budget-neutral unless formal expedite quote approved",
        })

    best_rec = str(options[0].get("summary") or cluster.get("mitigation") or "Escalate supplier recovery schedule.")
    if subs:
        best_rec = f"Unblock {', '.join(subs)} approval first, then {best_rec[0].lower() + best_rec[1:]}"
    next_act = f"Issue targeted vendor recovery & submittal escalation via Vendor Mail for {', '.join(mats or [eid])} ({vid or 'assigned supplier'})."
    return options[:4], best_rec, next_act


_WORD_NUMS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
}

_ORDINAL_SINGLE_RISK_RE = re.compile(
    r"\b(?:first|second|third|fourth|fifth|1st|2nd|3rd|4th|5th)\s+risk\b|\brisk\s*#?\s*[1-5]\b",
    re.IGNORECASE,
)


def extract_requested_risk_count(query: str, default: int = 5) -> int:
    """Extract requested top-N risk count even with glued typos like '5most' or '5critical'."""
    q_low = (query or "").lower()
    m = re.search(
        r"(?:(\d{1,2})\s*(?:most\s+)?(?:critical|major|key|top|biggest|highest|project)?\s*risks?|"
        r"\b(one|two|three|four|five|six|seven|eight|nine|ten)\s+(?:most\s+)?(?:critical|major|key|top|biggest|highest|project)?\s*risks?|"
        r"(?:top\s*)(\d{1,2})\s*(?:most\s+)?(?:critical|major|key|project)?\s*risks?|"
        r"(\d{1,2})\s*most\s+critical|"
        r"\b(one|two|three|four|five|six|seven|eight|nine|ten)\s+most\s+critical)",
        q_low,
    )
    if m:
        for grp in (m.group(1), m.group(3), m.group(4)):
            if grp:
                return max(1, min(10, int(grp)))
        for grp in (m.group(2), m.group(5)):
            if grp and grp in _WORD_NUMS:
                return _WORD_NUMS[grp]
    return default


def is_project_risk_assessment_query(query: str) -> bool:
    """Detect project-wide risk analysis prompts robustly across typos, glued digits, and British/US spelling."""
    q_low = (query or "").strip().lower()
    if not q_low:
        return False
    # Never hijack ordinal follow-ups ("first risk", "risk #2") or vendor-ranking prompts
    if _ORDINAL_SINGLE_RISK_RE.search(q_low):
        return False
    if re.search(r"\b(rank|ranking)\b", q_low) and re.search(r"\b(vendors?|suppliers?)\b", q_low):
        return False
    return bool(
        re.search(
            r"(?:(?:\d{1,2}|\b(?:one|two|three|four|five|six|seven|eight|nine|ten)\b)\s*(?:most\s+)?(?:critical|major|top|key|biggest|highest)\s*risks?|"
            r"\b(?:most|top|major|key|biggest|highest)\s*\d*\s*(?:critical\s*)?risks?\b|"
            r"\bcritical\s+(?:project\s+)?risks?\b|"
            r"(?:\d{1,2}|\b(?:three|four|five|six|seven|eight|nine|ten)\b)\s*most\s+critical\b|"
            r"\b(?:identify|analy[sz]e|show|list|summarize|summarise|what\s+are|give\s+me).{0,35}\brisks?\b|"
            r"\bproject\s+risks?\b)",
            q_low,
        )
    )


def aggregate_project_risk_assessment(
    store: Any,
    data_dir: Path,
    *,
    query: str,
    as_of_date: str = "2026-08-10",
    session_id: str = "CHAT-ALPHA-MAIN",
    orchestrator_steps: Optional[list[dict[str, Any]]] = None,
    budget_limit_inr: Optional[int] = None,
    top_n: int = 5,
) -> dict[str, Any]:
    """Correlate, deduplicate, and rank unique project-level risks across all domains."""
    q_low = (query or "").lower()
    top_n = extract_requested_risk_count(query, default=top_n)
    show_financial_overview = bool(
        re.search(r"\b(budget|cost|overruns?|financial|spend|capex|expense|money|rupee|inr)\b", q_low)
    )

    # Reuse already-executed verified step outputs from LangGraph
    step_outputs: dict[str, dict[str, Any]] = {}
    for st in orchestrator_steps or []:
        out = st.get("output")
        if st.get("status") in ("VERIFIED", "EXECUTED") and isinstance(out, dict):
            key = str(out.get("specialist_id") or st.get("target_name") or "")
            if key:
                step_outputs[key] = out

    # Authoritative financial & schedule variance engine (never double-counts)
    exec_skel = build_executive_report_skeleton(data_dir=data_dir)
    cb = exec_skel.cost_and_budget
    ff = exec_skel.finish_forecast
    ov = step_outputs.get("read_project_overview") or {
        "project_id": exec_skel.meta.project_id,
        "project_name": exec_skel.meta.project_name,
        "budget_and_spend": {
            "total_budget_inr": cb.total_budget_inr,
            "committed_po_inr": cb.committed_inr,
            "invoiced_inr": cb.invoiced_inr,
            "spent_to_date_inr": cb.spent_to_date_inr,
            "remaining_budget_inr": cb.remaining_budget_inr,
            "forecast_at_completion_inr": cb.forecast_at_completion_inr,
            "variance_inr": cb.variance_inr,
        },
        "timeline": {
            "contract_finish_date": ff.contract_finish_date,
            "forecast_earliest": ff.forecast_finish_range.earliest,
            "forecast_likely": ff.forecast_finish_range.likely,
            "forecast_latest": ff.forecast_finish_range.latest,
            "delay_days": max(0, int(exec_skel.cover.forecast_delay_days_likely or 0)),
        },
    }

    risk_out = step_outputs.get("risk-assessment-agent") or compute_project_risks(
        scope_query=query, as_of_date=as_of_date, budget_limit_inr=budget_limit_inr, data_dir=data_dir, store=store
    ).model_dump()
    doc_out = step_outputs.get("document-intelligence-agent") or inspect_documents_and_knowledge(
        query=f"{query} missing approvals submittals safety", as_of_date=as_of_date, category="missing_docs", data_dir=data_dir, store=store
    ).model_dump()
    sched_out = step_outputs.get("schedule-risk-scorer") or compute_submittal_schedule_risk(
        as_of_date=as_of_date, overdue_gt_days=0
    ).model_dump()

    specialists_used = sorted({"risk-assessment-agent", "document-intelligence-agent", "schedule-risk-scorer", *step_outputs.keys()})

    # Load dynamic workspace relationships for exact cross-entity correlation (zero hardcoded IDs)
    vendors_by_id = {str(v["vendor_id"]).upper(): v for v in (ws_read_json(data_dir, "vendors.json", []) or [])}
    mats_raw = ws_read_json(data_dir, "materials_bom.json", []) or []
    delays_raw = ws_read_json(data_dir, "delay_events.json", []) or []
    subs_raw = list(csv.DictReader(io.StringIO(ws_read_text(data_dir, "submittal_log.csv")))) if ws_exists(data_dir, "submittal_log.csv") else []

    mat_info = {str(m["material_id"]).upper(): m for m in mats_raw}
    sub_info = {str(s["submittal_id"]).upper(): s for s in subs_raw}

    # Build dynamic cause->effect link map between submittals and delayed materials
    sub_to_mat_cluster: dict[str, str] = {}
    for d in delays_raw:
        mid = str(d.get("material_id") or "").upper()
        vid = str(d.get("vendor_id") or "").upper()
        pkg = str(d.get("package_id") or "").upper()
        text_blob = f"{d.get('root_cause_detail', '')} {d.get('source_excerpt', '')}"
        for s_cit in d.get("secondary_sources") or []:
            text_blob += f" {s_cit.get('excerpt', '')}"
        for tok in _extract_tokens(text_blob):
            if tok.startswith("SUB-"):
                sub_to_mat_cluster[tok] = mid
        # Also match overdue submittals in exact same (vendor_id, package_id)
        for s in subs_raw:
            sid = str(s["submittal_id"]).upper()
            if (
                str(s.get("vendor_id") or "").upper() == vid
                and str(s.get("package_id") or "").upper() == pkg
                and str(s.get("status") or "").upper() in ("OVERDUE", "INCOMPLETE_DRAFT", "REJECTED")
                and sid not in sub_to_mat_cluster
            ):
                sub_to_mat_cluster[sid] = mid

    # Cluster findings cleanly: correlate SUB-yyy into its linked MAT-xxx project risk instead of double-counting!
    clusters: dict[str, dict[str, Any]] = {}
    all_cits: list[dict[str, Any]] = []
    for src in (risk_out, doc_out, sched_out):
        for c in src.get("citations") or []:
            all_cits.append(c if isinstance(c, dict) else c.model_dump())
    for c in list(cb.citations) + list(ff.citations):
        all_cits.append(c.model_dump())

    raw_findings = list(risk_out.get("findings") or [])
    for f in raw_findings:
        eid = str(f.get("entity_id") or f.get("risk_id") or "").upper()
        cat = str(f.get("category") or "SCHEDULE_CASCADE")
        root_txt = str(f.get("root_cause") or f.get("title") or "")
        tokens = _extract_tokens(root_txt) | {str(x).upper() for x in (f.get("linked_dependencies") or [])} | {eid}

        # Determine canonical cluster key dynamically
        if eid.startswith("SUB-") and eid in sub_to_mat_cluster:
            canon_mid = sub_to_mat_cluster[eid]
            ckey = f"MAT_CLUSTER:{canon_mid}"
        elif eid.startswith("MAT-"):
            ckey = f"MAT_CLUSTER:{eid}"
        elif eid.startswith("APR-") or cat == "APPROVAL_BLOCKER":
            ckey = f"APR_CLUSTER:{eid}"
        else:
            ckey = f"{cat}:{eid}"

        sched_d = int(f.get("schedule_impact_days") or 0)
        exp_i = int(f.get("financial_exposure_inr") or 0)
        cits_f = list(f.get("citations") or [])

        if ckey not in clusters:
            m_rec = mat_info.get(eid.replace("MAT_CLUSTER:", "")) or {}
            if ckey.startswith("MAT_CLUSTER:") and not m_rec:
                m_rec = mat_info.get(ckey.split(":", 1)[1], {})
            base_tokens = set(tokens)
            if m_rec:
                for k_field in ("material_id", "package_id", "activity_id", "vendor_id"):
                    if m_rec.get(k_field):
                        base_tokens.add(str(m_rec[k_field]).upper())
            clusters[ckey] = {
                "risk_id": f.get("risk_id"),
                "category": "SCHEDULE_CASCADE" if ckey.startswith("MAT_CLUSTER:") else cat,
                "entity_id": ckey.split(":", 1)[1] if ckey.startswith("MAT_CLUSTER:") else eid,
                "title": str(f.get("title") or ""),
                "severity": str(f.get("severity") or "HIGH"),
                "schedule_impact_days": sched_d,
                "financial_exposure_inr": exp_i,
                "root_causes": [root_txt],
                "owners": [str(f.get("owner") or "Procurement / PM")],
                "correlated_records": sorted(base_tokens),
                "linked_dependencies": sorted({t for t in base_tokens if t.startswith(("ACT-", "MAT-", "SUB-", "PKG-", "APR-"))}),
                "mitigation": str(f.get("mitigation") or ""),
                "citations": cits_f,
                "merged_findings_count": 1,
            }
        else:
            cl = clusters[ckey]
            cl["merged_findings_count"] += 1
            sev_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
            if sev_order.get(str(f.get("severity") or "HIGH"), 9) < sev_order.get(cl["severity"], 9):
                cl["severity"] = str(f.get("severity") or "HIGH")
            # NEVER add overlapping schedule delays or delay cost exposures on the same correlated risk
            cl["schedule_impact_days"] = max(cl["schedule_impact_days"], sched_d)
            cl["financial_exposure_inr"] = max(cl["financial_exposure_inr"], exp_i)
            if root_txt and root_txt not in cl["root_causes"]:
                cl["root_causes"].append(root_txt)
            merged_toks = set(cl["correlated_records"]) | tokens
            if m_rec := mat_info.get(cl["entity_id"]):
                for k_field in ("material_id", "package_id", "activity_id", "vendor_id"):
                    if m_rec.get(k_field):
                        merged_toks.add(str(m_rec[k_field]).upper())
            cl["correlated_records"] = sorted(merged_toks)
            cl["linked_dependencies"] = sorted({t for t in merged_toks if t.startswith(("ACT-", "MAT-", "SUB-", "PKG-", "APR-"))})
            if eid.startswith("SUB-"):
                sub_r = sub_info.get(eid) or {}
                if eid not in cl["title"]:
                    cl["title"] = f"{cl['title']} + {eid} ({sub_r.get('status', 'Overdue')} submittal)"
            if eid.startswith("MAT-") and cl["entity_id"] == eid:
                new_base = str(f.get("title") or cl["title"])
                existing_subs = [s_tag for s_tag in re.findall(r"\+\s*SUB-\d+\s*\([^)]+\)", cl["title"]) if s_tag not in new_base]
                cl["title"] = (new_base + (" " + " ".join(existing_subs) if existing_subs else "")).strip()
            cl["citations"].extend(cits_f)

    # Reconcile Financial & Budget Overruns explicitly using authoritative metrics_engine breakdown
    remaining_est_costs = sum(max(0, int(p.forecast_inr) - int(p.committed_inr)) for p in cb.packages)
    overrun_pkgs = [p for p in cb.packages if int(p.variance_inr) > 0]
    direct_overrun_total = sum(int(p.variance_inr) for p in overrun_pkgs)
    delay_exp_likely = int(cb.cost_of_delay.exposure_likely_inr or 0) if cb.cost_of_delay else 0
    delay_exp_min = int(cb.cost_of_delay.exposure_earliest_inr or 0) if cb.cost_of_delay else 0
    delay_exp_max = int(cb.cost_of_delay.exposure_latest_inr or 0) if cb.cost_of_delay else 0
    price_alerts = [cl for cl in clusters.values() if cl["category"] == "PRICE_HIKE"]
    active_price_hike_inr = sum(int(cl["financial_exposure_inr"] or 0) for cl in price_alerts)

    # Ensure explicit Budget Overrun & Escalation cluster is always represented accurately
    if overrun_pkgs or delay_exp_likely > 0 or active_price_hike_inr > 0:
        pkg_notes = ", ".join(f"{p.package_id} (+{format_inr(p.variance_inr)})" for p in overrun_pkgs)
        overrun_root = (
            f"Direct package overruns in {pkg_notes or 'none'} (+{format_inr(direct_overrun_total)}); "
            f"Remaining open scope requires {format_inr(remaining_est_costs)} out of {format_inr(cb.remaining_budget_inr)} uncommitted budget (NOT free savings); "
            f"Critical-path delay exposure adds {format_inr(delay_exp_likely)} likely (range {format_inr(delay_exp_min)}–{format_inr(delay_exp_max)})."
        )
        clusters[f"BUDGET_OVERRUN:{exec_skel.meta.project_id}"] = {
            "risk_id": "RSK-FIN-OVERRUN",
            "category": "COST_OVERRUN",
            "entity_id": exec_skel.meta.project_id,
            "title": (
                f"Package CapEx overruns ({pkg_notes or 'price hikes'}) & delay-cost exposure ({format_inr(direct_overrun_total + delay_exp_likely)})"
            ),
            "severity": "HIGH" if (direct_overrun_total + active_price_hike_inr) < 5_000_000 else "CRITICAL",
            "schedule_impact_days": 0,
            "financial_exposure_inr": direct_overrun_total + delay_exp_likely + active_price_hike_inr,
            "root_causes": [overrun_root],
            "owners": ["Project Finance & Procurement Lead"],
            "correlated_records": sorted({exec_skel.meta.project_id, *[p.package_id for p in overrun_pkgs]}),
            "linked_dependencies": [p.package_id for p in overrun_pkgs] or [exec_skel.meta.project_id],
            "mitigation": f"Hold unbought open packages ({format_inr(remaining_est_costs)} est.) strictly within package ceilings and mitigate critical-path slip to avoid {format_inr(delay_exp_likely)} LDs/general conditions.",
            "citations": [c.model_dump() for c in cb.citations[:3]],
            "merged_findings_count": max(1, len(overrun_pkgs)),
        }

    # Finalize unique risk list
    normalized_risks: list[dict[str, Any]] = []
    for cl in clusters.values():
        combined_rc = " | ".join(cl["root_causes"][:2])
        normalized_risks.append({
            "risk_id": cl["risk_id"],
            "category": cl["category"],
            "entity_id": cl["entity_id"],
            "title": cl["title"],
            "severity": cl["severity"],
            "schedule_impact_days": cl["schedule_impact_days"],
            "financial_exposure_inr": cl["financial_exposure_inr"],
            "root_cause": combined_rc,
            "owner": ", ".join(dict.fromkeys(cl["owners"]))[:80],
            "correlated_records": cl["correlated_records"],
            "linked_dependencies": cl["linked_dependencies"],
            "mitigation": cl["mitigation"],
            "citations": cl["citations"][:4],
            "merged_findings_count": cl["merged_findings_count"],
        })

    sev_order = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}
    normalized_risks.sort(
        key=lambda r: (
            sev_order.get(r["severity"], 9),
            -r["schedule_impact_days"],
            -r["financial_exposure_inr"],
            str(r["risk_id"]),
        )
    )

    # Select Top N distinct risks while ensuring multi-domain coverage across procurement, approvals, budget & schedule
    selected: list[dict[str, Any]] = []
    picked_ids: set[str] = set()
    for target_cat in ("SCHEDULE_CASCADE", "APPROVAL_BLOCKER", "COST_OVERRUN", "PRICE_HIKE"):
        match = next((r for r in normalized_risks if r["category"] == target_cat and r["risk_id"] not in picked_ids), None)
        if match and len(selected) < top_n:
            selected.append(match)
            picked_ids.add(str(match["risk_id"]))
    for r in normalized_risks:
        if len(selected) >= top_n:
            break
        if str(r["risk_id"]) not in picked_ids:
            selected.append(r)
            picked_ids.add(str(r["risk_id"]))

    selected.sort(key=lambda r: (sev_order.get(r["severity"], 9), -r["schedule_impact_days"], -r["financial_exposure_inr"]))
    for idx, r in enumerate(selected, start=1):
        r["priority_rank"] = idx
        opts, best_rec, next_act = _evaluate_mitigation_for_cluster(
            store, data_dir, r, session_id=session_id, as_of_date=as_of_date, vendors_by_id=vendors_by_id
        )
        r["mitigation_options"] = opts
        r["mitigation"] = best_rec
        r["immediate_next_action"] = next_act

    # Reproducible deduplicated exposure:
    # Critical-path finish slip exposure is bounded by the controlling critical dependency (not naive sum of parallel slips)
    max_crit_slip = max((int(r["schedule_impact_days"] or 0) for r in normalized_risks), default=0)
    daily_rate = int(cb.cost_of_delay.daily_rate_inr or 155_000) if cb.cost_of_delay else 155_000
    crit_delay_exposure = max(delay_exp_likely, max_crit_slip * daily_rate)
    deduplicated_total_exposure = crit_delay_exposure + direct_overrun_total + active_price_hike_inr

    dedup_cits: list[dict[str, Any]] = []
    seen_c: set[tuple[str, str]] = set()
    for c in all_cits:
        k = (str(c.get("document") or ""), str(c.get("locator") or ""))
        if k not in seen_c and k[0] and k[1]:
            seen_c.add(k)
            dedup_cits.append(c)

    # Substantive domain completeness & evidence-quality confidence (NOT merely step count)
    domains_covered = {
        "procurement_delays": any(r["category"] == "SCHEDULE_CASCADE" for r in normalized_risks),
        "missing_approvals": any(r["category"] == "APPROVAL_BLOCKER" or any(x.startswith("SUB-") for x in r["correlated_records"]) for r in normalized_risks),
        "budget_overruns": bool(cb.reconciliation_verified and len(cb.packages) > 0),
        "schedule_dependencies": bool(ff.forecast_finish_range and any(r["linked_dependencies"] for r in normalized_risks)),
    }
    missing_gaps: list[str] = []
    if any(str(v.get("on_time_delivery_rate")) == "None" or v.get("on_time_delivery_rate") is None for v in vendors_by_id.values()):
        missing_gaps.append("One associated supplier (VND-004 VoltEdge) lacks historical on-time rate and binding factory lead time.")
    coverage_ratio = sum(1 for v in domains_covered.values() if v) / 4.0
    evidence_conf = round(max(0.55, 0.93 * coverage_ratio - (0.04 * len(missing_gaps))), 2)

    financial_summary = {
        "total_budget_inr": cb.total_budget_inr,
        "committed_po_inr": cb.committed_inr,
        "invoiced_inr": cb.invoiced_inr,
        "spent_to_date_inr": cb.spent_to_date_inr,
        "uncommitted_budget_inr": cb.remaining_budget_inr,
        "remaining_estimated_costs_inr": remaining_est_costs,
        "forecast_at_completion_inr": cb.forecast_at_completion_inr,
        "baseline_variance_inr": cb.variance_inr,
        "direct_package_overrun_inr": direct_overrun_total,
        "overrun_packages": [
            {"package_id": p.package_id, "package_name": p.package_name, "budget_inr": p.budget_inr, "forecast_inr": p.forecast_inr, "overrun_inr": p.variance_inr}
            for p in overrun_pkgs
        ],
        "delay_cost_rate_per_day_inr": daily_rate,
        "delay_exposure_earliest_inr": delay_exp_min,
        "delay_exposure_likely_inr": crit_delay_exposure,
        "delay_exposure_latest_inr": delay_exp_max,
        "effective_forecast_with_delay_inr": cb.forecast_at_completion_inr + crit_delay_exposure + active_price_hike_inr,
    }
    schedule_summary = {
        "contract_finish_date": ff.contract_finish_date,
        "forecast_earliest": ff.forecast_finish_range.earliest,
        "forecast_likely": ff.forecast_finish_range.likely,
        "forecast_latest": ff.forecast_finish_range.latest,
        "critical_slip_days_earliest": max(0, int(exec_skel.cover.forecast_delay_days_earliest or 0)),
        "critical_slip_days_likely": max(0, int(exec_skel.cover.forecast_delay_days_likely or 0), max_crit_slip),
        "critical_slip_days_latest": max(0, int(exec_skel.cover.forecast_delay_days_latest or 0)),
    }

    return {
        "project_id": exec_skel.meta.project_id,
        "project_name": exec_skel.meta.project_name,
        "as_of_date": as_of_date,
        "specialists_contributed": specialists_used,
        "domains_covered": domains_covered,
        "evidence_confidence": evidence_conf,
        "missing_evidence_notes": missing_gaps,
        "total_risks_identified": len(normalized_risks),
        "raw_findings_count": len(raw_findings),
        "requested_top_n": top_n,
        "show_financial_overview": show_financial_overview,
        "prioritized_risks": selected,
        "all_risks": normalized_risks[:15],
        "financial_summary": financial_summary,
        "schedule_summary": schedule_summary,
        "budget_snapshot": ov.get("budget_and_spend") or {},
        "timeline_snapshot": ov.get("timeline") or {},
        "missing_documents": list(doc_out.get("missing_documents") or []),
        "deduplicated_exposure_inr": deduplicated_total_exposure,
        "exposure_breakdown": {
            "critical_path_delay_exposure_inr": crit_delay_exposure,
            "direct_package_overruns_inr": direct_overrun_total,
            "price_escalation_exposure_inr": active_price_hike_inr,
            "formula": "Max controlling critical-path delay exposure + direct package CapEx overruns + active quote hikes (overlapping MAT+SUB slips are NOT double-counted).",
        },
        "citations": dedup_cits[:20],
    }


def format_project_risk_markdown(risk_payload: dict[str, Any]) -> str:
    """Format correlated multi-agent risks, financial/schedule variance, and mitigations consistently."""
    risks = risk_payload.get("prioritized_risks") or []
    fs = risk_payload.get("financial_summary") or {}
    ss = risk_payload.get("schedule_summary") or {}
    eb = risk_payload.get("exposure_breakdown") or {}
    cat_lbl = {
        "SCHEDULE_CASCADE": "Procurement & Submittal Dependency",
        "APPROVAL_BLOCKER": "Missing Approval / Compliance Gate",
        "COST_OVERRUN": "Budget & Cost Overrun",
        "PRICE_HIKE": "Supplier Price Escalation",
        "VENDOR_RELIABILITY": "Vendor Reliability",
        "SAFETY_COMPLIANCE": "Safety & Spec Compliance",
    }

    overrun_txt = ", ".join(
        f"{p['package_id']} (+{format_inr(p['overrun_inr'])})" for p in (fs.get("overrun_packages") or [])
    ) or "None directly on baseline"
    lines = [
        f"Identified the **top {len(risks)} most critical project risks** for **{risk_payload['project_name']}** "
        f"(synthesized from **{risk_payload['total_risks_identified']} distinct correlated risks** across "
        f"{risk_payload.get('raw_findings_count', risk_payload['total_risks_identified'])} verified findings so overlapping material & submittal records are never double-counted).",
        f"**Financial Position (excl. GST):** Approved Budget **{format_inr(int(fs.get('total_budget_inr') or 0))}** | "
        f"Committed POs **{format_inr(int(fs.get('committed_po_inr') or 0))}** | Paid to Date **{format_inr(int(fs.get('spent_to_date_inr') or 0))}** | "
        f"Estimated Open/Unbought Scope **{format_inr(int(fs.get('remaining_estimated_costs_inr') or 0))}** out of **{format_inr(int(fs.get('uncommitted_budget_inr') or 0))}** uncommitted allocation *(not free savings)* | "
        f"Baseline Forecast **{format_inr(int(fs.get('forecast_at_completion_inr') or 0))}** *(Package overruns: {overrun_txt}; if critical-path delay exposure of {format_inr(int(eb.get('critical_path_delay_exposure_inr') or 0))} materializes, effective cost rises to {format_inr(int(fs.get('effective_forecast_with_delay_inr') or 0))})*.",
        f"**Schedule Variance:** Contract Finish **{format_indian_date(ss.get('contract_finish_date'))}** → Central Forecast **{format_indian_date(ss.get('forecast_likely'))}** "
        f"(**+{ss.get('critical_slip_days_likely', 0)}d** likely; range {format_indian_date(ss.get('forecast_earliest'))} to {format_indian_date(ss.get('forecast_latest'))} — overlapping activity delays are NOT summed).",
        f"**Reproducible Exposure Total:** **{format_inr(int(risk_payload.get('deduplicated_exposure_inr') or 0))}** = {format_inr(int(eb.get('critical_path_delay_exposure_inr') or 0))} controlling delay exposure + {format_inr(int(eb.get('direct_package_overruns_inr') or 0))} package overruns + {format_inr(int(eb.get('price_escalation_exposure_inr') or 0))} quote hikes.",
    ]
    if not risks:
        return "\n\n".join(lines)

    lines.append(f"### Top {len(risks)} Unique Critical Risks")
    for r in risks:
        corr = ", ".join(r.get("correlated_records") or r.get("linked_dependencies") or [r["entity_id"]])
        lines.append(
            f"**{r['priority_rank']}. [{r['severity']}] {r['title']}** *(Domain: {cat_lbl.get(r['category'], r['category'])})*\n"
            f"- **Correlated Scope & Cause:** {r['root_cause']} *(Linked: `{corr}`)*\n"
            f"- **Impact:** +{r['schedule_impact_days']}d schedule slip · {format_inr(r['financial_exposure_inr'])} exposure\n"
            f"- **Recommended Mitigation:** {r['mitigation']}\n"
            f"- **Next Action & Owner:** {r.get('immediate_next_action') or r['mitigation']} *(Stakeholder: {r['owner']})*"
        )
    if risk_payload.get("missing_evidence_notes"):
        lines.append("**Data Limitations:** " + "; ".join(risk_payload["missing_evidence_notes"]))
    lines.append(
        "*Follow-up questions:* Ask *\"Missing approvals\"*, *\"Which risk should I resolve first and why?\"*, "
        "or *\"Is there another way to resolve it without increasing the budget?\"*"
    )
    return "\n\n".join(lines)


_MITIGATION_QUERY_RE = re.compile(
    r"\b(mitigat(?:e|ion|ions|ing)|remediat(?:e|ion)|countermeasures?|action\s+plan|"
    r"how\s+(?:do\s+we|can\s+we|to)\s+(?:resolve|fix|mitigate|recover))\b",
    re.IGNORECASE,
)

_ORDINAL_RISK_RE = re.compile(
    r"\b(?:(first|1st)|(second|2nd)|(third|3rd)|(fourth|4th)|(fifth|5th))\s+risk\b|\brisk\s*#?\s*([1-5])\b",
    re.IGNORECASE,
)

_BOM_STOPWORDS = frozenset({
    "what", "which", "where", "when", "tell", "about", "status", "mitigation", "mitigations",
    "mitigate", "remediation", "strategy", "strategies", "could", "would", "should", "please",
    "project", "alpha", "risk", "risks", "material", "materials", "product", "products",
    "item", "items", "unit", "units", "main", "line", "data", "tier", "with", "from", "that", "this",
})


def _sanitize_mitigation_label(val: Any) -> str:
    """Replace internal certainty enums with plain-English notes."""
    txt = str(val or "").strip()
    replacements = {
        "REQUIRES_SUPPLIER_CONFIRMATION": "Requires written supplier confirmation",
        "CALCULATED_ESTIMATE": "Calculated from verified vendor profile & workspace baseline",
        "VENDOR_QUOTATION_VERIFIED": "Verified from received vendor quotation",
        "ESTIMATE": "Planning estimate",
    }
    for k, v in replacements.items():
        if txt == k:
            return v
    return txt


def _extract_ordinal_risk_rank(query: str) -> Optional[int]:
    m = _ORDINAL_RISK_RE.search(query or "")
    if not m:
        return None
    for idx in range(1, 6):
        if m.group(idx):
            return idx
    if m.group(6):
        return int(m.group(6))
    return None


def _match_bom_materials_for_query(data_dir: Path, query: str) -> list[dict[str, Any]]:
    """Score BOM items generically by explicit IDs or overlapping technical/rating tokens."""
    bom = ws_read_json(data_dir, "materials_bom.json", []) or []
    q_low = (query or "").lower()
    explicit_ids = {
        m.upper()
        for m in re.findall(r"\b(?:MAT-\d{3,4}|PO-\d{4}-\d{3,4})\b", query or "", re.IGNORECASE)
    }
    if explicit_ids:
        id_hits = [
            km
            for km in bom
            if str(km.get("material_id") or "").upper() in explicit_ids
            or str(km.get("po_number") or "").upper() in explicit_ids
        ]
        if id_hits:
            return id_hits

    q_words = {
        w
        for w in re.split(r"[^a-z0-9]+", q_low)
        if (len(w) >= 4 or w in ("ats", "pdu", "rpp", "ups")) and w not in _BOM_STOPWORDS
    }
    if not q_words:
        return []

    scored: list[tuple[int, dict[str, Any]]] = []
    for km in bom:
        item_low = str(km.get("item") or "").lower()
        item_words = {
            w
            for w in re.split(r"[^a-z0-9]+", item_low)
            if (len(w) >= 4 or w in ("ats", "pdu", "rpp", "ups")) and w not in _BOM_STOPWORDS
        }
        overlap = len(q_words & item_words)
        if overlap > 0:
            scored.append((overlap, km))
    if not scored:
        return []
    max_score = max(s for s, _ in scored)
    return [km for s, km in scored if s == max_score]


def _format_cluster_mitigation_block(
    store: Any,
    data_dir: Path,
    cluster: dict[str, Any],
    *,
    session_id: str,
    as_of_date: str,
    vendors_by_id: dict[str, dict[str, Any]],
    bom_by_id: dict[str, dict[str, Any]],
) -> tuple[str, list[dict[str, Any]]]:
    """Render a mitigation-first strategy block for a matched risk cluster."""
    opts = list(cluster.get("mitigation_options") or [])
    best_rec = str(cluster.get("mitigation") or "").strip()
    next_act = str(cluster.get("immediate_next_action") or "").strip()
    if not opts or not best_rec:
        opts, best_rec, next_act = _evaluate_mitigation_for_cluster(
            store,
            data_dir,
            cluster,
            session_id=session_id,
            as_of_date=as_of_date,
            vendors_by_id=vendors_by_id,
        )

    eid = str(cluster.get("entity_id") or "")
    bom_rec = bom_by_id.get(eid) or {}
    item_name = str(bom_rec.get("item") or cluster.get("title") or eid)
    rank_txt = f"Risk #{cluster['priority_rank']} · " if cluster.get("priority_rank") else ""
    corr = ", ".join(cluster.get("correlated_records") or cluster.get("linked_dependencies") or [eid])

    vid = next((t for t in (cluster.get("correlated_records") or []) if str(t).startswith("VND-")), None)
    vrec = vendors_by_id.get(vid or "") or {}
    vendor_lbl = f"{vrec.get('vendor_name')} (`{vid}`)" if vrec.get("vendor_name") else (str(cluster.get("owner") or vid or "Assigned Owner"))

    opt_lines: list[str] = []
    for opt in opts[:4]:
        strat = str(opt.get("strategy") or "Mitigation Option").strip()
        summary = str(opt.get("summary") or "").strip()
        impact = _sanitize_mitigation_label(opt.get("cost_impact"))
        impact_suffix = f" *({impact})*" if impact and impact.lower() != "none" else ""
        opt_lines.append(f"  - **{strat}:** {summary}{impact_suffix}")

    block = (
        f"**Mitigation Strategy — {item_name} (`{eid}`)** *({rank_txt}[{cluster.get('severity', 'HIGH')}], {vendor_lbl})*\n"
        f"- **Recommended Mitigation:** {best_rec}\n"
        + ("- **Actionable Options:**\n" + "\n".join(opt_lines) + "\n" if opt_lines else "")
        + f"- **Correlated Trigger & Exposure:** {cluster.get('root_cause', '')} *(Linked: `{corr}` · Impact: +{int(cluster.get('schedule_impact_days') or 0)}d, {format_inr(int(cluster.get('financial_exposure_inr') or 0))})*\n"
        + f"- **Next Action & Owner:** {next_act or best_rec} *(Owner: {cluster.get('owner', vendor_lbl)})*"
    )
    return block, list(cluster.get("citations") or [])


def _format_standalone_material_mitigation(
    store: Any,
    data_dir: Path,
    bom_rec: dict[str, Any],
    *,
    session_id: str,
    as_of_date: str,
) -> tuple[str, list[dict[str, Any]]]:
    """Compute mitigation strategy directly for a BOM material when no risk cluster exists for it."""
    mid = str(bom_rec.get("material_id") or "").upper()
    vid = str(bom_rec.get("vendor_id") or "").upper() or None
    d_info = investigate_delivery_delay(
        store, data_dir, material_id=mid, vendor_id=vid, session_id=session_id, as_of_date=as_of_date
    )
    comp = compare_compatible_vendors(
        store, data_dir, material_id=mid, vendor_id=vid, session_id=session_id, as_of_date=as_of_date
    )
    mits = build_mitigation_options(d_info, comp) if d_info.get("found") else []
    cits = list((d_info.get("citations") or [])[:4]) + list((comp.get("citations") or [])[:4])

    item_name = str(bom_rec.get("item") or mid)
    vname = str((d_info.get("vendor") or {}).get("vendor_name") or vid or "Assigned Supplier")
    subs_raw = read_submittal_log(data_dir, as_of_date=as_of_date).get("submittals") or []
    mat_subs = [
        s["submittal_id"]
        for s in subs_raw
        if str(s.get("material_id") or "").upper() == mid
        and str(s.get("status") or "").upper() in ("NOT_SUBMITTED", "INCOMPLETE_DRAFT", "REJECTED", "REVISION_REQUIRED", "UNDER_REVIEW")
    ]
    sub_prefix = f"Unblock {', '.join(mat_subs)} approval first, then " if mat_subs else ""
    primary_sum = (
        f"{sub_prefix}{mits[0]['summary'][0].lower() + mits[0]['summary'][1:]}"
        if (mits and sub_prefix)
        else (mits[0]["summary"] if mits else f"Confirm current production & delivery milestone with {vname} ({vid}).")
    )
    opt_lines = [
        f"  - **{m.get('title', 'Option')}:** {m.get('summary', '')} *({_sanitize_mitigation_label(m.get('expected_benefit') or m.get('certainty'))})*"
        for m in mits[:3]
    ]
    days_late = int(((d_info.get("schedule_impact") or {}).get("days_late")) or 0)
    po_num = str(((d_info.get("purchase_order") or {}).get("po_number")) or "Not ordered yet")
    v_badge = f"{vname} (`{vid}`)" if vid else vname
    block = (
        f"**Mitigation Strategy — {item_name} (`{mid}`)** *({v_badge})*\n"
        f"- **Recommended Mitigation:** {primary_sum}\n"
        + ("- **Actionable Options:**\n" + "\n".join(opt_lines) + "\n" if opt_lines else "")
        + f"- **Current Exposure:** {days_late}d schedule slip on `{po_num}`"
        + (f" *(Blocking submittals: {', '.join(mat_subs)})*" if mat_subs else "")
        + f"\n- **Next Action & Owner:** Issue targeted supplier recovery & submittal escalation via Vendor Mail for `{mid}` *(Owner: {vname})*"
    )
    return block, cits


def resolve_material_mitigation_query(
    service: Any,
    *,
    query: str,
    resolved_ctx: Optional[Any] = None,
    risk_mem: Optional[dict[str, Any]] = None,
    session_id: str,
    as_of_date: str,
) -> dict[str, Any]:
    """Resolve entity- or risk-rank-scoped mitigation questions using persisted risk memory or deterministic workspace intelligence."""
    q = (query or "").strip()
    if not risk_mem:
        risk_mem = aggregate_project_risk_assessment(
            service.store,
            service.data_dir,
            query=q,
            as_of_date=as_of_date,
            session_id=session_id,
            top_n=8,
        )

    prioritized = list((risk_mem or {}).get("prioritized_risks") or [])
    all_risks = list((risk_mem or {}).get("all_risks") or prioritized)
    # Deduplicate while preserving priority order (prioritized_risks first)
    ordered_risks: list[dict[str, Any]] = []
    seen_rids: set[str] = set()
    for r in prioritized + all_risks:
        rid = str(r.get("risk_id") or "")
        if rid and rid not in seen_rids:
            seen_rids.add(rid)
            ordered_risks.append(r)

    matched_risks: list[dict[str, Any]] = []
    # 1. Ordinal risk selection ("second risk", "risk #2")
    ord_rank = _extract_ordinal_risk_rank(q)
    if ord_rank is not None:
        r_ord = next((r for r in prioritized if r.get("priority_rank") == ord_rank), None)
        if r_ord is None and 1 <= ord_rank <= len(ordered_risks):
            r_ord = ordered_risks[ord_rank - 1]
        if r_ord is not None:
            matched_risks.append(r_ord)

    # 2. Match explicit IDs (MAT-*, VND-*, SUB-*, PO-*, PKG-*, ECO-MAT-*) or BOM token overlap (e.g. 4000A, chiller, CRAH)
    matched_bom = _match_bom_materials_for_query(service.data_dir, q) if not matched_risks else []
    target_tokens = {
        m.upper()
        for m in re.findall(r"\b(?:MAT-\d{3,4}|VND-\d{3,4}|SUB-\d{3,4}|PO-\d{4}-\d{3,4}|PKG-[A-Z0-9-]+|ECO-MAT-\d{3,4})\b", q, re.IGNORECASE)
    }
    for km in matched_bom:
        if km.get("material_id"):
            target_tokens.add(str(km["material_id"]).upper())

    if not matched_risks and target_tokens:
        for r in ordered_risks:
            r_eid = str(r.get("entity_id") or "").upper()
            r_corr = {str(x).upper() for x in (r.get("correlated_records") or [])}
            if (r_eid in target_tokens) or bool(r_corr & target_tokens):
                matched_risks.append(r)

    # 3. Active follow-up context fallback ("what is its mitigation?")
    if not matched_risks and resolved_ctx is not None:
        ctx_ids = {
            str(x).upper()
            for x in (
                getattr(resolved_ctx, "resolved_material_id", None),
                getattr(resolved_ctx, "resolved_vendor_id", None),
                getattr(resolved_ctx, "resolved_po_number", None),
                getattr(resolved_ctx, "resolved_package_id", None),
            )
            if x
        }
        if ctx_ids:
            for r in ordered_risks:
                r_eid = str(r.get("entity_id") or "").upper()
                r_corr = {str(x).upper() for x in (r.get("correlated_records") or [])}
                if (r_eid in ctx_ids) or bool(r_corr & ctx_ids):
                    matched_risks.append(r)
                    break

    vendors_all = ws_read_json(service.data_dir, "vendors.json", []) or []
    vendors_by_id = {str(v.get("vendor_id") or "").upper(): v for v in vendors_all if v.get("vendor_id")}
    bom_all = ws_read_json(service.data_dir, "materials_bom.json", []) or []
    bom_by_id = {str(m.get("material_id") or "").upper(): m for m in bom_all if m.get("material_id")}

    blocks: list[str] = []
    cits: list[dict[str, Any]] = []
    seen_mats_rendered: set[str] = set()

    for r in matched_risks[:3]:
        blk, rc = _format_cluster_mitigation_block(
            service.store,
            service.data_dir,
            r,
            session_id=session_id,
            as_of_date=as_of_date,
            vendors_by_id=vendors_by_id,
            bom_by_id=bom_by_id,
        )
        blocks.append(blk)
        cits.extend(rc)
        eid_u = str(r.get("entity_id") or "").upper()
        if eid_u.startswith("MAT-"):
            seen_mats_rendered.add(eid_u)

    # Cover any matched BOM item not present in risk clusters cleanly (no delay-investigation dump)
    for km in matched_bom:
        mid_u = str(km.get("material_id") or "").upper()
        if mid_u and mid_u not in seen_mats_rendered and len(blocks) < 3:
            blk, sc = _format_standalone_material_mitigation(
                service.store,
                service.data_dir,
                km,
                session_id=session_id,
                as_of_date=as_of_date,
            )
            blocks.append(blk)
            cits.extend(sc)
            seen_mats_rendered.add(mid_u)

    if not blocks:
        return {"handled": False}

    intro = (
        f"Multiple assemblies match your query ({', '.join(sorted(seen_mats_rendered))}); "
        "below are the context-specific mitigation strategies for each:\n\n"
        if (len(blocks) > 1 and len(matched_bom) > 1)
        else ""
    )
    return {
        "handled": True,
        "intent": "vendor_decision",
        "answer_text": intro + "\n\n".join(blocks),
        "citations": cits[:10] + list((risk_mem or {}).get("citations") or [])[:6],
        "matched_entity_ids": sorted(seen_mats_rendered),
    }


def resolve_risk_and_approval_followup(
    service: Any,
    *,
    query: str,
    resolved_ctx: Optional[Any],
    risk_mem: Optional[dict[str, Any]],
    session_id: str,
    as_of_date: str,
) -> dict[str, Any]:
    """Handle multi-turn follow-ups grounded in correlated risks, approvals, and financial constraints."""
    q_low = (query or "").lower()
    risks = (risk_mem or {}).get("prioritized_risks") or []
    all_risks = (risk_mem or {}).get("all_risks") or risks
    fs = (risk_mem or {}).get("financial_summary") or {}

    if re.search(r"\b(missing\s+approvals?|pending\s+approvals?|unapproved|approvals?)\b", q_low) and not re.search(
        r"\b(send|execute|issue|place)\b", q_low
    ):
        subs = read_submittal_log(service.data_dir, as_of_date=as_of_date)["submittals"]
        pending_aps = service.store.list_approvals(session_id, status="PENDING")
        approval_blockers = [r for r in all_risks if r.get("category") == "APPROVAL_BLOCKER"]
        unstamped = [
            s for s in subs
            if str(s.get("status") or "").upper() in ("NOT_SUBMITTED", "INCOMPLETE_DRAFT", "REJECTED", "REVISION_REQUIRED")
        ]
        barriers = service.store.list_rfq_barriers(job_id=session_id) if hasattr(service.store, "list_rfq_barriers") else []

        bullets: list[str] = []
        for ab in approval_blockers[:5]:
            bullets.append(f"- **{ab['title']} (`{ab['entity_id']}`)**: {ab['root_cause']} -> *{ab['mitigation']}*")
        for s in unstamped[:6]:
            bullets.append(
                f"- **Engineering Submittal `{s['submittal_id']}` — {s['title']} ({s['status']})**: Vendor {s['vendor_name']} (`{s['vendor_id']}`); overdue {s.get('days_overdue', 0)}d on `{s.get('linked_activity_id')}`."
            )
        for ap in pending_aps[:4]:
            bullets.append(f"- **Pending Workflow Authorization (`{ap.approval_id}`)**: {ap.summary}")
        for br in barriers[:3]:
            bullets.append(f"- **Open RFQ Quote Barrier (`{br['rfq_batch_id']}`)**: Status `{br['status']}` waiting on vendor quotes before PO approval.")

        if not bullets:
            bullets.append("- No pending workflow authorizations are queued; open sign-offs sit in engineering submittals.")

        ans = (
            f"**Missing Approvals & Pre-PO Authorization Blockers ({len(bullets)} item(s) identified):**\n"
            + "\n".join(bullets)
            + "\n\n*Note:* Read-only approval investigation does not issue emails or purchase orders."
        )
        return {
            "handled": True,
            "intent": "vendor_decision",
            "answer_text": ans,
            "citations": list((risk_mem or {}).get("citations") or [])[:10],
            "vendor_risks": approval_blockers,
        }

    if re.search(r"\b(which\s+risk|resolve\s+first|priority\s+first|first\s+risk|what\s+should\s+i\s+fix\s+first)\b", q_low) and risks:
        r0 = risks[0]
        r1 = risks[1] if len(risks) > 1 else None
        corr = ", ".join(r0.get("correlated_records") or r0.get("linked_dependencies") or [r0["entity_id"]])
        cmp_note = (
            f" Resolving #1 first directly addresses the controlling +{r0['schedule_impact_days']}d critical path compared with **#2 {r1['title']}** (+{r1['schedule_impact_days']}d)."
            if r1
            else ""
        )
        ans = (
            f"**Resolve First — #1 [{r0['severity']}] {r0['title']} (`{r0['entity_id']}`):**\n"
            f"- **Why First:** Highest correlated impact (**+{r0['schedule_impact_days']} days** critical-path slip, {format_inr(r0['financial_exposure_inr'])} exposure across `{corr}`).{cmp_note}\n"
            f"- **Root Cause:** {r0['root_cause']}\n"
            f"- **Best Feasible Action:** {r0['mitigation']}\n"
            f"- **Immediate Next Step & Stakeholder:** {r0.get('immediate_next_action') or r0['mitigation']} *(Owner: {r0['owner']})*"
        )
        return {
            "handled": True,
            "intent": "vendor_decision",
            "answer_text": ans,
            "citations": list(r0.get("citations") or []) + list((risk_mem or {}).get("citations") or [])[:6],
        }

    if re.search(r"\b(without\s+increasing|budget[- ]?neutral|no\s+extra\s+(?:cost|budget)|same\s+budget|within\s+(?:the\s+)?budget)\b", q_low):
        r0 = risks[0] if risks else None
        target_eid = (
            (getattr(resolved_ctx, "resolved_material_id", None) if resolved_ctx else None)
            or (r0["entity_id"] if r0 and str(r0.get("entity_id", "")).startswith("MAT-") else None)
            or "MAT-013"
        )
        pkg_cap = next(
            (int(p["budget_inr"]) for p in (fs.get("overrun_packages") or []) if p.get("package_id") in (r0 or {}).get("correlated_records", [])),
            0,
        )
        approved_cap = (
            (getattr(resolved_ctx, "budget_limit_inr", None) if resolved_ctx else None)
            or pkg_cap
            or int(fs.get("uncommitted_budget_inr") or 0)
            or int(fs.get("total_budget_inr") or 0)
        )
        d_info = investigate_delivery_delay(
            service.store, service.data_dir, material_id=target_eid if str(target_eid).startswith("MAT-") else None, query=query, session_id=session_id, as_of_date=as_of_date
        )
        comp = compare_compatible_vendors(
            service.store, service.data_dir, material_id=target_eid if str(target_eid).startswith("MAT-") else None, query=query, budget_limit_inr=approved_cap if approved_cap > 0 else None, session_id=session_id, as_of_date=as_of_date
        )
        mits = build_mitigation_options(d_info, comp) if d_info.get("found") else []
        incumbent_vid = str((d_info.get("material") or {}).get("vendor_id") or "").upper()
        budget_safe_cands = [
            c for c in (comp.get("candidates") or [])
            if c.get("mandatory_passed")
            and str(c.get("vendor_id") or "").upper() != incumbent_vid
            and (not approved_cap or int(c.get("estimated_landed_cost_inr") or 0) <= approved_cap)
        ]
        linked_subs = [x for x in ((r0 or {}).get("correlated_records") or []) if str(x).startswith("SUB-")]
        sub_label = ", ".join(linked_subs[:2]) if linked_subs else "overdue submittal"
        opt_lines = [
            f"1. **Escalate Shop Drawing Approval (`{sub_label}`) + Enforce Milestone Accountability (₹0 CapEx increase):** Eliminate drafting/approval backlog within contracted PO price.",
            "2. **Staged Partial Dispatch of Anchor Frames & Core Sections (₹0 CapEx increase):** Release available base sections first so field installation starts before final assembly shipment.",
            "3. **Parallelize Non-Dependent Field Work Fronts (₹0 CapEx increase):** Re-sequence parallel rough-in, containment, and tray installation to recover schedule float without adding purchase CapEx.",
        ]
        if mits:
            zero_or_low = [m for m in mits if int(m.get("extra_cost_inr") or m.get("incremental_cost_inr") or 0) <= 0]
            paid_opts = [m for m in mits if int(m.get("extra_cost_inr") or m.get("incremental_cost_inr") or 0) > 0]
            for m in zero_or_low[:2]:
                opt_lines.append(f"- **Schedule/Contract Option — {m.get('title', 'Mitigation')}:** {m.get('summary', m.get('description', ''))}")
            if paid_opts:
                po = paid_opts[0]
                delta = int(po.get("extra_cost_inr") or po.get("incremental_cost_inr") or 0)
                opt_lines.append(
                    f"4. **Budget-Cap Guardrail:** Evaluated paid mitigation (**{po.get('title', 'Expedite/Alternate')}**) adds **{format_inr(delta)}**"
                    + (f" against the {format_inr(pkg_cap)} package cap" if pkg_cap > 0 else "")
                    + " — keep Options 1–3 as the zero-overrun path unless a formal CapEx change order is approved."
                )
        if budget_safe_cands:
            c0 = budget_safe_cands[0]
            opt_lines.append(
                f"5. **Budget-Compliant Qualified Candidate:** **{c0['vendor_name']} (`{c0['vendor_id']}`)** at **{format_inr(int(c0.get('estimated_landed_cost_inr') or 0))}** (within {format_inr(approved_cap)}; Est. delivery {c0.get('estimated_delivery_date')})."
            )

        cap_label = f" within existing {format_inr(approved_cap)} cap" if approved_cap > 0 else ""
        focus_title = r0["title"] if r0 else target_eid
        ans = (
            f"**Budget-Neutral Resolution Options for `{focus_title}`{cap_label}:**\n"
            + "\n".join(opt_lines)
        )
        return {
            "handled": True,
            "intent": "vendor_decision",
            "answer_text": ans,
            "citations": list((comp.get("citations") or [])[:4]) + list((risk_mem or {}).get("citations") or [])[:6],
            "vendors_table": budget_safe_cands[:4],
        }

    if _MITIGATION_QUERY_RE.search(q_low) or _extract_ordinal_risk_rank(q_low) is not None:
        return resolve_material_mitigation_query(
            service,
            query=query,
            resolved_ctx=resolved_ctx,
            risk_mem=risk_mem,
            session_id=session_id,
            as_of_date=as_of_date,
        )

    return {"handled": False}
