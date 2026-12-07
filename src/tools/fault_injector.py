"""File-backed transient fault injector for Stage 2 / Challenge 1.3 resilience testing."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class TransientToolError(RuntimeError):
    """Recoverable transient tool/network error that should trigger bounded retries."""


def _fault_file(data_dir: Path | str) -> Path:
    return Path(data_dir) / ".injected_faults.json"


def inject_fault(
    data_dir: Path | str,
    target_tool: str,
    fail_times: int = 1,
    error_message: str = "Simulated transient tool failure (HTTP 503)",
) -> None:
    path = _fault_file(data_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    current: dict[str, Any] = {}
    if path.exists():
        try:
            current = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            current = {}
    existing = current.get(target_tool, {"remaining": 0, "error_message": error_message})
    current[target_tool] = {
        "remaining": int(existing.get("remaining", 0)) + int(fail_times),
        "error_message": error_message,
    }
    path.write_text(json.dumps(current, indent=2), encoding="utf-8")


def clear_faults(data_dir: Path | str) -> None:
    path = _fault_file(data_dir)
    if path.exists():
        path.unlink()


def maybe_raise_fault(data_dir: Path | str, tool_name: str) -> None:
    path = _fault_file(data_dir)
    if not path.exists():
        return
    try:
        current = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return
    entry = current.get(tool_name)
    if not entry or int(entry.get("remaining", 0)) <= 0:
        return
    entry["remaining"] = int(entry["remaining"]) - 1
    msg = str(entry.get("error_message", f"Simulated transient failure in {tool_name}"))
    if entry["remaining"] <= 0:
        current.pop(tool_name, None)
    else:
        current[tool_name] = entry
    path.write_text(json.dumps(current, indent=2), encoding="utf-8")
    raise TransientToolError(msg)
