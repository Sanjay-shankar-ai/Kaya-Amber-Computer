"""Specialist Agent (e): Multi-Factor Construction Risk Assessor.

Hosted on the single unified Amber FastMCP Server (`src/mcp_gateway.py`).
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.schemas.specialists import RiskAssessmentReport, RiskFinding
from src.storage.pg_workspace import ws_read_json
from src.tools.workspace import read_bids_index, read_schedule, read_submittal_log
from src.utils.formatting import format_inr


def _data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "./data")).resolve()


def compute_project_risks(
    *,
    scope_query: str,
    as_of_date: str = "2026-08-10",
    delay_gt_days: Optional[int] = None,
    budget_limit_inr: Optional[int] = None,
    package_id: Optional[str] = None,
    data_dir: Optional[Path | str] = None,
    store: Optional[Any] = None,
) -> RiskAssessmentReport:
    root = Path(data_dir) if data_dir else _data_dir()
    project = ws_read_json(root, "project.json", {}) or {}
    delay_rate = int(project.get("delay_cost_rate_per_day_inr") or 155_000)
    materials = ws_read_json(root, "materials_bom.json", []) or []
    delays = ws_read_json(root, "delay_events.json", []) or []
    sched = read_schedule(root, package_id=package_id)
    act_by_id = {a["activity_id"]: a for a in sched["activities"]}

    findings: list[RiskFinding] = []
    all_cits: list[SourceCitation] = []
    min_delay = int(delay_gt_days) if delay_gt_days is not None else 0

    # 1. Delivery & Construction Schedule Cascade Risks
    for d in delays:
        days_late = int(d.get("days_late") or 0)
        if delay_gt_days is not None and days_late <= min_delay:
            continue
        act = act_by_id.get(str(d.get("activity_id") or ""))
        flt = int(act.get("total_float_days", 0)) if act else 0
        net_slip = max(0, days_late - max(0, flt))
        is_crit = bool(act.get("is_critical_path")) if act else net_slip > 0
        exposure = net_slip * delay_rate if is_crit else int(net_slip * delay_rate * 0.4)
        sev = "CRITICAL" if (is_crit and net_slip >= 7) else ("HIGH" if days_late > 7 else "MEDIUM")
        cit = SourceCitation(
            source_type="json",
            document="delay_events.json",
            locator=f"delay_id={d['delay_id']}",
            excerpt=f"{d.get('material_or_equipment', d.get('material_id'))}: {days_late}d late, float={flt}d, cause={d.get('cause_summary', '')[:160]}",
            verified=True,
        )
        all_cits.append(cit)
        findings.append(
            RiskFinding(
                risk_id=f"RSK-{d['delay_id']}",
                category="SCHEDULE_CASCADE",
                entity_id=str(d.get("material_id") or d["delay_id"]),
                title=f"{d.get('material_or_equipment', d.get('material_id'))} delayed {days_late}d",
                severity=sev,  # type: ignore[arg-type]
                financial_exposure_inr=exposure,
                schedule_impact_days=net_slip,
                root_cause=str(d.get("cause_summary") or d.get("root_cause_detail") or "Reported schedule delay")[:240],
                owner=str(d.get("vendor_id") or "Procurement / Vendor"),
                linked_dependencies=[x for x in (str(d.get("activity_id") or ""), str(d.get("material_id") or "")) if x],
                mitigation=f"Expedite with {d.get('vendor_id', 'vendor')} or evaluate qualified alternate supplier.",
                citations=[cit],
            )
        )

    # 2. Submittal overdue risks matching threshold
    sub_data = read_submittal_log(root, as_of_date=as_of_date, overdue_gt_days=delay_gt_days)
    for sub in sub_data["submittals"]:
        act = act_by_id.get(sub.get("linked_activity_id", ""))
        flt = int(act.get("total_float_days", 5)) if act else 5
        overdue = int(sub.get("days_overdue") or 0)
        slip = max(0, overdue - max(0, flt))
        if slip <= 0 and overdue <= 7:
            continue
        cit = SourceCitation(
            source_type="csv",
            document="submittal_log.csv",
            locator=f"row={sub['csv_row']}",
            excerpt=f"{sub['submittal_id']} ({sub['title']}): overdue={overdue}d, activity={sub.get('linked_activity_id')}, float={flt}d",
            verified=True,
        )
        all_cits.append(cit)
        findings.append(
            RiskFinding(
                risk_id=f"RSK-{sub['submittal_id']}",
                category="SCHEDULE_CASCADE",
                entity_id=str(sub["submittal_id"]),
                title=f"Submittal {sub['submittal_id']} ({sub['title']}) delays construction by {slip}d",
                severity="CRITICAL" if slip > 0 and act and act.get("is_critical_path") else "HIGH",
                financial_exposure_inr=slip * delay_rate,
                schedule_impact_days=slip,
                mitigation=f"Send escalation follow-up to {sub['vendor_name']} ({sub['vendor_id']}).",
                citations=[cit],
            )
        )

    # 3. Budget overrun / Price hike alerts from PostgreSQL & BOM
    for m in materials:
        po_val = int(m.get("total_cost_inr") or 0)
        if budget_limit_inr and po_val > int(budget_limit_inr):
            cit = SourceCitation(
                source_type="json",
                document="materials_bom.json",
                locator=f"material_id={m['material_id']}",
                excerpt=f"{m['item']} cost {format_inr(po_val)} exceeds cap {format_inr(budget_limit_inr)}",
                verified=True,
            )
            all_cits.append(cit)
            findings.append(
                RiskFinding(
                    risk_id=f"RSK-BUD-{m['material_id']}",
                    category="COST_OVERRUN",
                    entity_id=str(m["material_id"]),
                    title=f"{m['item']} exceeds threshold ({format_inr(po_val)})",
                    severity="HIGH",
                    financial_exposure_inr=max(0, po_val - int(budget_limit_inr)),
                    schedule_impact_days=0,
                    mitigation="Value-engineer or solicit alternate competitive bids.",
                    citations=[cit],
                )
            )

    if store is not None:
        alerts = store.list_budget_alerts(None) if hasattr(store, "list_budget_alerts") else []
        for al in alerts:
            cit = SourceCitation(
                source_type="json",
                document="postgres:vendor_budget_alerts",
                locator=f"alert_id={al['alert_id']}",
                excerpt=f"{al['vendor_name']} revised {al['product_or_scope']} by +{al.get('increase_pct', 0)}% ({format_inr(al.get('revised_budget_inr') or 0)})",
                verified=True,
            )
            all_cits.append(cit)
            findings.append(
                RiskFinding(
                    risk_id=f"RSK-{al['alert_id']}",
                    category="PRICE_HIKE",
                    entity_id=str(al.get("vendor_id") or al["alert_id"]),
                    title=f"Price revision alert from {al['vendor_name']} (+{al.get('increase_pct', 0)}%)",
                    severity="CRITICAL" if float(al.get("increase_pct") or 0) >= 10.0 else "HIGH",
                    financial_exposure_inr=int(al.get("increase_inr") or 0),
                    schedule_impact_days=0,
                    mitigation="Recalculate bid ranking and present alternative vendors to human.",
                    citations=[cit],
                )
            )
        # Check live vendor_quotations revisions too
        quotes = store.list_vendor_quotations(active_only=True) if hasattr(store, "list_vendor_quotations") else []
        for q in quotes:
            if float(q.get("price_change_pct") or 0.0) > 0.0:
                cit = SourceCitation(
                    source_type="json",
                    document="postgres:vendor_quotations",
                    locator=f"quote_id={q['quote_id']}",
                    excerpt=f"{q['vendor_name']} raised quote by +{q['price_change_pct']}% to {format_inr(q['quoted_amount_inr'])}",
                    verified=True,
                )
                all_cits.append(cit)
                findings.append(
                    RiskFinding(
                        risk_id=f"RSK-QT-{q['quote_id']}",
                        category="PRICE_HIKE",
                        entity_id=str(q["vendor_id"]),
                        title=f"{q['vendor_name']} quote revised +{q['price_change_pct']}%",
                        severity="CRITICAL" if float(q["price_change_pct"]) >= 10.0 else "HIGH",
                        financial_exposure_inr=int(q["quoted_amount_inr"]),
                        schedule_impact_days=0,
                        mitigation="Re-evaluate commercial ranking with updated quotation.",
                        citations=[cit],
                    )
                )

    findings.sort(key=lambda f: ({"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}[f.severity], -f.financial_exposure_inr))

    # 4. Missing Approvals, Unissued Critical POs, and Overlapping Critical-Path Dependency Deduplication
    if delay_gt_days is None:
        # Unissued POs / missing commercial approvals past latest safe order date (NOT vendor fault when PO wasn't issued)
        for m in materials:
            st_raw = str(m.get("status") or "").upper()
            mid = str(m.get("material_id") or "")
            act_id = str(m.get("activity_id") or "")
            act = act_by_id.get(act_id)
            flt = int(act.get("total_float_days", 0)) if act else 0
            lsod = str(m.get("latest_safe_order_date") or "")
            if st_raw in ("YET_TO_BUY", "NOT_ORDERED", "PENDING_APPROVAL") and lsod and lsod < as_of_date:
                from datetime import date as _d

                try:
                    overdue_ord = max(0, (_d.fromisoformat(as_of_date[:10]) - _d.fromisoformat(lsod[:10])).days)
                except Exception:
                    overdue_ord = 7
                net_s = max(0, overdue_ord - max(0, flt))
                cit_m = SourceCitation(
                    source_type="json",
                    document="materials_bom.json",
                    locator=f"material_id={mid}",
                    excerpt=f"{m.get('item')} status={st_raw}, latest_safe_order_date={lsod} (past due by {overdue_ord}d, no PO issued)",
                    verified=True,
                )
                all_cits.append(cit_m)
                findings.append(
                    RiskFinding(
                        risk_id=f"RSK-APR-{mid}",
                        category="APPROVAL_BLOCKER",
                        entity_id=mid,
                        title=f"Missing PO / procurement approval for {m.get('item', mid)} ({overdue_ord}d past safe order date)",
                        severity="CRITICAL" if (net_s > 0 and act and act.get("is_critical_path")) else "HIGH",
                        financial_exposure_inr=max(int(m.get("total_cost_inr") or 0), net_s * delay_rate),
                        schedule_impact_days=net_s,
                        root_cause=f"No Purchase Order issued yet ({st_raw}); latest safe order date {lsod} elapsed — internal approval/buying action pending.",
                        owner="Procurement Lead / Project Approvals",
                        linked_dependencies=[x for x in (mid, act_id) if x],
                        mitigation=f"Finalize vendor qualification & expedite PO approval for {mid} immediately.",
                        citations=[cit_m],
                    )
                )

        # Engineering sign-off / PE-stamp missing approvals in submittals
        for sub in read_submittal_log(root, as_of_date=as_of_date)["submittals"]:
            st_sub = str(sub.get("status") or "").upper()
            if st_sub in ("INCOMPLETE_DRAFT", "REJECTED", "REVISION_REQUIRED"):
                sid_sub = str(sub["submittal_id"])
                if any(f.entity_id == sid_sub for f in findings):
                    continue
                act_id = str(sub.get("linked_activity_id") or "")
                cit_s = SourceCitation(
                    source_type="csv",
                    document="submittal_log.csv",
                    locator=f"row={sub['csv_row']}",
                    excerpt=f"{sid_sub} ({sub['title']}): status={st_sub}, vendor={sub['vendor_name']}",
                    verified=True,
                )
                all_cits.append(cit_s)
                findings.append(
                    RiskFinding(
                        risk_id=f"RSK-SUB-{sid_sub}",
                        category="APPROVAL_BLOCKER",
                        entity_id=sid_sub,
                        title=f"Pending engineering approval/stamp on {sid_sub} ({sub['title']} — {st_sub})",
                        severity="HIGH",
                        financial_exposure_inr=delay_rate * 7,
                        schedule_impact_days=7,
                        root_cause=str(sub.get("notes") or f"Submittal status is {st_sub}, blocking downstream sign-off."),
                        owner=f"Engineering Reviewer & {sub['vendor_name']} ({sub['vendor_id']})",
                        linked_dependencies=[x for x in (sid_sub, act_id) if x],
                        mitigation=f"Obtain PE-stamped compliance resubmittal for {sid_sub} before release.",
                        citations=[cit_s],
                    )
                )

        # Pending human approvals in StateStore
        if store is not None and hasattr(store, "list_approvals"):
            try:
                p_aps = store.list_approvals("CHAT-ALPHA-MAIN", status="PENDING")
            except Exception:
                p_aps = []
            for ap in p_aps[:5]:
                cit_a = SourceCitation(
                    source_type="json",
                    document="postgres:approvals",
                    locator=f"approval_id={ap.approval_id}",
                    excerpt=f"Pending approval {ap.approval_id} ({ap.reason}): {ap.summary[:140]}",
                    verified=True,
                )
                all_cits.append(cit_a)
                findings.append(
                    RiskFinding(
                        risk_id=f"RSK-{ap.approval_id}",
                        category="APPROVAL_BLOCKER",
                        entity_id=str(ap.step_id or ap.approval_id),
                        title=f"Pending authorization: {ap.summary[:90]}",
                        severity="HIGH",
                        financial_exposure_inr=0,
                        schedule_impact_days=2,
                        root_cause="Awaiting authorized human approval in procurement workflow.",
                        owner="Project Approver / PM",
                        linked_dependencies=[str(ap.approval_id)],
                        mitigation="Review and approve or reject the pending action to unblock execution.",
                        citations=[cit_a],
                    )
                )

        # Project budget overrun / daily delay exposure check vs approved CapEx
        approved_budget = int(project.get("approved_budget_inr") or project.get("budget_inr") or 0)
        if approved_budget > 0:
            total_bom_cost = sum(int(m.get("total_cost_inr") or 0) for m in materials)
            if total_bom_cost > approved_budget:
                overrun_amt = total_bom_cost - approved_budget
                cit_b = SourceCitation(
                    source_type="json",
                    document="project.json",
                    locator="field=approved_budget_inr",
                    excerpt=f"Approved budget {format_inr(approved_budget)} vs BOM total {format_inr(total_bom_cost)} (+{format_inr(overrun_amt)})",
                    verified=True,
                )
                all_cits.append(cit_b)
                findings.append(
                    RiskFinding(
                        risk_id="RSK-BUD-PROJ",
                        category="COST_OVERRUN",
                        entity_id=str(project.get("project_id") or "PA-24MW-2026"),
                        title=f"Projected BOM & procurement overrun (+{format_inr(overrun_amt)} over approved budget)",
                        severity="CRITICAL",
                        financial_exposure_inr=overrun_amt,
                        schedule_impact_days=0,
                        root_cause="Baseline procurement commitments plus open package estimates exceed approved project CapEx.",
                        owner="Project Finance & Procurement Lead",
                        linked_dependencies=["PA-24MW-2026"],
                        mitigation="Consolidate scope, eliminate non-essential alternates, and enforce CapEx ceiling on unbought packages.",
                        citations=[cit_b],
                    )
                )

    findings.sort(
        key=lambda f: (
            {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3}[f.severity],
            -f.schedule_impact_days,
            -f.financial_exposure_inr,
        )
    )
    # Deduplicate overlapping schedule impacts per activity/dependency instead of naive summation
    max_slip_by_dep: dict[str, int] = {}
    for f in findings:
        dep_key = f.linked_dependencies[0] if f.linked_dependencies else f.entity_id
        max_slip_by_dep[dep_key] = max(max_slip_by_dep.get(dep_key, 0), int(f.schedule_impact_days or 0))
    # Cap schedule-driven exposure at deduplicated critical dependency impact plus distinct cost/price exposures
    distinct_cost_exp = sum(f.financial_exposure_inr for f in findings if f.category in ("COST_OVERRUN", "PRICE_HIKE"))
    dedup_sched_exp = max(max_slip_by_dep.values(), default=0) * delay_rate
    total_exp = max(distinct_cost_exp, dedup_sched_exp) or sum(f.financial_exposure_inr for f in findings)
    summary = (
        f"Evaluated {len(findings)} risk item(s) across schedule, approvals, budget, and vendors for '{scope_query[:80]}', "
        f"with deduplicated schedule/cost exposure of {format_inr(total_exp)}."
    )
    return RiskAssessmentReport(
        as_of_date=as_of_date,
        scope_query=scope_query,
        findings=findings,
        total_exposure_inr=total_exp,
        summary=summary,
        citations=all_cits[:20],
        confidence=ConfidenceAssessment(
            score=0.90 if findings else 0.78,
            rationale="Derived strictly from schedule float, delay events, submittal log, BOM financials, and PostgreSQL price-revision records.",
            missing_data=[],
            requires_human_handoff=False,
        ),
    )


def assess_project_risks(
    scope_query: str,
    as_of_date: str = "2026-08-10",
    delay_gt_days: Optional[int] = None,
    budget_limit_inr: Optional[int] = None,
    package_id: Optional[str] = None,
) -> dict[str, Any]:
    """Evaluate construction schedule cascade, budget overrun, and vendor price-hike risks with citations."""
    return compute_project_risks(
        scope_query=scope_query,
        as_of_date=as_of_date,
        delay_gt_days=delay_gt_days,
        budget_limit_inr=budget_limit_inr,
        package_id=package_id,
    ).model_dump()
