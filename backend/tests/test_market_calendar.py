from datetime import date, datetime

from app.core.market_calendar import IST, is_market_open, is_trading_day, nse_holidays


def test_holiday_file_loads() -> None:
    assert date(2026, 1, 26) in nse_holidays()


def test_weekend_and_holiday_are_not_trading_days() -> None:
    assert not is_trading_day(date(2026, 11, 21))  # Saturday
    assert not is_trading_day(date(2026, 1, 26))  # Republic Day (Monday)
    assert is_trading_day(date(2026, 11, 18))  # Wednesday


def test_market_hours_boundaries_in_ist() -> None:
    d = (2026, 11, 18)
    assert not is_market_open(datetime(*d, 9, 14, tzinfo=IST))
    assert is_market_open(datetime(*d, 9, 15, tzinfo=IST))
    assert is_market_open(datetime(*d, 15, 29, tzinfo=IST))
    assert not is_market_open(datetime(*d, 15, 30, tzinfo=IST))


def test_utc_input_is_converted_to_ist() -> None:
    from datetime import UTC

    # 04:00 UTC == 09:30 IST
    assert is_market_open(datetime(2026, 11, 18, 4, 0, tzinfo=UTC))
