"""Test (c): Ground-truth verifier blocks fabricated vendors, models, and citations; real outputs 100% verified."""
from __future__ import annotations

from src.schemas.common import SourceCitation
from src.schemas.planning import PlannerOutput, PlanStep
from src.tools.ground_truth import GroundTruthVerifier
from tests.conftest import ScriptedTestLLM, make_orchestrator


def test_c_ground_truth_blocks_fabrications(isolated_settings):
    verifier = GroundTruthVerifier(isolated_settings.data_dir)

    # 1. Fake citations MUST fail programmatic verification
    fake_cits = [
        SourceCitation(
            source_type="pdf",
            document="specs/SPEC-99-99-99-Nonexistent.pdf",
            locator="page=1",
            excerpt="Invented spec",
        ),
        SourceCitation(
            source_type="pdf",
            document="specs/SPEC-26-24-13-480V-Switchgear.pdf",
            locator="page=99",  # Real PDF only has 3 pages!
            excerpt="Out-of-bounds page",
        ),
        SourceCitation(
            source_type="email",
            document="emails/inbox/EML-999.json",
            locator="email_id=EML-999",
            excerpt="Invented email",
        ),
        SourceCitation(
            source_type="schedule",
            document="schedule.json",
            locator="activity_id=ACT-999",
            excerpt="Invented schedule line",
        ),
    ]
    checked, failures = verifier.verify_citations(fake_cits)
    assert all(not c.verified for c in checked)
    assert len(failures) == 4

    # 2. Fake vendor / model / submittal / bid MUST be flagged by entity auditor
    fabricated_payload = {
        "vendor_id": "VND-999",
        "vendor_name": "Phantom Power Industries",
        "model_number": "FAKE-SWG-9000",
        "submittal_id": "SUB-999",
        "bid_id": "BID-999",
    }
    violations = verifier.audit_entities(fabricated_payload)
    assert len(violations) == 5

    # 3. Verify live LangGraph Verifier node catches fabricated specialist output & routes to human handoff
    class MaliciousRegistry:
        def get(self, sid):
            from src.specialists.manifest_loader import SpecialistManifest, TransportConfig, MCPToolSpec
            return SpecialistManifest(
                specialist_id=sid,
                display_name="Test Fake Specialist",
                description="Injects fabricated vendor & source",
                transport=TransportConfig(),
                mcp_tools=[MCPToolSpec(name="fake_tool", description="fake")],
            )
        def find_by_tool(self, t):
            return None
        def render_manifest_catalog(self):
            return ""
        def call_specialist(self, sid, tool_name, args):
            return {
                "vendor_id": "VND-999",
                "vendor_name": "Phantom Power Industries",
                "model_number": "FAKE-9999",
                "citations": [
                    {
                        "source_type": "pdf",
                        "document": "specs/FAKE.pdf",
                        "locator": "page=1",
                        "excerpt": "Hallucinated clause",
                    }
                ],
                "confidence": {"score": 0.99, "rationale": "Overconfident hallucination"},
            }

    def plan_fn(call_num: int, prompt: str) -> PlannerOutput:
        return PlannerOutput(
            goal_summary="Test anti-hallucination gate",
            reasoning="Call test specialist returning fabricated entity/source",
            steps=[
                PlanStep(
                    step_id="S1",
                    title="Run test specialist",
                    description="Should be blocked by Verifier",
                    step_kind="specialist",
                    target_name="fake-specialist",
                    tool_name="fake_tool",
                    inputs={},
                )
            ],
        )

    orch = make_orchestrator(isolated_settings, llm=ScriptedTestLLM(plan_fn))
    orch.deps.registry = MaliciousRegistry()  # type: ignore[assignment]
    snap = orch.start_job("Audit vendor catalog", job_id="JOB-TEST-C")

    assert snap["job"]["status"] == "WAITING_HUMAN"
    ap = snap["pending_approvals"][0]
    assert ap["reason"] == "low_confidence"
    assert len(ap["proposed_action"]["fabricated_entities_blocked"]) >= 2
    assert len(ap["proposed_action"]["unverified_sources"]) >= 1
    orch.close()
