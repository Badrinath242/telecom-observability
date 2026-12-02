from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from backend.app.models.object_models import BTS, TelecomEvent


def error_types(exc: ValidationError) -> dict[tuple, str]:
    return {err["loc"]: err["type"] for err in exc.errors()}


class TestBTS:
    def test_accepts_identifiers_and_preserves_internal_text(self):
        tower = BTS(tower_id="  DEL 001  ", region="  New  Delhi  ")

        assert tower.tower_id == "DEL 001"
        assert tower.region == "New  Delhi"
        assert tower == BTS(tower_id="DEL 001", region="New  Delhi")

    def test_single_character_and_long_identifiers_are_valid(self):
        long_name = "A" * 10_000

        tower = BTS(tower_id="X", region=long_name)

        assert tower.tower_id == "X"
        assert tower.region == long_name

    def test_equality_uses_field_values(self):
        assert BTS(tower_id="A", region="East") == BTS(tower_id="A", region="East")
        assert BTS(tower_id="A", region="East") != BTS(tower_id="A", region="West")

    def test_ignores_unknown_fields(self):
        tower = BTS.model_validate(
            {"tower_id": "HYD-001", "region": "Hyderabad", "vendor": "Nokia"}
        )

        assert tower.model_dump() == {"tower_id": "HYD-001", "region": "Hyderabad"}

    def test_json_round_trip(self):
        tower = BTS(tower_id="CHN-001", region="Chennai")

        assert BTS.model_validate_json(tower.model_dump_json()) == tower

    def test_copy_updates_one_field_and_leaves_the_original(self):
        tower = BTS(tower_id="MUM-001", region="Mumbai")

        updated = tower.model_copy(update={"region": "Mumbai West"})

        assert updated.region == "Mumbai West"
        assert tower.region == "Mumbai"
        assert updated is not tower

    def test_requires_both_fields(self):
        with pytest.raises(ValidationError) as exc_info:
            BTS()

        assert error_types(exc_info.value) == {
            ("tower_id",): "missing",
            ("region",): "missing",
        }

    @pytest.mark.parametrize(
        ("kwargs", "loc", "error_type"),
        [
            ({"tower_id": "", "region": "East"}, ("tower_id",), "string_too_short"),
            ({"tower_id": "   ", "region": "East"}, ("tower_id",), "string_too_short"),
            ({"tower_id": "\n\t", "region": "East"}, ("tower_id",), "string_too_short"),
            ({"tower_id": "T", "region": ""}, ("region",), "string_too_short"),
            ({"tower_id": "T", "region": "  \n"}, ("region",), "string_too_short"),
            ({"tower_id": None, "region": "East"}, ("tower_id",), "string_type"),
            ({"tower_id": 12, "region": "East"}, ("tower_id",), "string_type"),
            ({"tower_id": True, "region": "East"}, ("tower_id",), "string_type"),
            ({"tower_id": ["T"], "region": "East"}, ("tower_id",), "string_type"),
            ({"tower_id": "T", "region": None}, ("region",), "string_type"),
            ({"tower_id": "T", "region": 5}, ("region",), "string_type"),
            ({"region": "East"}, ("tower_id",), "missing"),
            ({"tower_id": "T"}, ("region",), "missing"),
        ],
    )
    def test_rejects_invalid_identifiers(self, kwargs, loc, error_type):
        with pytest.raises(ValidationError) as exc_info:
            BTS(**kwargs)

        assert error_types(exc_info.value) == {loc: error_type}


class TestTelecomEvent:
    def test_field_order_and_valid_event(self, valid_event_data):
        event = TelecomEvent(**valid_event_data)

        assert list(event.model_dump()) == [
            "tower_id",
            "region",
            "latency_ms",
            "packet_loss",
            "throughput_mbps",
            "active_users",
            "timestamp",
        ]
        assert event.tower_id == "BLR-001"
        assert event.region == "Bangalore"
        assert event.latency_ms == 42.5
        assert event.packet_loss == 1.25
        assert event.throughput_mbps == 180.0
        assert event.active_users == 120
        assert event.timestamp == valid_event_data["timestamp"]

    def test_equal_events_match_and_a_changed_copy_does_not(self, valid_event_data):
        event = TelecomEvent(**valid_event_data)
        same = TelecomEvent.model_validate(valid_event_data)
        changed = event.model_copy(update={"active_users": 121})

        assert event == same
        assert event != changed
        assert changed.active_users == 121
        assert event.active_users == 120

    def test_json_round_trip_uses_compact_zulu_timestamp(self, valid_event_data):
        event = TelecomEvent(**valid_event_data)
        payload = event.model_dump_json()

        assert '"tower_id":"BLR-001"' in payload
        assert '"timestamp":"2026-12-02T09:15:00Z"' in payload
        assert TelecomEvent.model_validate_json(payload) == event

    def test_preserves_non_utc_offset(self, valid_event_data):
        ist = timezone(timedelta(hours=5, minutes=30))
        valid_event_data["timestamp"] = datetime(2026, 6, 15, 10, 30, tzinfo=ist)

        event = TelecomEvent(**valid_event_data)

        assert event.timestamp.utcoffset() == timedelta(hours=5, minutes=30)
        assert event.timestamp.hour == 10
        assert "+05:30" in event.model_dump_json()

    def test_accepts_zulu_and_numeric_offset_strings(self, valid_event_data):
        valid_event_data["timestamp"] = "2026-01-01T00:00:00Z"
        zulu = TelecomEvent(**valid_event_data)
        assert zulu.timestamp == datetime(2026, 1, 1, tzinfo=timezone.utc)

        valid_event_data["timestamp"] = "2024-11-03T01:00:00-04:00"
        offset = TelecomEvent(**valid_event_data)
        assert offset.timestamp.utcoffset() == timedelta(hours=-4)
        assert offset.timestamp.hour == 1

    def test_accepts_unix_timestamp_as_utc(self, valid_event_data):
        valid_event_data["timestamp"] = 0

        event = TelecomEvent(**valid_event_data)

        assert event.timestamp == datetime(1970, 1, 1, tzinfo=timezone.utc)
        assert event.timestamp.utcoffset() == timedelta(0)

    def test_ignores_unknown_fields(self, valid_event_data):
        valid_event_data["vendor"] = "Nokia"
        valid_event_data["cell_id"] = 7

        event = TelecomEvent(**valid_event_data)

        assert set(event.model_dump()) == set(TelecomEvent.model_fields)

    def test_metrics_payload_can_be_read_back_as_a_tower(self, valid_event_data):
        event = TelecomEvent(**valid_event_data)

        tower = BTS.model_validate(event.model_dump())

        assert tower == BTS(tower_id="BLR-001", region="Bangalore")

    def test_tower_payload_is_not_a_complete_event(self):
        with pytest.raises(ValidationError) as exc_info:
            TelecomEvent.model_validate({"tower_id": "A", "region": "East"})

        assert error_types(exc_info.value) == {
            ("latency_ms",): "missing",
            ("packet_loss",): "missing",
            ("throughput_mbps",): "missing",
            ("active_users",): "missing",
            ("timestamp",): "missing",
        }

    def test_reports_every_invalid_field_together(self):
        with pytest.raises(ValidationError) as exc_info:
            TelecomEvent(
                tower_id="   ",
                region="",
                latency_ms=-5,
                packet_loss=150,
                throughput_mbps=-1,
                active_users=-1,
                timestamp=datetime(2026, 1, 1, 12, 0),
            )

        assert error_types(exc_info.value) == {
            ("tower_id",): "string_too_short",
            ("region",): "string_too_short",
            ("latency_ms",): "greater_than_equal",
            ("packet_loss",): "less_than_equal",
            ("throughput_mbps",): "greater_than_equal",
            ("active_users",): "greater_than_equal",
            ("timestamp",): "timezone_aware",
        }

    def test_constraints_apply_at_construction_not_on_later_mutation(self, valid_event_data):
        event = TelecomEvent(**valid_event_data)

        event.packet_loss = 250
        event.active_users = -5
        copied = event.model_copy(update={"latency_ms": -10})

        assert event.packet_loss == 250
        assert event.active_users == -5
        assert copied.latency_ms == -10
        with pytest.raises(ValidationError):
            TelecomEvent(**{**valid_event_data, "packet_loss": 250})

    @pytest.mark.parametrize("field", list(TelecomEvent.model_fields))
    def test_each_field_is_required(self, valid_event_data, field):
        del valid_event_data[field]

        with pytest.raises(ValidationError) as exc_info:
            TelecomEvent.model_validate(valid_event_data)

        assert error_types(exc_info.value)[(field,)] == "missing"

    @pytest.mark.parametrize(
        ("field", "value", "expected"),
        [
            ("latency_ms", 0, 0.0),
            ("latency_ms", 0.0, 0.0),
            ("latency_ms", -0.0, 0.0),
            ("latency_ms", 12, 12.0),
            ("latency_ms", 1e-9, 1e-9),
            ("latency_ms", 1_000_000, 1_000_000.0),
            ("latency_ms", "12.5", 12.5),
            ("latency_ms", "1e2", 100.0),
            ("latency_ms", float("inf"), float("inf")),
            ("packet_loss", 0, 0.0),
            ("packet_loss", -0.0, 0.0),
            ("packet_loss", 100, 100.0),
            ("packet_loss", 100.0, 100.0),
            ("packet_loss", "0", 0.0),
            ("packet_loss", "100", 100.0),
            ("packet_loss", 0.125, 0.125),
            ("throughput_mbps", 0, 0.0),
            ("throughput_mbps", -0.0, 0.0),
            ("throughput_mbps", 1, 1.0),
            ("throughput_mbps", float("inf"), float("inf")),
            ("active_users", 0, 0),
            ("active_users", 1, 1),
            ("active_users", 4.0, 4),
            ("active_users", "10", 10),
            ("active_users", True, 1),
            ("active_users", False, 0),
            ("active_users", 10**18, 10**18),
            ("tower_id", "  BLR-001  ", "BLR-001"),
            ("region", "\n Bangalore \t", "Bangalore"),
            ("region", "東京", "東京"),
        ],
    )
    def test_accepts_boundary_and_coerced_values(self, valid_event_data, field, value, expected):
        valid_event_data[field] = value

        event = TelecomEvent(**valid_event_data)

        assert getattr(event, field) == expected

    @pytest.mark.parametrize(
        ("field", "value", "error_type"),
        [
            ("latency_ms", -0.01, "greater_than_equal"),
            ("latency_ms", -1, "greater_than_equal"),
            ("latency_ms", float("-inf"), "greater_than_equal"),
            ("latency_ms", float("nan"), "greater_than_equal"),
            ("latency_ms", None, "float_type"),
            ("latency_ms", "fast", "float_parsing"),
            ("packet_loss", -0.01, "greater_than_equal"),
            ("packet_loss", "-1", "greater_than_equal"),
            ("packet_loss", float("-inf"), "greater_than_equal"),
            ("packet_loss", 100.0001, "less_than_equal"),
            ("packet_loss", 101, "less_than_equal"),
            ("packet_loss", "100.1", "less_than_equal"),
            ("packet_loss", float("inf"), "less_than_equal"),
            ("packet_loss", None, "float_type"),
            ("throughput_mbps", -0.01, "greater_than_equal"),
            ("throughput_mbps", None, "float_type"),
            ("throughput_mbps", "fast", "float_parsing"),
            ("active_users", -1, "greater_than_equal"),
            ("active_users", 1.5, "int_from_float"),
            ("active_users", "1.5", "int_parsing"),
            ("active_users", "ten", "int_parsing"),
            ("active_users", "", "int_parsing"),
            ("active_users", None, "int_type"),
            ("tower_id", "", "string_too_short"),
            ("tower_id", "   ", "string_too_short"),
            ("tower_id", "\n\t", "string_too_short"),
            ("tower_id", 123, "string_type"),
            ("tower_id", None, "string_type"),
            ("tower_id", ["BLR"], "string_type"),
            ("region", "", "string_too_short"),
            ("region", "   ", "string_too_short"),
            ("region", None, "string_type"),
            ("timestamp", datetime(2026, 1, 1), "timezone_aware"),
            ("timestamp", datetime(2026, 1, 1, 12, 30), "timezone_aware"),
            ("timestamp", "2026-01-01T00:00:00", "timezone_aware"),
            ("timestamp", "2026-01-01", "timezone_aware"),
            ("timestamp", "", "datetime_from_date_parsing"),
            ("timestamp", "not-a-timestamp", "datetime_from_date_parsing"),
            ("timestamp", None, "datetime_type"),
        ],
    )
    def test_rejects_out_of_range_and_mistyped_values(
        self, valid_event_data, field, value, error_type
    ):
        valid_event_data[field] = value

        with pytest.raises(ValidationError) as exc_info:
            TelecomEvent(**valid_event_data)

        assert error_types(exc_info.value) == {(field,): error_type}
