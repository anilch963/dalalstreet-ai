import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from app.models import Base
from app.scripts.seed_symbols import (
    Constituent,
    load_local_constituents,
    merge,
    parse_nse_csv,
)


def test_local_snapshot_has_50_unique_canonical_symbols() -> None:
    items = load_local_constituents()
    assert len({c.symbol for c in items}) == 50
    assert all(c.sector for c in items)
    assert {"RELIANCE", "TCS", "HDFCBANK", "INFY"} <= {c.symbol for c in items}


def test_exchange_suffix_rejected() -> None:
    with pytest.raises(ValidationError):
        Constituent(symbol="RELIANCE.NS", name="x", sector="y")


def test_parse_nse_csv_and_merge_keeps_local_industry() -> None:
    csv_text = (
        "﻿Company Name,Industry,Symbol,Series,ISIN Code\n"
        "Tata Consultancy Services Ltd.,Information Technology,TCS,EQ,INE467B01029\n"
    )
    nse = parse_nse_csv(csv_text)
    assert nse[0].symbol == "TCS" and nse[0].isin == "INE467B01029"
    merged = merge(load_local_constituents(), nse)
    assert merged[0].industry == "IT Services"


def test_all_models_compile_for_postgres() -> None:
    from sqlalchemy.schema import CreateTable

    dialect = postgresql.dialect()  # type: ignore[no-untyped-call]
    names = set(Base.metadata.tables)
    assert {
        "users",
        "watchlists",
        "watchlist_items",
        "symbols",
        "ohlcv_daily",
        "fii_dii_daily",
        "quarterly_results",
        "news_items",
        "reports",
        "alert_rules",
    } <= names
    for table in Base.metadata.sorted_tables:
        assert str(CreateTable(table).compile(dialect=dialect))
