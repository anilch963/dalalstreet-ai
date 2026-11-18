"""Toolbox that calls FastMCP servers in-process (same tool contracts, no SSE hop).

Used by evals and scripts; the API uses McpToolbox over SSE.
"""

import json
from collections.abc import Iterable, Sequence
from typing import Any

from langchain_core.tools import BaseTool, StructuredTool
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from app.services.toolbox import ToolCallError, _unwrap


class InProcessToolbox:
    def __init__(self, servers: Sequence[FastMCP]) -> None:
        self.servers = list(servers)
        self._index: dict[str, tuple[FastMCP, Any]] | None = None

    async def _tools(self) -> dict[str, tuple[FastMCP, Any]]:
        if self._index is None:
            self._index = {}
            for srv in self.servers:
                for tool in await srv.list_tools():
                    self._index[tool.name] = (srv, tool)
        return self._index

    async def call(self, name: str, args: dict[str, Any] | None = None) -> Any:
        tools = await self._tools()
        if name not in tools:
            raise ToolCallError(f"tool {name!r} not available")
        srv, _ = tools[name]
        try:
            result = await srv.call_tool(name, args or {})
        except ToolError as exc:
            raise ToolCallError(str(exc)) from exc
        structured = result[1] if isinstance(result, tuple) else None
        if structured is not None:
            return _unwrap(structured)
        texts = [
            getattr(c, "text", "") for c in (result[0] if isinstance(result, tuple) else result)
        ]
        try:
            return json.loads(texts[0]) if len(texts) == 1 else [json.loads(t) for t in texts]
        except (json.JSONDecodeError, IndexError):
            return "\n".join(texts)

    async def langchain_tools(self, names: Iterable[str]) -> list[BaseTool]:
        tools = await self._tools()
        out: list[BaseTool] = []
        for n in names:
            if n not in tools:
                continue
            _, meta = tools[n]

            async def run(_name: str = n, **kwargs: Any) -> str:
                try:
                    return json.dumps(await self.call(_name, kwargs), default=str)
                except ToolCallError as exc:
                    return f"Error: {exc}"

            out.append(
                StructuredTool.from_function(
                    coroutine=run,
                    name=n,
                    description=meta.description or n,
                    args_schema=meta.inputSchema,
                )
            )
        return out

    async def aclose(self) -> None:
        return None


def all_servers() -> list[FastMCP]:
    from mcp_servers.filings.server import mcp as filings
    from mcp_servers.flows.server import mcp as flows
    from mcp_servers.fundamentals.server import mcp as fundamentals
    from mcp_servers.market_data.server import mcp as market_data
    from mcp_servers.news.server import mcp as news
    from mcp_servers.technicals.server import mcp as technicals

    return [market_data, technicals, flows, news, fundamentals, filings]
