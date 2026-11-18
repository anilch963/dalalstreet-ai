"""Alert agent: natural language -> validated AlertRuleSpec -> saved via alerts-mcp."""

from typing import Any

from pydantic import ValidationError

from app.agents.base import AgentDeps, call_tool, interpret
from app.agents.router import resolve_mention
from app.schemas.alert import AlertRuleSpec
from app.schemas.alert_agent import AlertParseLLM, AlertSetupResult
from app.schemas.common import Finding

NAME = "alert"
NEEDS_SYMBOL = {"price_cross", "pct_move", "rsi", "dma_cross", "news"}


def build_condition(p: AlertParseLLM, symbol: str | None) -> dict[str, Any]:
    t = p.type
    if t == "price_cross":
        return {"type": t, "symbol": symbol, "level": p.level, "direction": p.direction}
    if t == "pct_move":
        d = {"above": "up", "below": "down"}.get(p.direction or "", p.direction or "either")
        return {"type": t, "symbol": symbol, "threshold_pct": p.threshold_pct, "direction": d}
    if t == "rsi":
        return {"type": t, "symbol": symbol, "level": p.level, "direction": p.direction}
    if t == "dma_cross":
        return {"type": t, "symbol": symbol, "period": p.period, "direction": p.direction}
    if t == "fii_net_sell":
        return {"type": t, "threshold_cr": p.threshold_cr}
    return {"type": "news", "symbol": symbol, "keywords": p.keywords}


async def parse_alert(text: str, deps: AgentDeps) -> tuple[AlertRuleSpec | None, list[str], str]:
    """Returns (rule, errors, summary)."""
    p = await interpret(deps, NAME, AlertParseLLM, text, {"request": text})
    if not p.understood or p.type is None:
        return None, [], p.clarification or "Which stock and condition should the alert watch?"
    symbol = None
    if p.type in NEEDS_SYMBOL:
        if not p.company:
            return None, ["company missing"], "Which company should this alert watch?"
        symbol, _sector, note = await resolve_mention(p.company, deps.toolbox)
        if symbol is None:
            return (
                None,
                [f"unknown company {p.company!r}"],
                (f"I couldn't find an NSE company called '{p.company}'."),
            )
    try:
        rule = AlertRuleSpec.model_validate(
            {"condition": build_condition(p, symbol), "description": p.description or text[:300]}
        )
    except ValidationError as exc:
        errors = [f"{'.'.join(str(x) for x in e['loc'][1:])}: {e['msg']}" for e in exc.errors()]
        return None, errors, "The alert is missing details: " + "; ".join(errors)
    return rule, [], rule.description


async def run(inputs: dict[str, Any], deps: AgentDeps) -> Finding:
    evidence: dict[str, Any] = {}
    rule, errors, summary = await parse_alert(inputs["query"], deps)
    if rule is None:
        out = AlertSetupResult(status="needs_clarification", summary=summary, errors=errors)
        return Finding(agent=NAME, status="ok", output=out.model_dump(mode="json"))
    user_id = inputs.get("user_id")
    if not user_id:
        out = AlertSetupResult(
            status="needs_login",
            rule=rule,
            summary=f"{rule.description}. Log in to save this alert.",
        )
        return Finding(agent=NAME, status="ok", output=out.model_dump(mode="json"))
    saved = await call_tool(
        deps.toolbox,
        evidence,
        "create_alert",
        "create_alert",
        {"user_id": user_id, "rule": rule.model_dump(mode="json")},
    )
    if not saved:
        return Finding(
            agent=NAME,
            status="failed",
            reason=evidence["create_alert"].get("error", "could not save alert"),
            evidence=evidence,
        )
    out = AlertSetupResult(
        status="created",
        rule=rule,
        alert_id=saved["id"],
        summary=f"Alert created: {rule.description}.",
    )
    return Finding(agent=NAME, status="ok", output=out.model_dump(mode="json"), evidence=evidence)
