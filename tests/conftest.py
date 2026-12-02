import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.models.object_models import BTS  # noqa: E402


@pytest.fixture
def utc_timestamp() -> datetime:
    return datetime(2026, 12, 2, 9, 15, tzinfo=timezone.utc)


@pytest.fixture
def bangalore_tower() -> BTS:
    return BTS(tower_id="BLR-001", region="Bangalore")


@pytest.fixture
def valid_event_data(utc_timestamp: datetime) -> dict:
    return {
        "tower_id": "BLR-001",
        "region": "Bangalore",
        "latency_ms": 42.5,
        "packet_loss": 1.25,
        "throughput_mbps": 180.0,
        "active_users": 120,
        "timestamp": utc_timestamp,
    }
