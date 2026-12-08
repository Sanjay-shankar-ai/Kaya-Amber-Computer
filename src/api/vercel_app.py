"""Vercel ASGI entrypoint exposing top-level `app` cleanly while preserving lazy `create_app` for tests."""
from __future__ import annotations

import os

os.environ.setdefault("MCP_STATELESS_HTTP", "true")

from src.api.app import create_app

app = create_app()
