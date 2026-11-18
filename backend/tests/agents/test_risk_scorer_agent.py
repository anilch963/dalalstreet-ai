from datetime import date, timedelta
from typing import Any

import pytest

from app.agents import risk_scorer as rs
from app.agents.base import AgentDeps
from tests.agent_fakes import FakeLLM, FakeToolbox, all_structured, market_handlers


def test_component_scoring_rules() -> None:
    t = rs.score_technical(
        {
            "signals": {
                "price_above_ema200": False,
                "trend_strength": "strong",
                "ema20_above_ema50": False,
            },
            "supertrend_direction": "down",
            "rsi14": 25,
        }
    )
    assert t and t.score == 95.0 and "price below EMA200" in t.drivers
    f = rs.score_fundamental(
        {"pe_ttm": 40, "roe_pct": 8, "debt_to_equity": 150}, {"peer_median": {"pe_ttm": 25}}
    )
    assert f and f.score == 90.0
    assert rs.score_fundamental({}, None) is None
    assert rs.score_sentiment(0.5) and rs.score_sentiment(0.5).score == 30.0  # type: ignore[union-attr]
    assert rs.score_volatility(30).score == 55.0  # type: ignore[union-attr]
    assert (
        rs.score_beta(2.0).score == 100.0
    )  # beyond the scale: clamped  # type: ignore[union-attr]
    today = date(2026, 11, 18)
    ev = rs.score_event([{"event": "results", "event_date": "2026-11-21"}], today)
    assert ev.score == 75.0 and "results in 3 day(s)" in ev.drivers[0]
    assert rs.score_event([], today).score == 20.0


def test_composite_renormalises_missing_weights() -> None:
    comps = [
        rs.RiskComponent(name="volatility", score=80, weight=0, drivers=[]),
        rs.RiskComponent(name="event", score=20, weight=0, drivers=[]),
    ]
    score, level = rs.composite(comps, {"volatility": 0.15, "event": 0.15, "technical": 0.7})
    assert score == 50.0 and level == "moderate"
    assert comps[0].weight == 0.5


async def test_run_uses_specialist_evidence_and_risk_metrics() -> None:
    from app.analytics.indicators import compute_indicators
    from tests.fakes import make_bars

    snap = compute_indicators("TCS", make_bars(260)).model_dump(mode="json")
    soon = (date.today() + timedelta(days=2)).isoformat()
    findings: dict[str, Any] = {
        "technical": {"status": "ok", "evidence": {"compute_indicators:TCS": snap}},
        "sentiment": {"status": "ok", "metrics": [{"name": "sentiment_7d", "value": -0.5}]},
        "quarterly_results": {
            "status": "ok",
            "evidence": {"calendar:TCS": {"events": [{"event": "results", "event_date": soon}]}},
        },
    }
    tb = FakeToolbox(market_handlers())
    deps = AgentDeps(toolbox=tb, llm=FakeLLM(structured=all_structured()))
    f = await rs.run(
        {
            "query": "q",
            "intent": "stock_deep_dive",
            "entities": {"symbols": ["TCS"]},
            "findings": findings,
        },
        deps,
    )
    assert f.status == "ok" and f.output
    names = {c["name"] for c in f.output["components"]}
    assert {"technical", "sentiment", "event", "volatility", "beta"} <= names
    assert set(f.output["missing"]) == {"fundamental", "flows"}
    assert not tb.called("results_calendar")  # reused the quarterly_results evidence
    m = {x.name: x.value for x in f.metrics}
    assert m["risk_event"] == 75.0 and m["beta_vs_nifty_1y"] == 0.82
    assert sum(c["weight"] for c in f.output["components"]) == pytest.approx(1.0, abs=1e-3)


async def test_skipped_without_symbol() -> None:
    deps = AgentDeps(toolbox=FakeToolbox({}), llm=FakeLLM())
    f = await rs.run({"query": "q", "intent": "stock_deep_dive", "entities": {}}, deps)
    assert f.status == "skipped"
