"""LangGraph AgentState definition and runtime context container."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal, Optional
from typing_extensions import TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages

from src.config import Settings
from src.llm.client import BaseLLMClient
from src.specialists.manifest_loader import SpecialistRegistry
from src.storage.action_logger import ActionLogger
from src.storage.db import StateStore
from src.storage.idempotency import IdempotencyGuard
from src.tools.ground_truth import GroundTruthVerifier


RouteTarget = Literal[
    "read_tool",
    "synthesis",
    "specialist",
    "parallel_batch",
    "side_effect",
    "approval_gate",
    "event_handler",
    "planner",
    "router",
    "report",
]


class AgentState(TypedDict, total=False):
    # Job identity & simulated clock
    job_id: str
    objective: str
    current_sim_day: int
    as_of_date: str
    query_constraints: dict[str, Any]

    # Bounded conversation memory (trimmed in intake_and_sync)
    messages: Annotated[list[AnyMessage], add_messages]
    state_digest: str
    required_objectives: list[str]
    completed_objectives: list[str]
    aggregated_evidence: dict[str, Any]

    # Execution cursor
    plan_version: int
    active_step_id: Optional[str]
    active_batch_step_ids: list[str]
    active_route: Optional[RouteTarget]
    last_raw_output: Optional[dict[str, Any]]
    batch_raw_outputs: dict[str, dict[str, Any]]
    last_verification: Optional[dict[str, Any]]

    # Governance, events, and conflict escalation
    pending_event_ids: list[str]
    needs_replan: bool
    replan_reason: Optional[str]
    pending_approval_id: Optional[str]
    pending_interrupt_reason: Optional[str]
    pending_interrupt_payload: Optional[dict[str, Any]]
    last_human_decision: Optional[dict[str, Any]]
    active_conflict_ids: list[str]
    error_message: Optional[str]

    # Final structured JSON deliverable
    final_report: Optional[dict[str, Any]]


@dataclass
class OrchestratorDeps:
    """Dependency bundle shared across LangGraph nodes (never serialized in checkpoint)."""

    settings: Settings
    data_dir: Path
    store: StateStore
    logger: ActionLogger
    idempotency: IdempotencyGuard
    verifier: GroundTruthVerifier
    registry: SpecialistRegistry
    llm: BaseLLMClient
