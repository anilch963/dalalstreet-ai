"""Builds router_golden.jsonl: labelled queries (intent + expected symbols/sector/index).

Labels are correct by construction (each template belongs to exactly one intent).
Run:  python evals/datasets/build_router_set.py
"""

import itertools
import json
from pathlib import Path

COMPANIES = [
    ("TCS", "TCS"),
    ("Infosys", "INFY"),
    ("Reliance", "RELIANCE"),
    ("HDFC Bank", "HDFCBANK"),
    ("ICICI Bank", "ICICIBANK"),
    ("Airtel", "BHARTIARTL"),
    ("Maruti", "MARUTI"),
    ("Sun Pharma", "SUNPHARMA"),
    ("L&T", "LT"),
    ("Tata Steel", "TATASTEEL"),
    ("ITC", "ITC"),
    ("Wipro", "WIPRO"),
    ("Asian Paints", "ASIANPAINT"),
    ("SBI", "SBIN"),
]

STOCK_TEMPLATES = {
    "stock_deep_dive": [
        "Analyse {n}",
        "Give me a complete analysis of {n}",
        "Full research report on {n} stock",
    ],
    "stock_technical": [
        "What is the RSI of {n}?",
        "Is {n} trading above its 200-day moving average?",
        "Support and resistance levels for {n}",
        "Is {n} in an uptrend on the daily chart?",
    ],
    "stock_fundamental": [
        "How does {n}'s P/E compare with its peers?",
        "How strong is {n}'s balance sheet?",
        "What are {n}'s return on equity and margins?",
    ],
    "results_preview": [
        "When are {n}'s next quarterly results?",
        "What should we watch in {n}'s upcoming quarterly results?",
    ],
    "filings_qa": [
        "What did {n} management say about margins on the earnings call?",
        "What does {n}'s annual report say about capital expenditure?",
    ],
    "news_sentiment": [
        "What's the latest news on {n}?",
        "What is the news sentiment around {n} this week?",
    ],
    "alert_setup": [
        "Alert me if {n} falls 5% in a day",
        "Notify me when {n}'s RSI drops below 30",
    ],
}

FIXED = [
    ("How is the IT sector doing?", "sector_analysis", {"sector": "Information Technology"}),
    ("How are banking stocks performing this month?", "sector_analysis",
     {"sector": "Financial Services"}),
    ("What's the outlook for the pharma sector?", "sector_analysis", {"sector": "Healthcare"}),
    ("How have FMCG stocks done this week?", "sector_analysis",
     {"sector": "Fast Moving Consumer Goods"}),
    ("Is the auto sector outperforming the market?", "sector_analysis",
     {"sector": "Automobile and Auto Components"}),
    ("How are metal stocks doing?", "sector_analysis", {"sector": "Metals & Mining"}),
    ("Why did NIFTY move today?", "index_move", {"index": "NIFTY 50"}),
    ("Why is the Sensex down today?", "index_move", {"index": "SENSEX"}),
    ("What drove Bank Nifty this week?", "index_move", {"index": "BANK NIFTY"}),
    ("Why did the Indian stock market fall today?", "index_move", {}),
    ("What are FIIs doing this month?", "flows", {}),
    ("Show me FII and DII flows for the last week", "flows", {}),
    ("Are foreign investors selling Indian equities?", "flows", {}),
    ("Are DIIs still buying the dip?", "flows", {}),
    ("How will rising crude oil prices affect Indian markets?", "macro_geopolitics", {}),
    ("What does the US Fed rate decision mean for India?", "macro_geopolitics", {}),
    ("What does the Middle East conflict mean for Indian stocks?", "macro_geopolitics", {}),
    ("How does a weak rupee affect the Indian market?", "macro_geopolitics", {}),
    ("What is the difference between NSE and BSE?", "general", {}),
    ("Explain what the NIFTY 50 index is", "general", {}),
    ("What are the NSE trading hours?", "general", {}),
    ("What is a P/E ratio?", "general", {}),
]


def build() -> list[dict[str, object]]:
    rows: list[dict[str, object]] = []
    for intent, templates in STOCK_TEMPLATES.items():
        # rotate companies so every template meets several companies
        for i, (tpl, (name, sym)) in enumerate(
            zip(itertools.cycle(templates), itertools.islice(itertools.cycle(COMPANIES), 3, None))
        ):
            if i >= len(COMPANIES):  # 14 per intent, every company once
                break
            rows.append({"query": tpl.format(n=name), "intent": intent, "symbols": [sym]})
    for q, intent, extra in FIXED:
        rows.append({"query": q, "intent": intent, "symbols": [], **extra})
    # ambiguity case: HDFC -> HDFCBANK with a note
    rows.append({"query": "Analyse HDFC", "intent": "stock_deep_dive", "symbols": ["HDFCBANK"],
                 "expect_note": True})
    return rows


if __name__ == "__main__":
    out = Path(__file__).with_name("router_golden.jsonl")
    rows = build()
    out.write_text("\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8")
    print(f"wrote {len(rows)} rows to {out}")
