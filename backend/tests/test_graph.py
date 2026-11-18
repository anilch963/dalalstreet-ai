import asyncio
from typing import Any

from langgraph.checkpoint.memory import InMemorySaver

from app.agents.base import AgentDeps
from app.graph.builder import build_graph
from app.graph.plans import PLANS
from app.schemas.common import Finding, Intent
from app.schemas.market_data import MarketDataAnalysis
from app.schemas.router import RouterLLMOutput
from app.schemas.technical import TechnicalAnalysis
from tests.agent_fakes import (
    FakeLLM,
    FakeToolbox,
    all_structured,
    market_handlers,
    tool_call,
)

DEEP_DIVE = list(PLANS[Intent.STOCK_DEEP_DIVE])


def router_reply(messages: Any) -> RouterLLMOutput:
    text = str(messages[-1].content)
    if "valuation" in text:
        return RouterLLMOutput(intent="stock_technical", uses_previous_context=True)
    return RouterLLMOutput(intent="stock_deep_dive", company_mentions=["TCS"])


def make_deps(timeout: float = 20.0) -> tuple[AgentDeps, FakeLLM, FakeToolbox]:
    llm = FakeLLM(
        structured={
            **all_structured(),
            "RouterLLMOutput": router_reply,
            "MarketDataAnalysis": MarketDataAnalysis(price_action="up", summary="TCS rose."),
            "TechnicalAnalysis": TechnicalAnalysis(
                symbol="TCS",
                trend="uptrend",
                momentum="positive",
                key_levels="k",
                summary="Uptrend.",
            ),
        },
        text="## Summary\nTCS is in an uptrend.",
        script=[tool_call("compute_indicators", {"symbol": "TCS"}, "c1"), "done"],
    )
    tb = FakeToolbox(market_handlers())
    return AgentDeps(toolbox=tb, llm=llm, agent_timeout_s=timeout), llm, tb


async def test_analyse_tcs_end_to_end() -> None:
    deps, _, _ = make_deps()
    graph = build_graph(deps, InMemorySaver())
    cfg = {"configurable": {"thread_id": "t1"}}
    out = await graph.ainvoke({"query": "Analyse TCS"}, cfg)
    assert out["intent"] == "stock_deep_dive"
    assert out["plan"] == DEEP_DIVE
    f = out["findings"]
    assert {a: f[a]["status"] for a in DEEP_DIVE} == dict.fromkeys(DEEP_DIVE, "ok"), {
        a: f[a].get("reason") for a in DEEP_DIVE if f[a]["status"] != "ok"
    }
    report = out["report"]
    assert report["title"] == "TCS — Stock deep dive"
    assert report["markdown"].startswith("## Summary\nTCS is in an uptrend.")
    assert "For educational purposes only. Not investment advice." in report["markdown"]
    assert report["data_gaps"] == []
    assert f["risk_scorer"]["status"] == "ok" and report["risk"]["level"] in (
        "low",
        "moderate",
        "high",
    )
    assert report["guardrail"]["final"] is True and report["guardrail"]["passed"] is True
    assert len(out["history"]) == 1  # appended once, by the guardrail
    assert any(c.get("page") == 4 for c in report["citations"])  # filings [doc, page]
    assert any(m["name"] == "rsi14" for m in report["key_metrics"])


async def test_slow_agent_times_out_without_breaking_the_graph() -> None:
    deps, _, _ = make_deps(timeout=0.05)

    async def slow(inputs: dict[str, Any], d: AgentDeps) -> Finding:
        await asyncio.sleep(1)
        return Finding(agent="technical", status="ok")

    from app.agents import market_data

    graph = build_graph(
        deps, InMemorySaver(), specialists={"market_data": market_data.run, "technical": slow}
    )
    out = await graph.ainvoke({"query": "Analyse TCS"}, {"configurable": {"thread_id": "t2"}})
    tech = out["findings"]["technical"]
    assert tech["status"] == "failed" and "timed out" in tech["reason"]
    assert out["report"] and any(g["agent"] == "technical" for g in out["report"]["data_gaps"])


async def test_follow_up_on_same_thread_resets_findings_and_keeps_history() -> None:
    deps, _, _ = make_deps()
    graph = build_graph(deps, InMemorySaver())
    cfg = {"configurable": {"thread_id": "t3"}}
    await graph.ainvoke({"query": "Analyse TCS"}, cfg)
    out = await graph.ainvoke({"query": "and its valuation?"}, cfg)
    assert out["intent"] == "stock_technical"
    assert out["entities"]["symbols"] == ["TCS"]  # carried over from history
    assert "fundamental" not in out["findings"]  # previous turn's findings were reset
    assert set(out["findings"]) == {"market_data", "technical", "risk_scorer"}
    assert len(out["history"]) == 2
