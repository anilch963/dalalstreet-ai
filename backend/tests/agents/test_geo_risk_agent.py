from app.agents import geo_risk
from app.schemas.geo_risk import GeoRiskLLM, RegionRiskLLM
from tests.agent_fakes import agent_deps as deps
from tests.agent_fakes import agent_inputs as inp


async def test_exposure_map_drives_regions_and_affected_sectors() -> None:
    d, tb, _ = deps()
    f = await geo_risk.run(inp(), d)
    assert f.status == "ok" and f.output
    assert len(tb.called("search_global_news")) == 2  # IT -> us_trade, us_rates
    risk = f.output["risks"][0]
    assert risk["region"] == "us_trade"
    assert "Information Technology" in risk["affected_sectors"]
    assert "TCS" in risk["affected_symbols"]
    assert risk["headlines"][0]["url"] == "https://news.test/10"


def test_map_loads_and_regions_are_relevant() -> None:
    assert {"middle_east", "us_trade", "china", "monsoon"} <= set(geo_risk.exposure_map())
    assert geo_risk.relevant_regions({"symbols": ["INDIGO"]}) == ["middle_east"]
    assert geo_risk.relevant_regions({"sector": "Nothing"}) == []


async def test_unknown_region_from_llm_is_dropped() -> None:
    d, _, llm = deps()
    llm.structured["GeoRiskLLM"] = GeoRiskLLM(
        risks=[
            RegionRiskLLM(region="atlantis", impact="headwind", severity="high", explanation="x")
        ],
        overall_level="high",
        summary="s",
    )
    f = await geo_risk.run(inp(), d)
    assert f.output and f.output["risks"] == []
