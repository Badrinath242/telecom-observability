import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

APP_DIR = Path(__file__).resolve().parents[1] / "backend" / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from main import app  # noqa: E402


@pytest.fixture
def client():
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def valid_event_payload(valid_event_data):
    payload = dict(valid_event_data)
    payload["timestamp"] = "2026-12-02T09:15:00Z"
    return payload


def _error_locations(response) -> list[tuple]:
    return [tuple(error["loc"]) for error in response.json()["detail"]]


def test_health_returns_ok(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "healthy"}


def test_valid_event_returns_created(client, valid_event_payload):
    response = client.post("/events", json=valid_event_payload)

    assert response.status_code == 201
    body = response.json()
    assert body["status"] == "ingested"
    assert body["tower_id"] == valid_event_payload["tower_id"]
    assert body["timestamp"].startswith("2026-12-02T09:15:00")


def test_missing_tower_id_returns_422(client, valid_event_payload):
    payload = dict(valid_event_payload)
    del payload["tower_id"]

    response = client.post("/events", json=payload)

    assert response.status_code == 422
    assert ("body", "tower_id") in _error_locations(response)


def test_negative_latency_returns_422(client, valid_event_payload):
    payload = dict(valid_event_payload)
    payload["latency_ms"] = -1

    response = client.post("/events", json=payload)

    assert response.status_code == 422
    assert ("body", "latency_ms") in _error_locations(response)


def test_invalid_timestamp_returns_422(client, valid_event_payload):
    payload = dict(valid_event_payload)
    payload["timestamp"] = "not-a-timestamp"

    response = client.post("/events", json=payload)

    assert response.status_code == 422
    assert ("body", "timestamp") in _error_locations(response)
