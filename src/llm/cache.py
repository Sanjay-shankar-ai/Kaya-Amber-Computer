"""On-disk deterministic LLM response cache keyed by model + prompt hash (dev/demo mode)."""
from __future__ import annotations

import hashlib
import json
import threading
from pathlib import Path
from typing import Any, Optional

from src.schemas.common import utc_now_iso


class DiskResponseCache:
    """Thread-safe JSON file cache so dev/demo reruns are instant, free, and deterministic."""

    def __init__(self, cache_dir: Path | str, enabled: bool = True) -> None:
        self.cache_dir = Path(cache_dir)
        self.enabled = enabled
        self._lock = threading.Lock()
        if self.enabled:
            try:
                self.cache_dir.mkdir(parents=True, exist_ok=True)
            except OSError:
                self.cache_dir = Path("/tmp/amber/llm_cache")
                try:
                    self.cache_dir.mkdir(parents=True, exist_ok=True)
                except OSError:
                    self.enabled = False

    @staticmethod
    def build_key(
        *,
        provider: str,
        model_name: str,
        system_prompt: str,
        user_prompt: str,
        schema_name: str = "",
        temperature: float = 0.1,
        json_mode: bool = False,
    ) -> str:
        payload = json.dumps(
            {
                "provider": provider,
                "model": model_name,
                "system": system_prompt,
                "user": user_prompt,
                "schema": schema_name,
                "temperature": round(float(temperature), 3),
                "json_mode": bool(json_mode),
            },
            sort_keys=True,
            ensure_ascii=False,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def get(self, key: str) -> Optional[dict[str, Any]]:
        if not self.enabled:
            return None
        fp = self.cache_dir / f"{key}.json"
        if not fp.exists():
            return None
        with self._lock:
            try:
                return json.loads(fp.read_text(encoding="utf-8"))
            except Exception:
                return None

    def set(
        self,
        key: str,
        *,
        text: str,
        actual_model: str,
        prompt_tokens: int,
        completion_tokens: int,
    ) -> None:
        if not self.enabled:
            return
        try:
            self.cache_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            return
        fp = self.cache_dir / f"{key}.json"
        tmp = self.cache_dir / f"{key}.tmp"
        record = {
            "text": text,
            "actual_model": actual_model,
            "prompt_tokens": int(prompt_tokens),
            "completion_tokens": int(completion_tokens),
            "cached_at": utc_now_iso(),
        }
        with self._lock:
            try:
                tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.replace(fp)
            except OSError:
                pass
