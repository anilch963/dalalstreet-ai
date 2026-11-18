"""news-mcp (port 8104): Indian market news (ingested RSS) and live global news search."""

import logging
from datetime import datetime, timedelta
from urllib.parse import quote_plus

import httpx
from pydantic import BaseModel, TypeAdapter
from sqlalchemy.exc import SQLAlchemyError

from app.config import get_settings
from app.core.market_calendar import now_ist
from app.ingest.fetch import fetch_bytes
from app.ingest.news import SymbolTagger, parse_feed
from app.providers.base import normalize_symbol
from app.repositories.market import NewsRow, SymbolInfo
from mcp_servers.common import create_server, deps
from mcp_servers.market_data.server import constituents

logger = logging.getLogger(__name__)

mcp = create_server(
    "news",
    "News search. search_news covers Indian market news (ET Markets, Moneycontrol, Business "
    "Standard) tagged with NSE symbols; search_global_news searches global headlines live.",
)

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={q}+when:{days}d&hl=en-US&gl=US&ceid=US:en"
LIVE_FEEDS_TTL_S = 600
_rows = TypeAdapter(list[NewsRow])


class NewsSearchResult(BaseModel):
    symbol: str | None
    query: str | None
    days: int
    count: int
    items: list[NewsRow]
    source: str = "news_db"


async def live_feed_rows() -> list[NewsRow]:
    """Fallback when the news DB is unavailable: read the configured RSS feeds directly
    (cached 10 min) and tag symbols in-process."""
    cache = deps.cache()
    key = cache.key("news:live_feeds")
    hit = await cache.get(key)
    if hit is not None:
        return _rows.validate_json(hit)
    from app.scripts.seed_symbols import load_local_constituents

    tagger = SymbolTagger([SymbolInfo(**c.model_dump()) for c in load_local_constituents()])
    rows: dict[str, NewsRow] = {}
    for source, url in get_settings().news_feeds.items():
        try:
            content = await fetch_bytes(deps.http(), url, retries=1)
        except httpx.HTTPError as exc:
            logger.warning("live feed failed", extra={"source": source, "error": repr(exc)})
            continue
        for row in parse_feed(content, source):
            row.symbols = tagger.tag(f"{row.title} {row.summary or ''}")
            rows.setdefault(row.url_hash, row)
    out = list(rows.values())
    await cache.set(key, _rows.dump_json(out).decode(), LIVE_FEEDS_TTL_S)
    return out


def filter_rows(
    rows: list[NewsRow],
    symbol: str | None,
    query: str | None,
    since: datetime,
    limit: int,
    any_symbols: set[str] | None = None,
) -> list[NewsRow]:
    terms = [t.lower() for t in (query or "").split()]
    out = [
        r
        for r in rows
        if (r.published_at is None or r.published_at >= since)
        and (symbol is None or symbol in r.symbols)
        and (not any_symbols or bool(any_symbols & set(r.symbols)))
        and all(t in f"{r.title} {r.summary or ''}".lower() for t in terms)
    ]
    out.sort(key=lambda r: r.published_at or since, reverse=True)
    return out[:limit]


@mcp.tool()
async def search_news(
    symbol: str | None = None,
    query: str | None = None,
    sector: str | None = None,
    days: int = 7,
    limit: int = 20,
) -> NewsSearchResult:
    """Indian market news from the last `days` days (1–90), newest first. Filter by NSE
    `symbol` (e.g. TCS), by `sector` (news tagged with any NIFTY 50 constituent of that
    sector, e.g. 'Information Technology') and/or free-text `query`; with no filter,
    returns the latest headlines."""
    days, limit = max(1, min(days, 90)), max(1, min(limit, 100))
    sym = normalize_symbol(symbol) if symbol else None
    q = query.strip() if query and query.strip() else None
    members: set[str] | None = None
    if sector:
        wanted = sector.strip().lower()
        members = {
            m.symbol
            for m in await constituents("NIFTY 50")
            if m.sector and (m.sector.lower() == wanted or wanted in m.sector.lower())
        }
        if not members:
            raise ValueError(f"Unknown sector {sector!r} (use NSE macro-sector names).")
    since = now_ist() - timedelta(days=days)
    try:
        items = await deps.repo().search_news(sym, q, since, limit, sorted(members or []))
        source = "news_db"
    except (SQLAlchemyError, OSError) as exc:
        logger.warning(
            "search_news: DB unavailable, reading live feeds", extra={"error": repr(exc)}
        )
        items = filter_rows(await live_feed_rows(), sym, q, since, limit, members)
        source = "live_rss"
    return NewsSearchResult(
        symbol=sym, query=q, days=days, count=len(items), items=items, source=source
    )


@mcp.tool()
async def search_global_news(query: str, days: int = 3, limit: int = 15) -> NewsSearchResult:
    """Live global headline search (Google News RSS) for macro/geopolitical context,
    e.g. 'Fed rate decision', 'crude oil OPEC', 'US tariffs pharma'."""
    q = query.strip()
    if not q:
        raise ValueError("query is required")
    days, limit = max(1, min(days, 30)), max(1, min(limit, 50))
    cache = deps.cache()
    key = cache.key("gnews", q.lower(), days)
    hit = await cache.get(key)
    if hit is not None:
        rows = _rows.validate_json(hit)
    else:
        url = GOOGLE_NEWS_RSS.format(q=quote_plus(q), days=days)
        rows = parse_feed(await fetch_bytes(deps.http(), url), "google_news")
        await cache.set(key, _rows.dump_json(rows).decode(), get_settings().global_news_ttl_s)
    since = now_ist() - timedelta(days=days)
    rows = filter_rows(rows, None, None, since, limit)
    return NewsSearchResult(
        symbol=None, query=q, days=days, count=len(rows), items=rows, source="google_news"
    )
