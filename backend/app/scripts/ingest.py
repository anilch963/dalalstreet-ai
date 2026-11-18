"""Run ingestion jobs once, without the ARQ scheduler.

uv run python -m app.scripts.ingest prices            # incremental; backfills empty symbols
uv run python -m app.scripts.ingest fii-dii           # today's NSE report
uv run python -m app.scripts.ingest fii-dii --csv f.csv
uv run python -m app.scripts.ingest news
"""

import argparse
import asyncio
import json
from pathlib import Path
from typing import Any

from app.ingest.fii_dii import parse_fii_dii_csv
from app.workers import settings as w


async def main(args: argparse.Namespace) -> None:
    ctx: dict[str, Any] = {}
    await w.startup(ctx)
    try:
        if args.job == "prices":
            result = await w.ingest_prices_job(ctx, force=True)
        elif args.job == "fii-dii" and args.csv:
            text = await asyncio.to_thread(Path(args.csv).read_text, encoding="utf-8")
            rows = parse_fii_dii_csv(text)
            for row in rows:
                await ctx["repo"].upsert_fii_dii(row)
            result = {"status": "ok", "rows": len(rows)}
        elif args.job == "fii-dii":
            result = await w.ingest_fii_dii_job(ctx, force=True)
        elif args.job == "fundamentals":
            result = await w.ingest_fundamentals_job(ctx)
        else:
            result = await w.ingest_news_job(ctx)
        print(json.dumps(result, indent=2, default=str))
    finally:
        await w.shutdown(ctx)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("job", choices=["prices", "fii-dii", "news", "fundamentals"])
    p.add_argument("--csv", help="fii-dii only: load rows from a CSV instead of NSE")
    asyncio.run(main(p.parse_args()))
