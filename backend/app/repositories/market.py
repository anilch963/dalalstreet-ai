"""Data access for ingestion jobs and MCP tools.

`MarketRepository` is a protocol so tests (and later phases) can swap the SQL
implementation for an in-memory one.
"""

from collections.abc import Sequence
from datetime import date, datetime
from decimal import Decimal
from typing import Protocol

from pydantic import BaseModel
from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import FiiDiiDaily, NewsItem, OhlcvDaily, Symbol
from app.providers.base import Bar

# --- DTOs ---------------------------------------------------------------------


class SymbolInfo(BaseModel):
    symbol: str
    name: str
    sector: str | None = None
    industry: str | None = None
    isin: str | None = None
    index_membership: list[str] = []


class FiiDiiRow(BaseModel):
    """NSE cash-market activity for one day. Values in ₹ crore."""

    trade_date: date
    fii_buy: float | None = None
    fii_sell: float | None = None
    fii_net: float | None = None
    dii_buy: float | None = None
    dii_sell: float | None = None
    dii_net: float | None = None
    source: str = "nse"


class NewsRow(BaseModel):
    url_hash: str
    url: str
    title: str
    summary: str | None = None
    source: str
    published_at: datetime | None = None
    symbols: list[str] = []


class ClosePoint(BaseModel):
    trade_date: date
    close: float


# --- protocol -------------------------------------------------------------------


class MarketRepository(Protocol):
    async def list_symbols(self, index: str | None = None) -> list[SymbolInfo]: ...

    async def latest_closes(
        self, symbols: Sequence[str], n: int = 2
    ) -> dict[str, list[ClosePoint]]: ...

    async def max_ohlcv_date(self, symbol: str) -> date | None: ...

    async def upsert_ohlcv(self, symbol: str, bars: Sequence[Bar], source: str) -> int: ...

    async def fii_dii(self, days: int) -> list[FiiDiiRow]: ...

    async def upsert_fii_dii(self, row: FiiDiiRow) -> None: ...

    async def insert_news(self, items: Sequence[NewsRow]) -> int: ...

    async def search_news(
        self, symbol: str | None, query: str | None, since: datetime, limit: int
    ) -> list[NewsRow]: ...


# --- SQL implementation -----------------------------------------------------------


def _f(v: Decimal | float | None) -> float | None:
    return None if v is None else float(v)


class SqlMarketRepository:
    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self.sessionmaker = sessionmaker

    async def list_symbols(self, index: str | None = None) -> list[SymbolInfo]:
        stmt = select(Symbol).order_by(Symbol.symbol)
        if index:
            stmt = stmt.where(Symbol.index_membership.contains([index]))
        async with self.sessionmaker() as s:
            rows = (await s.scalars(stmt)).all()
        return [
            SymbolInfo(
                symbol=r.symbol,
                name=r.name,
                sector=r.sector,
                industry=r.industry,
                isin=r.isin,
                index_membership=list(r.index_membership or []),
            )
            for r in rows
        ]

    async def latest_closes(
        self, symbols: Sequence[str], n: int = 2
    ) -> dict[str, list[ClosePoint]]:
        rn = (
            func.row_number()
            .over(partition_by=OhlcvDaily.symbol, order_by=OhlcvDaily.trade_date.desc())
            .label("rn")
        )
        inner = (
            select(OhlcvDaily.symbol, OhlcvDaily.trade_date, OhlcvDaily.close, rn)
            .where(OhlcvDaily.symbol.in_(list(symbols)))
            .subquery()
        )
        stmt = select(inner.c.symbol, inner.c.trade_date, inner.c.close).where(inner.c.rn <= n)
        out: dict[str, list[ClosePoint]] = {}
        async with self.sessionmaker() as s:
            for sym, d, close in (await s.execute(stmt)).all():
                out.setdefault(sym, []).append(ClosePoint(trade_date=d, close=float(close)))
        for points in out.values():
            points.sort(key=lambda p: p.trade_date, reverse=True)
        return out

    async def max_ohlcv_date(self, symbol: str) -> date | None:
        async with self.sessionmaker() as s:
            return await s.scalar(
                select(func.max(OhlcvDaily.trade_date)).where(OhlcvDaily.symbol == symbol)
            )

    async def upsert_ohlcv(self, symbol: str, bars: Sequence[Bar], source: str) -> int:
        if not bars:
            return 0
        rows = [
            {
                "symbol": symbol,
                "trade_date": b.date,
                "open": b.open,
                "high": b.high,
                "low": b.low,
                "close": b.close,
                "adj_close": b.adj_close,
                "volume": b.volume,
                "source": source,
            }
            for b in bars
        ]
        stmt = insert(OhlcvDaily).values(rows)
        stmt = stmt.on_conflict_do_update(
            index_elements=[OhlcvDaily.symbol, OhlcvDaily.trade_date],
            set_={
                c: stmt.excluded[c]
                for c in ("open", "high", "low", "close", "adj_close", "volume", "source")
            },
        )
        async with self.sessionmaker() as s:
            await s.execute(stmt)
            await s.commit()
        return len(rows)

    async def fii_dii(self, days: int) -> list[FiiDiiRow]:
        stmt = select(FiiDiiDaily).order_by(FiiDiiDaily.trade_date.desc()).limit(days)
        async with self.sessionmaker() as s:
            rows = (await s.scalars(stmt)).all()
        return [
            FiiDiiRow(
                trade_date=r.trade_date,
                fii_buy=_f(r.fii_buy),
                fii_sell=_f(r.fii_sell),
                fii_net=_f(r.fii_net),
                dii_buy=_f(r.dii_buy),
                dii_sell=_f(r.dii_sell),
                dii_net=_f(r.dii_net),
                source=r.source,
            )
            for r in rows
        ]

    async def upsert_fii_dii(self, row: FiiDiiRow) -> None:
        values = row.model_dump()
        stmt = insert(FiiDiiDaily).values(**values)
        stmt = stmt.on_conflict_do_update(
            index_elements=[FiiDiiDaily.trade_date],
            set_={k: stmt.excluded[k] for k in values if k != "trade_date"},
        )
        async with self.sessionmaker() as s:
            await s.execute(stmt)
            await s.commit()

    async def insert_news(self, items: Sequence[NewsRow]) -> int:
        if not items:
            return 0
        stmt = (
            insert(NewsItem)
            .values([i.model_dump() for i in items])
            .on_conflict_do_nothing(index_elements=[NewsItem.url_hash])
            .returning(NewsItem.id)
        )
        async with self.sessionmaker() as s:
            inserted = (await s.execute(stmt)).all()
            await s.commit()
        return len(inserted)

    async def search_news(
        self, symbol: str | None, query: str | None, since: datetime, limit: int
    ) -> list[NewsRow]:
        published = func.coalesce(NewsItem.published_at, NewsItem.created_at)
        stmt = select(NewsItem).where(published >= since)
        if symbol:
            stmt = stmt.where(NewsItem.symbols.contains([symbol]))
        if query:
            for term in query.split():
                like = f"%{term}%"
                stmt = stmt.where(or_(NewsItem.title.ilike(like), NewsItem.summary.ilike(like)))
        stmt = stmt.order_by(published.desc()).limit(limit)
        async with self.sessionmaker() as s:
            rows = (await s.scalars(stmt)).all()
        return [
            NewsRow(
                url_hash=r.url_hash,
                url=r.url,
                title=r.title,
                summary=r.summary,
                source=r.source,
                published_at=r.published_at,
                symbols=list(r.symbols or []),
            )
            for r in rows
        ]
