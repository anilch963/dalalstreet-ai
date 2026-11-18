from datetime import date
from typing import Any

import pandas as pd
import pytest

from app.providers.base import (
    MarketDataProvider,
    ProviderError,
    SymbolNotFoundError,
    normalize_index,
    normalize_symbol,
)
from app.providers.yfinance_provider import YFinanceProvider


def frame(closes: list[float], start: str = "2026-11-16") -> pd.DataFrame:
    idx = pd.date_range(start, periods=len(closes), freq="B", tz="Asia/Kolkata")
    return pd.DataFrame(
        {
            "Open": [c - 1 for c in closes],
            "High": [c + 2 for c in closes],
            "Low": [c - 2 for c in closes],
            "Close": closes,
            "Adj Close": closes,
            "Volume": [1000] * len(closes),
        },
        index=idx,
    )


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, dict[str, Any]]]:
    seen: list[tuple[str, dict[str, Any]]] = []
    frames = {"RELIANCE.NS": frame([1400.0, 1428.0]), "^NSEI": frame([25000.0, 24750.0])}

    def fake_history(ticker: str, **kwargs: Any) -> pd.DataFrame:
        seen.append((ticker, kwargs))
        if ticker == "BOOM.NS":
            raise RuntimeError("yahoo exploded")
        return frames.get(ticker, pd.DataFrame())

    monkeypatch.setattr(YFinanceProvider, "_history_sync", staticmethod(fake_history))
    return seen


def test_provider_satisfies_protocol() -> None:
    assert isinstance(YFinanceProvider(), MarketDataProvider)


def test_symbol_normalisation_and_ticker_mapping() -> None:
    assert normalize_symbol(" reliance.ns ") == "RELIANCE"
    assert normalize_index("bank nifty") == "BANKNIFTY"
    assert YFinanceProvider.to_ticker("RELIANCE") == "RELIANCE.NS"
    assert YFinanceProvider.to_ticker("RELIANCE", "BSE") == "RELIANCE.BO"
    assert YFinanceProvider.to_ticker("NIFTY50") == "^NSEI"
    with pytest.raises(ValueError):
        normalize_index("DOW")


async def test_get_quote_computes_change_from_previous_close(calls: list[Any]) -> None:
    q = await YFinanceProvider().get_quote("reliance")
    assert calls[0][0] == "RELIANCE.NS"
    assert q.symbol == "RELIANCE" and q.price == 1428.0 and q.previous_close == 1400.0
    assert q.change == pytest.approx(28.0) and q.change_pct == pytest.approx(2.0)
    assert q.trade_date == date(2026, 11, 17)  # session date, separate from fetch time


async def test_float32_noise_is_rounded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        YFinanceProvider,
        "_history_sync",
        staticmethod(lambda t, **kw: frame([1367.0, 1362.5999755859375])),
    )
    q = await YFinanceProvider().get_quote("RELIANCE")
    assert q.price == 1362.6 and q.change == -4.4 and q.change_pct == -0.322


async def test_get_index_uses_caret_ticker_and_canonical_code(calls: list[Any]) -> None:
    q = await YFinanceProvider().get_index("NIFTY 50")
    assert calls[0][0] == "^NSEI" and q.symbol == "NIFTY50" and q.change_pct == pytest.approx(-1.0)


async def test_get_ohlcv_returns_bars_with_exclusive_end(calls: list[Any]) -> None:
    s = await YFinanceProvider().get_ohlcv(
        "RELIANCE", start=date(2026, 11, 1), end=date(2026, 11, 17)
    )
    assert calls[0][1]["end"] == "2026-11-18"  # yfinance end is exclusive
    assert [b.date for b in s.bars] == [date(2026, 11, 16), date(2026, 11, 17)]
    assert s.bars[-1].close == 1428.0 and s.symbol == "RELIANCE"


async def test_empty_and_failing_upstream_raise_provider_errors(calls: list[Any]) -> None:
    with pytest.raises(SymbolNotFoundError):
        await YFinanceProvider().get_quote("NOPE")
    with pytest.raises(ProviderError, match="exploded"):
        await YFinanceProvider().get_quote("BOOM")


async def test_get_global_skips_missing_markets(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_history(ticker: str, **kwargs: Any) -> pd.DataFrame:
        return frame([80.0, 82.0]) if ticker == "BZ=F" else pd.DataFrame()

    monkeypatch.setattr(YFinanceProvider, "_history_sync", staticmethod(fake_history))
    out = await YFinanceProvider().get_global()
    assert [g.key for g in out] == ["brent"]
    assert out[0].unit == "USD/bbl" and out[0].change_pct == pytest.approx(2.5)
