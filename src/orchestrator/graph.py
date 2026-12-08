"""Custom LangGraph StateGraph wiring with PostgresSaver (Supabase PostgreSQL 17 ONLY)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from psycopg.rows import dict_row

from src.orchestrator.nodes.approval_gate import make_approval_gate_node
from src.orchestrator.nodes.event_handler import make_event_handler_node
from src.orchestrator.nodes.executor import (
    make_parallel_batch_executor_node,
    make_specialist_caller_node,
    make_tool_executor_node,
)
from src.orchestrator.nodes.intake import make_intake_node
from src.orchestrator.nodes.planner import make_planner_node
from src.orchestrator.nodes.reporter import make_reporter_node
from src.orchestrator.nodes.router import make_router_node
from src.orchestrator.nodes.side_effect import make_side_effect_node
from src.orchestrator.nodes.verifier import make_verifier_node
from src.orchestrator.state import AgentState, OrchestratorDeps


def build_amber_graph(
    deps: OrchestratorDeps,
    checkpoint_db_path: Path | str,
    database_url: Optional[str] = None,
    pg_schema: Optional[str] = None,
) -> tuple[Any, Any]:
    """Build and compile the unified Amber Computer LangGraph StateGraph using Supabase PostgreSQL."""
    dsn = (database_url or "").strip()
    if not dsn.lower().startswith(("postgresql://", "postgres://")):
        from src.config import get_settings

        dsn = (get_settings().database_url or "").strip()
    if not dsn.lower().startswith(("postgresql://", "postgres://")):
        raise RuntimeError("DATABASE_URL (Supabase PostgreSQL 17) is required for LangGraph PostgresSaver; SQLite is disabled.")

    conn_kwargs: dict[str, Any] = {
        "autocommit": True,
        "prepare_threshold": None,
        "row_factory": dict_row,
    }
    schema_clean = (pg_schema or "").strip()
    if schema_clean:
        if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", schema_clean):
            raise ValueError(f"Invalid PostgreSQL schema name: {schema_clean}")
        conn_kwargs["options"] = f"-c search_path={schema_clean},public"

    conn = psycopg.connect(dsn, **conn_kwargs)
    if schema_clean:
        from src.storage.pg_adapter import register_schema_connection

        register_schema_connection(schema_clean, conn)
        conn.execute(f"CREATE SCHEMA IF NOT EXISTS {schema_clean}")
        conn.execute(f"SET search_path TO {schema_clean}, public")
    checkpointer = PostgresSaver(conn)
    checkpointer.setup()

    builder = StateGraph(AgentState)

    builder.add_node("intake_and_sync", make_intake_node(deps))
    builder.add_node("event_handler", make_event_handler_node(deps))
    builder.add_node("planner", make_planner_node(deps))
    builder.add_node("router", make_router_node(deps))
    builder.add_node("tool_executor", make_tool_executor_node(deps))
    builder.add_node("specialist_caller", make_specialist_caller_node(deps))
    builder.add_node("parallel_executor", make_parallel_batch_executor_node(deps))
    builder.add_node("verifier", make_verifier_node(deps))
    builder.add_node("approval_gate", make_approval_gate_node(deps))
    builder.add_node("side_effect_executor", make_side_effect_node(deps))
    builder.add_node("reporter", make_reporter_node(deps))

    # Entry -> intake_and_sync
    builder.add_edge(START, "intake_and_sync")

    # intake_and_sync -> event_handler | planner | router
    builder.add_conditional_edges(
        "intake_and_sync",
        lambda s: s.get("active_route") or "router",
        {
            "event_handler": "event_handler",
            "planner": "planner",
            "router": "router",
        },
    )

    # event_handler -> planner | router
    builder.add_conditional_edges(
        "event_handler",
        lambda s: s.get("active_route") or "planner",
        {
            "planner": "planner",
            "router": "router",
        },
    )

    # planner -> router | approval_gate (if structured output failed after retry -> human escalation)
    builder.add_conditional_edges(
        "planner",
        lambda s: s.get("active_route") or "router",
        {
            "router": "router",
            "approval_gate": "approval_gate",
        },
    )

    # router -> read_tool | synthesis | specialist | parallel_batch | approval_gate | router (dup skip) | event_handler | planner | reporter
    def _route_from_router(s: AgentState) -> str:
        nxt = s.get("active_route")
        allowed = {"read_tool", "synthesis", "specialist", "parallel_batch", "approval_gate", "router", "event_handler", "planner", "report"}
        if nxt not in allowed:
            raise ValueError(f"Unsupported router active_route: {nxt!r}")
        return nxt

    builder.add_conditional_edges(
        "router",
        _route_from_router,
        {
            "read_tool": "tool_executor",
            "synthesis": "tool_executor",
            "specialist": "specialist_caller",
            "parallel_batch": "parallel_executor",
            "approval_gate": "approval_gate",
            "router": "router",
            "event_handler": "event_handler",
            "planner": "planner",
            "report": "reporter",
        },
    )

    # executors -> verifier
    builder.add_edge("tool_executor", "verifier")
    builder.add_edge("specialist_caller", "verifier")
    builder.add_edge("parallel_executor", "verifier")

    # verifier -> router | approval_gate | planner
    builder.add_conditional_edges(
        "verifier",
        lambda s: s.get("active_route") or "router",
        {
            "router": "router",
            "approval_gate": "approval_gate",
            "planner": "planner",
        },
    )

    # approval_gate -> side_effect_executor | planner | router
    builder.add_conditional_edges(
        "approval_gate",
        lambda s: s.get("active_route") or "router",
        {
            "side_effect": "side_effect_executor",
            "planner": "planner",
            "router": "router",
        },
    )

    # side_effect_executor -> router | planner
    builder.add_conditional_edges(
        "side_effect_executor",
        lambda s: s.get("active_route") or "router",
        {
            "router": "router",
            "planner": "planner",
        },
    )

    # reporter -> END
    builder.add_edge("reporter", END)

    compiled = builder.compile(checkpointer=checkpointer)
    return compiled, conn
