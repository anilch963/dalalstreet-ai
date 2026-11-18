"""Every MCP tool, called through FastMCP.call_tool with mocked dependencies."""

from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from app.repositories.market import FiiDiiRow, NewsRow, SymbolInfo
from app.services.cache import RedisCache
from mcp_servers.flows.server import mcp as flows
from mcp_servers.market_data.server import mcp as market
from mcp_servers.news.server import mcp as news
from mcp_servers.technicals.server import mcp as technicals
from tests.fakes import FakeProvider, FakeRedis, InMemoryRepo, make_bars, structured

NIFTY = ["NIFTY 50"]
SYMBOLS = [
    SymbolInfo(
        symbol="RELIANCE", name="Reliance Industries Ltd.", sector="Energy", index_membership=NIFTY
    ),
    SymbolInfo(
        symbol="HDFCBANK",
        name="HDFC Bank Ltd.",
        sector="Financial Services",
        index_membership=NIFTY,
    ),
    SymbolInfo(
        symbol="HDFCLIFE",
        name="HDFC Life Insurance Company Ltd.",
        sector="Financial Services",
        index_membership=NIFTY,
    ),
    SymbolInfo(
        symbol="TCS", name="Tata Consultancy Services Ltd.", sector="IT", index_membership=NIFTY
    ),
]


@pytest.fixture
def deps(mcp_deps: Any) -> Any:
    recent = datetime.now(UTC).date() - timedelta(days=420)  # 300 weekdays ≈ ending today
    bars = make_bars(300, start=recent)
    falling = make_bars(300, start=recent, base=500, drift=-0.5, wave=0.0)
    provider = FakeProvider({"RELIANCE": bars, "NIFTY50": bars, "TCS": falling})
    ohlcv = {"RELIANCE": bars[-2:], "HDFCBANK": falling[-2:], "TCS": falling[-2:]}
    today = datetime.now(UTC)
    repo = InMemoryRepo(
        symbols=SYMBOLS,
        ohlcv=ohlcv,
        fii_dii_rows=[
            FiiDiiRow(
                trade_date=date(2026, 11, 10) + timedelta(days=i),
                fii_net=-100.0 * (i + 1),
                dii_net=150.0,
            )
            for i in range(6)
        ],
        news=[
            NewsRow(
                url_hash="h1",
                url="https://x.test/1",
                title="Reliance Jio tariff hike",
                source="et_markets",
                published_at=today - timedelta(hours=2),
                symbols=["RELIANCE"],
            ),
            NewsRow(
                url_hash="h2",
                url="https://x.test/2",
                title="TCS wins deal",
                source="moneycontrol",
                published_at=today - timedelta(days=20),
                symbols=["TCS"],
            ),
        ],
    )
    mcp_deps.override(provider=provider, repo=repo, cache=RedisCache(FakeRedis()))
    return mcp_deps


# --- market-data ---------------------------------------------------------------------


async def test_get_quote(deps: Any) -> None:
    q = structured(await market.call_tool("get_quote", {"symbol": "reliance.ns"}))
    assert q["symbol"] == "RELIANCE" and q["price"] == make_bars(300)[-1].close


async def test_get_quote_unknown_symbol_suggests_lookup(deps: Any) -> None:
    with pytest.raises(ToolError, match="symbol_lookup"):
        await market.call_tool("get_quote", {"symbol": "NOPE"})


async def test_get_ohlcv_clamps_days_and_accepts_index_names(deps: Any) -> None:
    s = structured(await market.call_tool("get_ohlcv", {"symbol": "NIFTY 50", "days": 100000}))
    assert s["symbol"] == "NIFTY50" and s["bars"]
    start = deps.provider().calls[-1][1][1]
    assert (datetime.now(UTC).date() - start).days <= 3651


async def test_get_index(deps: Any) -> None:
    q = structured(await market.call_tool("get_index", {"name": "nifty"}))
    assert q["symbol"] == "NIFTY50"


async def test_get_market_breadth(deps: Any) -> None:
    b = structured(await market.call_tool("get_market_breadth", {"index": "NIFTY 50"}))
    assert b["advances"] == 1 and b["declines"] == 2 and b["total"] == 3
    assert b["missing"] == ["HDFCLIFE"]
    assert b["top_gainers"][0]["symbol"] == "RELIANCE"
    assert {m["symbol"] for m in b["top_losers"]} == {"HDFCBANK", "TCS"}
    assert b["advance_decline_ratio"] == 0.5


async def test_symbol_lookup_ambiguous_hdfc(deps: Any) -> None:
    matches = structured(await market.call_tool("symbol_lookup", {"query": "hdfc"}))
    assert {m["symbol"] for m in matches[:2]} == {"HDFCBANK", "HDFCLIFE"}
    exact = structured(await market.call_tool("symbol_lookup", {"query": "TCS"}))
    assert exact[0]["symbol"] == "TCS" and exact[0]["score"] == 1.0
    by_name = structured(await market.call_tool("symbol_lookup", {"query": "reliance"}))
    assert by_name[0]["symbol"] == "RELIANCE"


async def test_symbol_lookup_falls_back_to_bundled_list(mcp_deps: Any) -> None:
    mcp_deps.override(repo=InMemoryRepo())  # unseeded DB
    matches = structured(await market.call_tool("symbol_lookup", {"query": "infosys"}))
    assert matches[0]["symbol"] == "INFY"


class DownRepo(InMemoryRepo):
    async def list_symbols(self, index: str | None = None) -> list[SymbolInfo]:
        raise OSError("connection refused")

    async def fii_dii(self, days: int) -> list[FiiDiiRow]:
        raise OSError("connection refused")


async def test_db_outage_flows_error_but_market_tools_fall_back(mcp_deps: Any) -> None:
    bars = make_bars(30, start=datetime.now(UTC).date() - timedelta(days=45))
    mcp_deps.override(
        repo=DownRepo(),
        provider=FakeProvider({"TCS": bars, "INFY": bars}),
        cache=RedisCache(FakeRedis()),
    )
    with pytest.raises(ToolError, match="Database unavailable"):
        await flows.call_tool("get_fii_dii", {})
    b = structured(await market.call_tool("get_market_breadth", {}))
    assert b["source"] == "provider_ohlcv" and b["total"] == 2  # bundled NIFTY 50 list
    assert len(b["missing"]) == 48
    matches = structured(await market.call_tool("symbol_lookup", {"query": "TCS"}))
    assert matches[0]["symbol"] == "TCS"  # bundled fallback


async def test_sector_performance_groups_and_filters(deps: Any) -> None:
    sp = structured(await market.call_tool("sector_performance", {}))
    names = {s["sector"] for s in sp["sectors"]}
    assert {"Energy", "Financial Services", "IT"} <= names
    fin = next(s for s in sp["sectors"] if s["sector"] == "Financial Services")
    assert [m["symbol"] for m in fin["members"]] == ["HDFCBANK"]
    assert fin["members"][0]["change_1d_pct"] < 0 and fin["declines_1d"] == 1
    it = structured(await market.call_tool("sector_performance", {"sector": "it"}))
    assert [s["sector"] for s in it["sectors"]] == ["IT"]


async def test_get_global_indices(deps: Any) -> None:
    g = structured(await market.call_tool("get_global_indices", {}))
    assert g[0]["key"] == "brent" and g[0]["unit"] == "USD/bbl"


# --- technicals ------------------------------------------------------------------------


async def test_compute_indicators(deps: Any) -> None:
    snap = structured(await technicals.call_tool("compute_indicators", {"symbol": "RELIANCE"}))
    assert snap["symbol"] == "RELIANCE" and snap["rsi14"] is not None
    assert snap["signals"]["ema20_above_ema50"] is True


async def test_support_resistance(deps: Any) -> None:
    sr = structured(
        await technicals.call_tool(
            "support_resistance", {"symbol": "RELIANCE", "lookback_days": 3650}
        )
    )
    assert sr["symbol"] == "RELIANCE"
    assert {"pivot", "r1", "s1"} <= set(sr["pivots"])
    assert all(s["price"] < sr["close"] for s in sr["supports"])


# --- flows -----------------------------------------------------------------------------


async def test_get_fii_dii(deps: Any) -> None:
    out = structured(await flows.call_tool("get_fii_dii", {"days": 3}))
    assert out["days_available"] == 3
    assert out["rows"][0]["trade_date"] == "2026-11-15"  # newest first
    assert out["fii_net_total"] == -1500.0 and out["dii_net_total"] == 450.0


async def test_get_fii_dii_empty(mcp_deps: Any) -> None:
    mcp_deps.override(repo=InMemoryRepo())
    out = structured(await flows.call_tool("get_fii_dii", {}))
    assert out["days_available"] == 0 and out["note"]


async def test_fii_dii_trend(deps: Any) -> None:
    t = structured(await flows.call_tool("fii_dii_trend", {"days": 30}))
    assert t["days_available"] == 6 and t["fii_streak"] == {"direction": "selling", "days": 6}
    assert t["fii_net_5d"] == -2000.0


# --- news ------------------------------------------------------------------------------


async def test_search_news_by_symbol_and_window(deps: Any) -> None:
    r = structured(await news.call_tool("search_news", {"symbol": "reliance", "days": 7}))
    assert r["count"] == 1 and r["items"][0]["symbols"] == ["RELIANCE"]
    old = structured(await news.call_tool("search_news", {"symbol": "TCS", "days": 7}))
    assert old["count"] == 0  # outside window
    q = structured(await news.call_tool("search_news", {"query": "deal", "days": 30}))
    assert [i["title"] for i in q["items"]] == ["TCS wins deal"]


async def test_search_global_news_fetches_once_then_caches(deps: Any) -> None:
    now = datetime.now(UTC)
    rss = (
        '<?xml version="1.0"?><rss version="2.0"><channel>'
        f"<item><title>Oil jumps on OPEC cut</title><link>https://n.test/a</link>"
        f"<pubDate>{now.strftime('%a, %d %b %Y %H:%M:%S +0000')}</pubDate></item>"
        "</channel></rss>"
    )
    hits = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal hits
        hits += 1
        assert "news.google.com" in str(req.url) and "when%3A3d" not in str(req.url)
        return httpx.Response(200, text=rss)

    deps.override(http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    r1 = structured(await news.call_tool("search_global_news", {"query": "crude oil"}))
    r2 = structured(await news.call_tool("search_global_news", {"query": "crude oil"}))
    assert r1["count"] == 1 and r1["items"][0]["title"] == "Oil jumps on OPEC cut"
    assert r2 == r1 and hits == 1


async def test_search_news_falls_back_to_live_feeds_when_db_down(mcp_deps: Any) -> None:
    class NewsDown(InMemoryRepo):
        async def search_news(self, *a: Any, **k: Any) -> list[NewsRow]:
            raise OSError("db down")

    now = datetime.now(UTC).strftime("%a, %d %b %Y %H:%M:%S +0000")
    rss = (
        '<?xml version="1.0"?><rss version="2.0"><channel>'
        f"<item><title>Infosys bags large deal</title><link>https://n.test/i</link>"
        f"<pubDate>{now}</pubDate></item>"
        f"<item><title>Markets end flat</title><link>https://n.test/m</link>"
        f"<pubDate>{now}</pubDate></item></channel></rss>"
    )
    mcp_deps.override(
        repo=NewsDown(),
        cache=RedisCache(FakeRedis()),
        http=httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(200, text=rss))
        ),
    )
    r = structured(await news.call_tool("search_news", {"symbol": "INFY"}))
    assert r["source"] == "live_rss" and [i["title"] for i in r["items"]] == [
        "Infosys bags large deal"
    ]
    assert r["items"][0]["symbols"] == ["INFY"]


async def test_search_news_sector_filter_uses_constituent_tags(deps: Any) -> None:
    repo = deps.repo()
    repo.news["h3"] = NewsRow(
        url_hash="h3",
        url="https://x.test/3",
        title="HDFC Bank NIM",
        source="et",
        published_at=datetime.now(UTC),
        symbols=["HDFCBANK"],
    )
    r = structured(await news.call_tool("search_news", {"sector": "Financial Services"}))
    assert [i["symbols"] for i in r["items"]] == [["HDFCBANK"]]
    with pytest.raises(ToolError, match="Unknown sector"):
        await news.call_tool("search_news", {"sector": "Space mining"})
