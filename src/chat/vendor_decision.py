"""Autonomous Vendor Comparison, Cost/Delay Decision & Human-Gated Outreach Engine.

Analyzes delayed Project Alpha products alongside:
  1) Uploaded vendor lists / quote documents in DocumentMemory (`vendor_contacts_memory`)
  2) Baseline Project Alpha bids (`level_bids_for_package` + `vendors.json`)

Ranks candidates deterministically by lowest cost (INR excl. GST) and schedule recovery
(shortest lead time / earliest delivery), explains the trade-off cleanly in structured
bulletin format, and generates persistent PENDING `VendorEmailDraftApproval` draft(s)
so nothing is ever sent to a vendor without explicit human approval.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Optional

from src.schemas.chat import (
    BidComparisonNumberCite,
    BidComparisonRow,
    BidExclusionDetail,
    BidLevelingComparisonPayload,
    VendorEmailDraftApproval,
)
from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.schemas.governance import ApprovalRequest
from src.schemas.specialists import BidLevelingReport, LeveledBid
from src.specialists.bid_leveling_server import level_bids_for_package, level_uploaded_bids
from src.storage.db import StateStore
from src.utils.formatting import format_indian_date, format_inr


def _add_days(iso: str, days: int) -> str:
    return (date.fromisoformat(iso[:10]) + timedelta(days=days)).isoformat()


def _stable_id(prefix: str, key: str) -> str:
    return f"{prefix}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:8].upper()}"


@dataclass
class CandidateOffer:
    vendor_id: str
    vendor_name: str
    contact_person: Optional[str]
    email: Optional[str]
    phone: Optional[str]
    offered_product: str
    quoted_price_inr: Optional[int]
    lead_time_days: Optional[int]
    expected_delivery: str
    source_label: str
    notes: str
    is_from_upload: bool
    citation: SourceCitation


def _select_target_delay_summary(
    exec_data: Any,
    target_entity: Optional[str],
) -> tuple[str, str, int, str]:
    """Identify the delayed product context triggering the vendor decision."""
    delays = list(exec_data.delay_analysis.known_causes) + list(exec_data.delay_analysis.suspected_causes)
    delays.sort(key=lambda d: -int(d.days_late))

    chosen = None
    if target_entity:
        te = target_entity.lower()
        for d in delays:
            if te in (d.material_id or "").lower() or te in (d.material_or_equipment or "").lower():
                chosen = d
                break

    if chosen is None and delays:
        chosen = delays[0]

    if chosen:
        mat_id = chosen.material_id or "MAT-013"
        mat_name = chosen.material_or_equipment or "480V Main Switchgear Lineup"
        days_late = int(chosen.days_late)
        summary = f"{mat_name} ({mat_id}) is currently {days_late} days delayed ({chosen.root_cause_category})."
        return mat_id, mat_name, days_late, summary

    return (
        "MAT-013",
        "480V Main Switchgear Lineup",
        0,
        "Evaluating alternate vendors to reduce cost and avoid procurement delays.",
    )


def _gather_uploaded_candidates(
    store: StateStore,
    session_id: str,
    target_entity: Optional[str],
    as_of_date: str,
    doc_filter_id: Optional[str] = None,
) -> list[CandidateOffer]:
    mem_rows = store.list_vendor_contacts_memory(session_id)
    if doc_filter_id:
        filtered = [r for r in mem_rows if r.get("source_doc_id") == doc_filter_id]
        if filtered:
            mem_rows = filtered

    if target_entity and len(mem_rows) > 1:
        te = target_entity.lower()
        narrowed = [
            r
            for r in mem_rows
            if te in (r.get("offered_product") or "").lower()
            or te in (r.get("role_or_trade") or "").lower()
            or te in (r.get("notes") or "").lower()
            or te in (r.get("vendor_name") or "").lower()
        ]
        if narrowed:
            mem_rows = narrowed

    candidates: list[CandidateOffer] = []
    for r in mem_rows:
        lead_days = int(r["lead_time_days"]) if r.get("lead_time_days") is not None else None
        exp_del = format_indian_date(_add_days(as_of_date, lead_days)) if lead_days is not None else "Data not available"
        price_val = int(r["quoted_price_inr"]) if r.get("quoted_price_inr") is not None else None
        src_doc = str(r.get("source_doc_name") or "Uploaded vendor document")
        doc_id = str(r.get("source_doc_id") or src_doc)
        candidates.append(
            CandidateOffer(
                vendor_id=str(r.get("vendor_id") or r["contact_id"]),
                vendor_name=str(r["vendor_name"]),
                contact_person=r.get("contact_person"),
                email=r.get("email"),
                phone=r.get("phone"),
                offered_product=str(r.get("offered_product") or r.get("role_or_trade") or "Equipment / Material"),
                quoted_price_inr=price_val,
                lead_time_days=lead_days,
                expected_delivery=exp_del,
                source_label=f"Uploaded: {src_doc}",
                notes=str(r.get("notes") or ""),
                is_from_upload=True,
                citation=SourceCitation(
                    source_type="pdf",
                    document=f"uploads/{doc_id}",
                    locator=f"vendor={r['vendor_name']}",
                    excerpt=(
                        f"{r['vendor_name']}"
                        + (f" · Price: {format_inr(price_val)}" if price_val else "")
                        + (f" · Lead: {lead_days} days" if lead_days is not None else "")
                    ),
                    verified=True,
                ),
            )
        )
    return candidates


def _build_bid_comparison_payload(report: BidLevelingReport) -> BidLevelingComparisonPayload:
    """Convert a BidLevelingReport into a UI-ready ranked matrix with per-number citations."""

    def _sort_key(b: LeveledBid) -> tuple[int, int, int, int]:
        eligible = not b.spec_flags and not b.missing_fields and b.leveled_price_inr is not None
        compliant_only = not b.spec_flags and not b.missing_fields
        tier = 0 if (eligible and b.within_budget) else (1 if compliant_only else (2 if not b.missing_fields else 3))
        return (
            tier,
            b.leveled_price_inr if b.leveled_price_inr is not None else 10**15,
            len(b.spec_flags) + len(b.missing_fields),
            b.bid_id,  # type: ignore[return-value]
        )

    sorted_bids = sorted(
        report.leveled_bids,
        key=lambda b: (
            0
            if (not b.spec_flags and not b.missing_fields and b.leveled_price_inr is not None and b.within_budget)
            else (
                1
                if (not b.spec_flags and not b.missing_fields and b.leveled_price_inr is not None)
                else (2 if not b.missing_fields else 3)
            ),
            b.leveled_price_inr if b.leveled_price_inr is not None else 10**15,
            b.bid_id,
        ),
    )

    rows: list[BidComparisonRow] = []
    for idx, b in enumerate(sorted_bids, start=1):
        budget_delta = (b.leveled_price_inr - report.budget_limit_inr) if b.leveled_price_inr is not None else None
        if report.recommended_vendor_id and b.vendor_id == report.recommended_vendor_id and not b.spec_flags and not b.missing_fields:
            status_lbl = "Recommended · Compliant & Within Budget"
        elif b.spec_flags:
            status_lbl = "Spec Deviation (Disqualified)"
        elif b.missing_fields:
            status_lbl = "Incomplete · Needs Human Review"
        elif b.within_budget is False and budget_delta is not None:
            status_lbl = f"Compliant · Over Budget ({format_inr(budget_delta, signed=True)})"
        else:
            status_lbl = "Compliant"

        rows.append(
            BidComparisonRow(
                rank=idx,
                bid_id=b.bid_id,
                vendor_id=b.vendor_id,
                vendor_name=b.vendor_name,
                model_number=b.model_number,
                status_label=status_lbl,
                base_price_inr=b.base_price_inr,
                exclusions_add_inr=b.total_exclusions_inr,
                leveled_price_inr=b.leveled_price_inr,
                budget_delta_inr=budget_delta,
                within_budget=b.within_budget,
                quoted_delivery_date=b.quoted_delivery_date,
                meets_target_date=b.meets_target_date,
                scope_completeness_pct=b.scope_completeness_pct,
                exclusions=[
                    BidExclusionDetail(
                        item=ex.item,
                        estimated_add_cost_inr=ex.estimated_add_cost_inr,
                        impact_note=ex.impact_note,
                        citation=ex.citation,
                        allowance_citation=ex.allowance_citation,
                    )
                    for ex in b.hidden_exclusions
                ],
                spec_flags=list(b.spec_flags),
                missing_fields=list(b.missing_fields),
                cited_numbers=[
                    BidComparisonNumberCite(
                        metric=cn.metric,
                        label=cn.label,
                        value_display=cn.value_display,
                        numeric_value=cn.numeric_value,
                        formula=cn.formula,
                        citations=list(cn.citations),
                    )
                    for cn in b.cited_numbers
                ],
                citations=list(b.citations),
            )
        )

    return BidLevelingComparisonPayload(
        package_id=report.package_id,
        bid_count=len(rows),
        currency="INR",
        budget_limit_inr=report.budget_limit_inr,
        target_date=report.target_date,
        recommended_vendor_id=report.recommended_vendor_id,
        recommended_vendor_name=report.recommended_vendor_name,
        rationale=report.recommendation_rationale,
        common_scope_items=list(report.common_scope_items),
        bids=rows,
        cited_numbers=[
            BidComparisonNumberCite(
                metric=cn.metric,
                label=cn.label,
                value_display=cn.value_display,
                numeric_value=cn.numeric_value,
                formula=cn.formula,
                citations=list(cn.citations),
            )
            for cn in report.cited_numbers
        ],
    )


def _gather_baseline_bid_candidates(
    data_dir: Path,
    vendors_by_id: dict[str, dict[str, Any]],
    as_of_date: str,
) -> tuple[list[CandidateOffer], Optional[BidLevelingReport]]:
    try:
        report = level_bids_for_package("PKG-SWG-480V", data_dir=data_dir)
    except Exception:
        return [], None

    candidates: list[CandidateOffer] = []
    as_dt = date.fromisoformat(as_of_date[:10])
    for b in report.leveled_bids:
        vrec = vendors_by_id.get(b.vendor_id, {})
        lead_days: Optional[int] = None
        exp_display = "Data not available"
        if b.quoted_delivery_date:
            try:
                q_dt = date.fromisoformat(b.quoted_delivery_date[:10])
                lead_days = max(1, (q_dt - as_dt).days)
                exp_display = format_indian_date(b.quoted_delivery_date)
            except ValueError:
                exp_display = b.quoted_delivery_date

        excl_note = (
            f"Includes {len(b.hidden_exclusions)} leveling add(s) (+{format_inr(b.total_exclusions_inr)}) above base {format_inr(b.base_price_inr)}"
            if b.hidden_exclusions and b.base_price_inr
            else "All mandatory scope included in base bid"
        )
        cit = b.citations[0] if b.citations else SourceCitation(
            source_type="pdf",
            document="bids/bids_index.json",
            locator=f"bid={b.bid_id}",
            excerpt=f"{b.vendor_name} ({b.bid_id})",
            verified=True,
        )
        candidates.append(
            CandidateOffer(
                vendor_id=b.vendor_id,
                vendor_name=b.vendor_name,
                contact_person=vrec.get("contact_name"),
                email=vrec.get("email") or None,
                phone=vrec.get("phone"),
                offered_product="480V Main Switchgear Lineup (PKG-SWG-480V)",
                quoted_price_inr=b.leveled_price_inr or b.base_price_inr,
                lead_time_days=lead_days,
                expected_delivery=exp_display,
                source_label=f"Bid {b.bid_id}",
                notes=excl_note,
                is_from_upload=False,
                citation=cit,
            )
        )
    return candidates, report


def _rank_candidates(candidates: list[CandidateOffer]) -> list[CandidateOffer]:
    """Rank strictly by: (1) has price, (2) lowest cost INR, (3) shortest lead time, (4) has email."""
    return sorted(
        candidates,
        key=lambda c: (
            c.quoted_price_inr is None,
            c.quoted_price_inr if c.quoted_price_inr is not None else 10**15,
            c.lead_time_days if c.lead_time_days is not None else 10**6,
            not bool(c.email),
            c.vendor_name.lower(),
        ),
    )


def _create_approval_draft_for_candidate(
    *,
    store: StateStore,
    session_id: str,
    candidate: CandidateOffer,
    mat_id: str,
    mat_name: str,
    days_late: int,
    savings_vs_max_inr: int,
    as_of_date: str,
    rank_label: str,
) -> VendorEmailDraftApproval:
    deadline = _add_days(as_of_date, 2)
    idem_key = f"vendor_decision_contact|{mat_id}|{candidate.vendor_id}|{as_of_date}"
    approval_id = _stable_id("APR", idem_key)
    existing = store.get_approval(approval_id)

    price_str = format_inr(candidate.quoted_price_inr) if candidate.quoted_price_inr else "your quoted rate"
    savings_note = (
        f" (saving {format_inr(savings_vs_max_inr)} compared to higher quotes)"
        if savings_vs_max_inr > 0
        else ""
    )
    delay_phrase = (
        f"due to a {days_late}-day delivery delay on our current schedule for {mat_name} ({mat_id})"
        if days_late > 0
        else f"for {candidate.offered_product}"
    )

    subject = (
        f"Project Alpha — Priority Quote Confirmation & Expedite Request: "
        f"{candidate.offered_product} ({candidate.vendor_name})"
    )
    greeting = f"Dear {candidate.contact_person}," if candidate.contact_person else f"Dear {candidate.vendor_name} Team,"
    lead_line = (
        f"- Quoted Lead Time / Delivery: {candidate.lead_time_days} days ({candidate.expected_delivery})\n"
        if candidate.lead_time_days is not None
        else ""
    )
    body = (
        f"{greeting}\n\n"
        f"Following our commercial & schedule review on {format_indian_date(as_of_date)} {delay_phrase}, "
        f"{candidate.vendor_name} ranked #{1 if 'Lowest' in rank_label else 2} in our evaluation{savings_note}.\n\n"
        f"Recorded Quote Summary ({candidate.source_label}):\n"
        f"- Equipment / Scope: {candidate.offered_product}\n"
        f"- Evaluated Price: {price_str} (excl. GST)\n"
        f"{lead_line}\n"
        f"To proceed with Purchase Order clearance, please reply by {format_indian_date(deadline)} confirming:\n"
        f"1. Binding validity of {price_str} (excl. GST) with all mandatory spec compliance included.\n"
        f"2. Your earliest binding factory slot and site delivery window.\n\n"
        f"Regards,\n"
        f"Project Alpha Procurement Team"
    )
    why = (
        f"{rank_label}: selected {candidate.vendor_name} at {price_str}"
        + (f", saving {format_inr(savings_vs_max_inr)}" if savings_vs_max_inr > 0 else "")
        + f" to mitigate {mat_id} delay."
    )

    missing_contact = not bool(candidate.email)
    status = "NEEDS_HUMAN_REVIEW" if missing_contact else (existing.status if existing else "PENDING")
    human_prompt = (
        f"No email address is listed for {candidate.vendor_name}. Please supply a verified email before contacting."
        if missing_contact
        else f"Review and click Send to contact {candidate.vendor_name} ({candidate.email}) regarding {price_str}."
    )

    draft = VendorEmailDraftApproval(
        approval_id=approval_id,
        material_id=mat_id,
        material_name=candidate.offered_product or mat_name,
        quantity_display="See quote / BOM",
        po_number="Alternate RFQ / Award Inquiry",
        vendor_id=candidate.vendor_id,
        vendor_name=candidate.vendor_name,
        to_email=candidate.email,
        subject=subject,
        body=body,
        why=why,
        response_deadline=deadline,
        idempotency_key=idem_key,
        confidence=0.92 if candidate.quoted_price_inr and candidate.email else 0.72,
        irreversible=True,
        needs_human_review=missing_contact,
        missing_contact=missing_contact,
        human_review_prompt=human_prompt,
        status=status if status in ("PENDING", "APPROVED", "REJECTED", "NEEDS_HUMAN_REVIEW") else "PENDING",
    )

    if not missing_contact and existing is None:
        store.create_approval(
            ApprovalRequest(
                approval_id=approval_id,
                job_id=session_id,
                step_id=mat_id,
                reason="irreversible_action",
                summary=f"Contact {candidate.vendor_name} ({candidate.email}) — {rank_label}",
                proposed_action={
                    "action_type": "send_email",
                    "material_id": mat_id,
                    "material_name": candidate.offered_product or mat_name,
                    "vendor_id": candidate.vendor_id,
                    "vendor_name": candidate.vendor_name,
                    "to_email": candidate.email,
                    "po_number": "Alternate RFQ / Award Inquiry",
                    "rationale": why,
                    "draft": draft.model_dump(),
                },
                idempotency_key=idem_key,
                confidence=draft.confidence,
                citations=[candidate.citation],
            )
        )
    return draft


def build_vendor_decision(
    *,
    data_dir: Path,
    store: StateStore,
    session_id: str,
    query: str,
    target_entity: Optional[str],
    exec_data: Any,
    vendors_by_id: dict[str, dict[str, Any]],
    as_of_date: str,
    doc_filter_id: Optional[str] = None,
) -> dict[str, Any]:
    """Compare vendor quotes (uploaded + baseline), pick lowest-cost/fastest option, and prepare approval drafts."""
    mat_id, mat_name, days_late, delay_ctx = _select_target_delay_summary(exec_data, target_entity)

    uploaded = _gather_uploaded_candidates(
        store, session_id, target_entity=target_entity, as_of_date=as_of_date, doc_filter_id=doc_filter_id
    )
    priced_uploaded = [c for c in uploaded if c.quoted_price_inr is not None]

    # Prefer uploaded document quotes whenever the user provided priced vendor options (unless explicitly asking about package bids);
    # otherwise include baseline Project Alpha leveled bid comparison across all package bids.
    source_scope = "uploaded vendor list"
    candidates: list[CandidateOffer]
    baseline_report: Optional[BidLevelingReport] = None
    baseline_rationale: Optional[str] = None
    bid_comparison: Optional[BidLevelingComparisonPayload] = None

    wants_package_bids = bool(
        not doc_filter_id
        and (
            not priced_uploaded
            or ("bid" in query.lower() and ("8" in query or "pkg-swg" in query.lower() or "exclusion" in query.lower() or "scope" in query.lower()))
        )
    )
    if priced_uploaded and not wants_package_bids:
        candidates = uploaded
        raw_mem = store.list_vendor_contacts_memory(session_id)
        if doc_filter_id:
            filtered_mem = [m for m in raw_mem if m.get("source_doc_id") == doc_filter_id]
            if filtered_mem:
                raw_mem = filtered_mem
        if len(raw_mem) >= 2:
            docs_by_id = {d["doc_id"]: d for d in store.list_uploaded_documents(session_id, include_text=True)}
            upl_report = level_uploaded_bids(
                docs_by_id=docs_by_id,
                uploaded_rows=raw_mem,
                as_of_date=as_of_date,
            )
            if upl_report.leveled_bids:
                bid_comparison = _build_bid_comparison_payload(upl_report)
                baseline_rationale = upl_report.recommendation_rationale
                by_vendor_id = {b.vendor_id: b for b in upl_report.leveled_bids}
                for cand in candidates:
                    matched_bid = by_vendor_id.get(cand.vendor_id)
                    if matched_bid and matched_bid.leveled_price_inr is not None:
                        cand.quoted_price_inr = matched_bid.leveled_price_inr
                        if matched_bid.hidden_exclusions:
                            cand.notes = (
                                f"Leveled +{format_inr(matched_bid.total_exclusions_inr)} across "
                                f"{len(matched_bid.hidden_exclusions)} exclusion(s). " + cand.notes
                            ).strip()
    else:
        baseline, baseline_report = _gather_baseline_bid_candidates(data_dir, vendors_by_id, as_of_date)
        candidates = uploaded + baseline if uploaded else baseline
        source_scope = "uploaded records & Project Alpha bids" if uploaded else "Project Alpha leveled bids"
        if baseline_report is not None:
            baseline_rationale = baseline_report.recommendation_rationale
            bid_comparison = _build_bid_comparison_payload(baseline_report)

    if not candidates:
        return {
            "has_decision": False,
            "answer_text": (
                "No vendor pricing comparison was found yet. Upload a vendor quote PDF, Word doc, or CSV with "
                "vendor prices, lead times, and email IDs, and I will rank the lowest-cost options and draft an approval email."
            ),
            "details_text": None,
            "vendors_table": [],
            "email_drafts": [],
            "citations": [],
            "confidence": ConfidenceAssessment(
                score=0.70,
                rationale="No candidate vendor quotes available to compare yet.",
                missing_data=["Upload a vendor quote sheet or specify a package to compare."],
                requires_human_handoff=True,
            ),
        }

    if bid_comparison and bid_comparison.bids:
        # Align ranked CandidateOffers with compliant/leveled bid matrix so winner is commercially eligible
        by_bid_vendor = {c.vendor_id: c for c in candidates if not c.is_from_upload}
        matrix_ranked: list[CandidateOffer] = []
        for row in bid_comparison.bids:
            c = by_bid_vendor.get(row.vendor_id)
            if c is not None:
                matrix_ranked.append(c)
        uploaded_extra = _rank_candidates([c for c in candidates if c.is_from_upload])
        ranked = uploaded_extra + matrix_ranked if uploaded_extra else matrix_ranked
    else:
        ranked = _rank_candidates(candidates)

    priced = [c for c in ranked if c.quoted_price_inr is not None]
    highest_price = max((c.quoted_price_inr or 0) for c in priced) if priced else 0
    best_cost = ranked[0]
    if bid_comparison and bid_comparison.recommended_vendor_id:
        win_cand = next((c for c in ranked if c.vendor_id == bid_comparison.recommended_vendor_id), None)
        if win_cand:
            best_cost = win_cand
    elif priced:
        best_cost = priced[0]
    savings_inr = max(0, highest_price - (best_cost.quoted_price_inr or 0)) if best_cost.quoted_price_inr else 0

    with_lead = [c for c in ranked if c.lead_time_days is not None]
    fastest = min(with_lead, key=lambda c: c.lead_time_days or 10**6) if with_lead else None

    # Build structured numbered executive bulletin
    best_price_str = format_inr(best_cost.quoted_price_inr) if best_cost.quoted_price_inr else "Data not available"
    if bid_comparison and bid_comparison.bids:
        lead_summary = (
            f"Leveled **{bid_comparison.bid_count} bids** for **{bid_comparison.package_id}** against Spec 26 24 13 "
            f"(Budget Cap: **{format_inr(bid_comparison.budget_limit_inr)}** excl. GST · Target: **{format_indian_date(bid_comparison.target_date)}**). "
            f"**{best_cost.vendor_name}** ranks #1 commercially at **{best_price_str}**"
            + (f", saving **{format_inr(savings_inr)}** vs highest leveled bid" if savings_inr > 0 else "")
            + "."
        )
    else:
        lead_summary = (
            f"Based on {source_scope}, **{best_cost.vendor_name}** provides the lowest price at **{best_price_str}** (excl. GST)"
            + (f", saving **{format_inr(savings_inr)}** compared to the highest quote" if savings_inr > 0 else "")
            + (f" while {delay_ctx}" if days_late > 0 else ".")
        )
    if fastest and fastest.vendor_name != best_cost.vendor_name and fastest.lead_time_days is not None:
        lead_summary += (
            f" Note: **{fastest.vendor_name}** offers the fastest delivery (**{fastest.lead_time_days} days**, {fastest.expected_delivery})."
        )

    bullet_lines: list[str] = ["Vendor Comparison & Decision:"]
    vendors_table: list[dict[str, Any]] = []
    if bid_comparison and bid_comparison.bids:
        for row in bid_comparison.bids:
            cand = next((c for c in ranked if c.vendor_id == row.vendor_id), None)
            base_s = format_inr(row.base_price_inr) if row.base_price_inr is not None else "Price N/A"
            lev_s = format_inr(row.leveled_price_inr) if row.leveled_price_inr is not None else "Unleveled"
            add_s = f"+{format_inr(row.exclusions_add_inr)} ({len(row.exclusions)} excl.)" if row.exclusions_add_inr > 0 else (f"{len(row.exclusions)} unpriced excl." if row.exclusions else "0 exclusions")
            del_s = format_indian_date(row.quoted_delivery_date) if row.quoted_delivery_date else "TBD / missing"
            doc_ref = Path(row.citations[0].document).name if row.citations else row.bid_id
            page_ref = row.citations[0].locator if row.citations else "page=1"
            bullet_lines.append(
                f"{row.rank}. **{row.bid_id} · {row.vendor_name} ({row.vendor_id})**: Base {base_s} · {add_s} → **Leveled {lev_s}** · Delivery: {del_s} · _{row.status_label}_ (`{doc_ref}` {page_ref})"
            )
            vendors_table.append(
                {
                    "vendor_id": row.vendor_id,
                    "vendor_name": f"{row.vendor_name} ({row.bid_id})",
                    "contact_person": (cand.contact_person if cand else None) or "Data not available",
                    "email": (cand.email if cand else None) or "Data not available",
                    "phone": (cand.phone if cand else None) or "Data not available",
                    "total_po_value_inr": row.leveled_price_inr or row.base_price_inr or 0,
                    "on_time_display": f"Base {base_s} + {format_inr(row.exclusions_add_inr)} → {lev_s}",
                    "prior_history_note": f"{row.status_label} · Delivery: {del_s}",
                }
            )
    else:
        for idx, c in enumerate(ranked, start=1):
            tag_parts: list[str] = []
            if c is best_cost and c.quoted_price_inr is not None:
                tag_parts.append("Recommended · Lowest Cost")
            if fastest and c is fastest and fastest.lead_time_days is not None:
                tag_parts.append("Fastest Delivery")
            if not c.email:
                tag_parts.append("Missing Email — Needs human review")
            tag = " / ".join(tag_parts) if tag_parts else "Higher Cost Alternative"

            p_str = format_inr(c.quoted_price_inr) if c.quoted_price_inr else "Price not listed"
            lt_str = f"{c.lead_time_days} days ({c.expected_delivery})" if c.lead_time_days is not None else "Lead time N/A"
            em_str = c.email or "No email on file"

            bullet_lines.append(
                f"{idx}. **{c.vendor_name} ({c.vendor_id})**: {p_str} · Delivery: {lt_str} · Email: {em_str} — {tag}"
            )
            vendors_table.append(
                {
                    "vendor_id": c.vendor_id,
                    "vendor_name": c.vendor_name,
                    "contact_person": c.contact_person or "Data not available",
                    "email": c.email or "Data not available",
                    "phone": c.phone or "Data not available",
                    "total_po_value_inr": c.quoted_price_inr or 0,
                    "on_time_display": f"{c.lead_time_days}d ({c.expected_delivery})" if c.lead_time_days else tag,
                    "prior_history_note": f"{tag} · {c.source_label}",
                }
            )

    # Create human-gated approval email draft for the winning vendor (and next emailable winner if missing email)
    email_drafts: list[VendorEmailDraftApproval] = []
    primary_rank_label = "Lowest Cost Recommendation"
    primary_draft = _create_approval_draft_for_candidate(
        store=store,
        session_id=session_id,
        candidate=best_cost,
        mat_id=mat_id,
        mat_name=mat_name,
        days_late=days_late,
        savings_vs_max_inr=savings_inr,
        as_of_date=as_of_date,
        rank_label=primary_rank_label,
    )
    email_drafts.append(primary_draft)

    # If the lowest-cost vendor had no email, also prepare a ready draft for the lowest-cost vendor WITH an email!
    if not best_cost.email:
        next_emailable = next((c for c in ranked if c.email), None)
        if next_emailable:
            next_sav = (
                max(0, highest_price - (next_emailable.quoted_price_inr or 0))
                if next_emailable.quoted_price_inr
                else 0
            )
            email_drafts.append(
                _create_approval_draft_for_candidate(
                    store=store,
                    session_id=session_id,
                    candidate=next_emailable,
                    mat_id=mat_id,
                    mat_name=mat_name,
                    days_late=days_late,
                    savings_vs_max_inr=next_sav,
                    as_of_date=as_of_date,
                    rank_label="Lowest Cost Emailable Candidate",
                )
            )

    # If fastest delivery vendor differs from lowest-cost vendor and has an email, attach optional expedite draft too
    if fastest and fastest.vendor_name != best_cost.vendor_name and fastest.email and fastest.vendor_id != best_cost.vendor_id:
        if all(d.vendor_id != fastest.vendor_id for d in email_drafts):
            fast_sav = max(0, highest_price - (fastest.quoted_price_inr or 0)) if fastest.quoted_price_inr else 0
            email_drafts.append(
                _create_approval_draft_for_candidate(
                    store=store,
                    session_id=session_id,
                    candidate=fastest,
                    mat_id=mat_id,
                    mat_name=mat_name,
                    days_late=days_late,
                    savings_vs_max_inr=fast_sav,
                    as_of_date=as_of_date,
                    rank_label="Fastest Delivery Recovery Option",
                )
            )

    action_note = (
        f"I have prepared an outreach email draft to **{best_cost.vendor_name}** (`{best_cost.email}`) below — "
        f"review or edit it and click **Send** to approve before anything goes out."
        if best_cost.email
        else f"**{best_cost.vendor_name}** is missing a verified email (`Needs human review`); check the approval card below."
    )

    answer_text = f"{lead_summary}\n\n" + "\n".join(bullet_lines) + f"\n\n{action_note}"
    details_lines = [
        f"Triggering schedule context: {delay_ctx}",
        f"Vendors compared: {len(ranked)} | Lowest cost: {best_cost.vendor_name} ({best_price_str})",
    ]
    if baseline_rationale:
        details_lines.append(f"Package leveling note: {baseline_rationale}")
    for c in ranked:
        details_lines.append(f"- {c.vendor_name}: {c.notes or c.offered_product} ({c.source_label})")

    if baseline_report is not None:
        dedup_cits: list[SourceCitation] = []
        seen_ck: set[tuple[str, str, str]] = set()
        for c in baseline_report.citations:
            k = (c.document, c.locator, c.excerpt[:80])
            if k not in seen_ck:
                seen_ck.add(k)
                dedup_cits.append(c)
        citations = dedup_cits
    else:
        citations = [c.citation for c in ranked[:12]]
    needs_review = any(d.needs_human_review for d in email_drafts)
    conf_score = (baseline_report.confidence.score if baseline_report is not None else None) or (
        0.94 if (priced and best_cost.email) else 0.78
    )

    return {
        "has_decision": True,
        "answer_text": answer_text,
        "details_text": "\n".join(details_lines),
        "vendors_table": vendors_table,
        "bid_comparison": bid_comparison,
        "email_drafts": email_drafts,
        "citations": citations,
        "needs_human_review": needs_review,
        "confidence": ConfidenceAssessment(
            score=conf_score,
            rationale=(
                f"Compared {len(ranked)} vendor bid(s) deterministically with per-number source citations; "
                "approval email staged pending human click."
            ),
            missing_data=(
                list(baseline_report.confidence.missing_data)
                if baseline_report is not None
                else ([] if best_cost.email else [f"Missing verified email for {best_cost.vendor_name}."])
            ),
            requires_human_handoff=needs_review,
        ),
    }
