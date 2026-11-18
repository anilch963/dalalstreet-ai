from app.agents import fundamental
from tests.agent_fakes import agent_deps as deps
from tests.agent_fakes import agent_inputs as inp
from tests.agent_fakes import raises


async def test_ratios_peer_medians_and_holders_become_metrics() -> None:
    d, tb, _ = deps()
    f = await fundamental.run(inp(), d)
    assert f.status == "ok"
    m = {x.name: x for x in f.metrics}
    assert m["pe_ttm"].value == 16.76 and m["pe_ttm"].source == "get_ratios"
    assert m["peer_median_pe_ttm"].value == 22.1
    assert m["promoter_or_insider_pct"].value == 71.79
    assert f.output and f.output["analyses"][0]["valuation_vs_peers"] == "discount"


async def test_fails_without_ratios_and_skips_without_symbol() -> None:
    d, _, llm = deps(get_ratios=raises(RuntimeError("no data")))
    f = await fundamental.run(inp(), d)
    assert f.status == "failed" and "no data" in (f.reason or "")
    assert llm.structured_calls == []
    assert (await fundamental.run(inp(symbols=[]), d)).status == "skipped"
