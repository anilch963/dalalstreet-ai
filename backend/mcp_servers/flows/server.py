"""flows-mcp (port 8103): NSE FII/DII cash-market flows (₹ crore)."""

from pydantic import BaseModel

from app.analytics.flows import FlowTrend
from app.analytics.flows import fii_dii_trend as _trend
from app.repositories.market import FiiDiiRow
from mcp_servers.common import create_server, db_tool, deps

mcp = create_server(
    "flows",
    "Institutional flows in the NSE cash segment. FII = foreign portfolio investors, "
    "DII = domestic institutions. All values are INR crore; positive net = net buying.",
)


class FiiDiiSummary(BaseModel):
    days_requested: int
    days_available: int
    rows: list[FiiDiiRow]  # newest first
    fii_net_total: float
    dii_net_total: float
    unit: str = "INR crore"
    note: str | None = None


@mcp.tool()
@db_tool
async def get_fii_dii(days: int = 10) -> FiiDiiSummary:
    """Daily FII/DII buy, sell and net values for the last `days` trading days (1–250)."""
    days = max(1, min(days, 250))
    rows = await deps.repo().fii_dii(days)
    return FiiDiiSummary(
        days_requested=days,
        days_available=len(rows),
        rows=rows,
        fii_net_total=round(sum(r.fii_net or 0 for r in rows), 2),
        dii_net_total=round(sum(r.dii_net or 0 for r in rows), 2),
        note=None if rows else "No FII/DII data ingested yet.",
    )


@mcp.tool()
@db_tool
async def fii_dii_trend(days: int = 30) -> FlowTrend:
    """Flow trend: totals, 5d/20d sums, buy/sell day counts, current streaks and the
    cumulative net series over the last `days` trading days (5–250)."""
    days = max(5, min(days, 250))
    return _trend(await deps.repo().fii_dii(days), days_requested=days)
