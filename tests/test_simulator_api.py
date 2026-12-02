from unittest.mock import MagicMock, patch

import pytest
import requests

from backend.app.models.object_models import TelecomEvent
from simulator.generate_events import API_URL, send_event


@pytest.fixture
def sample_event(valid_event_data) -> TelecomEvent:
    return TelecomEvent(**valid_event_data)


def test_successful_post_sends_expected_json_payload_and_timeout(sample_event):
    session = MagicMock(spec=requests.Session)
    response = MagicMock(status_code=201)

    with (
        patch.object(session, "post", return_value=response) as post,
        patch("simulator.generate_events.logger") as logger,
    ):
        assert send_event(session, sample_event) is None

    post.assert_called_once_with(
        API_URL,
        json={
            "tower_id": "BLR-001",
            "region": "Bangalore",
            "latency_ms": 42.5,
            "packet_loss": 1.25,
            "throughput_mbps": 180.0,
            "active_users": 120,
            "timestamp": "2026-12-02T09:15:00Z",
        },
        timeout=3.0,
    )
    response.raise_for_status.assert_called_once_with()
    logger.info.assert_called_once()
    assert sample_event.tower_id in logger.info.call_args.args[0]
    assert "201" in logger.info.call_args.args[0]


def test_http_500_is_handled_without_raising(sample_event):
    session = MagicMock(spec=requests.Session)
    response = MagicMock(status_code=500, text="internal error")
    response.raise_for_status.side_effect = requests.HTTPError(response=response)

    with (
        patch.object(session, "post", return_value=response) as post,
        patch("simulator.generate_events.logger") as logger,
    ):
        assert send_event(session, sample_event) is None

    post.assert_called_once_with(
        API_URL,
        json=sample_event.model_dump(mode="json"),
        timeout=3.0,
    )
    response.raise_for_status.assert_called_once_with()
    logger.info.assert_not_called()
    logger.warning.assert_called_once()
    warning = logger.warning.call_args.args[0]
    assert sample_event.tower_id in warning
    assert "500" in warning


def test_connection_error_is_handled_without_raising(sample_event):
    session = MagicMock(spec=requests.Session)

    with (
        patch.object(
            session,
            "post",
            side_effect=requests.exceptions.ConnectionError("connection refused"),
        ) as post,
        patch("simulator.generate_events.logger") as logger,
    ):
        assert send_event(session, sample_event) is None

    post.assert_called_once_with(
        API_URL,
        json=sample_event.model_dump(mode="json"),
        timeout=3.0,
    )
    logger.info.assert_not_called()
    logger.warning.assert_called_once()
    warning = logger.warning.call_args.args[0]
    assert sample_event.tower_id in warning
    assert "CONNECTION ERROR" in warning
