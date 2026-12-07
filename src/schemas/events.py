"""Pydantic v2 schemas for multi-day event simulation."""
from __future__ import annotations

from typing import Any, Literal, Optional

from pydantic import BaseModel, Field


EventType = Literal[
    "vendor_reply",
    "date_slip",
    "missing_doc",
    "tool_outage",
    "forced_restart",
]


class SimulatedEvent(BaseModel):
    event_id: str
    simulated_day: int = Field(..., ge=1)
    event_type: EventType
    description: str
    payload: dict[str, Any] = Field(default_factory=dict)


class DayAdvanceResult(BaseModel):
    job_id: str
    previous_day: int
    current_day: int
    as_of_date: str
    injected_events: list[SimulatedEvent] = Field(default_factory=list)
    replan_triggered: bool = False
    forced_restart_simulated: bool = False
    job_status: str
    pending_approvals: int = 0
    summary: str
