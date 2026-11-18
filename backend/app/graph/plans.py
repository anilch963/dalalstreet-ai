"""Intent -> specialist plan table (used by the Supervisor).

Agents named here but not yet registered in the graph are skipped with a warning and
reported as data gaps.
"""

from app.schemas.common import Intent

PLANS: dict[Intent, list[str]] = {
    Intent.STOCK_DEEP_DIVE: [
        "market_data",
        "technical",
        "fundamental",
        "quarterly_results",
        "sector",
        "india_news",
        "sentiment",
        "fii_dii_flow",
        "filings_rag",
    ],
    Intent.STOCK_TECHNICAL: ["market_data", "technical"],
    Intent.STOCK_FUNDAMENTAL: ["market_data", "fundamental", "quarterly_results", "filings_rag"],
    Intent.RESULTS_PREVIEW: [
        "market_data",
        "quarterly_results",
        "fundamental",
        "india_news",
        "sentiment",
        "filings_rag",
    ],
    Intent.SECTOR_ANALYSIS: [
        "sector",
        "india_news",
        "sentiment",
        "fii_dii_flow",
        "global_macro",
        "geo_risk",
    ],
    Intent.INDEX_MOVE: [
        "market_data",
        "sector",
        "fii_dii_flow",
        "global_macro",
        "india_news",
        "geo_risk",
        "sentiment",
    ],
    Intent.NEWS_SENTIMENT: ["india_news", "sentiment"],
    Intent.FLOWS: ["fii_dii_flow", "market_data"],
    Intent.MACRO_GEOPOLITICS: ["global_macro", "geo_risk", "india_news"],
    Intent.FILINGS_QA: ["filings_rag"],
    Intent.ALERT_SETUP: ["alert"],
    Intent.GENERAL: ["market_data", "india_news"],
}

# Post-fan-out agents (run after all specialists, before synthesis) per intent.
RISK_INTENTS = {
    Intent.STOCK_DEEP_DIVE,
    Intent.STOCK_TECHNICAL,
    Intent.STOCK_FUNDAMENTAL,
    Intent.RESULTS_PREVIEW,
}
