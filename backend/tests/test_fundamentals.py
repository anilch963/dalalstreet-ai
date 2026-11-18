from datetime import UTC, date, datetime, timedelta
from typing import Any

import pandas as pd
import pytest
from mcp.server.fastmcp.exceptions import ToolError

from app.ingest.fundamentals import ingest_fundamentals
from app.providers.base import SymbolNotFoundError
from app.providers.fundamentals import (
    CalendarEvent,
    QuarterlyResults,
    QuarterRow,
    Ratios,
    Shareholding,
    events_from_calendar,
    indian_fy,
    quarters_from_frame,
    ratios_from_info,
)
from app.repositories.market import SymbolInfo
from app.services.cache import RedisCache
from mcp_servers.fundamentals.server import mcp as fundamentals
from tests.fakes import FakeRedis, InMemoryRepo, structured


def test_indian_fiscal_year_mapping() -> None:
    assert indian_fy(date(2026, 6, 30)) == (2027, 1)
    assert indian_fy(date(2026, 9, 30)) == (2027, 2)
    assert indian_fy(date(2026, 12, 31)) == (2027, 3)
    assert indian_fy(date(2027, 3, 31)) == (2027, 4)


def test_quarters_yoy_only_when_exact_comparison_exists() -> None:
    cols = [pd.Timestamp(d) for d in ("2026-09-30", "2026-06-30", "2025-06-30")]
    df = pd.DataFrame(
        {
            c: v
            for c, v in zip(
                cols,
                [
                    (7.3e11, 1.4e11, 1.2e11, 38.0),
                    (7.2e11, 1.3e11, 1.1e11, 36.0),
                    (6.3e11, 1.2e11, 1.0e11, 35.0),
                ],
                strict=True,
            )
        },
        index=["Total Revenue", "EBITDA", "Net Income", "Diluted EPS"],
    )
    rows = quarters_from_frame(df)
    assert [r.label for r in rows] == ["Q2 FY27", "Q1 FY27", "Q1 FY26"]
    q2, q1 = rows[0], rows[1]
    assert q2.revenue_cr == 73000.0 and q2.net_profit_cr == 12000.0  # rupees -> crore
    assert q2.revenue_yoy_pct is None  # 2025-09 missing: never fabricated
    assert q2.revenue_qoq_pct == pytest.approx(1.39, abs=0.01)
    assert q1.revenue_yoy_pct == pytest.approx(14.29, abs=0.01)
    assert q2.net_margin_pct == pytest.approx(16.44, abs=0.01)


def test_ratios_units() -> None:
    r = ratios_from_info(
        "TCS",
        {
            "marketCap": 8.65e12,
            "returnOnEquity": 0.4557,
            "dividendYield": 1.99,
            "trailingPE": 16.75,
            "quoteType": "EQUITY",
        },
    )
    assert r.market_cap_cr == 865000.0 and r.roe_pct == 45.57 and r.dividend_yield_pct == 1.99
    legacy = ratios_from_info("X", {"dividendYield": 0.0199})
    assert legacy.dividend_yield_pct == 1.99


def test_events_from_calendar() -> None:
    ev = events_from_calendar(
        "TCS",
        {
            "Earnings Date": [date(2027, 1, 9)],
            "Earnings Average": 40.1,
            "Revenue Average": 7.5e11,
            "Ex-Dividend Date": date(2027, 1, 16),
        },
    )
    assert [(e.event, e.event_date) for e in ev] == [
        ("results", date(2027, 1, 9)),
        ("ex_dividend", date(2027, 1, 16)),
    ]
    assert ev[0].revenue_estimate_avg_cr == 75000.0


# --- fake provider + MCP tools ---------------------------------------------------------


def ratios(sym: str, pe: float, roe: float) -> Ratios:
    return Ratios(symbol=sym, as_of=datetime.now(UTC), pe_ttm=pe, roe_pct=roe, pb=5.0)


class FakeFundamentals:
    name = "fake"

    def __init__(self) -> None:
        self.data = {
            "TCS": ratios("TCS", 25, 45),
            "INFY": ratios("INFY", 22, 30),
            "HCLTECH": ratios("HCLTECH", 20, 24),
        }

    async def get_ratios(self, symbol: str) -> Ratios:
        if symbol not in self.data:
            raise SymbolNotFoundError(symbol)
        return self.data[symbol]

    async def get_quarterly(self, symbol: str) -> QuarterlyResults:
        if symbol != "TCS":
            raise SymbolNotFoundError(symbol)
        q = QuarterRow(
            period_end=date(2026, 9, 30),
            fiscal_year=2027,
            quarter=2,
            label="Q2 FY27",
            revenue_cr=73188.0,
            net_profit_cr=13884.0,
        )
        return QuarterlyResults(symbol=symbol, quarters=[q] * 10)

    async def get_shareholding(self, symbol: str) -> Shareholding:
        return Shareholding(symbol=symbol, promoter_or_insider_pct=71.79, institutions_pct=17.64)

    async def get_events(self, symbol: str) -> list[CalendarEvent]:
        soon = datetime.now(UTC).date() + timedelta(days=5)
        return [CalendarEvent(symbol=symbol, event="results", event_date=soon)]


IT = [
    SymbolInfo(
        symbol=s,
        name=s,
        sector="Information Technology",
        industry="IT Services",
        index_membership=["NIFTY 50"],
    )
    for s in ("TCS", "INFY", "HCLTECH", "WIPRO")
]


@pytest.fixture
def fdeps(mcp_deps: Any) -> Any:
    repo = InMemoryRepo(symbols=IT)
    mcp_deps.override(fundamentals=FakeFundamentals(), repo=repo, cache=RedisCache(FakeRedis()))
    return mcp_deps


async def test_get_ratios_and_not_found(fdeps: Any) -> None:
    r = structured(await fundamentals.call_tool("get_ratios", {"symbol": "tcs"}))
    assert r["pe_ttm"] == 25
    with pytest.raises(ToolError, match="No fundamentals"):
        await fundamentals.call_tool("get_ratios", {"symbol": "NOPE"})


async def test_quarterly_results_persisted_and_limited(fdeps: Any) -> None:
    r = structured(
        await fundamentals.call_tool("get_quarterly_results", {"symbol": "TCS", "quarters": 4})
    )
    assert len(r["quarters"]) == 4
    assert len(fdeps.repo().quarterly["TCS"].quarters) == 10  # full history stored


async def test_peers_same_industry_with_median_and_gaps(fdeps: Any) -> None:
    p = structured(await fundamentals.call_tool("get_peers", {"symbol": "TCS"}))
    assert p["basis"] == "industry: IT Services"
    assert {x["symbol"] for x in p["peers"]} == {"INFY", "HCLTECH"}
    assert p["unavailable"] == ["WIPRO"]
    assert p["peer_median"]["pe_ttm"] == 21.0 and p["target"]["roe_pct"] == 45


async def test_shareholding(fdeps: Any) -> None:
    s = structured(await fundamentals.call_tool("get_shareholding", {"symbol": "TCS"}))
    assert s["promoter_or_insider_pct"] == 71.79 and "FII" in s["note"]


async def test_results_calendar_db_then_live_symbol_fallback(fdeps: Any) -> None:
    empty = structured(await fundamentals.call_tool("results_calendar", {}))
    assert empty["events"] == [] and "ingest fundamentals" in empty["note"]
    one = structured(await fundamentals.call_tool("results_calendar", {"symbol": "TCS"}))
    assert one["source"] == "provider" and one["events"][0]["event"] == "results"
    again = structured(await fundamentals.call_tool("results_calendar", {}))
    assert again["source"] == "results_calendar_db" and len(again["events"]) == 1


async def test_ingest_fundamentals_job() -> None:
    repo = InMemoryRepo(symbols=IT)
    stats = await ingest_fundamentals(FakeFundamentals(), repo, ["TCS", "INFY"])
    assert stats.ok == 2 and "TCS" in repo.quarterly and stats.failed_quarterly == ["INFY"]
    assert len(repo.events) == 2
