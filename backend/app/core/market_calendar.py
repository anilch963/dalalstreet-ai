"""NSE trading calendar helpers. All market logic is in Asia/Kolkata (CLAUDE.md rule 8)."""

import json
from datetime import date, datetime, time
from functools import lru_cache
from pathlib import Path
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = time(9, 15)
MARKET_CLOSE = time(15, 30)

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
