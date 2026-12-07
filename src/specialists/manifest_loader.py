"""Dynamic manifest-driven specialist loader and MCP client bridge (langchain-mcp-adapters)."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, Field


class MCPToolSpec(BaseModel):
    name: str
    description: str
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema_ref: Optional[str] = None


class TransportConfig(BaseModel):
    mode: str = "stdio"
    command: str = "python"
    args: list[str] = Field(default_factory=list)
    http_url_env: Optional[str] = None


class SpecialistManifest(BaseModel):
    specialist_id: str
    display_name: str
    version: str = "1.0.0"
    description: str
    transport: TransportConfig
    mcp_tools: list[MCPToolSpec]
    domain_tags: list[str] = Field(default_factory=list)
    entity_types: list[str] = Field(default_factory=list)
    conflict_dimensions: list[str] = Field(default_factory=list)
    side_effects: bool = False
    default_timeout_sec: int = 45


class SpecialistRegistry:
    """Discovers specialists from manifests/*.json and calls them via MCP (langchain-mcp-adapters)."""

    def __init__(
        self,
        manifests_dir: Path | str,
        data_dir: Path | str,
        transport_mode: str = "stdio",
        project_root: Optional[Path] = None,
    ) -> None:
        self.manifests_dir = Path(manifests_dir)
        self.data_dir = Path(data_dir).resolve()
        self.transport_mode = transport_mode
        self.project_root = (project_root or Path(os.getcwd())).resolve()
        self._manifests: dict[str, SpecialistManifest] = {}
        self.reload()

    def reload(self) -> None:
        self._manifests.clear()
        if not self.manifests_dir.exists():
            return
        for fp in sorted(self.manifests_dir.glob("*.json")):
            data = json.loads(fp.read_text(encoding="utf-8"))
            m = SpecialistManifest.model_validate(data)
            self._manifests[m.specialist_id] = m

    def list_manifests(self) -> list[SpecialistManifest]:
        return list(self._manifests.values())

    def get(self, specialist_id: str) -> Optional[SpecialistManifest]:
        return self._manifests.get(specialist_id)

    def find_by_tool(self, tool_name: str) -> Optional[SpecialistManifest]:
        for m in self._manifests.values():
            for t in m.mcp_tools:
                if t.name == tool_name:
                    return m
        return None

    def render_manifest_catalog(self) -> str:
        """Compact catalog injected into Planner & Router prompts so new manifests work without code edits."""
        lines = []
        for m in self._manifests.values():
            tools_desc = []
            for t in m.mcp_tools:
                req = t.input_schema.get("required", [])
                props = list(t.input_schema.get("properties", {}).keys())
                tools_desc.append(
                    f"    * tool='{t.name}' (args={props}, required={req}, returns={t.output_schema_ref}): {t.description}"
                )
            lines.append(
                f"- specialist_id='{m.specialist_id}' ({m.display_name})\n"
                f"  description: {m.description}\n"
                f"  tags: {', '.join(m.domain_tags)} | conflict_dimensions: {', '.join(m.conflict_dimensions)}\n"
                + "\n".join(tools_desc)
            )
        return "\n".join(lines)

    def _build_mcp_connection(self, manifest: SpecialistManifest) -> dict[str, Any]:
        if self.transport_mode == "http" and manifest.transport.http_url_env:
            url = os.getenv(manifest.transport.http_url_env)
            if url:
                return {"transport": "streamable_http", "url": url}

        # Default: independent MCP server subprocess over stdio using the active venv Python
        cmd = sys.executable if manifest.transport.command in ("python", "python3") else manifest.transport.command
        env = dict(os.environ)
        env["DATA_DIR"] = str(self.data_dir)
        env["PYTHONPATH"] = str(self.project_root) + (
            os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else ""
        )
        return {
            "transport": "stdio",
            "command": cmd,
            "args": list(manifest.transport.args),
            "cwd": str(self.project_root),
            "env": env,
        }

    async def acall_specialist(
        self,
        specialist_id: str,
        tool_name: Optional[str],
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Invoke a specialist MCP tool through langchain-mcp-adapters MultiServerMCPClient."""
        from langchain_mcp_adapters.client import MultiServerMCPClient

        manifest = self.get(specialist_id)
        if manifest is None:
            raise ValueError(f"Unknown specialist_id '{specialist_id}'. Available: {list(self._manifests.keys())}")

        chosen_tool = tool_name or manifest.mcp_tools[0].name
        conn = self._build_mcp_connection(manifest)
        client = MultiServerMCPClient({specialist_id: conn})
        tools = await client.get_tools(server_name=specialist_id)

        tool_obj = next((t for t in tools if t.name == chosen_tool), None)
        if tool_obj is None:
            available = [t.name for t in tools]
            raise ValueError(
                f"Tool '{chosen_tool}' not found on MCP server '{specialist_id}'. Available: {available}"
            )

        call_args = dict(arguments)
        # Ensure active workspace data_dir is passed cleanly if accepted by the tool
        raw = await tool_obj.ainvoke(call_args)
        if isinstance(raw, dict):
            return raw
        if isinstance(raw, list):
            # langchain-mcp-adapters may return content blocks like [{"type": "text", "text": "..."}]
            texts = []
            for item in raw:
                if isinstance(item, dict) and "text" in item:
                    texts.append(str(item["text"]))
                else:
                    texts.append(str(item))
            joined = "\n".join(texts).strip()
            try:
                return json.loads(joined)
            except json.JSONDecodeError:
                return {"raw_text": joined}
        if isinstance(raw, str):
            try:
                return json.loads(raw)
            except json.JSONDecodeError:
                return {"raw_text": raw}
        return {"raw": str(raw)}

    def call_specialist(
        self,
        specialist_id: str,
        tool_name: Optional[str],
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        """Synchronous wrapper safe for calling from LangGraph sync nodes or FastAPI workers."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        if loop and loop.is_running():
            import concurrent.futures

            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                return pool.submit(
                    asyncio.run, self.acall_specialist(specialist_id, tool_name, arguments)
                ).result()
        return asyncio.run(self.acall_specialist(specialist_id, tool_name, arguments))
