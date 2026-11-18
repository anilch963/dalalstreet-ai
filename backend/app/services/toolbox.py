"""Agent-facing access to MCP tools (CLAUDE.md rule 3: agents use MCP only).

`McpToolbox` keeps ONE persistent MCP session per server. The sessions are owned by a
background task (MCP/anyio transports must be entered and exited in the same task);
request handlers use them concurrently. If a session dies, the next call reconnects.
"""

import asyncio
import json
import logging
from collections.abc import Iterable
from contextlib import AsyncExitStack
from typing import Any, Protocol

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.tools import load_mcp_tools
from mcp import ClientSession

logger = logging.getLogger(__name__)


class ToolCallError(Exception):
    """The MCP tool returned an error result or could not be reached."""


class Toolbox(Protocol):
    async def call(self, name: str, args: dict[str, Any] | None = None) -> Any:
        """Call a tool and return its structured result (dict / list)."""
        ...

    async def langchain_tools(self, names: Iterable[str]) -> list[BaseTool]:
        """LangChain tool objects (for ReAct agents)."""
        ...

    async def aclose(self) -> None:
        """Release connections."""
        ...


def _unwrap(structured: Any) -> Any:
    if isinstance(structured, dict) and set(structured) == {"result"}:
        return structured["result"]
    return structured


class McpToolbox:
    def __init__(self, client: MultiServerMCPClient, servers: Iterable[str]) -> None:
        self.client = client
        self.servers = list(servers)
        self._sessions: dict[str, ClientSession] = {}
        self._tool_server: dict[str, str] = {}
        self._lc_tools: dict[str, BaseTool] = {}
        self._owner: asyncio.Task[None] | None = None
        self._stop = asyncio.Event()
        self._lock = asyncio.Lock()

    # --- session lifecycle (all inside the owner task) ------------------------------
    async def _own(self, ready: asyncio.Event) -> None:
        try:
            async with AsyncExitStack() as stack:
                for server in self.servers:
                    try:
                        session = await stack.enter_async_context(self.client.session(server))
                        for tool in (await session.list_tools()).tools:
                            self._tool_server[tool.name] = server
                        for lc_tool in await load_mcp_tools(session):
                            self._lc_tools[lc_tool.name] = lc_tool
                        self._sessions[server] = session
                    except Exception as exc:  # noqa: BLE001 - one server down != all down
                        logger.warning(
                            "MCP server unavailable", extra={"server": server, "error": repr(exc)}
                        )
                ready.set()
                await self._stop.wait()
        finally:
            self._sessions.clear()
            self._tool_server.clear()
            self._lc_tools.clear()
            ready.set()

    async def _ensure(self) -> None:
        async with self._lock:
            if self._owner is not None and not self._owner.done() and self._sessions:
                return
            await self._shutdown_owner()
            self._stop = asyncio.Event()
            ready = asyncio.Event()
            self._owner = asyncio.create_task(self._own(ready), name="mcp-sessions")
            await ready.wait()
            if not self._sessions:
                raise ToolCallError("no MCP servers reachable")

    async def _shutdown_owner(self) -> None:
        if self._owner is not None and not self._owner.done():
            self._stop.set()
            try:
                await asyncio.wait_for(self._owner, timeout=5)
            except (TimeoutError, Exception):  # noqa: BLE001
                self._owner.cancel()
        self._owner = None

    async def aclose(self) -> None:
        async with self._lock:
            await self._shutdown_owner()

    # --- public API ---------------------------------------------------------------------
    async def call(self, name: str, args: dict[str, Any] | None = None) -> Any:
        for attempt in (1, 2):
            await self._ensure()
            server = self._tool_server.get(name)
            if server is None:
                raise ToolCallError(f"tool {name!r} not available")
            try:
                result = await self._sessions[server].call_tool(name, args or {})
                break
            except Exception as exc:  # noqa: BLE001 - dead session: reconnect once
                if attempt == 2:
                    raise ToolCallError(f"{name} failed: {exc}") from exc
                logger.warning("MCP session failed; reconnecting", extra={"server": server})
                async with self._lock:
                    await self._shutdown_owner()
        if result.isError:
            text = " ".join(getattr(c, "text", "") for c in result.content)
            raise ToolCallError(text or f"{name} returned an error")
        if result.structuredContent is not None:
            return _unwrap(result.structuredContent)
        texts = [getattr(c, "text", "") for c in result.content]
        try:
            parsed = [json.loads(t) for t in texts]
        except json.JSONDecodeError:
            return "\n".join(texts)
        return parsed[0] if len(parsed) == 1 else parsed

    async def langchain_tools(self, names: Iterable[str]) -> list[BaseTool]:
        await self._ensure()
        return [self._lc_tools[n] for n in names if n in self._lc_tools]
