"""Pydantic v2 schemas for dynamic task graphs and planning."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field

from src.schemas.common import SourceCitation


StepKind = Literal["read_tool", "specialist", "side_effect", "synthesis"]
StepStatus = Literal[
    "PENDING",
    "READY",
    "RUNNING",
    "WAITING_HUMAN",
    "VERIFIED",
    "EXECUTED",
    "SKIPPED_DUPLICATE",
    "FAILED",
    "CANCELLED",
]


class PlanStep(BaseModel):
    step_id: str = Field(..., description="Unique step identifier within the plan, e.g. S1, S2")
    title: str
    description: str
    step_kind: StepKind
    target_name: str = Field(
        ...,
        description="Exact workspace tool name, specialist_id from manifests, side-effect action, or 'synthesize'",
    )
    tool_name: Optional[str] = Field(
        default=None,
        description="When step_kind=='specialist', the MCP tool name inside that specialist server",
    )
    depends_on: list[str] = Field(default_factory=list)
    inputs: dict[str, Any] = Field(default_factory=dict)
    status: StepStatus = "PENDING"
    idempotency_key: Optional[str] = None
    retry_count: int = 0
    max_retries: int = 2
    confidence: Optional[float] = None
    citations: list[SourceCitation] = Field(default_factory=list)
    output_summary: Optional[str] = None


class TaskGraph(BaseModel):
    plan_version: int = Field(default=1, ge=1)
    goal_summary: str
    replan_reason: Optional[str] = None
    steps: list[PlanStep] = Field(..., min_length=1)


class PlannerOutput(BaseModel):
    """Structured output contract returned by the Planner LLM."""

    goal_summary: str
    reasoning: str
    steps: list[PlanStep] = Field(..., min_length=1)
