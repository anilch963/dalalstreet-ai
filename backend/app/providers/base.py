"""Market data provider interface (CLAUDE.md rule 10).

Symbols passed in and returned are canonical NSE symbols (e.g. RELIANCE) or canonical
index codes (NIFTY50, SENSEX, BANKNIFTY). Exchange suffixes / vendor tickers never
leave the adapter.
"""

from datetime import date, datetime
from typing import Literal, Protocol, runtime_checkable

from pydantic import BaseModel

Exchange = Literal["NSE", "BSE"]
Interval = Literal["1d", "1wk"]

# Canonical index codes and the names users type for them.
INDEX_CODES: dict[str, str] = {
    "NIFTY50": "NIFTY 50",
    "SENSEX": "S&P BSE SENSEX",
    "BANKNIFTY": "NIFTY BANK",
}
_INDEX_ALIASES: dict[str, str] = {
    "NIFTY": "NIFTY50",
    "NIFTY 50": "NIFTY50",
    "NIFTY50": "NIFTY50",
    "SENSEX": "SENSEX",
    "BSE SENSEX": "SENSEX",
    "BANK NIFTY": "BANKNIFTY",
    "BANKNIFTY": "BANKNIFTY",
    "NIFTY BANK": "BANKNIFTY",
}


class ProviderError(Exception):
    """Upstream data source failed."""


class SymbolNotFoundError(ProviderError):
    """Upstream returned no data for the symbol."""


def normalize_symbol(symbol: str) -> str:
    """Canonicalise user/agent input: upper-case, strip exchange suffix."""
    s = symbol.strip().upper()
    for suffix in (".NS", ".BO"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
    if not s:
        raise ValueError("empty symbol")
    return s


def normalize_index(name: str) -> str:
    key = " ".join(name.strip().upper().split())
    if key in _INDEX_ALIASES:
        return _INDEX_ALIASES[key]
    raise ValueError(f"unknown index {name!r}; supported: {', '.join(INDEX_CODES)}")


def is_index_code(symbol: str) -> bool:
    return symbol in INDEX_CODES


class Quote(BaseModel):
    symbol: str
    price: float
    previous_close: float | None = None
    change: float | None = None
    change_pct: float | None = None
    open: float | None = None
    day_high: float | None = None
    day_low: float | None = None
    volume: int | None = None
    currency: str = "INR"
    trade_date: date | None = None  # session the price belongs to
    as_of: datetime  # when the data was fetched
    source: str


class Bar(BaseModel):
    date: date
    open: float
    high: float
    low: float
    close: float
    adj_close: float | None = None
    volume: int | None = None


class OhlcvSeries(BaseModel):
    symbol: str
    interval: Interval
    bars: list[Bar]
    source: str


class GlobalQuote(BaseModel):
    key: str  # sp500 | nasdaq | brent | gold | usdinr | us10y
    name: str
    price: float
    previous_close: float | None = None
    change: float | None = None
    change_pct: float | None = None
    unit: str
    trade_date: date | None = None
    as_of: datetime
    source: str


@runtime_checkable
class MarketDataProvider(Protocol):
    name: str

    async def get_quote(self, symbol: str, exchange: Exchange = "NSE") -> Quote: ...

    async def get_ohlcv(
        self,
        symbol: str,
        start: date,
        end: date | None = None,
        interval: Interval = "1d",
        exchange: Exchange = "NSE",
    ) -> OhlcvSeries: ...

    async def get_index(self, index: str) -> Quote: ...

    async def get_global(self) -> list[GlobalQuote]: ...
