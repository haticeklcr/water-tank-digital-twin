import json
import math
from pathlib import Path

import control_service as cs
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SHARED_CONFIG = REPO_ROOT / "config" / "tank_params.yaml"
SAMPLES = REPO_ROOT / "samples"

THRESHOLDS = cs.Thresholds(low_m=0.6, high_m=1.4)


def telemetry(level_m, pump_state, seq=0, ts=None):
    return cs.Telemetry(seq=seq, level_m=level_m, pump_state=pump_state, ts=ts)


def test_thresholds_are_read_from_shared_config():
    thresholds = cs.load_thresholds(SHARED_CONFIG)
    assert thresholds == THRESHOLDS


def test_inverted_thresholds_are_rejected(tmp_path):
    config = tmp_path / "params.yaml"
    config.write_text(
        "control:\n  low_threshold_m: 1.4\n  high_threshold_m: 0.6\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError):
        cs.load_thresholds(config)


@pytest.mark.parametrize(
    ("level_m", "pump_state", "expected"),
    [
        (0.59, "OFF", ("ON", "LOW_THRESHOLD")),
        (0.60, "OFF", ("ON", "LOW_THRESHOLD")),
        (1.41, "ON", ("OFF", "HIGH_THRESHOLD")),
        (1.40, "ON", ("OFF", "HIGH_THRESHOLD")),
        (1.00, "OFF", None),
        (1.00, "ON", None),
        (0.59, "ON", None),
        (1.41, "OFF", None),
    ],
)
def test_hysteresis_decision(level_m, pump_state, expected):
    assert cs.decide(level_m, pump_state, THRESHOLDS) == expected


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b"[1, 2]",
        b'{"pump_state": "OFF"}',
        b'{"level_m": 0.5, "pump_state": "MAYBE"}',
        b'{"level_m": true, "pump_state": "OFF"}',
        b'{"level_m": "0.5", "pump_state": "OFF"}',
        b'{"level_m": NaN, "pump_state": "OFF"}',
        b'{"level_m": Infinity, "pump_state": "OFF"}',
    ],
)
def test_invalid_telemetry_is_rejected(payload):
    assert cs.parse_telemetry(payload) is None


def test_valid_telemetry_is_parsed():
    parsed = cs.parse_telemetry(b'{"seq": 7, "level_m": 1, "pump_state": "ON"}')
    assert parsed == telemetry(1.0, "ON", seq=7)
    with_ts = cs.parse_telemetry(
        b'{"seq": 7, "ts": 1000, "level_m": 1, "pump_state": "ON"}'
    )
    assert with_ts.ts == 1000


def test_sample_replay_matches_expected_pump_command():
    service = cs.ControlService(THRESHOLDS)
    lines = (SAMPLES / "telemetry.jsonl").read_text(encoding="utf-8").splitlines()
    commands = []
    for line in lines:
        parsed = cs.parse_telemetry(line.encode())
        command = service.handle_telemetry(parsed, now=parsed.ts / 1000.0)
        if command is not None:
            commands.append((parsed.seq, command))

    expected = json.loads(
        (SAMPLES / "pump_command.jsonl").read_text(encoding="utf-8").splitlines()[0]
    )
    assert len(commands) == 1
    seq, command = commands[0]
    assert seq == 26
    for key in ("command", "reason", "level_m"):
        assert command[key] == expected[key]


def test_command_payload_follows_contract_envelope():
    service = cs.ControlService(THRESHOLDS)
    command = service.handle_telemetry(telemetry(0.55, "OFF"), now=1000.5)
    assert command == {
        "schema_version": "0.1",
        "ts": 1000500,
        "source": "control",
        "seq": 0,
        "command": "ON",
        "reason": "LOW_THRESHOLD",
        "level_m": 0.55,
    }
    json.dumps(command, allow_nan=False)


def test_repeated_command_is_suppressed_while_pending():
    service = cs.ControlService(THRESHOLDS)
    assert service.handle_telemetry(telemetry(0.59, "OFF"), now=0.0) is not None
    assert service.handle_telemetry(telemetry(0.58, "OFF"), now=1.0) is None
    assert service.handle_telemetry(telemetry(0.57, "OFF"), now=4.9) is None


def test_command_is_retried_when_state_does_not_change():
    service = cs.ControlService(THRESHOLDS)
    first = service.handle_telemetry(telemetry(0.59, "OFF"), now=0.0)
    retry = service.handle_telemetry(telemetry(0.55, "OFF"), now=cs.COMMAND_RETRY_S)
    assert first["seq"] == 0
    assert retry["seq"] == 1
    assert retry["command"] == "ON"


def test_full_cycle_sends_one_command_per_switch():
    service = cs.ControlService(THRESHOLDS)
    sent = []
    states = [(0.61, "OFF"), (0.60, "OFF"), (0.606, "ON"), (1.0, "ON"),
              (1.40, "ON"), (1.396, "OFF"), (1.0, "OFF"), (0.60, "OFF")]
    for step, (level, state) in enumerate(states):
        command = service.handle_telemetry(telemetry(level, state), now=float(step))
        if command is not None:
            sent.append(command["command"])
    assert sent == ["ON", "OFF", "ON"]


def test_runtime_settings_from_environment(monkeypatch, tmp_path):
    monkeypatch.setattr(cs, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.setenv("MQTT_HOST", "mosquitto")
    monkeypatch.setenv("MQTT_PORT", "11883")
    monkeypatch.setenv("MQTT_CLIENT_ID", "control-test")
    monkeypatch.setenv("RUN_DURATION_S", "30")
    settings = cs.load_runtime_settings()
    assert settings == cs.RuntimeSettings("mosquitto", 11883, "control-test", 30.0)


def test_runtime_settings_defaults_and_env_file(monkeypatch, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# local\nMQTT_PORT=1884\n", encoding="utf-8")
    monkeypatch.setattr(cs, "ENV_FILE", env_file)
    for name in ("MQTT_HOST", "MQTT_PORT", "MQTT_CLIENT_ID", "RUN_DURATION_S"):
        monkeypatch.delenv(name, raising=False)
    settings = cs.load_runtime_settings()
    assert settings == cs.RuntimeSettings("localhost", 1884, "control", 0.0)


@pytest.mark.parametrize(
    ("name", "value"),
    [("MQTT_PORT", "abc"), ("RUN_DURATION_S", "-1"), ("RUN_DURATION_S", "nan")],
)
def test_invalid_runtime_settings_are_rejected(monkeypatch, tmp_path, name, value):
    monkeypatch.setattr(cs, "ENV_FILE", tmp_path / "missing.env")
    monkeypatch.setenv(name, value)
    with pytest.raises(ValueError):
        cs.load_runtime_settings()


def test_retry_interval_is_positive_and_finite():
    assert cs.COMMAND_RETRY_S > 0
    assert math.isfinite(cs.COMMAND_RETRY_S)


def test_duplicate_and_out_of_order_telemetry_are_ignored():
    service = cs.ControlService(THRESHOLDS)
    assert service.handle_telemetry(telemetry(1.0, "OFF", 1, ts=2000), now=2.0) is None
    assert service.handle_telemetry(telemetry(0.5, "OFF", 1, ts=2000), now=2.1) is None
    assert service.handle_telemetry(telemetry(0.5, "OFF", 0, ts=1000), now=2.2) is None
    command = service.handle_telemetry(telemetry(0.5, "OFF", 2, ts=3000), now=3.0)
    assert command["command"] == "ON"


def test_stale_telemetry_does_not_switch_the_pump():
    service = cs.ControlService(THRESHOLDS)
    stale_now = 1.0 + cs.MAX_TELEMETRY_AGE_S + 0.5
    assert service.handle_telemetry(telemetry(0.5, "OFF", 0, ts=1000), stale_now) is None
    fresh_now = 2.0 + cs.MAX_TELEMETRY_AGE_S - 0.5
    command = service.handle_telemetry(telemetry(0.5, "OFF", 1, ts=2000), fresh_now)
    assert command["command"] == "ON"


def test_network_delay_within_the_limit_is_accepted():
    service = cs.ControlService(THRESHOLDS)
    command = service.handle_telemetry(telemetry(0.5, "OFF", 0, ts=1000), now=1.65)
    assert command is not None


def test_gap_in_telemetry_is_logged(caplog):
    service = cs.ControlService(THRESHOLDS)
    service.handle_telemetry(telemetry(1.0, "OFF", 0, ts=1000), now=1.0)
    with caplog.at_level("WARNING", logger="control"):
        service.handle_telemetry(telemetry(1.0, "OFF", 9, ts=10000), now=10.0)
    assert "gap of 9.0 s" in caplog.text


def test_publisher_restart_is_accepted_after_the_last_timestamp():
    service = cs.ControlService(THRESHOLDS)
    service.handle_telemetry(telemetry(1.0, "OFF", 500, ts=5000), now=5.0)
    command = service.handle_telemetry(telemetry(0.5, "OFF", 0, ts=6000), now=6.0)
    assert command["command"] == "ON"
