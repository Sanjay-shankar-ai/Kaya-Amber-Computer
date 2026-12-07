"""Verification tests for build hygiene, LLM/citation trust checks, generalized compliance/leveling, and multimodal media ingestion."""
from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Optional, Type, TypeVar

import pdfplumber
from pydantic import BaseModel
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Table, TableStyle

from src.chat.answer_enhancer import enhance_answer_with_llm
from src.chat.query_service import QueryDrivenChatService
from src.llm.client import BaseLLMClient, Tier
from src.schemas.chat import ChatQueryRequest, ChatQueryResponse, GroundedChatAnswer
from src.schemas.common import ConfidenceAssessment, SourceCitation
from src.specialists.compliance_server import evaluate_compliance
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.tools.workspace import read_bids_index

T = TypeVar("T", bound=BaseModel)


class _HallucinatingChatLLM(BaseLLMClient):
    """Test double that returns specific GroundedChatAnswer payloads to exercise post-LLM guardrails."""

    def __init__(self, answer_text: str, details_text: Optional[str] = None) -> None:
        self.answer_text = answer_text
        self.details_text = details_text

    def call_structured(
        self,
        *,
        schema: Type[T],
        system_prompt: str,
        user_prompt: str,
        tier: Tier,
        job_id: str,
        node_name: str,
        step_id: Optional[str] = None,
        temperature: float = 0.1,
    ) -> T:
        if schema is GroundedChatAnswer:
            return GroundedChatAnswer(
                answer_text=self.answer_text,
                details_text=self.details_text,
            )  # type: ignore[return-value]
        raise NotImplementedError(schema.__name__)

    def call_text(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        tier: Tier,
        job_id: str,
        node_name: str,
        step_id: Optional[str] = None,
        temperature: float = 0.2,
    ) -> str:
        return "OK"


def _make_simple_pdf(path: Path, lines: list[str], table_rows: Optional[list[list[str]]] = None) -> None:
    doc = SimpleDocTemplate(str(path), pagesize=letter)
    styles = getSampleStyleSheet()
    story = [Paragraph(ln, styles["Normal"]) for ln in lines]
    if table_rows:
        tbl = Table(table_rows)
        tbl.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey)]))
        story.append(tbl)
    doc.build(story)


def _make_chat_service(isolated_settings) -> QueryDrivenChatService:
    store = StateStore(isolated_settings.state_db_path)
    logger = ActionLogger(store, isolated_settings.action_log_jsonl_path)
    return QueryDrivenChatService(
        data_dir=isolated_settings.data_dir,
        store=store,
        action_logger=logger,
        llm_client=None,
    )


def test_app_import_has_no_eager_init_and_lazy_attr_works() -> None:
    mod = importlib.import_module("src.api.app")
    assert "_DEFAULT_APP" in vars(mod)
    assert vars(mod)["_DEFAULT_APP"] is None
    assert "app" not in vars(mod)


def test_llm_answer_enhancer_rejects_ungrounded_numbers_dates_usd_and_entities() -> None:
    verified = {
        "budget_limit_inr": 104_500_000,
        "delay_days": 14,
        "eta_date": "2026-09-18",
        "material_id": "MAT-001",
    }
    fallback = "MAT-001 is delayed by 14 days against a cap of ₹10.45 Cr (ETA 18-09-2026)."

    # 1. Ungrounded INR amount must fall back
    ans, _ = enhance_answer_with_llm(
        query="Status of MAT-001?",
        intent="delay_status",
        verified_data=verified,
        fallback_answer=fallback,
        llm_client=_HallucinatingChatLLM("MAT-001 cap is ₹99.9 Cr with 14 days delay."),
        use_llm=True,
    )
    assert ans == fallback

    # 2. Ungrounded date must fall back
    ans_dt, _ = enhance_answer_with_llm(
        query="ETA of MAT-001?",
        intent="delay_status",
        verified_data=verified,
        fallback_answer=fallback,
        llm_client=_HallucinatingChatLLM("MAT-001 ETA is 25-12-2026."),
        use_llm=True,
    )
    assert ans_dt == fallback

    # 3. USD currency or ungrounded entity ID must fall back
    ans_usd, _ = enhance_answer_with_llm(
        query="Cost?",
        intent="budget",
        verified_data=verified,
        fallback_answer=fallback,
        llm_client=_HallucinatingChatLLM("Budget is $1250000 for MAT-999."),
        use_llm=True,
    )
    assert ans_usd == fallback

    # 4. Grounded answer paraphrasing exact verified INR & Indian date passes cleanly
    grounded = "MAT-001 carries a ₹10.45 Cr cap and a 14-day slip (ETA 18-09-2026)."
    ans_ok, _ = enhance_answer_with_llm(
        query="Status?",
        intent="delay_status",
        verified_data=verified,
        fallback_answer=fallback,
        llm_client=_HallucinatingChatLLM(grounded),
        use_llm=True,
    )
    assert ans_ok == grounded


def test_runtime_citation_verifier_flags_unverified_and_keeps_valid_citations(isolated_settings) -> None:
    svc = _make_chat_service(isolated_settings)

    sched = json.loads((isolated_settings.data_dir / "schedule.json").read_text(encoding="utf-8"))
    valid_act_id = sched["activities"][0]["activity_id"]

    good_resp = ChatQueryResponse(
        currency="INR",
        query_id="Q-TEST-GOOD",
        session_id="CHAT-ALPHA-MAIN",
        intent="general_project_question",
        intent_confidence=0.95,
        answer_text="Schedule verified.",
        citations=[
            SourceCitation(
                source_type="schedule",
                document="schedule.json",
                locator=f"activity_id={valid_act_id}",
                excerpt="Verified activity",
                verified=True,
            )
        ],
        confidence=ConfidenceAssessment(score=0.94, rationale="Verified.", missing_data=[]),
        confidence_label="High confidence",
    )
    checked_good = svc._verify_response_provenance(good_resp)
    assert checked_good.citations[0].verified is True
    assert checked_good.needs_human_review is False

    bad_resp = good_resp.model_copy(
        update={
            "query_id": "Q-TEST-BAD",
            "citations": [
                SourceCitation(
                    source_type="pdf",
                    document="nonexistent/fabricated_doc.pdf",
                    locator="page=99",
                    excerpt="Invented citation",
                    verified=True,
                )
            ],
            "confidence": ConfidenceAssessment(score=0.95, rationale="Initial", missing_data=[]),
        }
    )
    checked_bad = svc._verify_response_provenance(bad_resp)
    assert checked_bad.citations[0].verified is False
    assert checked_bad.needs_human_review is True
    assert checked_bad.confidence.requires_human_handoff is True
    assert checked_bad.confidence.score <= 0.72


def test_generalized_compliance_and_uploaded_exclusion_bid_leveling(isolated_settings) -> None:
    data_dir = isolated_settings.data_dir
    spec_path = data_dir / "specs" / "custom_transformer_spec.pdf"
    sub_path = data_dir / "submittals" / "custom_transformer_submittal.pdf"
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    sub_path.parent.mkdir(parents=True, exist_ok=True)

    # Non-REQ-* parameter table requirements for an unfamiliar transformer spec
    _make_simple_pdf(
        spec_path,
        ["SECTION 26 12 00 - OIL-FILLED PADMOUNT TRANSFORMER"],
        table_rows=[
            ["Parameter", "Mandatory Specification", "Severity"],
            ["Capacity Rating", "Minimum 2500 kVA continuous rating", "CRITICAL"],
            ["Audible Sound", "Maximum 68 dBA at 1 meter", "CRITICAL"],
            ["Winding Material", "Aluminum winding prohibited", "CRITICAL"],
        ],
    )
    _make_simple_pdf(
        sub_path,
        [
            "VENDOR SUBMITTAL: TX-2000",
            "Capacity Rating: 2000 kVA oil-filled padmount transformer.",
            "Audible Sound Level: 74 dBA tested at factory.",
            "Winding Material: Aluminum windings offered.",
        ],
    )
    rep_tbl = evaluate_compliance(
        "MAT-CUSTOM-TX",
        "specs/custom_transformer_spec.pdf",
        "submittals/custom_transformer_submittal.pdf",
        data_dir=data_dir,
    )
    tbl_statuses = {c.requirement_id: c.status for c in rep_tbl.checks}
    assert tbl_statuses["SPEC-001"] == "DEVIATES"
    assert tbl_statuses["SPEC-002"] == "DEVIATES"
    assert tbl_statuses["SPEC-003"] == "DEVIATES"
    assert rep_tbl.overall_status == "DEVIATES"

    # Also verify REQ-* prose requirements with dynamic numeric/prohibition rules
    _make_simple_pdf(
        spec_path,
        [
            "REQ-TX-01 (Capacity Rating): Minimum 2500 kVA continuous rating.",
            "REQ-TX-02 (Audible Sound): Maximum 68 dBA at 1 meter.",
            "REQ-TX-03 (Winding Material): Aluminum winding prohibited.",
        ],
    )
    rep = evaluate_compliance(
        "MAT-CUSTOM-TX",
        "specs/custom_transformer_spec.pdf",
        "submittals/custom_transformer_submittal.pdf",
        data_dir=data_dir,
    )
    statuses = {c.requirement_id: c.status for c in rep.checks}
    assert statuses["REQ-TX-01"] == "DEVIATES"
    assert statuses["REQ-TX-02"] == "DEVIATES"
    assert statuses["REQ-TX-03"] == "DEVIATES"
    assert rep.overall_status == "DEVIATES"

    # Multi-package bids_index.json resolution
    idx_file = data_dir / "bids" / "bids_index.json"
    orig_idx = json.loads(idx_file.read_text(encoding="utf-8"))
    multi_idx = {"packages": {orig_idx["package_id"]: orig_idx}}
    idx_file.write_text(json.dumps(multi_idx, indent=2), encoding="utf-8")
    loaded = read_bids_index(data_dir, package_id=orig_idx["package_id"])
    assert len(loaded["bids"]) == len(orig_idx["bids"])
    # Restore original single-package index cleanly
    idx_file.write_text(json.dumps(orig_idx, indent=2), encoding="utf-8")

    # Uploaded multi-vendor quote with explicit exclusion levels into BidLevelingComparisonPayload
    svc = _make_chat_service(isolated_settings)
    quote_txt = (
        "Vendor: Bharat Power Corp | Contact: R. Iyer | riyer@bharatpower.in | Price: ₹1,10,00,000 | Lead: 25 days\n"
        "Exclusion 1 (Bharat Power Corp): Factory witness test not included; add ₹4,50,000.\n"
        "Vendor: Shakti Transformers | Contact: M. Nair | mnair@shaktitx.in | Price: ₹1,12,00,000 | Lead: 20 days\n"
        "All mandatory items included in base lump sum by Shakti Transformers.\n"
    ).encode("utf-8")
    upl = svc.upload_document_to_memory(
        filename="tx_quotes_with_exclusions.txt",
        content_bytes=quote_txt,
        session_id="CHAT-ALPHA-MAIN",
        use_llm=False,
    )
    upl_resp = upl["assistant_turn"]
    assert upl_resp["bid_comparison"] is not None
    assert upl_resp["bid_comparison"]["bid_count"] == 2
    by_vendor = {b["vendor_name"]: b for b in upl_resp["bid_comparison"]["bids"]}
    assert by_vendor["Bharat Power Corp"]["exclusions_add_inr"] == 450_000
    assert by_vendor["Bharat Power Corp"]["leveled_price_inr"] == 11_450_000
    assert by_vendor["Shakti Transformers"]["exclusions_add_inr"] == 0
    assert by_vendor["Shakti Transformers"]["leveled_price_inr"] == 11_200_000
    assert upl_resp["bid_comparison"]["recommended_vendor_id"] != ""


def test_multimodal_photo_review_fallback_and_site_walk_transcript_matching(isolated_settings) -> None:
    svc = _make_chat_service(isolated_settings)

    # 1. Binary site photo when LLM vision is disabled -> flags human review honestly, never fabricates
    fake_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    photo_upl = svc.upload_document_to_memory(
        filename="delivered_equipment_photo.png",
        content_bytes=fake_png,
        session_id="CHAT-ALPHA-MAIN",
        use_llm=False,
    )
    photo_resp = photo_upl["assistant_turn"]
    assert photo_resp["needs_human_review"] is True
    assert photo_resp["confidence"]["score"] <= 0.70

    # 2. Site-walk WebVTT transcript referencing real project BOM & floor -> extracts actions, dates, and matches
    vtt_bytes = (
        "WEBVTT\n\n"
        "00:00:01.000 --> 00:00:05.000\n"
        "Site walk check on MAT-001 Diesel Generator at FLR-01 Mechanical Room.\n"
        "Vendor slipped delivery date to 28-09-2026.\n"
        "Action: Clear North Laydown Bay and reschedule crane install crew.\n"
    ).encode("utf-8")
    vtt_upl = svc.upload_document_to_memory(
        filename="site_walk_recording.vtt",
        content_bytes=vtt_bytes,
        session_id="CHAT-ALPHA-MAIN",
        use_llm=False,
    )
    vtt_resp = vtt_upl["assistant_turn"]
    assert "MAT-001" in vtt_resp["answer_text"]
    assert "28-09-2026" in (vtt_resp.get("details_text") or "") or "28-09-2026" in vtt_resp["answer_text"]
    assert any(c["document"] == "materials_bom.json" and c["verified"] for c in vtt_resp["citations"])
    assert any(c["document"].startswith("uploads/") and c["verified"] for c in vtt_resp["citations"])


def test_selective_abstention_only_when_unknown_not_on_known_queries(isolated_settings) -> None:
    svc = _make_chat_service(isolated_settings)

    # 1. Known, verified queries must answer confidently WITHOUT nagging for human review
    for known_q in (
        "What is the total budget and spend so far?",
        "What is Floor 1 status?",
        "Show vendor directory",
        "What is the overall progress of Project Alpha?",
    ):
        r = svc.handle_query(ChatQueryRequest(query=known_q, use_llm=False))
        assert r.needs_human_review is False, f"Unexpected human-review flag on known query: {known_q}"
        assert r.confidence.requires_human_handoff is False
        assert r.confidence.score >= 0.80

    # 2. Unknown / unrecorded / missing-contact queries MUST say not sure & check with a human
    for unknown_q in (
        "What is the status of Floor 9 (FLR-09)?",
        "Where is MAT-999 right now?",
        "What is the crane operator permit number on Project Alpha?",
        "What is VND-004's contact email?",
    ):
        r = svc.handle_query(ChatQueryRequest(query=unknown_q, use_llm=False))
        assert r.needs_human_review is True, f"Failed to flag unknown query: {unknown_q}"
        assert r.confidence.requires_human_handoff is True
        assert r.confidence.score < 0.75
        assert "not sure" in r.answer_text.lower() or "check with a human" in r.answer_text.lower()

    # 3. Unmatched query against uploaded documents also says not sure & flags review
    svc.upload_document_to_memory(
        filename="cable_tray_quote.txt",
        content_bytes=b"Vendor: Acme Cable Co | a@acme.example.com | Price: \xe2\x82\xb912,00,000 | Lead: 10 days\n",
        session_id="CHAT-ALPHA-MAIN",
        use_llm=False,
    )
    unmatched_doc_r = svc.handle_query(
        ChatQueryRequest(query="What does the uploaded brochure say about elevator warranty clauses?", use_llm=False)
    )
    assert unmatched_doc_r.needs_human_review is True
    assert unmatched_doc_r.confidence.requires_human_handoff is True
    assert unmatched_doc_r.confidence.score < 0.75
    assert "not sure" in unmatched_doc_r.answer_text.lower()


def test_vendor_bid_pdf_request_returns_bid_comparison_pdf_not_project_progress_report(isolated_settings) -> None:
    svc = _make_chat_service(isolated_settings)
    resp = svc.handle_query(ChatQueryRequest(query="i want the pdf for that vendor bid", use_llm=False))
    assert resp.intent == "generate_report"
    assert resp.report_card is not None
    assert resp.report_card.report_id.startswith("RPT-BIDS-")
    assert "report_type=bids" in resp.report_card.pdf_url
    assert resp.bid_comparison is not None
    assert resp.bid_comparison.bid_count == 8

    # Verify cached comparison PDF on disk contains vendor comparison matrix (and INR, never $)
    cached_pdfs = list((isolated_settings.data_dir / "report_cache").glob("BIDS_*.pdf"))
    assert len(cached_pdfs) == 1
    with pdfplumber.open(cached_pdfs[0]) as pdf:
        full_txt = "\n".join(p.extract_text() or "" for p in pdf.pages)
    assert "Vendor Bid Comparison" in full_txt
    assert "Meridian Switchgear Works" in full_txt
    assert "₹" in full_txt
    assert "$" not in full_txt and "USD" not in full_txt
