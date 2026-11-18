"""NSE daily FII/DII cash-market activity.

Primary source: NSE's JSON endpoint behind https://www.nseindia.com/reports/fii-dii.
NSE may refuse automated clients; the job fails gracefully (logs, writes nothing)
and data can be loaded from a CSV export instead (`parse_fii_dii_csv`).
"""

import asyncio
import csv
import io
import logging
from datetime import date, datetime
from typing import Any

import httpx

from app.repositories.market import FiiDiiRow, MarketRepository

logger = logging.getLogger(__name__)

NSE_REPORT_PAGE = "https://www.nseindia.com/reports/fii-dii"
NSE_FII_DII_API = "https://www.nseindia.com/api/fiidiiTradeReact"


class FiiDiiFetchError(Exception):
    pass


def _num(v: Any) -> float | None:
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if s in {"", "-", "NA"}:
        return None
    return float(s)


def _date(v: str) -> date:
    v = v.strip()
    for fmt in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d/%m/%Y"):
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"unrecognised date {v!r}")


def parse_fii_dii(payload: list[dict[str, Any]]) -> FiiDiiRow:
    """Parse NSE JSON: [{category: 'FII/FPI *'|'DII **', date, buyValue, sellValue, netValue}]."""
    fii = next((p for p in payload if "FII" in str(p.get("category", "")).upper()), None)
    dii = next((p for p in payload if "DII" in str(p.get("category", "")).upper()), None)
    if fii is None or dii is None:
        raise ValueError("payload missing FII or DII category")
    d_fii, d_dii = _date(fii["date"]), _date(dii["date"])
    if d_fii != d_dii:
        raise ValueError(f"FII date {d_fii} != DII date {d_dii}")
    return FiiDiiRow(
        trade_date=d_fii,
        fii_buy=_num(fii.get("buyValue")),
        fii_sell=_num(fii.get("sellValue")),
        fii_net=_num(fii.get("netValue")),
        dii_buy=_num(dii.get("buyValue")),
        dii_sell=_num(dii.get("sellValue")),
        dii_net=_num(dii.get("netValue")),
        source="nse",
    )


def parse_fii_dii_csv(text: str) -> list[FiiDiiRow]:
    """CSV with columns: date, fii_buy, fii_sell, fii_net, dii_buy, dii_sell, dii_net (₹ cr)."""
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    rows = []
    for r in reader:
        r = {k.strip().lower(): v for k, v in r.items() if k}
        fii_buy, fii_sell = _num(r.get("fii_buy")), _num(r.get("fii_sell"))
        dii_buy, dii_sell = _num(r.get("dii_buy")), _num(r.get("dii_sell"))
        fii_net = _num(r.get("fii_net"))
        dii_net = _num(r.get("dii_net"))
        if fii_net is None and fii_buy is not None and fii_sell is not None:
            fii_net = round(fii_buy - fii_sell, 2)
        if dii_net is None and dii_buy is not None and dii_sell is not None:
            dii_net = round(dii_buy - dii_sell, 2)
        rows.append(
            FiiDiiRow(
                trade_date=_date(r["date"]),
                fii_buy=fii_buy,
                fii_sell=fii_sell,
                fii_net=fii_net,
                dii_buy=dii_buy,
                dii_sell=dii_sell,
                dii_net=dii_net,
                source="csv",
            )
        )
    return rows


async def fetch_fii_dii(
    client: httpx.AsyncClient, retries: int = 3, base_delay: float = 2.0
) -> list[dict[str, Any]]:
    last_exc: Exception | None = None
    for attempt in range(retries):
        try:
            # The report page sets the session cookies the API expects.
            await client.get(NSE_REPORT_PAGE)
            resp = await client.get(
                NSE_FII_DII_API,
                headers={"Accept": "application/json", "Referer": NSE_REPORT_PAGE},
            )
            resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, list) or not data:
                raise FiiDiiFetchError(f"unexpected payload: {str(data)[:200]}")
            return data
        except (httpx.HTTPError, ValueError, FiiDiiFetchError) as exc:
            last_exc = exc
            logger.warning(
                "fii/dii fetch attempt failed", extra={"attempt": attempt + 1, "error": repr(exc)}
            )
            if attempt < retries - 1:
                await asyncio.sleep(base_delay * 2**attempt)
    raise FiiDiiFetchError(f"NSE FII/DII fetch failed after {retries} attempts: {last_exc!r}")


async def ingest_fii_dii(
    repo: MarketRepository, client: httpx.AsyncClient, retries: int = 3, base_delay: float = 2.0
) -> dict[str, Any]:
    """Never raises: returns a status dict so the scheduler keeps running."""
    try:
        row = parse_fii_dii(await fetch_fii_dii(client, retries, base_delay))
    except (FiiDiiFetchError, ValueError, KeyError) as exc:
        logger.error("fii/dii ingest failed", extra={"error": repr(exc)})
        return {"status": "failed", "reason": str(exc)}
    await repo.upsert_fii_dii(row)
    logger.info("fii/dii ingested", extra={"trade_date": row.trade_date.isoformat()})
    return {"status": "ok", "trade_date": row.trade_date.isoformat()}
