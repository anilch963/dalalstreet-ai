"""MarketDataProvider protocol + adapters."""

from app.config import get_settings
from app.providers.base import MarketDataProvider


def build_provider() -> MarketDataProvider:
    """Uncached provider selected by settings.market_data_provider."""
    name = get_settings().market_data_provider
    if name == "yfinance":
        from app.providers.yfinance_provider import YFinanceProvider

        return YFinanceProvider()
    raise ValueError(f"unknown market data provider {name!r}")
