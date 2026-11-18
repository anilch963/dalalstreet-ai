from app.agents import fii_dii_flow
from tests.agent_fakes import agent_deps as deps
from tests.agent_fakes import agent_inputs as inp


async def test_flow_metrics_from_tools() -> None:
    d, _, _ = deps()
    f = await fii_dii_flow.run(inp(), d)
    assert f.status == "ok"
    m = {x.name: x for x in f.metrics}
    assert m["fii_net_latest"].value == -2000.0 and m["fii_net_latest"].as_of == "2026-11-18"
    assert m["fii_streak_days"].value == 5 and m["fii_net_5d"].unit == "INR crore"


async def test_no_data_is_a_failed_finding() -> None:
    d, _, _ = deps(
        get_fii_dii=lambda days=10: {
            "days_available": 0,
            "rows": [],
            "note": "No FII/DII data ingested yet.",
        }
    )
    f = await fii_dii_flow.run(inp(), d)
    assert f.status == "failed" and "ingested" in (f.reason or "")
