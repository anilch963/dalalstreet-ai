"""In-memory fakes for Redis, the market data provider and the repository."""

import math
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.providers.base import (
    Bar,
    Exchange,
    GlobalQuote,
    Interval,
    OhlcvSeries,
    Quote,
    SymbolNotFoundError,
    normalize_index,
)
from app.providers.fundamentals import CalendarEvent, QuarterlyResults
from app.repositories.market import ClosePoint, FiiDiiRow, NewsRow, SymbolInfo


def structured(result: Any) -> Any:
    """FastMCP.call_tool returns (content_blocks, structured); unwrap list results."""
    data = result[1]
    return data["result"] if isinstance(data, dict) and set(data) == {"result"} else data


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}
        self.ttls: dict[str, int | None] = {}

    async def get(self, name: str) -> str | None:
        return self.store.get(name)

    async def set(self, name: str, value: Any, ex: int | None = None) -> bool:
        self.store[name] = value
        self.ttls[name] = ex
        return True

    async def incr(self, name: str) -> int:
        self.store[name] = str(int(self.store.get(name, 0)) + 1)
        return int(self.store[name])

    async def expire(self, name: str, seconds: int) -> bool:
        self.ttls[name] = seconds
        return True


class BrokenRedis:
    async def get(self, name: str) -> Any:
        raise ConnectionError("redis down")

    async def set(self, name: str, value: Any, ex: int | None = None) -> Any:
        raise ConnectionError("redis down")


def make_bars(
    n: int,
    start: date = date(2024, 1, 1),
    base: float = 100.0,
    drift: float = 0.5,
    wave: float = 3.0,
) -> list[Bar]:
    """Deterministic weekday bars: linear drift + sine wave (creates swings)."""
    bars: list[Bar] = []
    d = start
    i = 0
    while len(bars) < n:
        if d.weekday() < 5:
            close = base + drift * i + wave * math.sin(i / 4)
            bars.append(
                Bar(
                    date=d,
                    open=round(close - 0.3, 4),
                    high=round(close + 1.0, 4),
                    low=round(close - 1.0, 4),
                    close=round(close, 4),
                    adj_close=round(close, 4),
                    volume=1_000_000 + (i % 7) * 50_000,
                )
            )
            i += 1
        d += timedelta(days=1)
    return bars


class FakeProvider:
    name = "fake"

    def __init__(self, bars: dict[str, list[Bar]] | None = None) -> None:
        self.bars = bars or {}
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def get_quote(self, symbol: str, exchange: Exchange = "NSE") -> Quote:
        self.calls.append(("get_quote", (symbol,)))
        if symbol not in self.bars:
            raise SymbolNotFoundError(symbol)
        last, prev = self.bars[symbol][-1], self.bars[symbol][-2]
        return Quote(
            symbol=symbol,
            price=last.close,
            previous_close=prev.close,
            change=last.close - prev.close,
            change_pct=(last.close - prev.close) / prev.close * 100,
            as_of=datetime.combine(last.date, datetime.min.time(), UTC),
            source=self.name,
        )

    async def get_ohlcv(
        self,
        symbol: str,
        start: date,
        end: date | None = None,
        interval: Interval = "1d",
        exchange: Exchange = "NSE",
    ) -> OhlcvSeries:
        self.calls.append(("get_ohlcv", (symbol, start, end)))
        if symbol not in self.bars:
            raise SymbolNotFoundError(symbol)
        bars = [b for b in self.bars[symbol] if b.date >= start and (end is None or b.date <= end)]
        return OhlcvSeries(symbol=symbol, interval=interval, bars=bars, source=self.name)

    async def get_index(self, index: str) -> Quote:
        return await self.get_quote(normalize_index(index))

    async def get_global(self) -> list[GlobalQuote]:
        self.calls.append(("get_global", ()))
        return [
            GlobalQuote(
                key="brent",
                name="Brent Crude",
                price=80.0,
                previous_close=79.0,
                change=1.0,
                change_pct=1.2658,
                unit="USD/bbl",
                as_of=datetime(2026, 11, 18, tzinfo=UTC),
                source=self.name,
            )
        ]


class InMemoryRepo:
    def __init__(
        self,
        symbols: Sequence[SymbolInfo] = (),
        ohlcv: dict[str, list[Bar]] | None = None,
        fii_dii_rows: Sequence[FiiDiiRow] = (),
        news: Sequence[NewsRow] = (),
    ) -> None:
        self.symbols = list(symbols)
        self.ohlcv: dict[str, dict[date, Bar]] = {
            s: {b.date: b for b in bars} for s, bars in (ohlcv or {}).items()
        }
        self.fii_dii_rows = {r.trade_date: r for r in fii_dii_rows}
        self.news: dict[str, NewsRow] = {n.url_hash: n for n in news}
        self.quarterly: dict[str, QuarterlyResults] = {}
        self.events: dict[tuple[str, str, date], CalendarEvent] = {}

    async def list_symbols(self, index: str | None = None) -> list[SymbolInfo]:
        return [s for s in self.symbols if index is None or index in s.index_membership]

    async def latest_closes(
        self, symbols: Sequence[str], n: int = 2
    ) -> dict[str, list[ClosePoint]]:
        out = {}
        for s in symbols:
            bars = sorted(self.ohlcv.get(s, {}).values(), key=lambda b: b.date, reverse=True)
            if bars:
                out[s] = [ClosePoint(trade_date=b.date, close=b.close) for b in bars[:n]]
        return out

    async def max_ohlcv_date(self, symbol: str) -> date | None:
        return max(self.ohlcv.get(symbol, {}), default=None)

    async def upsert_ohlcv(self, symbol: str, bars: Sequence[Bar], source: str) -> int:
        self.ohlcv.setdefault(symbol, {}).update({b.date: b for b in bars})
        return len(bars)

    async def fii_dii(self, days: int) -> list[FiiDiiRow]:
        return sorted(self.fii_dii_rows.values(), key=lambda r: r.trade_date, reverse=True)[:days]

    async def upsert_fii_dii(self, row: FiiDiiRow) -> None:
        self.fii_dii_rows[row.trade_date] = row

    async def insert_news(self, items: Sequence[NewsRow]) -> int:
        new = [i for i in items if i.url_hash not in self.news]
        self.news.update({i.url_hash: i for i in new})
        return len(new)

    async def search_news(
        self,
        symbol: str | None,
        query: str | None,
        since: datetime,
        limit: int,
        any_symbols: Sequence[str] | None = None,
    ) -> list[NewsRow]:
        rows = [
            n
            for n in self.news.values()
            if (n.published_at is None or n.published_at >= since)
            and (symbol is None or symbol in n.symbols)
            and (not any_symbols or bool(set(any_symbols) & set(n.symbols)))
            and (
                query is None
                or all(t.lower() in f"{n.title} {n.summary or ''}".lower() for t in query.split())
            )
        ]
        rows.sort(key=lambda n: n.published_at or since, reverse=True)
        return rows[:limit]

    async def upsert_quarterly(self, results: QuarterlyResults) -> int:
        self.quarterly[results.symbol] = results
        return len(results.quarters)

    async def upsert_events(self, events: Sequence[CalendarEvent]) -> int:
        for e in events:
            self.events[(e.symbol, e.event, e.event_date)] = e
        return len(events)

    async def events_between(
        self, start: date, end: date, symbol: str | None = None
    ) -> list[CalendarEvent]:
        return sorted(
            (
                e
                for e in self.events.values()
                if start <= e.event_date <= end and (symbol is None or e.symbol == symbol)
            ),
            key=lambda e: (e.event_date, e.symbol),
        )
