"""Import every model so Base.metadata is complete (used by Alembic)."""

from app.db.base import Base
from app.models.content import AlertRule, NewsItem, Report
from app.models.filings import FilingChunk, FilingDocument
from app.models.fundamentals import ResultsCalendarEvent
from app.models.market import FiiDiiDaily, OhlcvDaily, QuarterlyResult
from app.models.symbol import Symbol
from app.models.user import User
from app.models.watchlist import Watchlist, WatchlistItem

__all__ = [
    "AlertRule",
    "Base",
    "FiiDiiDaily",
    "FilingChunk",
    "FilingDocument",
    "NewsItem",
    "OhlcvDaily",
    "QuarterlyResult",
    "Report",
    "ResultsCalendarEvent",
    "Symbol",
    "User",
    "Watchlist",
    "WatchlistItem",
]
