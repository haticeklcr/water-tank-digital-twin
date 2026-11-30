from __future__ import annotations

import json
from pathlib import Path

import pytest

from influx_writer.mapping import NS_PER_MS, TOPIC_QOS, MessageError, measurement_for, to_point

SAMPLES_DIR = Path(__file__).resolve().parents[3] / "samples"
SAMPLE_TOPICS = {
    "telemetry": "tank/telemetry",
    "groundtruth": "tank/groundtruth",
    "pump_command": "pump/command",
    "twin_state": "twin/state",
    "alerts": "alerts",
    "faults_control": "faults/control",
    "faults_events": "faults/events",
    "network_config": "network/config",
}

RECEIVED_MS = 1764424800500


def encode(message: dict) -> bytes:
    return json.dumps(message).encode("utf-8")


def envelope(**extra) -> dict:
    return {"schema_version": "0.1", "ts": 1764424800000, "source": "test", "seq": 7, **extra}


def test_topic_list_matches_contract_section_2():
    assert set(TOPIC_QOS) == {
        "tank/telemetry/raw",
        "tank/telemetry",
        "tank/groundtruth",
        "pump/command",
        "twin/state",
        "alerts",
        "faults/control",
        "faults/events",
        "network/config",
    }
    assert TOPIC_QOS["tank/telemetry/raw"] == 0
    assert TOPIC_QOS["tank/telemetry"] == 0
    assert TOPIC_QOS["twin/state"] == 0
    qos0_topics = {"tank/telemetry/raw", "tank/telemetry", "twin/state"}
    assert all(qos == 1 for topic, qos in TOPIC_QOS.items() if topic not in qos0_topics)


def test_measurement_names():
    assert measurement_for("tank/telemetry/raw") == "tank_telemetry_raw"
    assert measurement_for("alerts") == "alerts"


@pytest.mark.parametrize("stem,topic", sorted(SAMPLE_TOPICS.items()))
def test_every_sample_message_maps(stem, topic):
    lines = (SAMPLES_DIR / f"{stem}.jsonl").read_text(encoding="utf-8").splitlines()
    for line in filter(None, (raw.strip() for raw in lines)):
        point = to_point(topic, line.encode("utf-8"), RECEIVED_MS)
        assert point["measurement"] == measurement_for(topic)
        assert point["tags"]["source"]
        assert isinstance(point["fields"]["seq"], int)
        assert point["fields"]["received_ts"] == RECEIVED_MS


def test_telemetry_tags_fields_and_time():
    message = envelope(tank_id="tank-1", level_m=1, outflow_m3s=0.0061, pump_state="OFF")
    point = to_point("tank/telemetry", encode(message), RECEIVED_MS)
    assert point["tags"] == {"schema_version": "0.1", "source": "test", "tank_id": "tank-1"}
    assert point["fields"]["level_m"] == 1.0
    assert isinstance(point["fields"]["level_m"], float)
    assert point["fields"]["pump_state"] == "OFF"
    assert "ts" not in point["fields"]
    assert point["time"] == 1764424800000 * NS_PER_MS + 7


def test_time_keeps_millisecond_value_and_separates_equal_ts():
    first = to_point("alerts", encode(envelope(seq=0)), RECEIVED_MS)
    second = to_point("alerts", encode(envelope(seq=1)), RECEIVED_MS)
    assert first["time"] != second["time"]
    assert first["time"] // NS_PER_MS == second["time"] // NS_PER_MS == 1764424800000


def test_integer_fields_stay_integers():
    message = envelope(telemetry_seq=120, telemetry_ts=1764424800000, sync_lag_ms=42.0, missed_messages=0)
    fields = to_point("twin/state", encode(message), RECEIVED_MS)["fields"]
    assert fields["telemetry_seq"] == 120
    assert fields["sync_lag_ms"] == 42
    assert all(isinstance(fields[k], int) for k in ("telemetry_seq", "telemetry_ts", "sync_lag_ms", "missed_messages"))


def test_fractional_value_for_integer_field_is_rejected():
    payload = encode(envelope(sync_lag_ms=4.5))
    with pytest.raises(MessageError, match="sync_lag_ms"):
        to_point("twin/state", payload, RECEIVED_MS)


def test_nested_objects_are_flattened_as_floats():
    message = envelope(type="LEAK", state="RAISED", evidence={"mean_residual_m": -0.031, "window_s": 20})
    point = to_point("alerts", encode(message), RECEIVED_MS)
    assert point["tags"]["type"] == "LEAK"
    assert point["tags"]["state"] == "RAISED"
    assert point["fields"]["evidence_mean_residual_m"] == -0.031
    assert point["fields"]["evidence_window_s"] == 20.0
    assert isinstance(point["fields"]["evidence_window_s"], float)


def test_string_lists_are_joined_and_counted():
    message = envelope(active_faults=["LEAK", "STUCK_SENSOR"])
    fields = to_point("tank/groundtruth", encode(message), RECEIVED_MS)["fields"]
    assert fields["active_faults"] == "LEAK,STUCK_SENSOR"
    assert fields["active_faults_count"] == 2
    empty = to_point("tank/groundtruth", encode(envelope(active_faults=[])), RECEIVED_MS)["fields"]
    assert empty["active_faults"] == ""
    assert empty["active_faults_count"] == 0


def test_booleans_and_unknown_fields_are_kept():
    fields = to_point("tank/groundtruth", encode(envelope(overflow=False, future_field="x")), RECEIVED_MS)["fields"]
    assert fields["overflow"] is False
    assert fields["future_field"] == "x"


def test_null_values_are_skipped():
    fields = to_point("tank/telemetry", encode(envelope(level_m=None)), RECEIVED_MS)["fields"]
    assert "level_m" not in fields


@pytest.mark.parametrize(
    "payload,reason",
    [
        (b"not json", "invalid JSON"),
        (b"[1, 2]", "not a JSON object"),
        (b"\xff\xfe", "UTF-8"),
        (encode({"schema_version": "0.1", "ts": 1, "source": "x"}), "seq"),
        (encode({"schema_version": "0.1", "ts": True, "source": "x", "seq": 1}), "ts"),
        (encode({"schema_version": "0.1", "ts": 1.5, "source": "x", "seq": 1}), "ts"),
        (b'{"schema_version": "0.1", "ts": 1, "source": "x", "seq": 1, "level_m": NaN}', "NaN"),
    ],
)
def test_invalid_messages_are_rejected(payload, reason):
    with pytest.raises(MessageError, match=reason):
        to_point("tank/telemetry", payload, RECEIVED_MS)
