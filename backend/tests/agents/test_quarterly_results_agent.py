from app.agents import quarterly_results
from tests.agent_fakes import agent_deps as deps
from tests.agent_fakes import agent_inputs as inp


async def test_latest_quarter_and_calendar_metrics() -> None:
    d, tb, _ = deps()
    f = await quarterly_results.run(inp(), d)
    assert f.status == "ok"
    m = {x.name: x for x in f.metrics}
    assert m["revenue_cr"].value == 73188.0 and m["revenue_cr"].as_of == "Q2 FY27"
    assert "revenue_yoy_pct" not in m  # null in the source: not reported, not invented
    assert m["results_date"].value == "2027-01-09"
    assert tb.called("results_calendar")[0]["symbol"] == "TCS"
