import json
import logging
import random
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Callable
from unittest.mock import MagicMock, call, patch

import pytest
from pydantic import ValidationError

from backend.app.models.object_models import BTS, TelecomEvent
from simulator import generate_events
from simulator.generate_events import generate_event, load_towers, run_simulator

PROJECT_ROOT = Path(__file__).resolve().parents[1]
SIMULATOR_SCRIPT = PROJECT_ROOT / "simulator" / "generate_events.py"
BUNDLED_TOWERS = [
    ("BLR-001", "Bangalore"),
    ("BLR-002", "Bangalore"),
    ("BLR-003", "Bangalore"),
    ("HYD-001", "Hyderabad"),
    ("HYD-002", "Hyderabad"),
    ("CHN-001", "Chennai"),
    ("CHN-002", "Chennai"),
    ("MUM-001", "Mumbai"),
    ("MUM-002", "Mumbai"),
    ("DEL-001", "Delhi"),
]


def _write_json(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _logged_events(caplog) -> list[dict]:
    events = []
    for record in caplog.records:
        message = record.getMessage().strip()
        if message.startswith("{"):
            events.append(json.loads(message))
    return events


def _stop_after(cycles: int) -> tuple[Callable[[float], None], list]:
    remaining = {"cycles": cycles}
    calls = []

    def _sleep(seconds):
        calls.append(seconds)
        remaining["cycles"] -= 1
        if remaining["cycles"] <= 0:
            raise KeyboardInterrupt

    return _sleep, calls


class TestLoadTowers:
    def test_bundled_network_file_matches_the_known_towers(self):
        towers = load_towers()

        assert [(tower.tower_id, tower.region) for tower in towers] == BUNDLED_TOWERS
        assert all(isinstance(tower, BTS) for tower in towers)
        assert load_towers() is not towers

    def test_none_uses_the_json_file_beside_the_simulator(self):
        bundled = Path(generate_events.__file__).resolve().parent / "network_data.json"

        assert bundled.name == "network_data.json"
        assert load_towers(None) == load_towers(bundled)

    def test_accepts_path_and_string_and_pretty_json(self, tmp_path):
        payload = [{"tower_id": "A-1", "region": "East"}, {"tower_id": "B-2", "region": "West"}]
        path = tmp_path / "towers.json"
        path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

        from_path = load_towers(path)
        from_string = load_towers(str(path))

        assert from_path == from_string
        assert [(tower.tower_id, tower.region) for tower in from_path] == [
            ("A-1", "East"),
            ("B-2", "West"),
        ]

    def test_reads_the_file_on_every_call(self, tmp_path):
        path = tmp_path / "towers.json"
        _write_json(path, [{"tower_id": "A", "region": "East"}])
        first = load_towers(path)
        _write_json(path, [{"tower_id": "B", "region": "West"}])

        second = load_towers(path)

        assert first[0].tower_id == "A"
        assert second[0].tower_id == "B"

    def test_empty_list_is_valid(self, tmp_path):
        path = _write_json(tmp_path / "towers.json", [])

        assert load_towers(path) == []

    def test_strips_whitespace_and_keeps_unicode_and_order(self, tmp_path):
        path = _write_json(
            tmp_path / "towers.json",
            [
                {"tower_id": "  TYO-001  ", "region": " 東京 "},
                {"tower_id": "DEL-009", "region": "  New  Delhi  "},
            ],
        )

        towers = load_towers(path)

        assert [(tower.tower_id, tower.region) for tower in towers] == [
            ("TYO-001", "東京"),
            ("DEL-009", "New  Delhi"),
        ]

    def test_ignores_extra_fields_and_allows_duplicate_ids(self, tmp_path):
        path = _write_json(
            tmp_path / "towers.json",
            [
                {"tower_id": "DUP", "region": "East", "vendor": "Nokia"},
                {"tower_id": "DUP", "region": "West"},
            ],
        )

        towers = load_towers(path)

        assert towers == [
            BTS(tower_id="DUP", region="East"),
            BTS(tower_id="DUP", region="West"),
        ]

    def test_last_duplicate_json_key_wins(self, tmp_path):
        path = tmp_path / "towers.json"
        path.write_text(
            '[{"tower_id": "OLD", "tower_id": "NEW", "region": "East"}]',
            encoding="utf-8",
        )

        towers = load_towers(path)

        assert towers == [BTS(tower_id="NEW", region="East")]

    @pytest.mark.parametrize(
        ("raw", "loc", "error_type"),
        [
            ("", (), "json_invalid"),
            ("   ", (), "json_invalid"),
            ("{", (), "json_invalid"),
            ("{]", (), "json_invalid"),
            ("null", (), "list_type"),
            ("1", (), "list_type"),
            ('"tower"', (), "list_type"),
            ("{}", (), "list_type"),
            ("[null]", (0,), "model_type"),
            ('[{"tower_id": 12, "region": "East"}]', (0, "tower_id"), "string_type"),
            ('[{"tower_id": "A"}]', (0, "region"), "missing"),
            (
                '[{"tower_id": "OK", "region": "East"}, {"tower_id": "   ", "region": "East"}]',
                (1, "tower_id"),
                "string_too_short",
            ),
        ],
    )
    def test_rejects_invalid_documents(self, tmp_path, raw, loc, error_type):
        path = tmp_path / "towers.json"
        path.write_text(raw, encoding="utf-8")

        with pytest.raises(ValidationError) as exc_info:
            load_towers(path)

        errors = {(err["loc"], err["type"]) for err in exc_info.value.errors()}
        assert (loc, error_type) in errors

    def test_missing_file_raises(self, tmp_path):
        missing = tmp_path / "missing.json"

        with pytest.raises(FileNotFoundError) as exc_info:
            load_towers(missing)

        assert missing.name in str(exc_info.value)

    def test_directory_path_raises(self, tmp_path):
        with pytest.raises(OSError):
            load_towers(tmp_path)

    def test_invalid_utf8_raises(self, tmp_path):
        path = tmp_path / "towers.json"
        path.write_bytes(b"[\xff]")

        with pytest.raises(UnicodeDecodeError):
            load_towers(path)


class TestGenerateEvent:
    @pytest.fixture(autouse=True)
    def _restore_random_state(self):
        state = random.getstate()
        yield
        random.setstate(state)

    def test_copies_tower_identity_and_timestamp(self, bangalore_tower, utc_timestamp):
        before = bangalore_tower.model_dump()

        event = generate_event(bangalore_tower, utc_timestamp)

        assert isinstance(event, TelecomEvent)
        assert event.tower_id == "BLR-001"
        assert event.region == "Bangalore"
        assert event.timestamp == utc_timestamp
        assert bangalore_tower.model_dump() == before

    def test_requests_metrics_inside_the_simulator_ranges(self, bangalore_tower, utc_timestamp):
        with (
            patch("simulator.generate_events.random.uniform", side_effect=[20.126, 1.234, 80.4]) as uniform,
            patch("simulator.generate_events.random.randint", return_value=42) as randint,
        ):
            event = generate_event(bangalore_tower, utc_timestamp)

        assert uniform.call_args_list == [
            call(10.0, 400.0),
            call(0.0, 15.0),
            call(10.0, 500.0),
        ]
        randint.assert_called_once_with(0, 1000)
        assert event.latency_ms == round(20.126, 2)
        assert event.packet_loss == round(1.234, 2)
        assert event.throughput_mbps == round(80.4, 2)
        assert event.active_users == 42

    @pytest.mark.parametrize(
        ("latency", "loss", "throughput", "users"),
        [
            (10.0, 0.0, 10.0, 0),
            (400.0, 15.0, 500.0, 1000),
            (10.004, 0.004, 10.004, 1),
            (399.996, 14.996, 499.996, 999),
        ],
    )
    def test_rounds_to_two_decimals_and_accepts_range_edges(
        self, bangalore_tower, utc_timestamp, latency, loss, throughput, users
    ):
        with (
            patch("simulator.generate_events.random.uniform", side_effect=[latency, loss, throughput]),
            patch("simulator.generate_events.random.randint", return_value=users),
        ):
            event = generate_event(bangalore_tower, utc_timestamp)

        assert event.latency_ms == round(latency, 2)
        assert event.packet_loss == round(loss, 2)
        assert event.throughput_mbps == round(throughput, 2)
        assert event.active_users == users

    def test_does_not_clamp_values_outside_the_model(self, bangalore_tower, utc_timestamp):
        with (
            patch("simulator.generate_events.random.uniform", side_effect=[10.0, 150.0, 10.0]),
            patch("simulator.generate_events.random.randint", return_value=0),
        ):
            with pytest.raises(ValidationError) as exc_info:
                generate_event(bangalore_tower, utc_timestamp)

        assert any(err["loc"] == ("packet_loss",) for err in exc_info.value.errors())

    def test_negative_user_count_is_rejected(self, bangalore_tower, utc_timestamp):
        with (
            patch("simulator.generate_events.random.uniform", side_effect=[10.0, 0.0, 10.0]),
            patch("simulator.generate_events.random.randint", return_value=-1),
        ):
            with pytest.raises(ValidationError):
                generate_event(bangalore_tower, utc_timestamp)

    def test_user_count_above_the_random_range_is_still_a_valid_event(
        self, bangalore_tower, utc_timestamp
    ):
        with (
            patch("simulator.generate_events.random.uniform", side_effect=[10.0, 0.0, 10.0]),
            patch("simulator.generate_events.random.randint", return_value=5000),
        ):
            event = generate_event(bangalore_tower, utc_timestamp)

        assert event.active_users == 5000

    def test_real_random_draws_stay_inside_the_published_ranges(self, bangalore_tower, utc_timestamp):
        random.seed(7)
        seen_users = set()

        for _ in range(200):
            event = generate_event(bangalore_tower, utc_timestamp)
            assert 10.0 <= event.latency_ms <= 400.0
            assert 0.0 <= event.packet_loss <= 15.0
            assert 10.0 <= event.throughput_mbps <= 500.0
            assert 0 <= event.active_users <= 1000
            assert isinstance(event.latency_ms, float)
            assert isinstance(event.packet_loss, float)
            assert isinstance(event.throughput_mbps, float)
            assert type(event.active_users) is int
            assert event.latency_ms == round(event.latency_ms, 2)
            assert event.packet_loss == round(event.packet_loss, 2)
            assert event.throughput_mbps == round(event.throughput_mbps, 2)
            assert event.tower_id == bangalore_tower.tower_id
            assert event.timestamp == utc_timestamp
            seen_users.add(event.active_users)

        assert len(seen_users) > 1

    def test_same_seed_repeats_and_the_next_draw_changes(self, bangalore_tower, utc_timestamp):
        random.seed(1234)
        first = generate_event(bangalore_tower, utc_timestamp)
        random.seed(1234)
        repeated = generate_event(bangalore_tower, utc_timestamp)
        following = generate_event(bangalore_tower, utc_timestamp)

        assert first == repeated
        assert first != following

    def test_strips_identifiers_from_duck_typed_towers(self, utc_timestamp):
        tower = SimpleNamespace(tower_id="  SAT-1  ", region="  Orbit  ")

        event = generate_event(tower, utc_timestamp)

        assert event.tower_id == "SAT-1"
        assert event.region == "Orbit"

    def test_missing_tower_attributes_raise(self, utc_timestamp):
        with pytest.raises(AttributeError):
            generate_event(None, utc_timestamp)

    def test_naive_timestamp_is_rejected(self, bangalore_tower):
        with pytest.raises(ValidationError) as exc_info:
            generate_event(bangalore_tower, datetime(2026, 1, 1, 12, 0))

        assert any(
            err["loc"] == ("timestamp",) and err["type"] == "timezone_aware"
            for err in exc_info.value.errors()
        )

    def test_each_call_returns_a_new_event(self, bangalore_tower, utc_timestamp):
        with (
            patch("simulator.generate_events.random.uniform", side_effect=[10.0, 0.0, 10.0, 11.0, 1.0, 12.0]),
            patch("simulator.generate_events.random.randint", side_effect=[1, 2]),
        ):
            first = generate_event(bangalore_tower, utc_timestamp)
            second = generate_event(bangalore_tower, utc_timestamp)

        assert first is not second
        assert first != second


class TestRunSimulator:
    def test_one_cycle_logs_events_in_order_and_stops(self, caplog):
        towers = (
            BTS(tower_id="A-1", region="East"),
            BTS(tower_id="B-2", region="West"),
        )
        sleep, calls = _stop_after(1)

        with (
            caplog.at_level(logging.INFO),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=sleep),
        ):
            assert run_simulator(towers, interval_seconds=3) is None

        output = caplog.text
        events = _logged_events(caplog)
        assert "--- Cycle 1 | Generating 2 events ---" in output
        assert output.count("Simulator stopped.") == 1
        assert [event["tower_id"] for event in events] == ["A-1", "B-2"]
        assert [event["region"] for event in events] == ["East", "West"]
        assert events[0]["timestamp"] == events[1]["timestamp"]
        assert datetime.fromisoformat(events[0]["timestamp"]).utcoffset() == timedelta(0)
        assert calls == [3]
        for payload in events:
            TelecomEvent.model_validate(payload)

    def test_each_cycle_gets_a_new_timestamp(self, caplog):
        times = [
            datetime(2026, 1, 1, 0, 0, tzinfo=timezone.utc),
            datetime(2026, 1, 1, 0, 0, 5, tzinfo=timezone.utc),
        ]
        cursor = {"index": 0}

        class SequenceDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                value = times[cursor["index"]]
                cursor["index"] += 1
                return value

        towers = [BTS(tower_id="A-1", region="East"), BTS(tower_id="B-2", region="West")]
        sleep, calls = _stop_after(2)

        with (
            caplog.at_level(logging.INFO),
            patch("simulator.generate_events.datetime", SequenceDateTime),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=sleep),
        ):
            run_simulator(towers, 5)

        output = caplog.text
        events = _logged_events(caplog)
        assert "--- Cycle 1 | Generating 2 events ---" in output
        assert "--- Cycle 2 | Generating 2 events ---" in output
        assert "Cycle 3" not in output
        assert output.count("Simulator stopped.") == 1
        assert calls == [5, 5]
        assert [event["tower_id"] for event in events] == ["A-1", "B-2", "A-1", "B-2"]
        assert events[0]["timestamp"] == events[1]["timestamp"]
        assert events[2]["timestamp"] == events[3]["timestamp"]
        assert events[0]["timestamp"] != events[2]["timestamp"]
        assert datetime.fromisoformat(events[0]["timestamp"]) == times[0]
        assert datetime.fromisoformat(events[2]["timestamp"]) == times[1]

    def test_empty_tower_list_still_cycles(self, caplog):
        sleep, calls = _stop_after(1)

        with (
            caplog.at_level(logging.INFO),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=sleep),
        ):
            run_simulator([], interval_seconds=2)

        output = caplog.text
        assert "--- Cycle 1 | Generating 0 events ---" in output
        assert "Simulator stopped." in output
        assert _logged_events(caplog) == []
        assert calls == [2]

    def test_default_interval_is_five_seconds(self, caplog):
        sleep, calls = _stop_after(1)

        with (
            caplog.at_level(logging.INFO),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=sleep),
        ):
            run_simulator([BTS(tower_id="A-1", region="East")])

        assert calls == [5]
        assert "Generating 1 events" in caplog.text

    @pytest.mark.parametrize("interval", [0, 1, 5, 30, -1])
    def test_interval_is_forwarded_unchanged(self, interval):
        sleep, calls = _stop_after(1)

        with (
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=sleep),
        ):
            run_simulator([BTS(tower_id="A-1", region="East")], interval_seconds=interval)

        assert calls == [interval]

    def test_same_timestamp_is_passed_to_every_tower_in_a_cycle(self):
        fixed = datetime(2026, 5, 1, 8, 0, tzinfo=timezone.utc)

        class FrozenDateTime(datetime):
            @classmethod
            def now(cls, tz=None):
                return fixed

        towers = [BTS(tower_id="A-1", region="East"), BTS(tower_id="B-2", region="West")]
        sleep, _calls = _stop_after(1)

        with (
            patch("simulator.generate_events.datetime", FrozenDateTime),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=sleep),
            patch("simulator.generate_events.generate_event", wraps=generate_event) as generate,
        ):
            run_simulator(towers, interval_seconds=1)

        assert generate.call_count == 2
        assert generate.call_args_list[0].args == (towers[0], fixed)
        assert generate.call_args_list[1].args == (towers[1], fixed)

    def test_keyboard_interrupt_during_generation_stops_cleanly(self, caplog):
        sleep, calls = _stop_after(1)

        with (
            caplog.at_level(logging.INFO),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=sleep),
            patch("simulator.generate_events.generate_event", side_effect=KeyboardInterrupt),
        ):
            run_simulator([BTS(tower_id="A-1", region="East")], interval_seconds=4)

        output = caplog.text
        assert "--- Cycle 1 | Generating 1 events ---" in output
        assert "Simulator stopped." in output
        assert _logged_events(caplog) == []
        assert calls == []

    def test_other_exceptions_propagate(self, caplog):
        with (
            caplog.at_level(logging.INFO),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=RuntimeError("clock failed")),
        ):
            with pytest.raises(RuntimeError, match="clock failed"):
                run_simulator([BTS(tower_id="A-1", region="East")], interval_seconds=1)

        assert "Simulator stopped." not in caplog.text

    def test_system_exit_is_not_treated_as_a_stop_request(self, caplog):
        with (
            caplog.at_level(logging.INFO),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=SystemExit(2)),
        ):
            with pytest.raises(SystemExit) as exc_info:
                run_simulator([BTS(tower_id="A-1", region="East")], interval_seconds=1)

        assert exc_info.value.code == 2
        assert "Simulator stopped." not in caplog.text

    def test_generate_event_errors_propagate(self, caplog):
        with (
            caplog.at_level(logging.INFO),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.generate_event", side_effect=ValueError("bad tower")),
        ):
            with pytest.raises(ValueError, match="bad tower"):
                run_simulator([BTS(tower_id="A-1", region="East")])

        assert "Cycle 1" in caplog.text
        assert "Simulator stopped." not in caplog.text

    def test_pipeline_from_file_through_logging(self, tmp_path, caplog):
        path = _write_json(
            tmp_path / "towers.json",
            [
                {"tower_id": "  TYO-001 ", "region": " 東京 "},
                {"tower_id": "DEL-009", "region": "Delhi"},
            ],
        )
        towers = load_towers(path)
        sleep, calls = _stop_after(1)

        with (
            caplog.at_level(logging.INFO),
            patch("simulator.generate_events.send_event"),
            patch("simulator.generate_events.time.sleep", side_effect=sleep),
        ):
            run_simulator(towers, interval_seconds=1)

        output = caplog.text
        events = _logged_events(caplog)
        assert [(tower.tower_id, tower.region) for tower in towers] == [
            ("TYO-001", "東京"),
            ("DEL-009", "Delhi"),
        ]
        assert [event["tower_id"] for event in events] == ["TYO-001", "DEL-009"]
        assert events[0]["region"] == "東京"
        assert "東京" in output
        assert calls == [1]
        for payload in events:
            TelecomEvent.model_validate(payload)


class TestModuleEntry:
    def test_importing_the_module_does_not_start_the_simulator(self):
        completed = subprocess.run(
            [sys.executable, "-c", "import simulator.generate_events"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

        assert completed.returncode == 0
        assert completed.stdout == ""
        assert completed.stderr == ""

    def test_main_loads_the_bundled_network_and_stops_on_interrupt(self, caplog):
        response = MagicMock(status_code=201)
        with (
            caplog.at_level(logging.INFO),
            patch("requests.Session.post", return_value=response),
            patch("time.sleep", side_effect=KeyboardInterrupt) as sleep,
        ):
            import runpy

            runpy.run_path(str(SIMULATOR_SCRIPT), run_name="__main__")

        output = caplog.text
        events = _logged_events(caplog)
        assert sleep.call_args_list == [call(5)]
        assert "--- Cycle 1 | Generating 10 events ---" in output
        assert output.count("Simulator stopped.") == 1
        assert [event["tower_id"] for event in events] == [tower_id for tower_id, _region in BUNDLED_TOWERS]
        for payload in events:
            TelecomEvent.model_validate(payload)
