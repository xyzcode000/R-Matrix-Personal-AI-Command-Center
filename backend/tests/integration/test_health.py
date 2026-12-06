from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_simple_returns_expected_shape() -> None:
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "version": "0.1.0",
        "environment": "development",
    }


def test_health_detailed_returns_expected_shape() -> None:
    response = client.get("/api/v1/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["version"] == "0.1.0"
    assert body["environment"] == "development"
    assert isinstance(body["timestamp"], str) and body["timestamp"]
    assert body["database"] in {"connected", "unavailable"}


def test_detailed_health_reports_connected_database() -> None:
    """A migrated database is present in this checkout, so status is honest."""
    body = client.get("/api/v1/health").json()

    assert body["database"] == "connected"


def test_unknown_route_returns_404() -> None:
    response = client.get("/nonexistent")

    assert response.status_code == 404
