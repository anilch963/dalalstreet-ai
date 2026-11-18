from datetime import date
from decimal import Decimal

from sqlalchemy import BigInteger, Boolean, Date, Numeric, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, TimestampMixin


class OhlcvDaily(TimestampMixin, Base):
    """Daily bars. `symbol` is a canonical NSE symbol or an index code (e.g. NIFTY50)."""

    __tablename__ = "ohlcv_daily"

    symbol: Mapped[str] = mapped_column(String(32), primary_key=True)
    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    open: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    high: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    low: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    close: Mapped[Decimal] = mapped_column(Numeric(14, 4))
    adj_close: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    volume: Mapped[int | None] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(32), default="yfinance")


class FiiDiiDaily(TimestampMixin, Base):
    """NSE daily FII/FPI and DII cash-market activity, values in ₹ crore."""

    __tablename__ = "fii_dii_daily"

    trade_date: Mapped[date] = mapped_column(Date, primary_key=True)
    fii_buy: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    fii_sell: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    fii_net: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    dii_buy: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    dii_sell: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    dii_net: Mapped[Decimal | None] = mapped_column(Numeric(16, 2))
    source: Mapped[str] = mapped_column(String(32), default="nse")


class QuarterlyResult(TimestampMixin, Base):
    """Quarterly P&L snapshot. Monetary values in ₹ crore."""

    __tablename__ = "quarterly_results"
    __table_args__ = (
        UniqueConstraint(
            "symbol", "period_end", "consolidated", name="uq_quarterly_results_symbol_period"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    fiscal_year: Mapped[int]  # e.g. 2026 for FY26
    quarter: Mapped[int]  # 1..4 (Indian FY: Q1 = Apr–Jun)
    period_end: Mapped[date] = mapped_column(Date)
    consolidated: Mapped[bool] = mapped_column(Boolean, default=True)
    revenue: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    ebitda: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    net_profit: Mapped[Decimal | None] = mapped_column(Numeric(18, 2))
    eps: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    source: Mapped[str] = mapped_column(String(32), default="yfinance")
