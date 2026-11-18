"""Run ingestion jobs once, without the ARQ scheduler (also the Azure Container Apps Jobs entry).

uv run python -m app.scripts.ingest prices            # incremental; backfills empty symbols
uv run python -m app.scripts.ingest fii-dii           # today's NSE report
uv run python -m app.scripts.ingest fii-dii --csv f.csv
uv run python -m app.scripts.ingest news
uv run python -m app.scripts.ingest fundamentals
uv run python -m app.scripts.ingest digests           # AI digest per watchlist stock

--scheduled  respect the NSE trading calendar (skip weekends/holidays) like the ARQ crons;
             without it, manual runs always execute.
Exit code is non-zero when the job raises, so a failed Container Apps Job execution is visible.
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from app.ingest.fii_dii import parse_fii_dii_csv
from app.workers import settings as w

JOBS = ["prices", "fii-dii", "news", "fundamentals", "digests"]


async def run_job(ctx: dict[str, Any], job: str, *, force: bool, csv: str | None = None) -> Any:
    if job == "prices":
        return await w.ingest_prices_job(ctx, force=force)
    if job == "fii-dii" and csv:
        text = await asyncio.to_thread(Path(csv).read_text, encoding="utf-8")
        rows = parse_fii_dii_csv(text)
        for row in rows:
            await ctx["repo"].upsert_fii_dii(row)
        return {"status": "ok", "rows": len(rows)}
    if job == "fii-dii":
        return await w.ingest_fii_dii_job(ctx, force=force)
    if job == "fundamentals":
        return await w.ingest_fundamentals_job(ctx)
    if job == "digests":
        return await w.generate_digests_job(ctx, force=force)
    return await w.ingest_news_job(ctx)


async def main(args: argparse.Namespace) -> None:
    ctx: dict[str, Any] = {}
    await w.startup(ctx)
    try:
        result = await run_job(ctx, args.job, force=not args.scheduled, csv=args.csv)
        print(json.dumps(result, indent=2, default=str))
    finally:
        await w.shutdown(ctx)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("job", choices=JOBS)
    p.add_argument("--csv", help="fii-dii only: load rows from a CSV instead of NSE")
    p.add_argument("--scheduled", action="store_true", help="skip non-trading days")
    asyncio.run(main(p.parse_args()))
