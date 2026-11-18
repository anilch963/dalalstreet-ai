"""Seed the `symbols` table with NIFTY 50 constituents and their sector mapping.

Usage (from backend/):
    uv run python -m app.scripts.seed_symbols              # local snapshot (offline)
    uv run python -m app.scripts.seed_symbols --from-nse   # refresh from NSE's official CSV

Idempotent: upserts on `symbol` and adds "NIFTY 50" to index_membership.
"""

import argparse
import asyncio
import csv
import io
import json
import logging
from pathlib import Path

import httpx
from pydantic import BaseModel, field_validator
from sqlalchemy import case, func
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.core.logging import configure_logging
from app.db.session import create_engine, create_sessionmaker
from app.models import Symbol

logger = logging.getLogger(__name__)

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "nifty50.json"
NSE_NIFTY50_CSV = "https://archives.nseindia.com/content/indices/ind_nifty50list.csv"
INDEX_NAME = "NIFTY 50"


class Constituent(BaseModel):
    symbol: str
    name: str
    sector: str
    industry: str | None = None
    isin: str | None = None

    @field_validator("symbol")
    @classmethod
    def _canonical(cls, v: str) -> str:
        v = v.strip().upper()
        if v.endswith((".NS", ".BO")):
            raise ValueError("symbols must be canonical NSE symbols without exchange suffix")
        return v


def load_local_constituents(path: Path = DATA_FILE) -> list[Constituent]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = [Constituent.model_validate(c) for c in raw["constituents"]]
    symbols = [c.symbol for c in items]
    if len(items) != 50 or len(set(symbols)) != 50:
        raise ValueError(f"expected 50 unique constituents, got {len(set(symbols))}")
    return items


def parse_nse_csv(text: str) -> list[Constituent]:
    """Parse NSE's ind_nifty50list.csv (Company Name, Industry, Symbol, Series, ISIN Code)."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    return [
        Constituent(
            symbol=row["Symbol"],
            name=row["Company Name"].strip(),
            sector=row["Industry"].strip(),
            isin=(row.get("ISIN Code") or "").strip() or None,
        )
        for row in reader
        if row.get("Symbol")
    ]


async def fetch_nse_constituents() -> list[Constituent]:
    headers = {"User-Agent": "Mozilla/5.0 (compatible; DalalStreetAI/0.1; research use)"}
    async with httpx.AsyncClient(timeout=20, headers=headers, follow_redirects=True) as client:
        resp = await client.get(NSE_NIFTY50_CSV)
        resp.raise_for_status()
    return parse_nse_csv(resp.text)


def merge(local: list[Constituent], nse: list[Constituent]) -> list[Constituent]:
    """NSE list is authoritative for membership/name/ISIN/sector; keep local `industry`."""
    industry = {c.symbol: c.industry for c in local}
    return [c.model_copy(update={"industry": industry.get(c.symbol)}) for c in nse]


async def upsert_constituents(session: AsyncSession, items: list[Constituent]) -> int:
    for c in items:
        stmt = insert(Symbol).values(
            symbol=c.symbol,
            name=c.name,
            isin=c.isin,
            sector=c.sector,
            industry=c.industry,
            index_membership=[INDEX_NAME],
        )
        membership = Symbol.__table__.c.index_membership
        stmt = stmt.on_conflict_do_update(
            index_elements=[Symbol.symbol],
            set_={
                "name": stmt.excluded.name,
                "isin": func.coalesce(stmt.excluded.isin, Symbol.isin),
                "sector": stmt.excluded.sector,
                "industry": func.coalesce(stmt.excluded.industry, Symbol.industry),
                # add INDEX_NAME only if not already present
                "index_membership": case(
                    (membership.any(INDEX_NAME), membership),
                    else_=func.array_append(membership, INDEX_NAME),
                ),
                "updated_at": func.now(),
            },
        )
        await session.execute(stmt)
    await session.commit()
    return len(items)


async def main(from_nse: bool) -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    items = load_local_constituents()
    if from_nse:
        try:
            items = merge(items, await fetch_nse_constituents())
        except (httpx.HTTPError, KeyError) as exc:
            logger.warning("NSE fetch failed, using local snapshot", extra={"error": repr(exc)})

    engine = create_engine(settings.database_url)
    try:
        async with create_sessionmaker(engine)() as session:
            n = await upsert_constituents(session, items)
        logger.info("seeded symbols", extra={"count": n, "index": INDEX_NAME})
    finally:
        await engine.dispose()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--from-nse", action="store_true", help="refresh from NSE official CSV")
    asyncio.run(main(parser.parse_args().from_nse))
