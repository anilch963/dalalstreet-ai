from app.agents import sector
from tests.agent_fakes import agent_deps as deps
from tests.agent_fakes import agent_inputs as inp


async def test_focus_sector_and_stock_vs_sector() -> None:
    d, _, _ = deps()
    f = await sector.run(inp(), d)
    assert f.status == "ok"
    names = {(x.name, x.symbol) for x in f.metrics}
    assert ("sector_avg_change_1d", "Information Technology") in names
    assert ("stock_change_1m", "TCS") in names
    assert ("nifty50_equal_weight_avg_change_1d", None) in names


async def test_market_wide_view_lists_all_sectors() -> None:
    d, _, _ = deps()
    f = await sector.run(inp(symbols=[], sector=None), d)
    got = {x.symbol for x in f.metrics if x.name == "sector_avg_change_1d"}
    assert got == {"Information Technology", "Financial Services"}


def test_pick_sector_matching() -> None:
    sectors = [{"sector": "Information Technology"}, {"sector": "Financial Services"}]
    picked = sector.pick_sector(sectors, "financial services")
    assert picked is not None and picked["sector"] == "Financial Services"
    assert sector.pick_sector(sectors, None) is None
