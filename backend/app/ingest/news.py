"""RSS news ingestion: fetch, parse, normalise, dedupe by URL hash, tag symbols."""

import hashlib
import html
import json
import logging
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import feedparser
import httpx
from pydantic import BaseModel

from app.ingest.fetch import fetch_bytes
from app.repositories.market import MarketRepository, NewsRow, SymbolInfo

logger = logging.getLogger(__name__)

ALIASES_FILE = Path(__file__).resolve().parent.parent / "data" / "symbol_aliases.json"
_TRACKING_PARAMS = re.compile(r"^(utm_|fbclid$|gclid$|ref$|from$|source$)", re.I)
_TAGS = re.compile(r"<[^>]+>")


def normalize_url(url: str) -> str:
    parts = urlsplit(url.strip())
    query = [(k, v) for k, v in parse_qsl(parts.query) if not _TRACKING_PARAMS.match(k)]
    path = parts.path.rstrip("/") or "/"
    return urlunsplit(
        (parts.scheme.lower() or "https", parts.netloc.lower(), path, urlencode(query), "")
    )


def url_hash(url: str) -> str:
    return hashlib.sha256(normalize_url(url).encode()).hexdigest()


_ORPHAN_ENTITY = re.compile(r"(?<!&)#(\d{2,5});")  # "day#39;s": '&' lost upstream


def clean_text(raw: str | None) -> str | None:
    if not raw:
        return None
    text = _TAGS.sub(" ", raw)
    for _ in range(2):  # some feeds double-escape (&amp;#39;)
        text = html.unescape(text)
    text = _ORPHAN_ENTITY.sub(lambda m: chr(int(m.group(1))), text)
    return " ".join(text.split()) or None


def _published(entry: Any) -> datetime | None:
    st = entry.get("published_parsed") or entry.get("updated_parsed")
    if not st:
        return None
    return datetime(*st[:6], tzinfo=UTC)


def parse_feed(content: bytes | str, source: str) -> list[NewsRow]:
    parsed = feedparser.parse(content)
    rows: list[NewsRow] = []
    for e in parsed.entries:
        link, title = e.get("link"), clean_text(e.get("title"))
        if not link or not title:
            continue
        rows.append(
            NewsRow(
                url_hash=url_hash(link),
                url=normalize_url(link),
                title=title,
                summary=clean_text(e.get("summary") or e.get("description")),
                source=source,
                published_at=_published(e),
            )
        )
    return rows


class SymbolTagger:
    """Tags text with NSE symbols using symbols, company names and curated aliases."""

    def __init__(
        self, symbols: Sequence[SymbolInfo], aliases: Mapping[str, Sequence[str]] | None = None
    ) -> None:
        if aliases is None:
            aliases = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))["aliases"]
        known = {s.symbol for s in symbols}
        patterns: list[tuple[re.Pattern[str], str]] = []
        for s in symbols:
            terms = {s.name.removesuffix(".").strip()}
            if len(s.symbol) >= 3 and s.symbol.replace("-", "").replace("&", "").isalpha():
                terms.add(s.symbol)
            terms.update(aliases.get(s.symbol, []))
            for term in terms:
                flags = 0 if term.isupper() else re.I
                pat = re.compile(rf"(?<![\w&]){re.escape(term)}(?![\w&])", flags)
                patterns.append((pat, s.symbol))
        self._patterns = [(p, sym) for p, sym in patterns if sym in known]

    def tag(self, text: str) -> list[str]:
        matches: list[tuple[int, int, str]] = []
        for pat, sym in self._patterns:
            matches.extend((m.start(), m.end(), sym) for m in pat.finditer(text))
        # Longest-first, non-overlapping: "SBI Life" wins over "SBI".
        matches.sort(key=lambda m: (-(m[1] - m[0]), m[0]))
        taken: list[tuple[int, int]] = []
        found: list[str] = []
        for start, end, sym in matches:
            if any(start < e and end > s for s, e in taken):
                continue
            taken.append((start, end))
            if sym not in found:
                found.append(sym)
        return sorted(found)


class NewsIngestStats(BaseModel):
    feeds_ok: int = 0
    feeds_failed: int = 0
    parsed: int = 0
    inserted: int = 0
    errors: dict[str, str] = {}


async def ingest_news(
    repo: MarketRepository,
    client: httpx.AsyncClient,
    feeds: Mapping[str, str],
    tagger: SymbolTagger,
    retry_delay: float = 1.0,
) -> NewsIngestStats:
    stats = NewsIngestStats()
    rows: dict[str, NewsRow] = {}
    for source, url in feeds.items():
        try:
            content = await fetch_bytes(client, url, base_delay=retry_delay)
        except httpx.HTTPError as exc:
            stats.feeds_failed += 1
            stats.errors[source] = repr(exc)
            logger.warning("news feed failed", extra={"source": source, "error": repr(exc)})
            continue
        stats.feeds_ok += 1
        for row in parse_feed(content, source):
            row.symbols = tagger.tag(f"{row.title} {row.summary or ''}")
            rows.setdefault(row.url_hash, row)  # dedupe across feeds in this batch
    stats.parsed = len(rows)
    stats.inserted = await repo.insert_news(list(rows.values()))  # DB dedupes on url_hash
    logger.info("news ingested", extra=stats.model_dump())
    return stats
