from app.agents import global_macro
from tests.agent_fakes import agent_deps as deps
from tests.agent_fakes import agent_inputs as inp
from tests.agent_fakes import raises


async def test_quotes_metrics_and_picked_headlines() -> None:
    d, _, _ = deps()
    f = await global_macro.run(inp(), d)
    assert f.status == "ok" and f.output
    m = {x.name: x.value for x in f.metrics}
    assert m["brent_level"] == 91.78 and m["sp500_change_pct"] == -1.026
    assert f.output["headlines"][0]["url"] == "https://news.test/11"
    assert f.output["risk_tone"] == "risk_off"


async def test_fails_without_global_quotes() -> None:
    d, _, _ = deps(get_global_indices=raises(RuntimeError("yahoo down")))
    assert (await global_macro.run(inp(), d)).status == "failed"
