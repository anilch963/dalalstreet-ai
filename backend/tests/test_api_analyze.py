import json
from typing import Any

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.graph.builder import build_graph
from tests.agent_fakes import FakeToolbox, market_handlers
from tests.test_graph import make_deps


def parse_sse(text: str) -> list[tuple[str, Any]]:
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines() if ": " in line)
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def use_fakes(client: TestClient) -> None:
    deps, _, tb = make_deps()
    client.app.state.graph = build_graph(deps, InMemorySaver())  # type: ignore[attr-defined]
    client.app.state.toolbox = tb  # type: ignore[attr-defined]
    client.app.state.sessionmaker = None  # type: ignore[attr-defined]  # skip DB persistence


def test_chat_streams_agent_trace_tokens_and_report(client: TestClient) -> None:
    use_fakes(client)
    resp = client.post("/api/v1/chat", json={"message": "Analyse TCS", "thread_id": "abc"})
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    events = parse_sse(resp.text)
    kinds = [e for e, _ in events]
    assert kinds[0] == "run_started" and kinds[-1] == "done"
    started = [d["agent"] for e, d in events if e == "agent_started"]
    assert started[:2] == ["router", "supervisor"]
    assert {"market_data", "technical", "synthesizer"} <= set(started)
    finished = {d["agent"]: d for e, d in events if e == "agent_finished"}
    assert finished["technical"]["status"] == "ok"
    assert finished["technical"]["duration_ms"] is not None
    from tests.test_graph import DEEP_DIVE

    assert next(d for e, d in events if e == "plan")["plan"] == DEEP_DIVE
    assert all(finished[a]["status"] == "ok" for a in DEEP_DIVE)
    tokens = "".join(d["text"] for e, d in events if e == "token")
    assert "uptrend" in tokens
    report = next(d for e, d in events if e == "report")
    assert report["title"] == "TCS — Stock deep dive"
    assert kinds.index("report") > max(i for i, k in enumerate(kinds) if k == "token")


def test_analyze_stock_forces_intent_and_symbol(client: TestClient) -> None:
    use_fakes(client)
    resp = client.post("/api/v1/analyze/stock", json={"symbol": "tcs.ns"})
    routed = next(d for e, d in parse_sse(resp.text) if e == "routed")
    assert routed["intent"] == "stock_deep_dive" and routed["entities"]["symbols"] == ["TCS"]


def test_validation_errors(client: TestClient) -> None:
    use_fakes(client)
    assert client.post("/api/v1/chat", json={"message": ""}).status_code == 422
    assert client.post("/api/v1/analyze/stock", json={}).status_code == 422


def test_ohlcv_and_symbol_search_go_through_toolbox(client: TestClient) -> None:
    use_fakes(client)
    r = client.get("/api/v1/stocks/TCS/ohlcv", params={"days": 30})
    assert r.status_code == 200 and r.json()["bars"]
    s = client.get("/api/v1/symbols/search", params={"q": "infosys"})
    assert s.json()[0]["symbol"] == "INFY"
    client.app.state.toolbox = FakeToolbox({})  # type: ignore[attr-defined]
    assert client.get("/api/v1/stocks/TCS/quote").status_code == 502
    _ = market_handlers  # keep import used


def test_done_event_carries_usage(client: TestClient) -> None:
    use_fakes(client)
    events = parse_sse(client.post("/api/v1/chat", json={"message": "Analyse TCS"}).text)
    done = events[-1]
    assert done[0] == "done" and "cost_usd_estimate" in done[1]["usage"]
