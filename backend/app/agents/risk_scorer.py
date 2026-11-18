"""Risk Scorer: deterministic weighted composite over specialist evidence + MCP risk stats.

Runs after the fan-out (it reads other agents' findings). Component scores are 0..100
(higher = riskier); the LLM only phrases the explanation.
"""

from datetime import date, datetime
from typing import Any

from app.agents.base import AgentDeps, call_tool, compact, interpret, metric
from app.config import get_settings
from app.core.market_calendar import now_ist
from app.schemas.common import Citation, Finding
from app.schemas.risk_scorer import RiskAssessment, RiskComponent, RiskExplanationLLM

NAME = "risk_scorer"


def clamp(x: float) -> float:
    return round(max(0.0, min(100.0, x)), 1)


def linear(x: float, x0: float, y0: float, x1: float, y1: float) -> float:
    return clamp(y0 + (x - x0) * (y1 - y0) / (x1 - x0))


def _ev(findings: dict[str, Any], agent: str, prefix: str) -> dict[str, Any] | None:
    f = findings.get(agent) or {}
    for k, v in (f.get("evidence") or {}).items():
        if k.startswith(prefix) and isinstance(v, dict) and "error" not in v:
            return v
    return None


def score_technical(snap: dict[str, Any]) -> RiskComponent | None:
    sig = snap.get("signals") or {}
    score, drivers = 50.0, []
    if sig.get("price_above_ema200") is False:
        score += 15
        drivers.append("price below EMA200")
    elif sig.get("price_above_ema200") is True:
        score -= 10
        drivers.append("price above EMA200")
    if snap.get("supertrend_direction") == "down":
        score += 10
        drivers.append("Supertrend down")
    rsi = snap.get("rsi14")
    if rsi is not None and (rsi >= 70 or rsi <= 30):
        score += 10
        drivers.append(f"RSI14 {rsi} at an extreme")
    if sig.get("trend_strength") == "strong" and sig.get("ema20_above_ema50") is False:
        score += 10
        drivers.append("strong downtrend (ADX)")
    return RiskComponent(
        name="technical",
        score=clamp(score),
        weight=0,
        drivers=drivers,
        inputs={"rsi14": rsi, "supertrend": snap.get("supertrend_direction")},
    )


def score_fundamental(ratios: dict[str, Any], peers: dict[str, Any] | None) -> RiskComponent | None:
    score, drivers = 50.0, []
    pe, med = ratios.get("pe_ttm"), ((peers or {}).get("peer_median") or {}).get("pe_ttm")
    if pe and med:
        rel = pe / med
        if rel > 1.3:
            score += 15
            drivers.append(f"P/E {pe} vs peer median {med} (premium)")
        elif rel < 0.8:
            score -= 10
            drivers.append(f"P/E {pe} vs peer median {med} (discount)")
    de = ratios.get("debt_to_equity")
    if de is not None and de > 100:
        score += 15
        drivers.append(f"debt/equity {de}")
    roe = ratios.get("roe_pct")
    if roe is not None:
        if roe < 10:
            score += 10
            drivers.append(f"ROE {roe}%")
        elif roe > 20:
            score -= 10
            drivers.append(f"ROE {roe}%")
    if pe is None and roe is None and de is None:
        return None
    return RiskComponent(
        name="fundamental",
        score=clamp(score),
        weight=0,
        drivers=drivers,
        inputs={"pe_ttm": pe, "peer_median_pe": med, "roe_pct": roe, "debt_to_equity": de},
    )


def score_flows(trend: dict[str, Any]) -> RiskComponent | None:
    if not trend.get("days_available"):
        return None
    score, drivers = 50.0, []
    f5 = trend.get("fii_net_5d") or 0
    score += 10 if f5 < 0 else -10
    drivers.append(f"FII 5-day net {f5} cr")
    st = trend.get("fii_streak") or {}
    if st.get("direction") == "selling" and st.get("days", 0) >= 5:
        score += 10
        drivers.append(f"FII selling streak {st['days']} days")
    return RiskComponent(
        name="flows",
        score=clamp(score),
        weight=0,
        drivers=drivers,
        inputs={"fii_net_5d": f5, "fii_streak": st},
    )


def score_sentiment(s7: float | None) -> RiskComponent | None:
    if s7 is None:
        return None
    return RiskComponent(
        name="sentiment",
        score=clamp(50 - 40 * s7),
        weight=0,
        drivers=[f"7-day news sentiment {s7}"],
        inputs={"sentiment_7d": s7},
    )


def score_event(events: list[dict[str, Any]], today: date) -> RiskComponent:
    score, drivers = 20.0, []
    for e in events:
        d = date.fromisoformat(str(e["event_date"])[:10])
        days = (d - today).days
        if 0 <= days <= 7:
            if e["event"] == "results":
                score = max(score, 75.0)
                drivers.append(f"results in {days} day(s) on {d}")
            else:
                score = max(score, 40.0)
                drivers.append(f"ex-dividend in {days} day(s) on {d}")
    if not drivers:
        drivers.append("no results/ex-dividend within 7 days")
    return RiskComponent(name="event", score=clamp(score), weight=0, drivers=drivers)


def score_volatility(v20: float | None) -> RiskComponent | None:
    if v20 is None:
        return None
    return RiskComponent(
        name="volatility",
        score=linear(v20, 15, 20, 45, 90),
        weight=0,
        drivers=[f"20-day annualised volatility {v20}%"],
        inputs={"volatility_20d_annualized_pct": v20},
    )


def score_beta(beta: float | None) -> RiskComponent | None:
    if beta is None:
        return None
    return RiskComponent(
        name="beta",
        score=linear(beta, 0.5, 20, 1.6, 85),
        weight=0,
        drivers=[f"beta vs NIFTY {beta}"],
        inputs={"beta_vs_nifty_1y": beta},
    )


def composite(components: list[RiskComponent], weights: dict[str, float]) -> tuple[float, str]:
    total = sum(weights.get(c.name, 0) for c in components)
    if total <= 0:
        return 0.0, "low"
    for c in components:
        c.weight = round(weights.get(c.name, 0) / total, 4)
    score = round(sum(c.score * c.weight for c in components), 1)
    level = "low" if score < 35 else "moderate" if score < 60 else "high"
    return score, level


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    symbols = inputs["entities"].get("symbols") or []
    if not symbols:
        return Finding(agent=NAME, status="skipped", reason="risk score needs a company")
    sym = symbols[0]
    findings: dict[str, Any] = inputs.get("findings") or {}
    evidence: dict[str, Any] = {}
    weights = get_settings().risk_weights

    rm = await call_tool(
        deps.toolbox, evidence, f"risk_metrics:{sym}", "risk_metrics", {"symbol": sym}
    )
    events = (_ev(findings, "quarterly_results", f"calendar:{sym}") or {}).get("events")
    if events is None:
        cal = await call_tool(
            deps.toolbox,
            evidence,
            f"calendar:{sym}",
            "results_calendar",
            {"symbol": sym, "days_ahead": 7, "days_back": 0},
        )
        events = (cal or {}).get("events", [])
    s7 = next(
        (
            m["value"]
            for m in (findings.get("sentiment") or {}).get("metrics", [])
            if m["name"] == "sentiment_7d"
        ),
        None,
    )

    snap = _ev(findings, "technical", f"compute_indicators:{sym}")
    ratios = _ev(findings, "fundamental", f"ratios:{sym}")
    trend = _ev(findings, "fii_dii_flow", "fii_dii_trend")
    candidates: dict[str, RiskComponent | None] = {
        "technical": score_technical(snap) if snap else None,
        "fundamental": (
            score_fundamental(ratios, _ev(findings, "fundamental", f"peers:{sym}"))
            if ratios
            else None
        ),
        "flows": score_flows(trend) if trend else None,
        "sentiment": score_sentiment(s7),
        "event": score_event(events or [], now_ist().date()),
        "volatility": score_volatility((rm or {}).get("volatility_20d_annualized_pct")),
        "beta": score_beta((rm or {}).get("beta_vs_nifty_1y")),
    }
    components = [c for c in candidates.values() if c is not None]
    missing = [k for k, c in candidates.items() if c is None]
    score, level = composite(components, weights)
    payload = {
        "symbol": sym,
        "score": score,
        "level": level,
        "missing": missing,
        "components": [c.model_dump() for c in components],
    }
    evidence["risk_composite"] = payload
    explanation = await interpret(deps, NAME, RiskExplanationLLM, inputs["query"], payload)
    out = RiskAssessment(
        symbol=sym,
        score=score,
        level=level,
        components=components,  # type: ignore[arg-type]
        missing=missing,
        weights=weights,
        summary=explanation.summary,
    )
    as_of = (rm or {}).get("as_of") or datetime.now().date().isoformat()
    metrics = compact(
        [
            metric("risk_score", score, NAME, "0-100", sym, as_of),
            *(metric(f"risk_{c.name}", c.score, NAME, "0-100", sym, as_of) for c in components),
            metric(
                "volatility_20d_annualized_pct",
                (rm or {}).get("volatility_20d_annualized_pct"),
                "risk_metrics",
                "%",
                sym,
                as_of,
            ),
            metric(
                "beta_vs_nifty_1y",
                (rm or {}).get("beta_vs_nifty_1y"),
                "risk_metrics",
                None,
                sym,
                as_of,
            ),
            metric(
                "max_drawdown_1y_pct",
                (rm or {}).get("max_drawdown_1y_pct"),
                "risk_metrics",
                "%",
                sym,
                as_of,
            ),
        ]
    )
    return Finding(
        agent=NAME,
        status="ok",
        output=out.model_dump(mode="json"),
        metrics=metrics,
        evidence=evidence,
        citations=[Citation(source="technicals-mcp", title="Risk statistics", agent=NAME)],
    )
