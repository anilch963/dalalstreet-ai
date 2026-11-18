from fastapi.testclient import TestClient


def test_health_returns_200_when_dependencies_ok(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["checks"] == {"database": "ok", "redis": "ok"}
    assert body["time_ist"].endswith("+05:30")
    assert isinstance(body["market_open"], bool)


def test_health_reports_degraded_but_stays_200(degraded_client: TestClient) -> None:
    resp = degraded_client.get("/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "degraded"
    assert body["checks"]["redis"] == "down"


def test_metrics_exposes_prometheus_text(client: TestClient) -> None:
    client.get("/health")
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    assert 'http_requests_total{method="GET",path="/health",status="200"}' in resp.text


def test_cors_allows_frontend_origin(client: TestClient) -> None:
    resp = client.options(
        "/health",
        headers={"Origin": "http://localhost:5173", "Access-Control-Request-Method": "GET"},
    )
    assert resp.headers.get("access-control-allow-origin") == "http://localhost:5173"
