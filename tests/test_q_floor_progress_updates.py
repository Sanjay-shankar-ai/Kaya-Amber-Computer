"""Tests for natural-language floor completion updates & live Project View / report sync."""
from __future__ import annotations

import json
from pathlib import Path

from starlette.testclient import TestClient

from src.api.app import create_app
from src.chat.floor_progress import parse_floor_progress_update
from src.chat.intent_router import _extract_target, _heuristic_classify


def test_parse_floor_progress_update_handles_natural_variants_and_rejects_questions() -> None:
    cmd1 = parse_floor_progress_update("the 3rd floor has been completed till 60% update it")
    assert cmd1 is not None and cmd1.is_valid
    assert cmd1.floor_id == "FLR-03"
    assert cmd1.pct_complete == 60.0

    cmd2 = parse_floor_progress_update("3rd floor is completed fully")
    assert cmd2 is not None and cmd2.is_valid
    assert cmd2.floor_id == "FLR-03"
    assert cmd2.pct_complete == 100.0

    cmd3 = parse_floor_progress_update("fourth floor completed till 75%")
    assert cmd3 is not None and cmd3.is_valid
    assert cmd3.floor_id == "FLR-04"
    assert cmd3.pct_complete == 75.0

    cmd4 = parse_floor_progress_update("rooftop is completed fully")
    assert cmd4 is not None and cmd4.is_valid
    assert cmd4.floor_id == "FLR-ROOF"
    assert cmd4.pct_complete == 100.0

    cmd5 = parse_floor_progress_update("set FLR-05 to 30%")
    assert cmd5 is not None and cmd5.is_valid
    assert cmd5.floor_id == "FLR-05"
    assert cmd5.pct_complete == 30.0

    # Questions must NOT mutate state
    for q in (
        "Floor 3 status",
        "Is the 3rd floor 100% complete?",
        "How much is the 3rd floor completed?",
        "Which floors are built?",
        "Why is Floor 3 only 55% complete?",
        "Generate comparison report for vendors",
    ):
        assert parse_floor_progress_update(q) is None, f"Should not treat question as update: {q}"

    # Invalid floor or invalid percentage
    bad_floor = parse_floor_progress_update("Floor 9 is completed 50%")
    assert bad_floor is not None and not bad_floor.is_valid

    bad_pct = parse_floor_progress_update("Floor 3 is completed 150%")
    assert bad_pct is not None and not bad_pct.is_valid

    # Ordinal floor extraction also works for read queries
    assert _extract_target("check 3rd floor status") == "FLR-03"
    assert _heuristic_classify("check 3rd floor status").intent == "floor_product_question"


def test_chat_floor_progress_update_syncs_building_view_detail_and_reports(isolated_settings) -> None:
    isolated_settings.llm_validate_models_on_startup = False
    isolated_settings.llm_provider = "mock"
    app = create_app(settings=isolated_settings)

    with TestClient(app) as client:
        baseline_floors_path = isolated_settings.data_dir / "floors.json"
        baseline_fl3_disk = next(
            f for f in json.loads(baseline_floors_path.read_text(encoding="utf-8")) if f["floor_id"] == "FLR-03"
        )
        assert float(baseline_fl3_disk["pct_complete"]) == 55.0

        # 1. Baseline check
        init_sum = client.get("/api/project/summary").json()
        assert init_sum["floors_built"] == 2
        assert init_sum["floors_in_progress"] == 1
        base_overall = float(init_sum["overall_completion_pct"])

        # 2. Partial floor update ("the 3rd floor has been completed till 60% update it")
        r1 = client.post(
            "/api/chat/query",
            json={"query": "the 3rd floor has been completed till 60% update it", "use_llm": False},
        )
        assert r1.status_code == 200
        b1 = r1.json()
        assert b1["highlight_target"]["id"] == "FLR-03"
        assert str(b1.get("scope_note") or "").startswith("floor_progress_updated")
        assert "55%" in b1["answer_text"] and "60%" in b1["answer_text"]

        fls_after_60 = {f["floor_id"]: f for f in client.get("/api/project/floors").json()}
        assert fls_after_60["FLR-03"]["pct_complete"] == 60.0
        assert fls_after_60["FLR-03"]["status"] == "IN_PROGRESS"

        sum_60 = client.get("/api/project/summary").json()
        assert sum_60["floors_built"] == 2
        assert float(sum_60["overall_completion_pct"]) > base_overall

        # 3. Complete 3rd floor fully ("3rd floor is completed fully")
        r2 = client.post(
            "/api/chat/query",
            json={"query": "3rd floor is completed fully", "use_llm": False},
        )
        assert r2.status_code == 200
        b2 = r2.json()
        assert b2["highlight_target"]["id"] == "FLR-03"
        assert "100%" in b2["answer_text"] and "Built" in b2["answer_text"]

        fl3_detail = client.get("/api/floors/FLR-03").json()
        assert fl3_detail["pct_complete"] == 100.0
        assert fl3_detail["status"] == "BUILT"
        assert fl3_detail["plain_status"] == "Built"
        assert fl3_detail["work_remaining"] == []
        assert fl3_detail["delay_count"] == 0

        sum_built = client.get("/api/project/summary").json()
        assert sum_built["floors_built"] == 3
        assert sum_built["floors_in_progress"] == 0

        # 4. Update Floor 4 from Remaining (10%) -> In progress (75%)
        r3 = client.post(
            "/api/chat/query",
            json={"query": "Floor 4 has been completed till 75% update it", "use_llm": False},
        )
        assert r3.status_code == 200
        assert r3.json()["highlight_target"]["id"] == "FLR-04"

        fls_after_f4 = {f["floor_id"]: f for f in client.get("/api/project/floors").json()}
        assert fls_after_f4["FLR-04"]["pct_complete"] == 75.0
        assert fls_after_f4["FLR-04"]["status"] == "IN_PROGRESS"
        assert fls_after_f4["FLR-04"]["plain_status"] == "In progress"

        # 5. Follow-up question reads updated Floor 3 completion (100%)
        r_read = client.post(
            "/api/chat/query",
            json={"query": "check 3rd floor status", "use_llm": False},
        )
        assert r_read.status_code == 200
        assert "100%" in r_read.json()["answer_text"]

        # 6. Executive Report JSON reconciles 1:1 with updated Project View
        rep = client.get("/api/jobs/CHAT-ALPHA-MAIN/report?format=json&use_llm=false&force=true").json()
        assert rep["work_completed"]["floors_built"] == 3
        assert rep["work_completed"]["floors_in_progress"] == 1
        assert rep["work_completed"]["overall_actual_pct"] == client.get("/api/project/summary").json()["overall_completion_pct"]

        # 7. Baseline floors.json file on disk was NOT mutated
        fl3_still_disk = next(
            f for f in json.loads(baseline_floors_path.read_text(encoding="utf-8")) if f["floor_id"] == "FLR-03"
        )
        assert float(fl3_still_disk["pct_complete"]) == 55.0
