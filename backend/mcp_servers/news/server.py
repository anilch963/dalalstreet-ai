"""news-mcp (port 8104): Indian market news (ingested RSS) and live global news search."""

from datetime import timedelta
from urllib.parse import quote_plus

from pydantic import BaseModel, TypeAdapter

from app.config import get_settings
from app.core.market_calendar import now_ist
from app.ingest.fetch import fetch_bytes
from app.ingest.news import parse_feed
from app.providers.base import normalize_symbol
from app.repositories.market import NewsRow
from mcp_servers.common import create_server, db_tool, deps

mcp = create_server(
    "news",
    "News search. search_news covers Indian market news (ET Markets, Moneycontrol, Business "
    "Standard) tagged with NSE symbols; search_global_news searches global headlines live.",
)

GOOGLE_NEWS_RSS = "https://news.google.com/rss/search?q={q}+when:{days}d&hl=en-US&gl=US&ceid=US:en"
_rows = TypeAdapter(list[NewsRow])


class NewsSearchResult(BaseModel):
    symbol: str | None
    query: str | None
    days: int
    count: int
    items: list[NewsRow]


@mcp.tool()
@db_tool
async def search_news(
    symbol: str | None = None, query: str | None = None, days: int = 7, limit: int = 20
) -> NewsSearchResult:
    """Indian market news from the last `days` days (1–90), newest first. Filter by NSE
    `symbol` (e.g. TCS) and/or free-text `query`; with neither, returns latest headlines."""
    days, limit = max(1, min(days, 90)), max(1, min(limit, 100))
    sym = normalize_symbol(symbol) if symbol else None
    q = query.strip() if query and query.strip() else None
    since = now_ist() - timedelta(days=days)
    items = await deps.repo().search_news(sym, q, since, limit)
    return NewsSearchResult(symbol=sym, query=q, days=days, count=len(items), items=items)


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
    rows = [r for r in rows if r.published_at is None or r.published_at >= since]
    rows.sort(key=lambda r: r.published_at or since, reverse=True)
    rows = rows[:limit]
    return NewsSearchResult(symbol=None, query=q, days=days, count=len(rows), items=rows)
