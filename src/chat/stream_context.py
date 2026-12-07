"""Thread-local live streaming callback context for incremental SSE emission without altering REST contracts."""
from __future__ import annotations

import threading
from typing import Any, Callable, Optional

_TLS = threading.local()


def set_stream_emitter(fn: Optional[Callable[[str, dict[str, Any]], None]]) -> None:
    _TLS.emitter = fn


def get_stream_emitter() -> Optional[Callable[[str, dict[str, Any]], None]]:
    return getattr(_TLS, "emitter", None)


def emit_stream_event(event_name: str, payload: dict[str, Any]) -> None:
    fn = getattr(_TLS, "emitter", None)
    if fn is not None:
        try:
            fn(event_name, payload)
        except Exception:
            pass
