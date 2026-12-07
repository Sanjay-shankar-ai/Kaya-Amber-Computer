"""Tests for persistent Audit Log API, Markdown/CSV/JSON exports, and SQLite DB proof."""
from __future__ import annotations

import json
from pathlib import Path

from starlette.testclient import TestClient

from src.api.app import create_app


def test_audit_log_api_downloads_and_chat_storage_answer(isolated_settings) -> None:
    isolated_settings.llm_validate_models_on_startup = False
    isolated_settings.llm_provider = "mock"
    app = create_app(settings=isolated_settings)

    with TestClient(app) as client:
        # Generate a couple of real events first
        q1 = client.post(
            "/api/chat/query",
            json={"query": "the 3rd floor has been completed till 60% update it", "use_llm": False},
        )
        assert q1.status_code == 200

        # Ask directly in chat for audit log & DB info
        q2 = client.post(
            "/api/chat/query",
            json={"query": "need audit log and tell me which db and document store past actions", "use_llm": False},
        )
        assert q2.status_code == 200
        b2 = q2.json()
        assert b2["scope_note"] == "audit_log_requested"
        assert "PostgreSQL" in b2["answer_text"]
        assert "PostgresSaver" in b2["answer_text"]
        assert "audit_log.md" in b2["answer_text"]
        assert "actions.jsonl" in b2["answer_text"]

        # JSON Audit Log inspection endpoint
        r_aud = client.get("/api/chat/audit-log?scope=all")
        assert r_aud.status_code == 200
        payload = r_aud.json()
        assert payload["storage"]["database"]["engine"] == "PostgreSQL 17 (Supabase)"
        assert payload["storage"]["database"]["total_rows"] > 0
        assert payload["storage"]["documents"]["jsonl_exists"] is True
        assert payload["storage"]["documents"]["audit_markdown_exists"] is True
        assert any(e["action_type"] == "floor_progress_updated" for e in payload["entries"])

        # Download endpoints (md, csv, json)
        r_md = client.get("/api/chat/audit-log/download?format=md")
        assert r_md.status_code == 200
        assert "Amber-Audit-Log.md" in r_md.headers.get("content-disposition", "")
        assert "PostgreSQL 17 (Supabase)" in r_md.text
        assert "floor_progress_updated" in r_md.text

        r_csv = client.get("/api/chat/audit-log/download?format=csv")
        assert r_csv.status_code == 200
        assert "log_id,timestamp" in r_csv.text

        r_json = client.get("/api/chat/audit-log/download?format=json")
        assert r_json.status_code == 200
        parsed = json.loads(r_json.text)
        assert parsed["storage"]["database"]["engine"] == "PostgreSQL 17 (Supabase)"
