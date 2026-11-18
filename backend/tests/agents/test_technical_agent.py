from app.agents import technical
from app.agents.base import AgentDeps
from app.schemas.technical import TechnicalAnalysis
from tests.agent_fakes import FakeLLM, FakeToolbox, market_handlers, tool_call

STRUCTURED = TechnicalAnalysis(
    symbol="TCS",
    trend="uptrend",
    momentum="positive",
    signals=["RSI14 above 50"],
    key_levels="Support near the pivot",
    summary="Uptrend intact.",
)


def inputs() -> dict[str, object]:
    return {
        "query": "TCS technicals",
        "intent": "stock_technical",
        "entities": {"symbols": ["TCS"], "timeframe": "short_term"},
    }


async def test_react_agent_calls_tools_and_records_evidence() -> None:
    tb = FakeToolbox(market_handlers())
    llm = FakeLLM(
        structured={"TechnicalAnalysis": STRUCTURED},
        script=[
            tool_call("compute_indicators", {"symbol": "TCS"}, "c1"),
            tool_call("support_resistance", {"symbol": "TCS"}, "c2"),
            "Done.",
        ],
    )
    f = await technical.run(inputs(), AgentDeps(toolbox=tb, llm=llm))
    assert f.status == "ok", f.reason
    assert [n for n, _ in tb.calls] == ["compute_indicators", "support_resistance"]
    assert f.output and f.output["analyses"][0]["trend"] == "uptrend"
    rsi = next(m for m in f.metrics if m.name == "rsi14")
    assert rsi.value == f.evidence["compute_indicators:TCS"]["rsi14"]
    assert {"pivot", "r1", "s1"} <= {m.name for m in f.metrics}


async def test_numbers_still_come_from_tools_when_llm_skips_them() -> None:
    tb = FakeToolbox(market_handlers())
    llm = FakeLLM(structured={"TechnicalAnalysis": STRUCTURED}, script=["No tools needed."])
    f = await technical.run(inputs(), AgentDeps(toolbox=tb, llm=llm))
    assert f.status == "ok"
    assert {n for n, _ in tb.calls} == {"compute_indicators", "support_resistance"}
    assert any(m.name == "ema20" for m in f.metrics)


async def test_skipped_without_target() -> None:
    f = await technical.run(
        {"query": "x", "intent": "general", "entities": {"symbols": []}},
        AgentDeps(toolbox=FakeToolbox({}), llm=FakeLLM()),
    )
    assert f.status == "skipped"
