from datetime import date, datetime
from typing import Any

from sqlalchemy import Date, DateTime, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class ResultsCalendarEvent(Base):
    """Upcoming/recent corporate events: quarterly results dates, ex-dividend dates."""

    __tablename__ = "results_calendar"
    __table_args__ = (
        UniqueConstraint("symbol", "event", "event_date", name="uq_results_calendar_event"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    symbol: Mapped[str] = mapped_column(String(32), index=True)
    event: Mapped[str] = mapped_column(String(20))  # results | ex_dividend
    event_date: Mapped[date] = mapped_column(Date, index=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)
    source: Mapped[str] = mapped_column(String(32), default="yfinance")
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
