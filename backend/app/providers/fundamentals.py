"""Fundamentals provider interface + yfinance adapter (dev).

Monetary values are converted to INR crore (1 crore = 1e7). Ratios are percentages
unless noted. A BSE/NSE XBRL adapter can implement the same protocol later.
"""

import asyncio
import math
from datetime import UTC, date, datetime
from typing import Any, Literal, Protocol, runtime_checkable

import pandas as pd
from pydantic import BaseModel

from app.providers.base import ProviderError, SymbolNotFoundError, normalize_symbol

CRORE = 1e7
SOURCE = "yfinance"


class Ratios(BaseModel):
    symbol: str
    as_of: datetime
    currency: str | None = "INR"
    market_cap_cr: float | None = None
    pe_ttm: float | None = None
    pe_forward: float | None = None
    pb: float | None = None
    ev_to_ebitda: float | None = None
    roe_pct: float | None = None
    roa_pct: float | None = None
    debt_to_equity: float | None = None  # as reported by source (percent-style, e.g. 9.83)
    gross_margin_pct: float | None = None
    operating_margin_pct: float | None = None
    net_margin_pct: float | None = None
    revenue_growth_yoy_pct: float | None = None
    earnings_growth_yoy_pct: float | None = None
    dividend_yield_pct: float | None = None
    eps_ttm: float | None = None
    book_value_per_share: float | None = None
    current_ratio: float | None = None
    beta: float | None = None
    high_52w: float | None = None
    low_52w: float | None = None
    source: str = SOURCE


class QuarterRow(BaseModel):
    period_end: date
    fiscal_year: int  # Indian FY, e.g. 2027 for FY27 (Apr-2026..Mar-2027)
    quarter: int  # 1..4 (Q1 = Apr–Jun)
    label: str  # "Q2 FY27"
    revenue_cr: float | None = None
    ebitda_cr: float | None = None
    operating_income_cr: float | None = None
    net_profit_cr: float | None = None
    eps: float | None = None
    ebitda_margin_pct: float | None = None
    net_margin_pct: float | None = None
    revenue_yoy_pct: float | None = None
    net_profit_yoy_pct: float | None = None
    revenue_qoq_pct: float | None = None
    net_profit_qoq_pct: float | None = None


class QuarterlyResults(BaseModel):
    symbol: str
    quarters: list[QuarterRow]  # newest first
    consolidated: bool = True
    source: str = SOURCE
    note: str | None = None


class Shareholding(BaseModel):
    symbol: str
    promoter_or_insider_pct: float | None = None
    institutions_pct: float | None = None
    institutions_float_pct: float | None = None
    institutions_count: int | None = None
    source: str = SOURCE
    note: str = (
        "Source reports insiders (≈ promoters) and institutions only; the FII vs DII split "
        "from NSE shareholding patterns will come with the XBRL adapter."
    )


EventType = Literal["results", "ex_dividend"]


class CalendarEvent(BaseModel):
    symbol: str
    event: EventType
    event_date: date
    eps_estimate_avg: float | None = None
    revenue_estimate_avg_cr: float | None = None
    source: str = SOURCE


@runtime_checkable
class FundamentalsProvider(Protocol):
    name: str

    async def get_ratios(self, symbol: str) -> Ratios: ...

    async def get_quarterly(self, symbol: str) -> QuarterlyResults: ...

    async def get_shareholding(self, symbol: str) -> Shareholding: ...

    async def get_events(self, symbol: str) -> list[CalendarEvent]: ...


# --- helpers ---------------------------------------------------------------------------


def _f(v: Any, scale: float = 1.0, nd: int = 2) -> float | None:
    if v is None or isinstance(v, str):
        return None
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if math.isnan(x) or math.isinf(x):
        return None
    return round(x * scale, nd)


def indian_fy(period_end: date) -> tuple[int, int]:
    """(fiscal_year, quarter) for a quarter ending on `period_end` (Indian FY Apr–Mar)."""
    m = period_end.month
    quarter = {6: 1, 9: 2, 12: 3, 3: 4}.get(m)
    if quarter is None:  # non-standard quarter end: map by month bucket
        quarter = ((m - 4) % 12) // 3 + 1
    fy = period_end.year if m <= 3 else period_end.year + 1
    return fy, quarter


def _pct_change(cur: float | None, prev: float | None) -> float | None:
    if cur is None or prev is None or prev == 0:
        return None
    return round((cur / prev - 1) * 100 if prev > 0 else (cur - prev) / abs(prev) * 100, 2)


def _shift_months(d: date, months: int) -> tuple[int, int]:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return y, m + 1


def quarters_from_frame(df: pd.DataFrame) -> list[QuarterRow]:
    """yfinance quarterly_income_stmt (rows = items, columns = period ends)."""

    def row(*names: str) -> pd.Series | None:
        for n in names:
            if n in df.index:
                return df.loc[n]
        return None

    rev = row("Total Revenue", "Operating Revenue")
    ebitda = row("EBITDA", "Normalized EBITDA")
    op = row("Operating Income")
    ni = row("Net Income", "Net Income Common Stockholders")
    eps = row("Diluted EPS", "Basic EPS")
    rows: dict[date, QuarterRow] = {}
    for col in df.columns:
        pe = pd.Timestamp(col).date()
        fy, q = indian_fy(pe)
        r = QuarterRow(
            period_end=pe,
            fiscal_year=fy,
            quarter=q,
            label=f"Q{q} FY{fy % 100:02d}",
            revenue_cr=_f(rev[col], 1 / CRORE) if rev is not None else None,
            ebitda_cr=_f(ebitda[col], 1 / CRORE) if ebitda is not None else None,
            operating_income_cr=_f(op[col], 1 / CRORE) if op is not None else None,
            net_profit_cr=_f(ni[col], 1 / CRORE) if ni is not None else None,
            eps=_f(eps[col]) if eps is not None else None,
        )
        if r.revenue_cr:
            if r.ebitda_cr is not None:
                r.ebitda_margin_pct = round(r.ebitda_cr / r.revenue_cr * 100, 2)
            if r.net_profit_cr is not None:
                r.net_margin_pct = round(r.net_profit_cr / r.revenue_cr * 100, 2)
        if r.revenue_cr is not None or r.net_profit_cr is not None:
            rows[pe] = r

    def find(y: int, m: int) -> QuarterRow | None:
        return next((r for d, r in rows.items() if d.year == y and d.month == m), None)

    for r in rows.values():
        prev_year = find(r.period_end.year - 1, r.period_end.month)
        prev_q = find(*_shift_months(r.period_end, -3))
        if prev_year:
            r.revenue_yoy_pct = _pct_change(r.revenue_cr, prev_year.revenue_cr)
            r.net_profit_yoy_pct = _pct_change(r.net_profit_cr, prev_year.net_profit_cr)
        if prev_q:
            r.revenue_qoq_pct = _pct_change(r.revenue_cr, prev_q.revenue_cr)
            r.net_profit_qoq_pct = _pct_change(r.net_profit_cr, prev_q.net_profit_cr)
    return sorted(rows.values(), key=lambda r: r.period_end, reverse=True)


def ratios_from_info(symbol: str, info: dict[str, Any]) -> Ratios:
    def pct(key: str) -> float | None:
        return _f(info.get(key), 100)

    dy = info.get("dividendYield")
    # yfinance >= 0.2.5x reports dividendYield already in percent (e.g. 1.99)
    dividend_pct = _f(dy) if dy is not None and float(dy) > 0.5 else _f(dy, 100)
    return Ratios(
        symbol=symbol,
        as_of=datetime.now(UTC),
        currency=info.get("financialCurrency") or info.get("currency"),
        market_cap_cr=_f(info.get("marketCap"), 1 / CRORE),
        pe_ttm=_f(info.get("trailingPE")),
        pe_forward=_f(info.get("forwardPE")),
        pb=_f(info.get("priceToBook")),
        ev_to_ebitda=_f(info.get("enterpriseToEbitda")),
        roe_pct=pct("returnOnEquity"),
        roa_pct=pct("returnOnAssets"),
        debt_to_equity=_f(info.get("debtToEquity")),
        gross_margin_pct=pct("grossMargins"),
        operating_margin_pct=pct("operatingMargins"),
        net_margin_pct=pct("profitMargins"),
        revenue_growth_yoy_pct=pct("revenueGrowth"),
        earnings_growth_yoy_pct=pct("earningsGrowth"),
        dividend_yield_pct=dividend_pct,
        eps_ttm=_f(info.get("trailingEps")),
        book_value_per_share=_f(info.get("bookValue")),
        current_ratio=_f(info.get("currentRatio")),
        beta=_f(info.get("beta"), nd=3),
        high_52w=_f(info.get("fiftyTwoWeekHigh")),
        low_52w=_f(info.get("fiftyTwoWeekLow")),
    )


def events_from_calendar(symbol: str, cal: dict[str, Any]) -> list[CalendarEvent]:
    events: list[CalendarEvent] = []
    earnings = cal.get("Earnings Date") or []
    if isinstance(earnings, date):
        earnings = [earnings]
    for d in earnings[:1]:
        events.append(
            CalendarEvent(
                symbol=symbol,
                event="results",
                event_date=d,
                eps_estimate_avg=_f(cal.get("Earnings Average")),
                revenue_estimate_avg_cr=_f(cal.get("Revenue Average"), 1 / CRORE),
            )
        )
    ex = cal.get("Ex-Dividend Date")
    if isinstance(ex, date):
        events.append(CalendarEvent(symbol=symbol, event="ex_dividend", event_date=ex))
    return events


class YFinanceFundamentals:
    name = SOURCE

    @staticmethod
    def _ticker(symbol: str) -> Any:
        import yfinance as yf

        return yf.Ticker(f"{normalize_symbol(symbol)}.NS")

    async def _run(self, fn: Any, what: str) -> Any:
        try:
            return await asyncio.to_thread(fn)
        except Exception as exc:  # noqa: BLE001
            raise ProviderError(f"yfinance {what} failed: {exc}") from exc

    async def get_ratios(self, symbol: str) -> Ratios:
        s = normalize_symbol(symbol)
        info = await self._run(lambda: self._ticker(s).info, "info")
        if not info or info.get("quoteType") is None and info.get("marketCap") is None:
            raise SymbolNotFoundError(f"no fundamentals for {s}")
        return ratios_from_info(s, info)

    async def get_quarterly(self, symbol: str) -> QuarterlyResults:
        s = normalize_symbol(symbol)
        df = await self._run(lambda: self._ticker(s).quarterly_income_stmt, "quarterly")
        if df is None or df.empty:
            raise SymbolNotFoundError(f"no quarterly results for {s}")
        return QuarterlyResults(
            symbol=s,
            quarters=quarters_from_frame(df),
            note="Quarterly history from the source can have gaps; YoY/QoQ are only "
            "computed when the exact comparison quarter is present.",
        )

    async def get_shareholding(self, symbol: str) -> Shareholding:
        s = normalize_symbol(symbol)
        df = await self._run(lambda: self._ticker(s).major_holders, "holders")
        if df is None or df.empty:
            raise SymbolNotFoundError(f"no shareholding for {s}")
        vals = {str(k): v for k, v in df.iloc[:, 0].items()}
        count = _f(vals.get("institutionsCount"), nd=0)
        return Shareholding(
            symbol=s,
            promoter_or_insider_pct=_f(vals.get("insidersPercentHeld"), 100),
            institutions_pct=_f(vals.get("institutionsPercentHeld"), 100),
            institutions_float_pct=_f(vals.get("institutionsFloatPercentHeld"), 100),
            institutions_count=int(count) if count is not None else None,
        )

    async def get_events(self, symbol: str) -> list[CalendarEvent]:
        s = normalize_symbol(symbol)
        cal = await self._run(lambda: self._ticker(s).calendar, "calendar")
        return events_from_calendar(s, cal or {})
