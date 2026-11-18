from app.agents import market_data
from app.agents.base import AgentDeps
from app.schemas.market_data import MarketDataAnalysis
from tests.agent_fakes import FakeLLM, FakeToolbox, bars_json, market_handlers, raises

ANALYSIS = MarketDataAnalysis(price_action="up", summary="TCS rose.", observations=["x"])


def inputs(**entities: object) -> dict[str, object]:
    return {
        "query": "Analyse TCS",
        "intent": "stock_deep_dive",
        "entities": {"symbols": ["TCS"], **entities},
    }


def test_price_stats_returns_and_52w_range() -> None:
    bars = bars_json(300)
    stats = market_data.price_stats(bars)
    last = bars[-1]["close"]
    assert stats["return_1w"] == round((last / bars[-6]["close"] - 1) * 100, 2)
    assert stats["high_52w"] == round(max(b["high"] for b in bars[-252:]), 2)
    assert market_data.price_stats(bars[:3])["return_1y"] is None


async def test_run_collects_metrics_from_tools() -> None:
    tb = FakeToolbox(market_handlers())
    llm = FakeLLM(structured={"MarketDataAnalysis": ANALYSIS})
    f = await market_data.run(inputs(), AgentDeps(toolbox=tb, llm=llm))
    assert f.status == "ok" and f.output and f.output["price_action"] == "up"
    names = {(m.name, m.symbol) for m in f.metrics}
    assert {
        ("price", "TCS"),
        ("return_1m", "TCS"),
        ("high_52w", "TCS"),
        ("index_level", "NIFTY50"),
    } <= names
    price = next(m for m in f.metrics if m.name == "price")
    assert price.value == f.evidence["quote:TCS"]["price"] and price.source == "get_quote"


async def test_index_question_uses_breadth() -> None:
    tb = FakeToolbox(market_handlers())
    llm = FakeLLM(structured={"MarketDataAnalysis": ANALYSIS})
    f = await market_data.run(
        {
            "query": "Why did NIFTY move?",
            "intent": "index_move",
            "entities": {"symbols": [], "index": "NIFTY 50"},
        },
        AgentDeps(toolbox=tb, llm=llm),
    )
    assert tb.called("get_market_breadth") and {"advances", "declines"} <= {
        m.name for m in f.metrics
    }


async def test_all_tools_failing_gives_failed_finding_without_llm_call() -> None:
    boom = raises(RuntimeError("down"))
    tb = FakeToolbox({"get_quote": boom, "get_ohlcv": boom, "get_index": boom})
    llm = FakeLLM()
    f = await market_data.run(inputs(), AgentDeps(toolbox=tb, llm=llm))
    assert f.status == "failed" and "down" in (f.reason or "")
    assert llm.structured_calls == []
