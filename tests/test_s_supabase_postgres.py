"""Tests for Supabase PostgreSQL 17 backend, DSN masking, SQL rewrite, and live connection."""
from __future__ import annotations

from starlette.testclient import TestClient

from src.api.app import create_app
from src.config import Settings, get_settings
from src.storage.pg_adapter import is_postgres_dsn, mask_postgres_dsn, rewrite_qmark_to_pyformat
from src.storage.pg_workspace import ws_read_json
from src.tools.workspace import read_pdf, read_submittal_log


def test_pg_adapter_helpers_and_masking() -> None:
    assert is_postgres_dsn("postgresql://postgres:secret@db.example.supabase.co:5432/postgres")
    assert not is_postgres_dsn("./data/amber_state.db")

    masked = mask_postgres_dsn("postgresql://postgres:MySecret%40123@db.example.supabase.co:5432/postgres?sslmode=require")
    assert "MySecret" not in masked
    assert "***" in masked
    assert "db.example.supabase.co:5432" in masked

    assert rewrite_qmark_to_pyformat("SELECT * FROM jobs WHERE job_id = ? AND notes = '50%?'", False) == (
        "SELECT * FROM jobs WHERE job_id = %s AND notes = '50%?'"
    )
    assert rewrite_qmark_to_pyformat("SELECT * FROM jobs WHERE job_id = ? AND notes = '50%?'", True) == (
        "SELECT * FROM jobs WHERE job_id = %s AND notes = '50%%?'"
    )


def test_live_supabase_postgres_connection_and_audit_inventory() -> None:
    cfg = get_settings()
    if not cfg.database_url:
        return
    test_cfg = Settings(
        llm_validate_models_on_startup=False,
    )
    app = create_app(settings=test_cfg)
    with TestClient(app) as client:
        r = client.get("/api/chat/audit-log?scope=all&limit=20")
        assert r.status_code == 200
        body = r.json()
        db = body["storage"]["database"]
        assert db["engine"] == "PostgreSQL 17 (Supabase)"
        assert "***" in db["state_db_path"]
        assert db["checkpoint_db_path"].startswith("PostgresSaver (")
        counts = {t["name"]: t["rows"] for t in db["tables"]}
        assert {
            "jobs",
            "action_log",
            "conversations",
            "messages",
            "floor_progress_updates",
            "checkpoints",
            "project_meta",
            "project_floors",
            "materials_bom",
            "vendors",
            "purchase_orders",
            "schedule_activities",
            "delay_events",
            "submittal_log",
            "bid_documents",
            "project_emails",
            "workspace_documents",
        }.issubset(set(counts.keys()))
        assert counts["project_floors"] == 7
        assert counts["materials_bom"] == 20
        assert counts["vendors"] >= 8
        assert counts["workspace_documents"] >= 35

        # Verify normalized reads & PDF binary reads directly through Postgres workspace store
        fls = ws_read_json(test_cfg.data_dir, "floors.json", [])
        assert len(fls) == 7
        pdf_res = read_pdf(test_cfg.data_dir, "specs/SPEC-26-24-13-480V-Switchgear.pdf", page=1)
        assert pdf_res["total_pages"] >= 1
        subs = read_submittal_log(test_cfg.data_dir)
        assert subs["total_matched"] >= 15

        r_sum = client.get("/project/summary")
        assert r_sum.status_code == 200
        assert r_sum.json()["floors_total"] == 6
        r_fl = client.get("/project/floors")
        assert r_fl.status_code == 200 and len(r_fl.json()) == 7
        r_pr = client.get("/project/products")
        assert r_pr.status_code == 200 and len(r_pr.json()) == 20
