from datetime import date

import httpx
import pytest

from app.ingest.fii_dii import ingest_fii_dii, parse_fii_dii, parse_fii_dii_csv
from app.ingest.news import (
    SymbolTagger,
    clean_text,
    ingest_news,
    normalize_url,
    parse_feed,
    url_hash,
)
from app.ingest.prices import ingest_prices, start_date_for
from app.repositories.market import SymbolInfo
from app.scripts.seed_symbols import load_local_constituents
from tests.fakes import FakeProvider, InMemoryRepo, make_bars

RSS = b"""<?xml version="1.0"?>
<rss version="2.0"><channel><title>Markets</title>
<item><title>SBI Life shares jump 4% after Q2 beat</title>
  <link>https://example.com/news/sbi-life?utm_source=rss&amp;id=7</link>
  <description><![CDATA[<p>SBI Life &amp; peers rally.</p>]]></description>
  <pubDate>Tue, 17 Nov 2026 10:00:00 +0530</pubDate></item>
<item><title>L&amp;T bags mega order; Reliance Industries, M&amp;M in focus</title>
  <link>https://example.com/news/lt-order/</link>
  <pubDate>Tue, 17 Nov 2026 11:00:00 +0530</pubDate></item>
<item><title>No link here</title></item>
</channel></rss>"""


@pytest.fixture(scope="module")
def symbols() -> list[SymbolInfo]:
    return [
        SymbolInfo(**c.model_dump(), index_membership=["NIFTY 50"])
        for c in load_local_constituents()
    ]


# --- news -------------------------------------------------------------------------


def test_normalize_url_strips_tracking_and_fragments() -> None:
    a = normalize_url("HTTPS://Example.com/a/?utm_source=x&id=1#top")
    assert a == "https://example.com/a?id=1"
    assert url_hash("https://example.com/a?id=1&utm_medium=y") == url_hash(a)


def test_clean_text_repairs_broken_entities() -> None:
    assert clean_text("Market fails to hold on to day#39;s gains") == (
        "Market fails to hold on to day's gains"
    )
    assert clean_text("<b>M&amp;amp;M</b> &amp;#39;ok&amp;#39;") == "M&M 'ok'"
    assert clean_text("Issue #123 stays") == "Issue #123 stays"  # no trailing ';'


def test_parse_feed_cleans_html_and_skips_linkless_items() -> None:
    rows = parse_feed(RSS, "test")
    assert len(rows) == 2
    assert rows[0].summary == "SBI Life & peers rally."
    assert rows[0].url == "https://example.com/news/sbi-life?id=7"
    assert rows[0].published_at is not None and rows[0].published_at.hour == 4  # UTC


def test_tagger_prefers_longest_match(symbols: list[SymbolInfo]) -> None:
    tagger = SymbolTagger(symbols)
    assert tagger.tag("SBI Life shares jump") == ["SBILIFE"]
    assert tagger.tag("SBI raises deposit rates") == ["SBIN"]
    assert tagger.tag("L&T bags order; Reliance Industries, M&M in focus") == [
        "LT",
        "M&M",
        "RELIANCE",
    ]
    assert tagger.tag("Tech Mahindra and Infosys") == ["INFY", "TECHM"]
    assert tagger.tag("a nice bell rang") == []  # 'BEL' is case-sensitive


async def test_ingest_news_dedupes_and_survives_feed_failure(
    symbols: list[SymbolInfo],
) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if "broken" in str(req.url):
            return httpx.Response(503)
        return httpx.Response(200, content=RSS)

    repo = InMemoryRepo(symbols=symbols)
    feeds = {"a": "https://a.test/rss", "b": "https://b.test/rss", "x": "https://broken.test/"}
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        stats = await ingest_news(repo, client, feeds, SymbolTagger(symbols), retry_delay=0)
        assert stats.feeds_ok == 2 and stats.feeds_failed == 1
        assert stats.parsed == 2 and stats.inserted == 2  # same items from 2 feeds
        again = await ingest_news(repo, client, feeds, SymbolTagger(symbols), retry_delay=0)
    assert again.inserted == 0  # already stored
    tagged = {n.title: n.symbols for n in repo.news.values()}
    assert tagged["SBI Life shares jump 4% after Q2 beat"] == ["SBILIFE"]


# --- FII/DII -------------------------------------------------------------------------

NSE_PAYLOAD = [
    {
        "category": "DII **",
        "date": "17-Nov-2026",
        "buyValue": "15,234.10",
        "sellValue": "12,100.55",
        "netValue": "3,133.55",
    },
    {
        "category": "FII/FPI *",
        "date": "17-Nov-2026",
        "buyValue": "11,002.00",
        "sellValue": "13,500.25",
        "netValue": "-2,498.25",
    },
]


def test_parse_fii_dii_payload() -> None:
    row = parse_fii_dii(NSE_PAYLOAD)
    assert row.trade_date == date(2026, 11, 17)
    assert row.fii_net == -2498.25 and row.dii_net == 3133.55 and row.dii_buy == 15234.10


def test_parse_fii_dii_csv_derives_net() -> None:
    rows = parse_fii_dii_csv(
        "date,fii_buy,fii_sell,fii_net,dii_buy,dii_sell,dii_net\n" "17-11-2026,100,150,,200,120,\n"
    )
    assert rows[0].fii_net == -50 and rows[0].dii_net == 80 and rows[0].source == "csv"


async def test_ingest_fii_dii_retries_then_succeeds() -> None:
    api_calls = 0

    def handler(req: httpx.Request) -> httpx.Response:
        nonlocal api_calls
        if req.url.path.startswith("/api/"):
            api_calls += 1
            return httpx.Response(403) if api_calls == 1 else httpx.Response(200, json=NSE_PAYLOAD)
        return httpx.Response(200, text="<html/>")

    repo = InMemoryRepo()
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        result = await ingest_fii_dii(repo, client, retries=3, base_delay=0)
    assert result == {"status": "ok", "trade_date": "2026-11-17"}
    assert api_calls == 2 and date(2026, 11, 17) in repo.fii_dii_rows


async def test_ingest_fii_dii_fails_gracefully() -> None:
    transport = httpx.MockTransport(lambda req: httpx.Response(403))
    repo = InMemoryRepo()
    async with httpx.AsyncClient(transport=transport) as client:
        result = await ingest_fii_dii(repo, client, retries=2, base_delay=0)
    assert result["status"] == "failed" and "403" in result["reason"]
    assert repo.fii_dii_rows == {}


# --- prices ----------------------------------------------------------------------------


def test_start_date_backfill_vs_incremental() -> None:
    today = date(2026, 11, 18)
    assert start_date_for(None, today, 2) == date(2024, 11, 17)
    assert start_date_for(date(2026, 11, 17), today, 2) == date(2026, 11, 12)


async def test_ingest_prices_backfills_new_and_reports_failures() -> None:
    bars = make_bars(600, start=date(2024, 6, 3))
    provider = FakeProvider({"TCS": bars, "INFY": bars})
    repo = InMemoryRepo(ohlcv={"INFY": bars[:-3]})
    today = bars[-1].date
    stats = await ingest_prices(provider, repo, ["TCS", "INFY", "GONE"], today, backfill_years=2)
    assert stats.ok == 2 and stats.failed == 1 and "GONE" in stats.errors
    assert stats.backfilled == ["TCS"]
    assert await repo.max_ohlcv_date("INFY") == today
    tcs_start = min(repo.ohlcv["TCS"])
    assert (today - tcs_start).days <= 2 * 365 + 1
