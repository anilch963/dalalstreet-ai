from typing import Any

from fastapi.testclient import TestClient

from tests.agent_fakes import FakeToolbox, market_handlers, raises
from tests.test_api_analyze import parse_sse, use_fakes


def with_toolbox(client: TestClient, **overrides: Any) -> None:
    client.app.state.toolbox = FakeToolbox(market_handlers(**overrides))  # type: ignore[attr-defined]


def test_market_overview_tolerates_partial_failure(client: TestClient) -> None:
    with_toolbox(client, get_global_indices=raises(RuntimeError("yahoo down")))
    body = client.get("/api/v1/market/overview").json()
    assert [i["symbol"] for i in body["indices"]] == ["NIFTY50", "NIFTY50", "NIFTY50"]
    assert body["global"] == [] and "get_global_indices" in body["errors"]
    assert body["breadth"]["advances"] == 18 and body["sectors"][0]["sector"]
    assert body["flows"]["fii_streak"]["direction"] == "selling"


def test_flows_calendar_heatmap(client: TestClient) -> None:
    with_toolbox(client)
    flows = client.get("/api/v1/flows/fii-dii", params={"days": 5}).json()
    assert flows["daily"]["days_available"] == 5 and flows["trend"]["days_available"] == 5
    cal = client.get("/api/v1/results/calendar", params={"symbol": "TCS"}).json()
    assert cal["events"][0]["event"] == "results"
    heat = client.get("/api/v1/sectors/heatmap").json()
    assert {s["sector"] for s in heat["sectors"]} == {
        "Information Technology",
        "Financial Services",
    }


def test_flows_502_when_everything_fails(client: TestClient) -> None:
    boom = raises(RuntimeError("db down"))
    with_toolbox(client, get_fii_dii=boom, fii_dii_trend=boom)
    assert client.get("/api/v1/flows/fii-dii").status_code == 502


def test_analyze_sector_and_index_force_intent(client: TestClient) -> None:
    use_fakes(client)
    r = client.post("/api/v1/analyze/sector", json={"sector": "IT"})
    routed = next(d for e, d in parse_sse(r.text) if e == "routed")
    assert routed["intent"] == "sector_analysis"
    assert routed["entities"]["sector"] == "Information Technology"
    r = client.post("/api/v1/analyze/index", json={"index": "nifty"})
    events = parse_sse(r.text)
    routed = next(d for e, d in events if e == "routed")
    assert routed["intent"] == "index_move" and routed["entities"]["index"] == "NIFTY 50"
    assert next(d for e, d in events if e == "report")["title"] == "NIFTY 50 — Market move"
    assert client.post("/api/v1/analyze/index", json={"index": "DOW"}).status_code == 422
