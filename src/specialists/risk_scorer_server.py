"""Specialist Agent (b): Delivery & Schedule Risk Scorer.

Hosted on the single unified Amber FastMCP Server (`src/mcp_gateway.py`).
"""
from __future__ import annotations

import os
import re
from datetime import date, datetime
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.schemas.specialists import ScheduleRiskItem, ScheduleRiskReport
from src.tools.workspace import read_bids_index, read_inbox, read_schedule, read_submittal_log


def _data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "./data")).resolve()


def _parse_date(val: Optional[str]) -> Optional[date]:
    if not val:
        return None
    m = re.search(r"(\d{4}-\d{2}-\d{2})", str(val))
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%Y-%m-%d").date()
    except ValueError:
        return None


def compute_submittal_schedule_risk(
    as_of_date: str,
    overdue_gt_days: int = 7,
    data_dir: Optional[Path | str] = None,
) -> ScheduleRiskReport:
    root = Path(data_dir) if data_dir else _data_dir()
    sub_data = read_submittal_log(root, as_of_date=as_of_date, overdue_gt_days=overdue_gt_days)
    sched_data = read_schedule(root)
    inbox_data = read_inbox(root)

    act_by_id = {a["activity_id"]: a for a in sched_data["activities"]}
    emails = inbox_data["emails"]

    ranked: list[ScheduleRiskItem] = []
    all_citations: list[SourceCitation] = []
    missing_data: list[str] = []

    for sub in sub_data["submittals"]:
        sid = sub["submittal_id"]
        aid = sub.get("linked_activity_id", "")
        act = act_by_id.get(aid)
        item_cits: list[SourceCitation] = [
            SourceCitation(
                source_type="csv",
                document="submittal_log.csv",
                locator=f"row={sub['csv_row']}",
                excerpt=f"{sid} {sub['title']} | vendor={sub['vendor_name']} | due={sub['due_date']} | overdue={sub['days_overdue']}d",
                verified=True,
            )
        ]

        if act:
            item_cits.append(
                SourceCitation(
                    source_type="schedule",
                    document="schedule.json",
                    locator=f"activity_id={aid}",
                    excerpt=f"{aid} {act['name']} | float={act['total_float_days']}d | critical={act['is_critical_path']} | milestone={act['milestone_target']}",
                    verified=True,
                )
            )
            total_float = int(act["total_float_days"])
            is_critical = bool(act["is_critical_path"])
            milestone = act.get("milestone_target")
        else:
            total_float = 999
            is_critical = False
            milestone = None
            missing_data.append(f"No linked schedule activity found for {sid}")

        # Cross-reference inbox emails for silent submissions, slips, or missing attachments
        rel_emails = [
            e
            for e in emails
            if sid in [str(x).upper() for x in e.get("related_entities", [])]
            or sid in f"{e.get('subject', '')} {e.get('body', '')}".upper()
        ]
        submitted_in_email = False
        email_slip_days = 0
        missing_attachment = False
        email_notes: list[str] = []

        for e in rel_emails:
            item_cits.append(
                SourceCitation(
                    source_type="email",
                    document=f"emails/inbox/{e['email_id']}.json",
                    locator=f"email_id={e['email_id']}",
                    excerpt=f"[{e['date']}] {e['subject']}: {e['body'][:180]}",
                    verified=True,
                )
            )
            txt = f"{e.get('subject', '')} {e.get('body', '')}".lower()
            if "failed to attach" in txt or "missing document" in txt or "0 attachments received" in txt or "unstamped" in txt:
                missing_attachment = True
                missing_data.append(f"{sid}: incomplete/missing attachment noted in {e['email_id']}")
                email_notes.append(f"Incomplete/missing attachment reported in {e['email_id']}.")
            elif ("submitted" in txt and ("please update the submittal log" in txt or "no chase needed" in txt or "uploaded final" in txt)):
                submitted_in_email = True
                email_notes.append(f"Vendor already submitted via {e['email_id']} ({e['date']}); submittal_log.csv stale.")
            m_slip = re.search(r"(\d+)[\s-]day\s+(?:delay|slip)", txt)
            if m_slip:
                email_slip_days = max(email_slip_days, int(m_slip.group(1)))
                email_notes.append(f"Vendor reported {m_slip.group(1)}-day slip in {e['email_id']}.")

        days_overdue = int(sub["days_overdue"])
        effective_delay = (0 if submitted_in_email else days_overdue) + email_slip_days
        projected_slip = max(0, effective_delay - total_float) if total_float >= 0 else effective_delay + abs(total_float)

        if submitted_in_email and not missing_attachment and email_slip_days == 0:
            risk_score = 15.0
            risk_level = "LOW"
            reason = (
                f"Marked OVERDUE ({days_overdue}d) in CSV, but already submitted in inbox email; "
                f"update submittal log instead of chasing. {' '.join(email_notes)}"
            )
        else:
            score = 0.0
            if is_critical:
                score += 42.0
            if total_float <= 0:
                score += 32.0
            elif total_float <= 5:
                score += 24.0
            elif total_float <= 12:
                score += 12.0
            score += min(22.0, days_overdue * 1.2)
            score += min(15.0, email_slip_days * 1.0)
            if missing_attachment:
                score += 8.0
            risk_score = round(min(100.0, max(5.0, score)), 1)

            if risk_score >= 75 or (is_critical and projected_slip > 0) or total_float < 0:
                risk_level = "CRITICAL"
            elif risk_score >= 55:
                risk_level = "HIGH"
            elif risk_score >= 35:
                risk_level = "MEDIUM"
            else:
                risk_level = "LOW"

            reason = (
                f"{days_overdue}d overdue vs {total_float}d total float on {aid} "
                f"({'CRITICAL PATH' if is_critical else 'non-critical'}; projected slip={projected_slip}d). "
                + " ".join(email_notes)
            ).strip()

        item = ScheduleRiskItem(
            entity_id=sid,
            item_name=sub["title"],
            vendor_id=sub["vendor_id"],
            vendor_name=sub["vendor_name"],
            linked_activity_ids=[aid] if aid else [],
            is_critical_path=is_critical,
            days_overdue=days_overdue,
            total_float_days=total_float,
            projected_slip_days=projected_slip,
            breaches_target_milestone=projected_slip > 0,
            target_milestone_date=milestone,
            risk_level=risk_level,
            risk_score=risk_score,
            reason=reason,
            citations=item_cits,
        )
        ranked.append(item)
        all_citations.extend(item_cits)

    ranked.sort(key=lambda r: r.risk_score, reverse=True)
    threats = [r.entity_id for r in ranked if r.risk_level in ("CRITICAL", "HIGH")]

    conf_score = 0.92 - (0.08 * len(missing_data))
    conf_score = round(max(0.45, min(0.95, conf_score)), 2)

    return ScheduleRiskReport(
        as_of_date=as_of_date,
        scope_description=f"Overdue submittals (> {overdue_gt_days} days late as of {as_of_date})",
        ranked_risks=ranked,
        critical_path_threats=threats,
        citations=all_citations,
        confidence=ConfidenceAssessment(
            score=conf_score,
            rationale=(
                f"Scored {len(ranked)} overdue submittals against CPM schedule and {len(emails)} inbox emails. "
                f"{len(threats)} items pose CRITICAL/HIGH schedule risk."
            ),
            missing_data=missing_data,
            requires_human_handoff=conf_score < 0.75,
        ),
    )


def compute_package_delivery_risk(
    package_id: str,
    target_date: str,
    data_dir: Optional[Path | str] = None,
) -> ScheduleRiskReport:
    """Assess schedule risk for every vendor bid in a procurement package using bids + schedule + inbox."""
    root = Path(data_dir) if data_dir else _data_dir()
    bids_data = read_bids_index(root, package_id=package_id)
    sched_data = read_schedule(root, package_id=package_id)
    inbox_data = read_inbox(root)

    target_dt = _parse_date(target_date) or _parse_date(bids_data.get("target_delivery_date"))
    if target_dt is None:
        raise ValueError(f"Invalid target_date: {target_date}")

    act_ids = [a["activity_id"] for a in sched_data["activities"]]
    is_crit = any(a.get("is_critical_path") for a in sched_data["activities"])
    min_float = min((int(a["total_float_days"]) for a in sched_data["activities"]), default=0)
    sched_cits = [SourceCitation.model_validate(c) for c in sched_data["citations"]]

    ranked: list[ScheduleRiskItem] = []
    all_citations: list[SourceCitation] = list(sched_cits)
    missing_data: list[str] = []

    for bid in bids_data.get("bids", []):
        bid_id = bid["bid_id"]
        vid = bid["vendor_id"]
        vname = bid["vendor_name"]
        doc_path = bid["document"]
        p1_text = bid["pages"][0]["text"] if bid.get("pages") else ""

        item_cits: list[SourceCitation] = list(sched_cits)
        item_cits.append(
            SourceCitation(
                source_type="bid",
                document=doc_path,
                locator="page=1",
                excerpt=p1_text.replace("\n", " ")[:260],
                verified=True,
            )
        )

        # Extract quoted delivery date from Bid Page 1
        quoted_dt: Optional[date] = None
        for line in p1_text.splitlines():
            if "delivery date" in line.lower():
                quoted_dt = _parse_date(line)
                break

        # Check inbox emails chronologically for newer delivery date overrides for this bid/vendor
        projected_dt = quoted_dt
        override_note = ""
        rel_emails = [
            e
            for e in inbox_data["emails"]
            if bid_id in [str(x).upper() for x in e.get("related_entities", [])]
            or (
                (e.get("vendor_id") or "").upper() == vid.upper()
                and (package_id.upper() in [str(x).upper() for x in e.get("related_entities", [])] or bid_id in e.get("body", "").upper())
            )
        ]
        for e in rel_emails:
            body = e.get("body", "")
            # Look for revised delivery dates in correspondence
            m_now = re.search(r"(?:delivery[^.\n]*?is now|deliver by)\s+(\d{4}-\d{2}-\d{2})", body, re.IGNORECASE)
            if m_now:
                new_dt = _parse_date(m_now.group(1))
                if new_dt:
                    item_cits.append(
                        SourceCitation(
                            source_type="email",
                            document=f"emails/inbox/{e['email_id']}.json",
                            locator=f"email_id={e['email_id']}",
                            excerpt=f"[{e['date']}] {e['subject']}: {body[:200]}",
                            verified=True,
                        )
                    )
                    if "expedite" in body.lower() and "optional" in e.get("subject", "").lower():
                        override_note += (
                            f" Optional expedite noted in {e['email_id']} ({new_dt.isoformat()}) pending human approval."
                        )
                    else:
                        projected_dt = new_dt
                        override_note = (
                            f"Inbox notice {e['email_id']} ({e['date']}) supersedes bid form date "
                            f"({quoted_dt.isoformat() if quoted_dt else 'N/A'}) -> revised delivery {new_dt.isoformat()}."
                        )
            elif "tbd" in body.lower() or "still tbd" in body.lower():
                item_cits.append(
                    SourceCitation(
                        source_type="email",
                        document=f"emails/inbox/{e['email_id']}.json",
                        locator=f"email_id={e['email_id']}",
                        excerpt=f"[{e['date']}] {e['subject']}: {body[:200]}",
                        verified=True,
                    )
                )

        if projected_dt is None:
            missing_data.append(f"{bid_id} ({vname}): delivery date is missing / TBD")
            item = ScheduleRiskItem(
                entity_id=bid_id,
                item_name=f"{package_id} Bid — {vname}",
                vendor_id=vid,
                vendor_name=vname,
                linked_activity_ids=act_ids,
                is_critical_path=is_crit,
                days_overdue=0,
                total_float_days=min_float,
                projected_slip_days=0,
                breaches_target_milestone=True,
                target_milestone_date=target_dt.isoformat(),
                projected_delivery_date=None,
                risk_level="HIGH",
                risk_score=78.0,
                reason=f"No firm delivery date provided (TBD); cannot verify {target_dt.isoformat()} milestone.",
                citations=item_cits,
            )
        else:
            slip = (projected_dt - target_dt).days
            breaches = slip > 0
            if breaches:
                risk_level = "CRITICAL"
                risk_score = round(min(99.0, 80.0 + min(19.0, slip * 0.4)), 1)
                reason = (
                    f"CRITICAL SCHEDULE BREACH: Projected delivery {projected_dt.isoformat()} slips "
                    f"{slip} days past hard critical-path milestone {target_dt.isoformat()} (float={min_float}d). {override_note}"
                ).strip()
            else:
                buffer_days = abs(slip)
                risk_level = "LOW" if buffer_days >= 14 else "MEDIUM"
                risk_score = 18.0 if buffer_days >= 14 else 42.0
                reason = (
                    f"Meets {target_dt.isoformat()} milestone with {buffer_days} days buffer "
                    f"(delivery {projected_dt.isoformat()}). {override_note}"
                ).strip()

            item = ScheduleRiskItem(
                entity_id=bid_id,
                item_name=f"{package_id} Bid — {vname}",
                vendor_id=vid,
                vendor_name=vname,
                linked_activity_ids=act_ids,
                is_critical_path=is_crit,
                days_overdue=0,
                total_float_days=min_float,
                projected_slip_days=max(0, slip),
                breaches_target_milestone=breaches,
                target_milestone_date=target_dt.isoformat(),
                projected_delivery_date=projected_dt.isoformat(),
                risk_level=risk_level,
                risk_score=risk_score,
                reason=reason,
                citations=item_cits,
            )

        ranked.append(item)
        all_citations.extend(item_cits)

    ranked.sort(key=lambda r: r.risk_score, reverse=True)
    threats = [r.entity_id for r in ranked if r.risk_level in ("CRITICAL", "HIGH")]
    conf_score = round(max(0.55, 0.93 - 0.12 * len(missing_data)), 2)

    return ScheduleRiskReport(
        as_of_date=sched_data.get("baseline_date") or target_dt.isoformat(),
        scope_description=f"Delivery schedule risk for {package_id} against target {target_dt.isoformat()}",
        ranked_risks=ranked,
        critical_path_threats=threats,
        citations=all_citations,
        confidence=ConfidenceAssessment(
            score=conf_score,
            rationale=(
                f"Evaluated {len(ranked)} vendor bids for {package_id} against critical milestone {target_dt.isoformat()} "
                f"and latest inbox correspondence."
            ),
            missing_data=missing_data,
            requires_human_handoff=conf_score < 0.75,
        ),
    )


def score_submittal_schedule_risk(as_of_date: str, overdue_gt_days: int = 7) -> str:
    """Rank overdue submittals by true CPM schedule impact with citations and confidence."""
    return compute_submittal_schedule_risk(as_of_date, overdue_gt_days).model_dump_json()


def score_package_delivery_risk(package_id: str, target_date: str) -> str:
    """Evaluate delivery/milestone schedule risk for all bids in a procurement package."""
    return compute_package_delivery_risk(package_id, target_date).model_dump_json()
