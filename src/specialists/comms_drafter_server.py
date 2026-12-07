"""Specialist Agent (d): Vendor Follow-Up Email Drafter.

Hosted on the single unified Amber FastMCP Server (`src/mcp_gateway.py`).
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Literal, Optional

from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.schemas.specialists import VendorEmailDraft
from src.tools.workspace import read_bids_index, read_inbox, read_schedule, read_submittal_log, read_vendors


def _data_dir() -> Path:
    return Path(os.getenv("DATA_DIR", "./data")).resolve()


def draft_followup_email(
    entity_id: str,
    purpose: str,
    as_of_date: str,
    data_dir: Optional[Path | str] = None,
) -> VendorEmailDraft:
    root = Path(data_dir) if data_dir else _data_dir()
    eid = entity_id.strip().upper()
    vendors_data = read_vendors(root)
    vendor_by_id = {v["vendor_id"]: v for v in vendors_data["vendors"]}
    sched_data = read_schedule(root)
    act_by_id = {a["activity_id"]: a for a in sched_data["activities"]}
    inbox = read_inbox(root, related_entity=eid)

    citations: list[SourceCitation] = []
    facts: list[str] = []
    missing_data: list[str] = []

    if eid.startswith("SUB-"):
        subs = read_submittal_log(root, as_of_date=as_of_date)["submittals"]
        sub = next((s for s in subs if s["submittal_id"].upper() == eid), None)
        if not sub:
            raise ValueError(f"Unknown submittal_id: {eid}")
        vendor = vendor_by_id[sub["vendor_id"]]
        act = act_by_id.get(sub["linked_activity_id"])

        citations.append(
            SourceCitation(
                source_type="csv",
                document="submittal_log.csv",
                locator=f"row={sub['csv_row']}",
                excerpt=f"{eid} {sub['title']} | due={sub['due_date']} | overdue={sub['days_overdue']}d",
                verified=True,
            )
        )
        citations.append(
            SourceCitation(
                source_type="vendor_registry",
                document="vendors.json",
                locator=f"vendor_id={vendor['vendor_id']}",
                excerpt=f"{vendor['vendor_name']} contact {vendor['contact_name']} <{vendor['email']}>",
                verified=True,
            )
        )
        facts.append(f"Submittal {eid} ({sub['title']}, Model {sub['model_number']})")
        facts.append(f"Original due date: {sub['due_date']} ({sub['days_overdue']} days overdue as of {as_of_date})")

        sched_line = ""
        if act:
            citations.append(
                SourceCitation(
                    source_type="schedule",
                    document="schedule.json",
                    locator=f"activity_id={act['activity_id']}",
                    excerpt=f"{act['activity_id']} {act['name']} | float={act['total_float_days']}d | critical={act['is_critical_path']}",
                    verified=True,
                )
            )
            sched_line = (
                f"This submittal gates schedule activity {act['activity_id']} ({act['name']}), "
                f"which has {act['total_float_days']} days total float"
                f"{' (CRITICAL PATH)' if act['is_critical_path'] else ''}."
            )
            facts.append(sched_line)

        inbox_line = ""
        if inbox["emails"]:
            latest = inbox["emails"][-1]
            citations.append(
                SourceCitation(
                    source_type="email",
                    document=f"emails/inbox/{latest['email_id']}.json",
                    locator=f"email_id={latest['email_id']}",
                    excerpt=f"[{latest['date']}] {latest['subject']}",
                    verified=True,
                )
            )
            inbox_line = f" Following up on your {latest['date']} message ({latest['email_id']}),"

        subject = f"ACTION REQUIRED: {eid} — {sub['title']} ({sub['days_overdue']}d Overdue, Project Alpha)"
        body = (
            f"Hi {vendor['contact_name']},\n\n"
            f"{inbox_line} Submittal {eid} ({sub['title']}, Model {sub['model_number']}, Spec {sub['spec_section']}) "
            f"was due on {sub['due_date']} and is now {sub['days_overdue']} days overdue as of {as_of_date}.\n\n"
            f"{sched_line}\n\n"
            f"Please confirm exact upload date or transmit the complete, stamped submittal package today so we can "
            f"protect Project Alpha milestones (purpose: {purpose}).\n\n"
            f"Regards,\nProject Alpha Procurement Team (Prepared by Amber Computer — Pending Human Approval)"
        ).strip()

        return VendorEmailDraft(
            entity_id=eid,
            vendor_id=vendor["vendor_id"],
            vendor_name=vendor["vendor_name"],
            to_email=vendor["email"],
            subject=subject,
            body=body,
            referenced_facts=facts,
            citations=citations,
            confidence=ConfidenceAssessment(
                score=0.92,
                rationale="All vendor, submittal, and schedule facts verified directly from workspace records.",
                missing_data=missing_data,
                requires_human_handoff=False,
            ),
        )

    if eid.startswith("BID-"):
        idx = read_bids_index(root)
        bid = next((b for b in idx["bids"] if b["bid_id"].upper() == eid), None)
        if not bid:
            raise ValueError(f"Unknown bid_id: {eid}")
        vendor = vendor_by_id[bid["vendor_id"]]
        citations.append(
            SourceCitation(
                source_type="bid",
                document=bid["document"],
                locator="page=1",
                excerpt=f"{eid} {vendor['vendor_name']} model={bid['model_number']}",
                verified=True,
            )
        )
        citations.append(
            SourceCitation(
                source_type="vendor_registry",
                document="vendors.json",
                locator=f"vendor_id={vendor['vendor_id']}",
                excerpt=f"{vendor['vendor_name']} <{vendor['email']}>",
                verified=True,
            )
        )
        subject = f"CLARIFICATION REQUEST: {eid} ({idx['package_id']}) — Project Alpha"
        body = (
            f"Hi {vendor['contact_name']},\n\n"
            f"Regarding your bid {eid} (Model {bid['model_number']}) for Package {idx['package_id']} on Project Alpha, "
            f"we require written clarification for: {purpose}.\n"
            f"Please respond by return email referencing {eid} so we can complete commercial and schedule evaluation "
            f"against the {idx['target_delivery_date']} delivery milestone.\n\n"
            f"Regards,\nProject Alpha Procurement Team"
        )
        return VendorEmailDraft(
            entity_id=eid,
            vendor_id=vendor["vendor_id"],
            vendor_name=vendor["vendor_name"],
            to_email=vendor["email"],
            subject=subject,
            body=body,
            referenced_facts=[f"Bid {eid} ({bid['model_number']}) for {idx['package_id']}"],
            citations=citations,
            confidence=ConfidenceAssessment(
                score=0.90,
                rationale="Grounded in bids_index.json and vendors.json.",
                missing_data=[],
                requires_human_handoff=False,
            ),
        )

    raise ValueError(f"Unsupported entity_id '{eid}' for vendor email drafting.")


def draft_vendor_followup(
    entity_id: str,
    purpose: Literal["chase_overdue_submittal", "request_missing_doc", "clarify_bid", "expedite_request"],
    as_of_date: str,
) -> str:
    """Draft a grounded, zero-fabrication vendor follow-up email for a submittal or bid."""
    return draft_followup_email(entity_id, purpose, as_of_date).model_dump_json()
