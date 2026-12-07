"""Deterministic Project-Associated Vendor Performance & Communication Ranking Engine.

Evaluates ONLY vendors associated with the active project by aggregating:
  - Purchase order delivery history (closed POs, promised vs actual dates, overdue open POs)
  - Active project delay events & root causes
  - Submittal log overdue / response gaps
  - Vendor Mail linked outbound -> inbound communication response times & reply behavior
  - Verified historical vendor records (strictly disclosing small sample sizes / missing data)

Computes deterministic scores with configurable weights (default 60% delivery, 40% communication),
never fabricates metrics, and prevents insufficient-evidence vendors from ranking as confirmed #1.
"""
from __future__ import annotations

import csv
import io
import json
import re
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Optional

from src.storage.db import StateStore
from src.storage.pg_workspace import ws_exists, ws_list_rel, ws_read_json, ws_read_text
from src.utils.formatting import format_indian_date, format_inr

_BEHAVIOR_LABEL = {
    "confirms_date": "Confirms firm dates",
    "asks_for_info": "Asks clarifying questions",
    "vague_reply": "Vague / non-committal replies",
    "silent": "Silent / unresponsive",
}


def _parse_iso_dt(raw: Any) -> Optional[datetime]:
    txt = str(raw or "").strip()
    if not txt:
        return None
    txt = txt.replace("Z", "+00:00")
    for fmt in (None, "%Y-%m-%d"):
        try:
            dt = datetime.fromisoformat(txt) if fmt is None else datetime.strptime(txt[:10], fmt)
            return dt.astimezone(timezone.utc).replace(tzinfo=None) if dt.tzinfo else dt
        except Exception:
            continue
    return None


def _parse_iso_date(raw: Any) -> Optional[date]:
    txt = str(raw or "").strip()[:10]
    if not txt:
        return None
    try:
        return date.fromisoformat(txt)
    except Exception:
        return None


def _load_all_project_emails(store: StateStore, data_dir: Path) -> list[dict[str, Any]]:
    by_id: dict[str, dict[str, Any]] = {}
    for sub, folder in (("emails/inbox", "inbox"), ("emails/outbox", "outbox")):
        for rel in ws_list_rel(data_dir, sub, ".json"):
            rec = ws_read_json(data_dir, rel, {}) or {}
            eid = str(rec.get("email_id") or "").strip()
            if eid:
                rec = dict(rec)
                rec.setdefault("folder", folder)
                rec.setdefault("rel_path", rel)
                by_id[eid] = rec
    try:
        for row in store.list_project_emails():
            eid = str(row.get("email_id") or "").strip()
            if eid:
                by_id[eid] = dict(row)
    except Exception:
        pass
    return list(by_id.values())


def _compute_linked_comm_stats(
    vendor_id: str,
    emails: list[dict[str, Any]],
) -> dict[str, Any]:
    """Compute exact outbound -> reply pairing stats without rewarding raw email count."""
    v_emails = [e for e in emails if str(e.get("vendor_id") or "").upper() == vendor_id]
    outbound = [
        e for e in v_emails
        if str(e.get("folder") or "").lower() == "outbox"
        or str(e.get("direction") or "").upper() == "OUTBOUND"
    ]
    inbound = [
        e for e in v_emails
        if str(e.get("folder") or "").lower() == "inbox"
        or str(e.get("direction") or "").upper() == "INBOUND"
    ]

    response_hours_list: list[float] = []
    replied_outbound_ids: set[str] = set()

    for ob in outbound:
        ob_id = str(ob.get("email_id") or "")
        ob_dt = _parse_iso_dt(ob.get("email_date") or ob.get("sent_at") or ob.get("date"))
        ob_thread = str(ob.get("thread_id") or "").strip()
        ob_entities = {str(x).upper() for x in (ob.get("related_entities") or []) if x}
        ob_subj = re.sub(r"^(?:re|fw|fwd):\s*", "", str(ob.get("subject") or "").strip().lower())

        matched_replies: list[tuple[datetime, dict[str, Any]]] = []
        for ib in inbound:
            ib_dt = _parse_iso_dt(ib.get("email_date") or ib.get("sent_at") or ib.get("date"))
            if ob_dt and ib_dt and ib_dt < ob_dt:
                continue
            ib_thread = str(ib.get("thread_id") or "").strip()
            ib_entities = {str(x).upper() for x in (ib.get("related_entities") or []) if x}
            ib_in_reply = str(ib.get("in_reply_to") or "").strip()
            ib_subj = re.sub(r"^(?:re|fw|fwd):\s*", "", str(ib.get("subject") or "").strip().lower())

            same_thread = bool(
                (ob_thread and ib_thread and ob_thread == ib_thread)
                or (ob_id and ib_in_reply and ib_id_match(ob_id, ib_in_reply))
                or (ob_entities and ib_entities and (ob_entities & ib_entities))
                or (ob_subj and ib_subj and ob_subj == ib_subj)
            )
            if same_thread:
                matched_replies.append((ib_dt or datetime.min, ib))

        if matched_replies:
            matched_replies.sort(key=lambda x: x[0])
            replied_outbound_ids.add(ob_id)
            if ob_dt and matched_replies[0][0] != datetime.min:
                delta_h = max(0.5, (matched_replies[0][0] - ob_dt).total_seconds() / 3600.0)
                response_hours_list.append(round(delta_h, 1))

    linked_count = len(outbound)
    replied_count = len(replied_outbound_ids)
    unanswered_linked = max(0, linked_count - replied_count)
    resp_rate = round((replied_count / linked_count) * 100.0, 1) if linked_count > 0 else None
    avg_hours = (
        round(sum(response_hours_list) / len(response_hours_list), 1)
        if response_hours_list
        else None
    )
    return {
        "linked_outbound_count": linked_count,
        "replied_count": replied_count,
        "unanswered_linked": unanswered_linked,
        "inbox_count": len(inbound),
        "response_rate_pct": resp_rate,
        "avg_linked_response_hours": avg_hours,
        "inbox_email_ids": [str(e.get("email_id")) for e in inbound if e.get("email_id")],
        "inbound_subjects": [str(e.get("subject") or "") for e in inbound],
    }


def ib_id_match(ob_id: str, ib_in_reply: str) -> bool:
    return ob_id.strip().upper() == ib_in_reply.strip().upper()


def _score_communication(
    *,
    avg_response_hours: Optional[float],
    response_rate_pct: Optional[float],
    unanswered_requests: int,
    behavior: str,
    has_missing_email: bool,
) -> tuple[float, bool]:
    """Deterministically score communication responsiveness (0-100) + whether evidence exists."""
    beh = (behavior or "").strip().lower()
    if avg_response_hours is None and response_rate_pct is None and beh == "silent":
        return 12.0, False
    if avg_response_hours is None and has_missing_email:
        return 15.0, False
    if avg_response_hours is None and response_rate_pct is None:
        return 25.0, False

    # Speed component (0..60 points): <= 24h -> 56, 48h -> 44, 72h -> 32, >96h -> lower
    if avg_response_hours is not None:
        days = avg_response_hours / 24.0
        speed_pts = max(8.0, min(60.0, 66.0 - (days * 11.5)))
    else:
        speed_pts = 20.0

    # Clarity / reliability & response rate component (0..40 points)
    beh_bonus = {
        "confirms_date": 36.0,
        "asks_for_info": 24.0,
        "vague_reply": 16.0,
        "silent": 4.0,
    }.get(beh, 20.0)

    if response_rate_pct is not None:
        rate_pts = (response_rate_pct / 100.0) * 40.0
        clarity_pts = 0.65 * rate_pts + 0.35 * beh_bonus
    else:
        clarity_pts = beh_bonus

    unanswered_penalty = min(22.0, unanswered_requests * 6.5)
    missing_penalty = 12.0 if has_missing_email else 0.0
    score = max(5.0, min(98.0, speed_pts + clarity_pts - unanswered_penalty - missing_penalty))
    has_comm_evidence = bool(
        (avg_response_hours is not None and beh != "silent")
        or (response_rate_pct is not None and response_rate_pct > 0)
    )
    return round(score, 1), has_comm_evidence


def evaluate_project_vendor_ranking(
    store: StateStore,
    data_dir: Path,
    *,
    project_id: Optional[str] = None,
    delivery_weight: float = 0.60,
    communication_weight: float = 0.40,
    as_of_date: str = "2026-08-10",
) -> dict[str, Any]:
    """Aggregate project vendors, delivery history, delays, and linked comms into a deterministic ranking."""
    dw = max(0.0, float(delivery_weight))
    cw = max(0.0, float(communication_weight))
    total_w = dw + cw
    if total_w <= 0:
        dw, cw = 0.60, 0.40
    else:
        dw, cw = round(dw / total_w, 4), round(cw / total_w, 4)

    proj = ws_read_json(data_dir, "project.json", {}) or {}
    eff_project_id = str(project_id or proj.get("project_id") or "PA-24MW-2026")
    eff_project_name = str(proj.get("project_name") or "Project Alpha — 24MW Tier III Data Center")
    ref_date = _parse_iso_date(proj.get("baseline_as_of_date") or as_of_date) or date(2026, 8, 10)

    vendors = ws_read_json(data_dir, "vendors.json", []) or []
    mats = ws_read_json(data_dir, "materials_bom.json", []) or []
    pos = ws_read_json(data_dir, "purchase_orders.json", []) or []
    delays = ws_read_json(data_dir, "delay_events.json", []) or []
    submittals: list[dict[str, Any]] = []
    if ws_exists(data_dir, "submittal_log.csv"):
        submittals = list(csv.DictReader(io.StringIO(ws_read_text(data_dir, "submittal_log.csv"))))
    all_emails = _load_all_project_emails(store, data_dir)

    # Strict project association: BOM, POs, delay events, submittals, or project emails
    associated_vids: set[str] = set()
    for src, key in ((mats, "vendor_id"), (pos, "vendor_id"), (delays, "vendor_id"), (submittals, "vendor_id"), (all_emails, "vendor_id")):
        for row in src:
            vid = str(row.get(key) or "").strip().upper()
            if vid.startswith("VND-"):
                associated_vids.add(vid)

    excluded_vendors = [
        {"vendor_id": str(v["vendor_id"]).upper(), "vendor_name": v["vendor_name"]}
        for v in vendors
        if str(v.get("vendor_id") or "").upper() not in associated_vids
    ]

    ranked_rows: list[dict[str, Any]] = []
    citations_raw: list[dict[str, Any]] = []

    for v in vendors:
        vid = str(v.get("vendor_id") or "").upper()
        if vid not in associated_vids:
            continue
        vname = str(v.get("vendor_name") or vid)
        has_missing_email = not bool(str(v.get("email") or "").strip())

        v_mats = [m for m in mats if str(m.get("vendor_id") or "").upper() == vid]
        v_pos = [p for p in pos if str(p.get("vendor_id") or "").upper() == vid]
        v_delays = [d for d in delays if str(d.get("vendor_id") or "").upper() == vid]
        v_subs = [s for s in submittals if str(s.get("vendor_id") or "").upper() == vid]

        # 1. Delivery performance calculation (closed POs + active overdue/delayed deliveries)
        closed_pos = [p for p in v_pos if p.get("actual_delivery_date")]
        open_pos = [p for p in v_pos if not p.get("actual_delivery_date")]

        closed_on_time = 0
        closed_delayed = 0
        delay_days_list: list[int] = []
        delayed_mat_ids: set[str] = set()

        for p in closed_pos:
            act_d = _parse_iso_date(p.get("actual_delivery_date"))
            exp_d = _parse_iso_date(p.get("expected_delivery_likely"))
            if act_d and exp_d and act_d > exp_d:
                closed_delayed += 1
                delay_days_list.append((act_d - exp_d).days)
                if p.get("material_id"):
                    delayed_mat_ids.add(str(p["material_id"]).upper())
            else:
                closed_on_time += 1

        overdue_open_count = 0
        on_track_open_count = 0
        for p in open_pos:
            exp_d = _parse_iso_date(p.get("expected_delivery_likely"))
            mid = str(p.get("material_id") or "").upper()
            matching_delay = next((d for d in v_delays if str(d.get("material_id") or "").upper() == mid), None)
            if matching_delay and int(matching_delay.get("days_late") or 0) > 0:
                overdue_open_count += 1
                delay_days_list.append(int(matching_delay["days_late"]))
                delayed_mat_ids.add(mid)
            elif exp_d and exp_d < ref_date:
                overdue_open_count += 1
                delay_days_list.append((ref_date - exp_d).days)
                delayed_mat_ids.add(mid)
            else:
                on_track_open_count += 1

        # Include unlinked active delay events (e.g. PO not issued yet or delayed submittal driving procurement)
        for d in v_delays:
            mid = str(d.get("material_id") or "").upper()
            dl_days = int(d.get("days_late") or 0)
            if dl_days > 0 and mid not in delayed_mat_ids:
                overdue_open_count += 1
                delay_days_list.append(dl_days)
                delayed_mat_ids.add(mid)

        total_eligible_deliveries = len(closed_pos) + overdue_open_count
        delayed_deliveries = closed_delayed + overdue_open_count
        on_time_deliveries = closed_on_time
        avg_delay_days = round(sum(delay_days_list) / len(delay_days_list), 1) if delay_days_list else 0.0

        direct_on_time_pct = (
            round((on_time_deliveries / total_eligible_deliveries) * 100.0, 1)
            if total_eligible_deliveries > 0
            else None
        )
        raw_hist_rate = v.get("on_time_delivery_rate")
        hist_on_time_pct = round(float(raw_hist_rate) * 100.0, 1) if raw_hist_rate is not None else None

        if direct_on_time_pct is not None and hist_on_time_pct is not None:
            n = total_eligible_deliveries
            # Shrink small project sample sizes honestly toward verified multi-project track record
            blended_on_time_pct = round(((direct_on_time_pct * n) + (hist_on_time_pct * 2.0)) / (n + 2.0), 1)
            on_time_source = "Project PO/delay record + verified multi-project history"
        elif direct_on_time_pct is not None:
            blended_on_time_pct = direct_on_time_pct
            on_time_source = "Direct project delivery & delay records"
        elif hist_on_time_pct is not None:
            blended_on_time_pct = hist_on_time_pct
            on_time_source = "Verified multi-project track record (0 closed Project Alpha POs yet)"
        else:
            blended_on_time_pct = None
            on_time_source = "Missing historical delivery data"

        if blended_on_time_pct is not None:
            delay_severity_penalty = min(35.0, avg_delay_days * 0.65)
            delivery_score = round(max(5.0, min(98.0, blended_on_time_pct - delay_severity_penalty)), 1)
            has_delivery_evidence = bool(closed_pos or (hist_on_time_pct is not None and total_eligible_deliveries == 0 and on_track_open_count > 0) or (hist_on_time_pct is not None and total_eligible_deliveries > 0))
        else:
            delivery_score = 10.0
            has_delivery_evidence = False

        # 2. Communication responsiveness calculation
        comm_stats = _compute_linked_comm_stats(vid, all_emails)
        reply_prof = v.get("reply_profile") or {}
        behavior = str(reply_prof.get("behavior") or "").strip().lower() or "unknown"
        prof_days = reply_prof.get("typical_response_days")
        prof_hours = round(float(prof_days) * 24.0, 1) if prof_days is not None else None

        # Check overdue submittals with no reply email as unanswered communication gaps
        overdue_unreplied_subs = [
            s for s in v_subs
            if str(s.get("status") or "").upper() in ("NOT_SUBMITTED", "OVERDUE", "INCOMPLETE_DRAFT")
            and not comm_stats["inbox_email_ids"]
        ]
        unanswered_requests = int(comm_stats["unanswered_linked"]) + (1 if (behavior == "silent" and overdue_unreplied_subs) else 0)

        if comm_stats["avg_linked_response_hours"] is not None:
            avg_resp_hours = comm_stats["avg_linked_response_hours"]
            resp_source = "Measured from linked outbound -> inbound email timestamps"
            eff_resp_rate = comm_stats["response_rate_pct"]
        else:
            avg_resp_hours = prof_hours
            resp_source = (
                "Verified supplier response profile + inbox updates (0 outbound chases sent yet)"
                if prof_hours is not None
                else "No verified response-time record"
            )
            eff_resp_rate = (
                0.0
                if (behavior == "silent" and overdue_unreplied_subs)
                else comm_stats["response_rate_pct"]
            )

        comm_score, has_comm_evidence = _score_communication(
            avg_response_hours=avg_resp_hours,
            response_rate_pct=eff_resp_rate,
            unanswered_requests=unanswered_requests,
            behavior=behavior,
            has_missing_email=has_missing_email,
        )

        # 3. Evidence classification & composite score
        prior_hist_pos = sum(int(h.get("po_count") or 0) for h in (v.get("prior_purchase_history") or []))
        if not has_delivery_evidence or not has_comm_evidence:
            evidence_tier = "INSUFFICIENT_EVIDENCE"
            evidence_label = "Insufficient evidence"
        elif len(closed_pos) >= 2 or (prior_hist_pos >= 2 and total_eligible_deliveries >= 1):
            evidence_tier = "CONFIRMED"
            evidence_label = "Confirmed performance"
        else:
            evidence_tier = "LIMITED_SAMPLE"
            evidence_label = "Small sample size"

        composite_raw = round(dw * delivery_score + cw * comm_score, 1)
        overall_score = min(composite_raw, 44.9) if evidence_tier == "INSUFFICIENT_EVIDENCE" else composite_raw

        total_po_val = sum(int(p.get("value_inr") or 0) for p in v_pos)
        gap_notes: list[str] = []
        if has_missing_email:
            gap_notes.append("Missing vendor email contact")
        if hist_on_time_pct is None:
            gap_notes.append("Missing historical on-time delivery baseline")
        if avg_resp_hours is None:
            gap_notes.append("No measured communication response time")
        if len(closed_pos) == 0:
            gap_notes.append(
                f"0 closed POs on Project Alpha ({on_track_open_count} on-track open, {overdue_open_count} delayed)"
            )
        if unanswered_requests > 0:
            gap_notes.append(f"{unanswered_requests} unanswered follow-up/submittal request(s)")

        delay_reasons = [
            f"{d.get('material_id')}: {d.get('days_late')}d late ({d.get('root_cause_detail') or d.get('root_cause_category')})"
            for d in v_delays
            if int(d.get("days_late") or 0) > 0
        ]

        avg_resp_display = (
            f"{avg_resp_hours:.1f} hrs ({avg_resp_hours / 24.0:.1f}d)"
            if avg_resp_hours is not None
            else "Data not available"
        )
        on_time_display = f"{blended_on_time_pct:.1f}%" if blended_on_time_pct is not None else "Data not available"
        resp_rate_display = f"{eff_resp_rate:.1f}%" if eff_resp_rate is not None else "No outbound chase yet"

        ranked_rows.append(
            {
                "vendor_id": vid,
                "vendor_name": vname,
                "category": str(v.get("category") or v.get("trade") or "General Supplier"),
                "contact_person": v.get("contact_name") or "Data not available",
                "email": v.get("email") or "Data not available",
                "missing_contact": has_missing_email,
                "assigned_materials": [str(m["material_id"]) for m in v_mats],
                "total_po_value_inr": total_po_val,
                "total_po_count": len(v_pos),
                "closed_po_count": len(closed_pos),
                "on_track_open_po_count": on_track_open_count,
                "prior_project_po_count": prior_hist_pos,
                "total_eligible_deliveries": total_eligible_deliveries,
                "on_time_deliveries": on_time_deliveries,
                "delayed_deliveries": delayed_deliveries,
                "on_time_delivery_pct": blended_on_time_pct,
                "on_time_display": on_time_display,
                "direct_on_time_pct": direct_on_time_pct,
                "historical_on_time_pct": hist_on_time_pct,
                "on_time_source": on_time_source,
                "avg_delay_days": avg_delay_days,
                "avg_response_time_hours": avg_resp_hours,
                "avg_response_time_display": avg_resp_display,
                "response_source": resp_source,
                "linked_outbound_count": comm_stats["linked_outbound_count"],
                "replied_count": comm_stats["replied_count"],
                "unanswered_requests": unanswered_requests,
                "communication_response_rate_pct": eff_resp_rate,
                "communication_response_rate_display": resp_rate_display,
                "inbox_count": comm_stats["inbox_count"],
                "behavior": behavior,
                "behavior_label": _BEHAVIOR_LABEL.get(behavior, "Recorded"),
                "delivery_score": delivery_score,
                "communication_score": comm_score,
                "overall_score": overall_score,
                "evidence_tier": evidence_tier,
                "evidence_label": evidence_label,
                "data_gaps": gap_notes,
                "delay_reasons": delay_reasons,
                "reliability_notes": str(reply_prof.get("reliability_notes") or ""),
                "prior_history_note": (
                    f"{len(v_pos)} POs ({len(closed_pos)} closed) on {eff_project_id}; "
                    f"prior track record {prior_hist_pos} POs | Avg reply: {avg_resp_display}"
                ),
            }
        )
        citations_raw.append(
            {
                "source_type": "json",
                "document": "vendors.json",
                "locator": f"vendor_id={vid}",
                "excerpt": f"{vname}: score {overall_score}/100, on-time {on_time_display}, reply {avg_resp_display}",
                "verified": True,
            }
        )

    # Place verified performers ahead of INSFFICIENT_EVIDENCE, keeping LIMITED_SAMPLE (small sample disclosed) ordered by score
    tier_priority = {"CONFIRMED": 0, "LIMITED_SAMPLE": 0, "INSUFFICIENT_EVIDENCE": 1}
    ranked_rows.sort(
        key=lambda r: (
            tier_priority.get(r["evidence_tier"], 9),
            -float(r["overall_score"]),
            -float(r["delivery_score"]),
            -float(r["communication_score"]),
            r["vendor_id"],
        )
    )
    for idx, row in enumerate(ranked_rows, start=1):
        row["rank"] = idx

    confirmed_or_limited = [r for r in ranked_rows if r["evidence_tier"] != "INSUFFICIENT_EVIDENCE"]
    insufficient_rows = [r for r in ranked_rows if r["evidence_tier"] == "INSUFFICIENT_EVIDENCE"]
    best_vendor = ranked_rows[0] if ranked_rows else None
    lowest_vendor = ranked_rows[-1] if ranked_rows else None
    underperformers = sorted(
        [
            r for r in ranked_rows
            if r["vendor_id"] != (best_vendor or {}).get("vendor_id")
            and (
                r["overall_score"] < 60.0
                or r["evidence_tier"] == "INSUFFICIENT_EVIDENCE"
                or (r["delayed_deliveries"] > 0 and r["avg_delay_days"] >= 20)
            )
        ],
        key=lambda r: (float(r["overall_score"]), -float(r["avg_delay_days"]), r["vendor_id"]),
    )

    risks: list[str] = []
    for u in underperformers[:4]:
        if u["delay_reasons"]:
            risks.append(f"**{u['vendor_name']} ({u['vendor_id']})**: " + "; ".join(u["delay_reasons"]))
        elif u["data_gaps"]:
            risks.append(f"**{u['vendor_name']} ({u['vendor_id']})**: " + "; ".join(u["data_gaps"]))

    recommendations: list[str] = []
    if best_vendor:
        sample_note = " (small project sample — verified historical track record)" if best_vendor["evidence_tier"] == "LIMITED_SAMPLE" else ""
        recommendations.append(
            f"Prioritize **{best_vendor['vendor_name']} ({best_vendor['vendor_id']})** (#1 overall score **{best_vendor['overall_score']}/100**{sample_note}) for **{best_vendor['category']}** awards."
        )
        if best_vendor["evidence_tier"] == "LIMITED_SAMPLE":
            top_conf = next((r for r in ranked_rows if r["evidence_tier"] == "CONFIRMED"), None)
            if top_conf:
                recommendations.append(
                    f"Among vendors with direct Project Alpha PO history, **{top_conf['vendor_name']} ({top_conf['vendor_id']})** leads confirmed performance (**{top_conf['overall_score']}/100**, {top_conf['category']})."
                )
    critical_laggards = [u for u in underperformers if u["vendor_id"] != (best_vendor or {}).get("vendor_id")]
    if critical_laggards:
        top_risk = max(critical_laggards, key=lambda x: (float(x["avg_delay_days"]), -float(x["overall_score"])))
        recommendations.append(
            f"Escalate or re-source delayed scope from **{top_risk['vendor_name']} ({top_risk['vendor_id']})** "
            f"({'avg ' + str(top_risk['avg_delay_days']) + 'd delay' if top_risk['avg_delay_days'] > 0 else 'low responsiveness'})."
        )
    missing_contact_vendors = [r for r in ranked_rows if r["missing_contact"]]
    if missing_contact_vendors:
        mc_names = ", ".join(f"{m['vendor_name']} ({m['vendor_id']})" for m in missing_contact_vendors)
        recommendations.append(f"Confirm missing procurement contact details for **{mc_names}** before issuing chase emails.")

    if citations_raw:
        citations_raw.append(
            {
                "source_type": "json",
                "document": "purchase_orders.json",
                "locator": f"project_id={eff_project_id}",
                "excerpt": f"Evaluated {len(pos)} project purchase orders across {len(ranked_rows)} vendors",
                "verified": True,
            }
        )

    return {
        "project_id": eff_project_id,
        "project_name": eff_project_name,
        "as_of_date": ref_date.isoformat(),
        "weights": {
            "on_time_delivery_pct": int(round(dw * 100)),
            "communication_responsiveness_pct": int(round(cw * 100)),
        },
        "total_associated_vendors": len(ranked_rows),
        "confirmed_count": len(confirmed_or_limited),
        "insufficient_evidence_count": len(insufficient_rows),
        "excluded_shortlist_count": len(excluded_vendors),
        "excluded_shortlist_vendors": excluded_vendors,
        "ranked_vendors": ranked_rows,
        "best_vendor": best_vendor,
        "lowest_vendor": lowest_vendor,
        "underperforming_vendors": underperformers,
        "business_risks": risks,
        "recommended_actions": recommendations,
        "methodology": (
            f"Weighted composite score = {int(round(dw * 100))}% On-Time Delivery Performance "
            f"(verified closed/overdue PO records blended smoothly on small samples with supplier track record, minus delay severity) "
            f"+ {int(round(cw * 100))}% Communication Responsiveness (response time + reply clarity + unanswered gap penalties, without rewarding email volume). "
            f"Vendors with missing delivery/response baselines or silent unanswered records are separated into an 'Insufficient evidence' tier so unverified suppliers cannot rank #1."
        ),
        "citations": citations_raw[:20],
    }


def format_vendor_ranking_markdown(ranking: dict[str, Any]) -> str:
    """Render a clean executive procurement response with vendor table, insights, risks & actions."""
    rows = ranking.get("ranked_vendors") or []
    best = ranking.get("best_vendor")
    lowest = ranking.get("lowest_vendor")
    w = ranking.get("weights") or {"on_time_delivery_pct": 60, "communication_responsiveness_pct": 40}

    lines: list[str] = []
    if best:
        lines.append(
            f"Evaluated **{ranking['total_associated_vendors']} project-associated vendors** for **{ranking['project_name']}** "
            f"(excluded {ranking.get('excluded_shortlist_count', 0)} non-contracted shortlist bidders with no assigned POs, BOM items, or communications).\n\n"
            f"**Top-Performing Vendor:** **#{best['rank']} {best['vendor_name']} (`{best['vendor_id']}`)** — Overall Score **{best['overall_score']}/100** "
            f"(On-Time: **{best['on_time_display']}**, Avg Reply: **{best['avg_response_time_display']}**, {best['behavior_label']})."
        )

    table_lines = [
        "| Rank | Vendor | Score | On-Time % | Eligible Deliv. (On-Time / Late) | Avg Reply Speed | Comm. Clarity / Unanswered | Evidence |",
        "|---|---|---:|---:|---|---:|---|---|",
    ]
    for r in rows:
        deliv_str = f"{r['total_eligible_deliveries']} ({r['on_time_deliveries']} on-time, {r['delayed_deliveries']} delayed"
        if r["avg_delay_days"] > 0:
            deliv_str += f", avg {r['avg_delay_days']:.0f}d late"
        deliv_str += ")"
        comm_str = f"{r['behavior_label']} ({r['unanswered_requests']} unanswered)"
        table_lines.append(
            f"| #{r['rank']} | **{r['vendor_name']}** (`{r['vendor_id']}`) | **{r['overall_score']}/100** | "
            f"{r['on_time_display']} | {deliv_str} | {r['avg_response_time_display']} | {comm_str} | {r['evidence_label']} |"
        )
    lines.append("\n".join(table_lines))

    lines.append(f"**Scoring Methodology ({w['on_time_delivery_pct']}% Delivery / {w['communication_responsiveness_pct']}% Communication):** {ranking['methodology']}")

    under = ranking.get("underperforming_vendors") or []
    if under:
        u_bullets = "\n".join(
            f"- **{u['vendor_name']} (`{u['vendor_id']}`) — {u['overall_score']}/100**: "
            + ("; ".join(u["delay_reasons"] or u["data_gaps"] or [u["behavior_label"]]))
            for u in under[:4]
        )
        lines.append(f"**Underperforming & High-Risk Vendors:**\n{u_bullets}")

    recs = ranking.get("recommended_actions") or []
    if recs:
        lines.append("**Recommended Actions:**\n" + "\n".join(f"- {a}" for a in recs))

    if lowest:
        lines.append(
            f"*Follow-up options:* Ask *\"Why is {best['vendor_name']} better?\"*, "
            f"*\"What caused {lowest['vendor_name']}'s delays?\"*, or *\"Draft a follow-up email to the lowest-performing vendor.\"* "
            "(Emails always require your approval before sending.)"
        )
    return "\n\n".join(lines)


def _match_vendor_from_ranking_followup(query: str, ranking: dict[str, Any]) -> tuple[Optional[dict[str, Any]], str]:
    """Resolve ordinal/superlative references ('first vendor', 'last vendor', 'lowest-performing', 'prioritize', VND-xxx)."""
    rows = ranking.get("ranked_vendors") or []
    if not rows:
        return None, "none"
    q = (query or "").lower()

    m_vid = re.search(r"\b(vnd-\d{3})\b", q)
    if m_vid:
        hit = next((r for r in rows if r["vendor_id"].upper() == m_vid.group(1).upper()), None)
        if hit:
            return hit, "explicit_id"

    for r in rows:
        first_word = r["vendor_name"].lower().split()[0]
        if first_word in q or r["vendor_name"].lower() in q:
            return r, "explicit_name"

    if re.search(r"\b(last|lowest|worst|poorest|bottom|weakest|performing poorly|lowest-performing|lowest ranked)\b", q):
        # Prefer the lowest-ranked vendor with active delays or lowest overall score
        return rows[-1], "lowest"
    if re.search(r"\b(second|2nd|#2)\b", q) and len(rows) >= 2:
        return rows[1], "second"
    if re.search(r"\b(third|3rd|#3)\b", q) and len(rows) >= 3:
        return rows[2], "third"
    if re.search(r"\b(first|top|best|highest|1st|#1|winner|better)\b", q):
        return rows[0], "top"
    return rows[0], "default_top"


def resolve_vendor_ranking_followup(
    service: Any,
    *,
    query: str,
    ranking: dict[str, Any],
    session_id: str,
    as_of_date: str,
) -> dict[str, Any]:
    """Answer multi-turn follow-up questions grounded in the persisted vendor ranking evaluation."""
    rows = ranking.get("ranked_vendors") or []
    q = (query or "").lower()
    target, role = _match_vendor_from_ranking_followup(query, ranking)
    if not target:
        return {"handled": False}

    best = rows[0]
    worst = rows[-1]
    email_drafts: list[dict[str, Any]] = []
    citations = list(ranking.get("citations") or [])[:8]

    # Draft follow-up email request (approval-gated, never auto-sent!)
    if re.search(r"\b(draft|write|compose|prepare|email|mail|chase|follow[- ]?up)\b", q) and not re.search(
        r"\bwhy\b|\bcause\b|\bwhat caused\b", q
    ):
        vid = target["vendor_id"]
        vname = target["vendor_name"]
        has_mail = not target.get("missing_contact") and str(target.get("email") or "").startswith(("",)) and "@" in str(target.get("email") or "")
        to_email = str(target.get("email") or "") if has_mail else None
        delay_summary = "; ".join(target.get("delay_reasons") or target.get("data_gaps") or ["Outstanding project deliverables and pending status confirmation"])
        subj = f"PROCUREMENT ACTION REQUIRED: Delivery & Communication Escalation — {vname} ({vid})"
        body = (
            f"Dear {vname} Team,\n\n"
            f"Our procurement review on {ranking.get('project_name', 'Project Alpha')} indicates urgent delivery/response gaps for {vid}:\n"
            f"- Observed issues: {delay_summary}\n"
            f"- Please provide a firm recovery schedule, revised dispatch commitment, and single point of contact within 24 hours.\n\n"
            f"Regards,\nAmber Computer — Project Alpha Procurement"
        )
        from src.chat.handlers import add_days as _add_days, stable_id as _stable_id
        from src.schemas.common import SourceCitation
        from src.schemas.governance import ApprovalRequest

        idem = f"ranking_followup_email|{session_id}|{vid}"
        aid = _stable_id("APR", idem)
        existing_ap = service.store.get_approval(aid)
        status_str = (
            "SENT"
            if (existing_ap and existing_ap.status in ("APPROVED", "OVERRIDDEN"))
            else ("REJECTED" if (existing_ap and existing_ap.status == "REJECTED") else ("NEEDS_HUMAN_REVIEW" if not to_email else "PENDING"))
        )
        draft_dict = {
            "approval_id": aid,
            "material_id": ",".join(target.get("assigned_materials") or [vid])[:40],
            "material_name": f"Vendor Performance Follow-Up ({vname})",
            "quantity_display": f"{target['total_po_count']} PO(s)",
            "po_number": "Not issued",
            "vendor_id": vid,
            "vendor_name": vname,
            "to_email": to_email,
            "subject": subj,
            "body": body,
            "why": f"Ranked #{target['rank']} (Score {target['overall_score']}/100): {delay_summary}",
            "response_deadline": _add_days(as_of_date, 1),
            "idempotency_key": idem,
            "confidence": 0.91 if to_email else 0.55,
            "irreversible": True,
            "needs_human_review": not bool(to_email),
            "missing_contact": not bool(to_email),
            "status": status_str,
            "citations": citations[:3],
        }
        if not existing_ap and to_email:
            service.store.create_approval(
                ApprovalRequest(
                    approval_id=aid,
                    job_id=session_id,
                    step_id=vid,
                    reason="irreversible_action",
                    idempotency_key=idem,
                    summary=f"Send escalation email to {vname} ({vid})",
                    proposed_action={"action_type": "send_email", "vendor_id": vid, "vendor_name": vname, "to_email": to_email, "draft": draft_dict},
                    citations=[SourceCitation.model_validate(c) for c in citations[:2]],
                    confidence=0.91,
                    status="PENDING",
                )
            )
        email_drafts.append(draft_dict)
        if not to_email:
            ans = (
                f"**{vname} (`{vid}`)** is currently the lowest-ranked vendor (#{target['rank']}, Score **{target['overall_score']}/100**), "
                f"but **no email address is recorded** in workspace contacts. Flagged **Needs human review** — please provide or verify a contact email before dispatching."
            )
        else:
            ans = (
                f"Prepared a **human-approval follow-up email draft** for **#{target['rank']} {vname} (`{vid}`, Score {target['overall_score']}/100)** (`{to_email}`).\n\n"
                f"**Issues referenced:** {delay_summary}\n\n"
                f"Review the draft below and click **Approve & Send** when ready — no email has been sent."
            )
        return {
            "handled": True,
            "intent": "vendor_followup_email",
            "answer_text": ans,
            "email_drafts": email_drafts,
            "vendors_table": [target],
            "citations": citations,
            "needs_human_review": not bool(to_email),
        }

    # Comparison / why better / why poorly / prioritize / root cause / alternative
    if re.search(r"\b(alternative|better alternative|replace|switch)\b", q):
        # Find alternatives among higher-ranked vendors or sourcing catalog
        top_alts = [r for r in rows[:3] if r["vendor_id"] != target["vendor_id"]]
        alt_lines = "\n".join(
            f"- **#{a['rank']} {a['vendor_name']} (`{a['vendor_id']}`)**: Score **{a['overall_score']}/100** | "
            f"On-Time **{a['on_time_display']}** | Avg Reply **{a['avg_response_time_display']}** | Category: {a['category']}"
            for a in top_alts
        )
        ans = (
            f"Based on evaluated project vendor performance relative to **{target['vendor_name']} (`{target['vendor_id']}`, #{target['rank']}, {target['overall_score']}/100)**, "
            f"the strongest verified alternatives in the active project roster are:\n{alt_lines}\n\n"
            f"If you are sourcing a specific material or equipment package, specify the item and constraints to compare catalog/shortlist vendors (`VND-011`–`VND-014` & PostgreSQL vendor catalogs)."
        )
    elif re.search(r"\b(prioritiz|should we choose|recommend|award)\b", q):
        crit_at_risk = [r for r in rows if r["delayed_deliveries"] > 0]
        ans = (
            f"**Procurement Prioritization:**\n"
            f"- **Prioritize for reliable new awards:** **#{best['rank']} {best['vendor_name']} (`{best['vendor_id']}`)** "
            f"(Score **{best['overall_score']}/100**, On-Time **{best['on_time_display']}**, Reply **{best['avg_response_time_display']}**, {best['behavior_label']}).\n"
            f"- **Prioritize for immediate schedule escalation ({len(crit_at_risk)} vendor(s) with delays):** "
            + ", ".join(f"**{r['vendor_name']} (`{r['vendor_id']}`, {r['avg_delay_days']:.0f}d late)**" for r in sorted(crit_at_risk, key=lambda x: -x["avg_delay_days"])[:3])
            + f".\n- **Lowest verified score requiring intervention:** **{worst['vendor_name']} (`{worst['vendor_id']}`)** (#{worst['rank']}, **{worst['overall_score']}/100**)."
        )
    elif re.search(r"\b(cause|why.*delay|delay|delayed)\b", q):
        t_use = target if target["delay_reasons"] else (
            next((r for r in rows if r["delay_reasons"] and r["vendor_id"] == worst["vendor_id"]), None)
            or next((r for r in reversed(rows) if r["delay_reasons"]), target)
        )
        causes_txt = "\n".join(f"- {c}" for c in (t_use.get("delay_reasons") or ["No active delay events recorded for this vendor."]))
        ans = (
            f"**Delivery Delay Root Causes — {t_use['vendor_name']} (`{t_use['vendor_id']}`, #{t_use['rank']}, Score {t_use['overall_score']}/100):**\n"
            f"{causes_txt}\n\n"
            f"- **Delivery Summary:** {t_use['on_time_deliveries']} on-time vs **{t_use['delayed_deliveries']} delayed** "
            f"(avg **{t_use['avg_delay_days']}d** delay); On-Time Rate **{t_use['on_time_display']}**.\n"
            f"- **Communication:** {t_use['behavior_label']} (Avg reply **{t_use['avg_response_time_display']}**; {t_use['unanswered_requests']} unanswered gap(s))."
        )
    elif role == "lowest":
        gaps_txt = "; ".join(target.get("data_gaps") or []) or "None"
        reasons_txt = "; ".join(target.get("delay_reasons") or []) or target.get("reliability_notes") or target["behavior_label"]
        ans = (
            f"**Why #{target['rank']} {target['vendor_name']} (`{target['vendor_id']}`) Ranked Lowest ({target['overall_score']}/100):**\n"
            f"- **Delivery Performance ({ranking['weights']['on_time_delivery_pct']}% weight -> {target['delivery_score']}/100):** "
            f"On-Time Rate **{target['on_time_display']}**, **{target['delayed_deliveries']} delayed delivery record(s)** (avg **{target['avg_delay_days']}d** late). {reasons_txt}.\n"
            f"- **Communication Responsiveness ({ranking['weights']['communication_responsiveness_pct']}% weight -> {target['communication_score']}/100):** "
            f"Avg reply **{target['avg_response_time_display']}**, behavior **{target['behavior_label']}**, **{target['unanswered_requests']} unanswered gap(s)**.\n"
            f"- **Evidence & Data Gaps:** *{target['evidence_label']}* — {gaps_txt}."
        )
    else:
        runner_up = rows[1] if len(rows) > 1 and target["vendor_id"] == best["vendor_id"] else worst
        ans = (
            f"**Why #{target['rank']} {target['vendor_name']} (`{target['vendor_id']}`) Ranks Ahead ({target['overall_score']}/100 vs #{runner_up['rank']} {runner_up['vendor_name']} at {runner_up['overall_score']}/100):**\n"
            f"- **Delivery Score ({target['delivery_score']}/100):** On-Time Rate **{target['on_time_display']}** "
            f"({target['on_time_deliveries']} on-time / {target['delayed_deliveries']} delayed across {target['total_eligible_deliveries']} evaluated record(s), avg delay **{target['avg_delay_days']}d**) — *{target['on_time_source']}*.\n"
            f"- **Communication Score ({target['communication_score']}/100):** Avg reply **{target['avg_response_time_display']}**, "
            f"**{target['behavior_label']}**, **{target['unanswered_requests']} unanswered gap(s)**.\n"
            f"- **Evidence Tier:** {target['evidence_label']}. "
            + (f"Note: {'; '.join(target['data_gaps'])}." if target.get("data_gaps") else "Supported by verified supplier records with zero missing contact gaps.")
        )

    return {
        "handled": True,
        "intent": "vendor_decision",
        "answer_text": ans,
        "email_drafts": email_drafts,
        "vendors_table": [target],
        "citations": citations,
        "needs_human_review": False,
    }
