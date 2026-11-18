from app.agents import india_news
from tests.agent_fakes import agent_deps as deps
from tests.agent_fakes import agent_inputs as inp


async def test_headlines_come_from_tool_by_index() -> None:
    d, tb, _ = deps()
    f = await india_news.run(inp(), d)
    assert f.status == "ok" and f.output
    h = f.output["headlines"]
    assert h[0]["title"] == "TCS wins $2 billion deal from European bank"
    assert h[0]["url"] == "https://news.test/0" and h[0]["why_it_matters"] == "deal"
    assert f.citations[0].url == "https://news.test/0"
    assert tb.called("search_news")[0]["symbol"] == "TCS"


async def test_sector_and_market_queries() -> None:
    d, tb, _ = deps()
    await india_news.run(inp(symbols=[]), d)
    assert tb.called("search_news")[-1]["sector"] == "Information Technology"
    await india_news.run(inp(symbols=[], sector=None), d)
    assert "query" not in tb.called("search_news")[-1]


async def test_no_news_is_ok_without_llm() -> None:
    d, _, llm = deps(search_news=lambda **k: {"items": []})
    f = await india_news.run(inp(), d)
    assert f.status == "ok" and f.output and f.output["headlines"] == []
    assert llm.structured_calls == []
