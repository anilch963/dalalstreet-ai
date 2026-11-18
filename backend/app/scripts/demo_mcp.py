"""Call every MCP tool for RELIANCE through MultiServerMCPClient (exactly as agents will).

Prereqs: the 4 MCP servers running (docker compose up, or `python -m mcp_servers.<name>`),
Postgres seeded + ingested for DB-backed tools (breadth, flows, news).

    uv run python -m app.scripts.demo_mcp [--symbol RELIANCE] [--full]
"""

import argparse
import asyncio
import contextlib
import json
import sys
from typing import Any

from app.services.mcp_client import get_mcp_client


def calls(symbol: str) -> list[tuple[str, dict[str, Any]]]:
    return [
        ("get_quote", {"symbol": symbol}),
        ("get_ohlcv", {"symbol": symbol, "days": 10}),
        ("get_index", {"name": "NIFTY 50"}),
        ("get_market_breadth", {"index": "NIFTY 50"}),
        ("symbol_lookup", {"query": "reliance"}),
        ("get_global_indices", {}),
        ("compute_indicators", {"symbol": symbol}),
        ("support_resistance", {"symbol": symbol}),
        ("get_fii_dii", {"days": 5}),
        ("fii_dii_trend", {"days": 30}),
        ("search_news", {"symbol": symbol, "days": 7, "limit": 5}),
        ("search_global_news", {"query": "crude oil prices", "limit": 5}),
    ]


def _render(result: Any, full: bool) -> str:
    if isinstance(result, list):  # content blocks
        text = "\n".join(b.get("text", "") if isinstance(b, dict) else str(b) for b in result)
    else:
        text = str(result)
    with contextlib.suppress(json.JSONDecodeError, TypeError):
        text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
    if not full and len(text) > 1500:
        text = text[:1500] + f"\n… ({len(text) - 1500} more chars, use --full)"
    return text


async def main(symbol: str, full: bool) -> None:
    if hasattr(sys.stdout, "reconfigure"):  # Windows consoles default to cp1252
        sys.stdout.reconfigure(encoding="utf-8")
    tools = {t.name: t for t in await get_mcp_client().get_tools()}
    print(f"Loaded {len(tools)} tools: {', '.join(sorted(tools))}\n")
    for name, args in calls(symbol):
        print(f"=== {name}({json.dumps(args)}) ===")
        if name not in tools:
            print("!! tool not available\n")
            continue
        try:
            print(_render(await tools[name].ainvoke(args), full), "\n")
        except Exception as exc:  # noqa: BLE001 - demo: show and continue
            print(f"!! error: {exc}\n")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--symbol", default="RELIANCE")
    p.add_argument("--full", action="store_true", help="do not truncate output")
    a = p.parse_args()
    asyncio.run(main(a.symbol, a.full))
