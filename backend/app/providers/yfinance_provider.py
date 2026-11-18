"""yfinance adapter (dev data source). The ONLY place .NS/.BO/^ tickers exist."""

import asyncio
import math
from datetime import date, datetime, timedelta
from typing import Any

import pandas as pd

from app.core.market_calendar import IST
from app.providers.base import (
    Bar,
    Exchange,
    GlobalQuote,
    Interval,
    OhlcvSeries,
    ProviderError,
    Quote,
    SymbolNotFoundError,
    normalize_index,
    normalize_symbol,
)

INDEX_TICKERS: dict[str, str] = {"NIFTY50": "^NSEI", "SENSEX": "^BSESN", "BANKNIFTY": "^NSEBANK"}

# key -> (ticker, display name, unit)
GLOBAL_TICKERS: dict[str, tuple[str, str, str]] = {
    "sp500": ("^GSPC", "S&P 500", "points"),
    "nasdaq": ("^IXIC", "Nasdaq Composite", "points"),
    "brent": ("BZ=F", "Brent Crude", "USD/bbl"),
    "gold": ("GC=F", "Gold", "USD/oz"),
    "usdinr": ("INR=X", "USD-INR", "INR"),
    "us10y": ("^TNX", "US 10Y Treasury Yield", "%"),
}

SOURCE = "yfinance"


def _num(v: Any) -> float | None:
    """float or None; rounded to 4 dp to strip yfinance float32 noise (1362.5999755 -> 1362.6)."""
    if v is None:
        return None
    f = float(v)
    return None if math.isnan(f) else round(f, 4)


def _req(v: Any) -> float:
    f = _num(v)
    if f is None:
        raise ProviderError("missing required price field")
    return f


class YFinanceProvider:
    name = SOURCE

    # --- ticker mapping -------------------------------------------------
    @staticmethod
    def to_ticker(symbol: str, exchange: Exchange = "NSE") -> str:
        s = normalize_symbol(symbol)
        if s in INDEX_TICKERS:
            return INDEX_TICKERS[s]
        return f"{s}{'.NS' if exchange == 'NSE' else '.BO'}"

    # --- raw access (patched in tests) ----------------------------------
    @staticmethod
    def _history_sync(ticker: str, **kwargs: Any) -> pd.DataFrame:
        import yfinance as yf

        return yf.Ticker(ticker).history(auto_adjust=False, actions=False, **kwargs)

    async def _history(self, ticker: str, **kwargs: Any) -> pd.DataFrame:
        try:
            df = await asyncio.to_thread(self._history_sync, ticker, **kwargs)
        except Exception as exc:  # yfinance raises a zoo of exception types
            raise ProviderError(f"yfinance failed for {ticker}: {exc}") from exc
        if df is None or df.empty:
            raise SymbolNotFoundError(f"no data for {ticker}")
        return df.dropna(subset=["Close"])

    # --- helpers --------------------------------------------------------
    @staticmethod
    def _quote_from_frame(symbol: str, df: pd.DataFrame, currency: str = "INR") -> Quote:
        last = df.iloc[-1]
        prev_close = _num(df["Close"].iloc[-2]) if len(df) > 1 else None
        price = _req(last["Close"])
        change = round(price - prev_close, 4) if prev_close is not None else None
        return Quote(
            symbol=symbol,
            price=price,
            previous_close=prev_close,
            change=change,
            change_pct=(
                round(change / prev_close * 100, 3) if change is not None and prev_close else None
            ),
            open=_num(last.get("Open")),
            day_high=_num(last.get("High")),
            day_low=_num(last.get("Low")),
            volume=int(last["Volume"]) if _num(last.get("Volume")) is not None else None,
            currency=currency,
            trade_date=df.index[-1].date(),
            as_of=datetime.now(IST),
            source=SOURCE,
        )

    # --- protocol -------------------------------------------------------
    async def get_quote(self, symbol: str, exchange: Exchange = "NSE") -> Quote:
        s = normalize_symbol(symbol)
        df = await self._history(self.to_ticker(s, exchange), period="5d", interval="1d")
        return self._quote_from_frame(s, df)

    async def get_ohlcv(
        self,
        symbol: str,
        start: date,
        end: date | None = None,
        interval: Interval = "1d",
        exchange: Exchange = "NSE",
    ) -> OhlcvSeries:
        s = normalize_symbol(symbol)
        # yfinance `end` is exclusive
        end_excl = (end or datetime.now(IST).date()) + timedelta(days=1)
        df = await self._history(
            self.to_ticker(s, exchange),
            start=start.isoformat(),
            end=end_excl.isoformat(),
            interval=interval,
        )
        bars = [
            Bar(
                date=ts.date(),
                open=_req(row["Open"]),
                high=_req(row["High"]),
                low=_req(row["Low"]),
                close=_req(row["Close"]),
                adj_close=_num(row.get("Adj Close")),
                volume=int(row["Volume"]) if _num(row.get("Volume")) is not None else None,
            )
            for ts, row in df.iterrows()
        ]
        return OhlcvSeries(symbol=s, interval=interval, bars=bars, source=SOURCE)

    async def get_index(self, index: str) -> Quote:
        code = normalize_index(index)
        df = await self._history(INDEX_TICKERS[code], period="5d", interval="1d")
        return self._quote_from_frame(code, df)

    async def get_global(self) -> list[GlobalQuote]:
        async def one(key: str) -> GlobalQuote | None:
            ticker, name, unit = GLOBAL_TICKERS[key]
            try:
                df = await self._history(ticker, period="5d", interval="1d")
            except ProviderError:
                return None  # one missing market should not fail the whole call
            q = self._quote_from_frame(key, df, currency=unit)
            return GlobalQuote(
                key=key,
                name=name,
                price=q.price,
                previous_close=q.previous_close,
                change=q.change,
                change_pct=q.change_pct,
                unit=unit,
                trade_date=q.trade_date,
                as_of=q.as_of,
                source=SOURCE,
            )

        results = await asyncio.gather(*(one(k) for k in GLOBAL_TICKERS))
        quotes = [r for r in results if r is not None]
        if not quotes:
            raise ProviderError("no global market data available")
        return quotes
