"""Domain handler mixins for QueryDrivenChatService."""
from __future__ import annotations

import hashlib
from datetime import date, timedelta


def add_days(iso: str, days: int) -> str:
    return (date.fromisoformat(iso[:10]) + timedelta(days=days)).isoformat()


def stable_id(prefix: str, key: str) -> str:
    return f"{prefix}-{hashlib.sha256(key.encode('utf-8')).hexdigest()[:8].upper()}"
