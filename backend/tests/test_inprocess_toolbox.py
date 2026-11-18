from typing import Any

import pytest

from app.services.cache import RedisCache
from app.services.inprocess_toolbox import InProcessToolbox
from app.services.toolbox import ToolCallError
from mcp_servers.market_data.server import mcp as market
from mcp_servers.technicals.server import mcp as technicals
from tests.fakes import FakeProvider, FakeRedis, InMemoryRepo, make_bars


@pytest.fixture
def toolbox(mcp_deps: Any) -> InProcessToolbox:
    from datetime import UTC, datetime, timedelta

    bars = make_bars(300, start=datetime.now(UTC).date() - timedelta(days=420))
    mcp_deps.override(
        provider=FakeProvider({"TCS": bars}), repo=InMemoryRepo(), cache=RedisCache(FakeRedis())
    )
    return InProcessToolbox([market, technicals])


async def test_call_returns_structured_and_maps_errors(toolbox: InProcessToolbox) -> None:
    q = await toolbox.call("get_quote", {"symbol": "TCS"})
    assert q["symbol"] == "TCS"
    lookup = await toolbox.call("symbol_lookup", {"query": "L&T"})
    assert lookup[0]["symbol"] == "LT"  # list results unwrapped
    with pytest.raises(ToolCallError, match="symbol_lookup"):
        await toolbox.call("get_quote", {"symbol": "NOPE"})
    with pytest.raises(ToolCallError, match="not available"):
        await toolbox.call("missing_tool")


async def test_langchain_tools_use_server_schema(toolbox: InProcessToolbox) -> None:
    [tool] = await toolbox.langchain_tools(["compute_indicators", "unknown"])
    assert tool.name == "compute_indicators" and "symbol" in tool.args
    out = await tool.ainvoke({"symbol": "TCS"})
    assert '"rsi14"' in out
