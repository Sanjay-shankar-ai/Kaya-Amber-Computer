"""Shared pytest fixtures: isolated synthetic workspace, Supabase PostgreSQL test schema, and scripted test LLM client."""
from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, Callable, Iterator, Optional, Type, TypeVar

import psycopg
import pytest
from pydantic import BaseModel

from scripts.generate_data import generate_dataset
from src.config import Settings, get_settings
from src.llm.client import BaseLLMClient, Tier
from src.orchestrator.nodes.reporter import ExecutiveBriefOutput
from src.orchestrator.runner import AmberOrchestrator
from src.schemas.planning import PlannerOutput

T = TypeVar("T", bound=BaseModel)


class ScriptedTestLLM(BaseLLMClient):
    """Deterministic LLM test double (lives ONLY in tests/, never in src/)."""

    def __init__(self, plan_provider: Callable[[int, str], PlannerOutput]) -> None:
        self.plan_provider = plan_provider
        self.plan_calls = 0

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
        if schema is PlannerOutput:
            self.plan_calls += 1
            return self.plan_provider(self.plan_calls, user_prompt)  # type: ignore[return-value]
        if schema is ExecutiveBriefOutput:
            return ExecutiveBriefOutput(
                executive_summary="Automated test executive brief grounded in verified SQLite step outputs.",
                recommended_next_day_actions=["Review flagged risks and approved actions."],
            )  # type: ignore[return-value]
        raise NotImplementedError(f"ScriptedTestLLM has no handler for {schema.__name__}")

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


@pytest.fixture
def isolated_settings(tmp_path: Path) -> Iterator[Settings]:
    data_dir = tmp_path / "data"
    generate_dataset(data_dir, clean=True)
    project_root = Path(__file__).resolve().parent.parent
    base_cfg = get_settings()
    if not base_cfg.database_url:
        raise RuntimeError("DATABASE_URL in .env is required for PostgreSQL-only test suite.")
    schema_name = f"pytest_{uuid.uuid4().hex[:12]}"
    cfg = Settings(
        LLM_PROVIDER="google",
        STRONG_MODEL="gemini-4-hydrogen",
        CHEAP_MODEL="gemini-3.5-flash-lite",
        CONFIDENCE_THRESHOLD=0.75,
        MAX_STEP_RETRIES=2,
        DATA_DIR=data_dir,
        DATABASE_URL=base_cfg.database_url,
        PG_SCHEMA=schema_name,
        STATE_DB_PATH=tmp_path / "postgres.remote",
        CHECKPOINT_DB_PATH=tmp_path / "postgres_checkpoints.remote",
        ACTION_LOG_JSONL_PATH=tmp_path / "logs" / "actions.jsonl",
        MANIFESTS_DIR=project_root / "manifests",
        MCP_TRANSPORT="stdio",
        PROJECT_START_DATE="2026-08-10",
    )
    try:
        yield cfg
    finally:
        try:
            from src.storage.pg_adapter import close_pools_for_schema

            close_pools_for_schema(schema_name)
        except Exception:
            pass
        try:
            with psycopg.connect(base_cfg.database_url, autocommit=True) as conn:
                conn.execute(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE")
        except Exception:
            pass


def make_orchestrator(settings: Settings, llm: Optional[BaseLLMClient] = None) -> AmberOrchestrator:
    return AmberOrchestrator(settings=settings, llm_client=llm)
