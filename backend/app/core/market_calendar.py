"""NSE trading calendar helpers. All market logic is in Asia/Kolkata (CLAUDE.md rule 8)."""

import json
from datetime import date, datetime, time, timedelta
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)
EOD_INGEST = time(16, 0)

_HOLIDAYS_FILE = Path(__file__).resolve().parent.parent / "data" / "nse_holidays.json"


@lru_cache
def nse_holidays() -> frozenset[date]:
    raw = json.loads(_HOLIDAYS_FILE.read_text(encoding="utf-8"))
    days: set[date] = set()
    for year, entries in raw["holidays"].items():
        for entry in entries:
            d = date.fromisoformat(entry["date"])
            if str(d.year) != year:
                raise ValueError(f"Holiday {d} listed under wrong year {year}")
            days.add(d)
    return frozenset(days)


def now_ist() -> datetime:
    return datetime.now(tz=IST)


def is_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in nse_holidays()


def is_market_open(at: datetime | None = None) -> bool:
    """True during the regular 09:15–15:30 IST session on a trading day."""
    at = (at or now_ist()).astimezone(IST)
    return is_trading_day(at.date()) and MARKET_OPEN <= at.time() < MARKET_CLOSE


def next_trading_day(d: date) -> date:
    d += timedelta(days=1)
    while not is_trading_day(d):
        d += timedelta(days=1)
    return d


def last_trading_day(on_or_before: date) -> date:
    d = on_or_before
    while not is_trading_day(d):
        d -= timedelta(days=1)
    return d


def next_eod(at: datetime | None = None) -> datetime:
    """Next EOD ingestion time (16:00 IST on a trading day) strictly after `at`."""
    at = (at or now_ist()).astimezone(IST)
    d = at.date()
    if is_trading_day(d) and at.time() < EOD_INGEST:
        return datetime.combine(d, EOD_INGEST, IST)
    return datetime.combine(next_trading_day(d), EOD_INGEST, IST)
