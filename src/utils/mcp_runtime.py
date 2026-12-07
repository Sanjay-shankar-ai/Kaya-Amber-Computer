"""Shared runtime helpers for running Amber MCP servers over stdio or always-on Streamable HTTP."""
from __future__ import annotations

import hmac
import os
from typing import Any, Optional

from mcp.server.auth.provider import AccessToken, TokenVerifier
from mcp.server.auth.settings import AuthSettings
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import JSONResponse


def _split_csv_env(name: str) -> list[str]:
    raw = os.getenv(name, "").strip()
    if not raw:
        return []
    return [item.strip() for item in raw.split(",") if item.strip()]


def build_transport_security() -> TransportSecuritySettings:
    """Configure Host/Origin validation for Docker service names and public HTTPS proxies.

    FastMCP locks `allowed_hosts` to localhost when initialized with default host `127.0.0.1`,
    which causes HTTP 421 inside Docker networks or behind reverse proxies. When `MCP_ALLOWED_HOSTS`
    is provided, enforce those hosts explicitly (plus localhost for Docker healthchecks); otherwise
    allow proxied Host headers safely.
    """
    hosts = _split_csv_env("MCP_ALLOWED_HOSTS")
    origins = _split_csv_env("MCP_ALLOWED_ORIGINS")
    if hosts:
        merged_hosts = list(dict.fromkeys(["127.0.0.1:*", "localhost:*", *hosts]))
        return TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=merged_hosts,
            allowed_origins=origins or ["*"],
        )
    return TransportSecuritySettings(enable_dns_rebinding_protection=False)


class StaticBearerTokenVerifier(TokenVerifier):
    """Constant-time bearer token verifier driven by `MCP_AUTH_TOKEN`."""

    def __init__(self, expected_token: str) -> None:
        self._expected = expected_token

    async def verify_token(self, token: str) -> Optional[AccessToken]:
        if hmac.compare_digest(token.encode("utf-8"), self._expected.encode("utf-8")):
            return AccessToken(
                token=token,
                client_id="external-mcp-client",
                scopes=["mcp:tools"],
            )
        return None


def build_optional_auth(
    *,
    public_url_env: str = "MCP_PUBLIC_URL",
    token_env: str = "MCP_AUTH_TOKEN",
) -> tuple[Optional[TokenVerifier], Optional[AuthSettings]]:
    """Return `(token_verifier, auth_settings)` when `MCP_AUTH_TOKEN` is set, else `(None, None)`."""
    token = os.getenv(token_env, "").strip()
    if not token:
        return None, None
    public_url = os.getenv(public_url_env, "http://127.0.0.1:8100").strip().rstrip("/")
    verifier = StaticBearerTokenVerifier(token)
    auth_settings = AuthSettings(
        issuer_url=public_url,  # type: ignore[arg-type]
        resource_server_url=f"{public_url}/mcp",  # type: ignore[arg-type]
        validate_token_resource=False,
        required_scopes=["mcp:tools"],
    )
    return verifier, auth_settings


def register_health_route(mcp: FastMCP[Any], service_name: str) -> None:
    """Expose unauthenticated `GET /health` on Streamable HTTP MCP servers for container healthchecks."""

    @mcp.custom_route("/health", methods=["GET"])
    async def _health_check(_request: Request) -> JSONResponse:
        return JSONResponse({"status": "ok", "service": service_name})


def run_mcp_server(
    mcp: FastMCP[Any],
    *,
    transport: str,
    host: str,
    port: int,
    stateless: Optional[bool] = None,
) -> None:
    """Start an MCP server cleanly in either `stdio` or `streamable-http` mode."""
    if transport == "http":
        mcp.settings.host = host
        mcp.settings.port = port
        mcp.settings.transport_security = build_transport_security()
        env_stateless = os.getenv("MCP_STATELESS_HTTP", "").strip().lower() in ("1", "true", "yes")
        if stateless is not None:
            mcp.settings.stateless_http = stateless
        elif env_stateless:
            mcp.settings.stateless_http = True
        mcp.run(transport="streamable-http")
    else:
        mcp.run(transport="stdio")
