"""Tests for 8-Bid Leveling across diverse scopes/exclusions with per-number source citations."""
from __future__ import annotations

from pathlib import Path

from scripts.generate_data import generate_dataset
from src.chat.query_service import QueryDrivenChatService
from src.schemas.chat import ChatQueryRequest
from src.specialists.bid_leveling_server import level_bids_for_package
from src.specialists.compliance_server import evaluate_compliance
from src.specialists.risk_scorer_server import compute_package_delivery_risk
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.tools.ground_truth import GroundTruthVerifier


def test_eight_bids_leveled_with_per_number_citations_and_ground_truth(tmp_path: Path):
    """All 8 switchgear bids with distinct scopes/exclusions level accurately and cite every number."""
    data_dir = tmp_path / "data"
    generate_dataset(data_dir, clean=True)

    report = level_bids_for_package("PKG-SWG-480V", data_dir=data_dir)
    assert len(report.leveled_bids) == 8
    assert report.budget_limit_inr == 122_000_000
    assert report.recommended_vendor_id == "VND-002"
    assert report.recommended_vendor_name == "Meridian Switchgear Works"

    by_id = {b.bid_id: b for b in report.leveled_bids}
    assert by_id["BID-001"].base_price_inr == 108_000_000
    assert by_id["BID-001"].total_exclusions_inr == 17_850_000
    assert by_id["BID-001"].leveled_price_inr == 125_850_000
    assert len(by_id["BID-001"].spec_flags) == 2

    assert by_id["BID-002"].base_price_inr == 118_500_000
    assert by_id["BID-002"].total_exclusions_inr == 0
    assert by_id["BID-002"].leveled_price_inr == 118_500_000
    assert by_id["BID-002"].within_budget is True

    assert by_id["BID-003"].leveled_price_inr == 127_650_000
    assert by_id["BID-004"].leveled_price_inr == 117_300_000
    assert len(by_id["BID-004"].missing_fields) >= 2

    # 4 newly added bids with distinct scopes, exclusions & deviations
    assert by_id["BID-005"].base_price_inr == 114_200_000
    assert by_id["BID-005"].total_exclusions_inr == 13_050_000  # Seismic 80L + Relay 18.5L + Freight 32L
    assert by_id["BID-005"].leveled_price_inr == 127_250_000
    assert by_id["BID-005"].within_budget is False

    assert by_id["BID-006"].base_price_inr == 115_500_000
    assert by_id["BID-006"].total_exclusions_inr == 10_850_000  # Seismic 80L + Spares 28.5L
    assert by_id["BID-006"].leveled_price_inr == 126_350_000

    assert by_id["BID-007"].base_price_inr == 116_800_000
    assert by_id["BID-007"].total_exclusions_inr == 3_800_000  # FWT 38L
    assert by_id["BID-007"].leveled_price_inr == 120_600_000
    assert by_id["BID-007"].within_budget is True
    assert any("Aluminum busbars" in f for f in by_id["BID-007"].spec_flags)

    assert by_id["BID-008"].base_price_inr == 120_500_000
    assert by_id["BID-008"].total_exclusions_inr == 5_050_000  # Relay 18.5L + Freight 32L
    assert by_id["BID-008"].leveled_price_inr == 125_550_000

    # Every single bid must cite its numbers (base_price_inr, exclusions, leveled_price_inr, etc.)
    for b in report.leveled_bids:
        metrics = {cn.metric for cn in b.cited_numbers}
        assert "base_price_inr" in metrics
        assert "leveled_price_inr" in metrics
        assert "budget_delta_inr" in metrics
        for cn in b.cited_numbers:
            assert len(cn.citations) >= 1
        for ex in b.hidden_exclusions:
            assert ex.citation.document == f"bids/{Path(ex.citation.document).name}"
            if ex.estimated_add_cost_inr is not None:
                assert ex.allowance_citation is not None

    # Programmatic GroundTruthVerifier check across entire BidLevelingReport
    gt = GroundTruthVerifier(data_dir)
    verified, failures = gt.verify_citations(report.citations)
    assert not failures, f"Unverified citations: {failures}"
    assert all(c.verified for c in verified)
    violations = gt.audit_entities(report.model_dump())
    assert not violations, f"Entity audit violations: {violations}"

    # Verify compliance_server catches BID-007 aluminum busbar alternate ("copper not offered")
    comp_7 = evaluate_compliance(
        entity_id="BID-007",
        spec_doc_path="specs/SPEC-26-24-13-480V-Switchgear.pdf",
        submittal_doc_path="bids/BID-007-Kaveri-Controls-Switchgear.pdf",
        data_dir=data_dir,
    )
    assert comp_7.overall_status == "DEVIATES"

    # Verify schedule risk scorer evaluates all 8 bids
    sched = compute_package_delivery_risk("PKG-SWG-480V", "2027-03-15", data_dir=data_dir)
    assert len(sched.ranked_risks) == 8


def test_chat_query_compares_eight_bids_with_cited_numbers(tmp_path: Path):
    """Querying chat to compare 8 bids returns bid_comparison matrix with 8 rows & citations."""
    data_dir = tmp_path / "data"
    generate_dataset(data_dir, clean=True)
    store = StateStore(tmp_path / "bids_chat.db")
    logger = ActionLogger(store, tmp_path / "logs" / "bids_actions.jsonl")
    svc = QueryDrivenChatService(data_dir=data_dir, store=store, action_logger=logger)

    resp = svc.handle_query(
        ChatQueryRequest(
            session_id="CHAT-8BIDS-TEST",
            query="Compare 8 bids with different scopes and exclusions and cite every number",
            use_llm=False,
        )
    )
    assert resp.intent == "vendor_decision"
    cmp_data = resp.bid_comparison
    assert cmp_data is not None
    assert cmp_data.bid_count == 8
    assert len(cmp_data.bids) == 8
    assert cmp_data.bids[0].bid_id == "BID-002"
    assert cmp_data.bids[0].vendor_name == "Meridian Switchgear Works"
    assert len(resp.citations) >= 16

    gt = GroundTruthVerifier(data_dir)
    for bid_row in cmp_data.bids:
        assert len(bid_row.cited_numbers) >= 3
        for cn in bid_row.cited_numbers:
            assert len(cn.citations) >= 1
            ver, fails = gt.verify_citations(cn.citations)
            assert not fails, f"Unverified number citation on {bid_row.bid_id}.{cn.metric}: {fails}"
            assert all(c.verified for c in ver)
