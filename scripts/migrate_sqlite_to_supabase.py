"""Idempotent one-shot migration script: local SQLite (amber_state.db) -> Supabase PostgreSQL 17."""
from __future__ import annotations

import sqlite3
from pathlib import Path

import psycopg
from langgraph.checkpoint.postgres import PostgresSaver
from psycopg.rows import dict_row

from src.config import get_settings
from src.storage.db import StateStore
from src.storage.pg_adapter import mask_postgres_dsn
from src.storage.pg_workspace import seed_workspace_data_to_postgres

# Parent tables before child FK tables
TABLE_ORDER = [
    "users",
    "user_sessions",
    "jobs",
    "plan_headers",
    "task_steps",
    "approvals",
    "action_log",
    "citations",
    "disagreements",
    "processed_events",
    "llm_runs",
    "vendor_notes",
    "conversations",
    "messages",
    "waiting_vendor_replies",
    "uploaded_documents",
    "vendor_contacts_memory",
    "vendor_budget_alerts",
    "floor_progress_updates",
]

SERIAL_COLS = {
    "action_log": "log_id",
    "citations": "citation_id",
    "llm_runs": "run_id",
}


def migrate_sqlite_to_supabase() -> None:
    cfg = get_settings()
    if not cfg.database_url:
        raise RuntimeError("DATABASE_URL is not configured in .env")

    # 1. Initialize Postgres schema + LangGraph checkpoint tables
    pg_store = StateStore(cfg.state_db_path, database_url=cfg.database_url, data_dir=cfg.data_dir)
    ds_counts = seed_workspace_data_to_postgres(cfg.data_dir, pg_store.pg_adapter)  # type: ignore[arg-type]
    print("Seeded synthetic dataset & files into Supabase:", ds_counts)
    with psycopg.connect(
        cfg.database_url,
        autocommit=True,
        prepare_threshold=0,
        row_factory=dict_row,
    ) as ckpt_conn:
        PostgresSaver(ckpt_conn).setup()

    sqlite_path = Path(cfg.state_db_path)
    if not sqlite_path.exists():
        print(f"Initialized empty Supabase schema at {mask_postgres_dsn(cfg.database_url)}")
        pg_store.close()
        return

    sconn = sqlite3.connect(str(sqlite_path))
    sconn.row_factory = sqlite3.Row

    try:
        with psycopg.connect(cfg.database_url, autocommit=False) as pconn:
            for table in TABLE_ORDER:
                exists = sconn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (table,),
                ).fetchone()
                if not exists:
                    continue
                rows = sconn.execute(f"SELECT * FROM {table}").fetchall()
                if not rows:
                    print(f"{table}: 0 rows (skipped)")
                    continue
                cols = list(rows[0].keys())
                col_list = ", ".join(cols)
                placeholders = ", ".join(["%s"] * len(cols))
                sql = f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) ON CONFLICT DO NOTHING"
                with pconn.cursor() as cur:
                    for r in rows:
                        cur.execute(sql, tuple(r[c] for c in cols))
                if table in SERIAL_COLS:
                    scol = SERIAL_COLS[table]
                    pconn.execute(
                        f"SELECT setval(pg_get_serial_sequence('{table}', '{scol}'), "
                        f"COALESCE((SELECT MAX({scol}) FROM {table}), 1), true)"
                    )
                cnt = pconn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                print(f"{table}: migrated ({len(rows)} src -> {cnt} pg rows)")
            pconn.commit()
    finally:
        sconn.close()
        pg_store.close()


if __name__ == "__main__":
    migrate_sqlite_to_supabase()
