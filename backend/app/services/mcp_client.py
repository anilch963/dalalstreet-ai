"""MultiServerMCPClient factory: the ONLY way agents reach data (CLAUDE.md rule 3)."""

from collections.abc import Iterable

from langchain_core.tools import BaseTool
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_mcp_adapters.sessions import SSEConnection

from app.config import get_settings


def server_connections(names: Iterable[str] | None = None) -> dict[str, SSEConnection]:
    servers = get_settings().mcp_servers
    selected = list(servers) if names is None else list(names)
    unknown = [n for n in selected if n not in servers]
    if unknown:
        raise KeyError(f"unknown MCP server(s) {unknown}; configured: {sorted(servers)}")
    return {n: SSEConnection(transport="sse", url=servers[n]) for n in selected}


def get_mcp_client(names: Iterable[str] | None = None) -> MultiServerMCPClient:
    return MultiServerMCPClient(server_connections(names))  # type: ignore[arg-type]


async def load_tools(names: Iterable[str] | None = None) -> list[BaseTool]:
    """LangChain tools for the given MCP servers (all configured servers by default)."""
    return await get_mcp_client(names).get_tools()
