import json
import statistics
from itertools import pairwise
from pathlib import Path

import pytest
import twin_service as tw

REPO_ROOT = Path(__file__).resolve().parents[3]
SHARED_CONFIG = REPO_ROOT / "config" / "tank_params.yaml"
SAMPLES = REPO_ROOT / "samples"

PARAMS = tw.TankParams(
    tank_id="tank-1",
    area_m2=1.0,
    height_m=2.0,
    inflow_nominal_m3s=0.002,
    pump_flow_m3s=0.010,
)


def sample_lines(name):
    return (SAMPLES / name).read_text(encoding="utf-8").splitlines()


def telemetry(seq, level_m, ts=None, outflow_m3s=0.006, pump_state="OFF"):
    return tw.Telemetry(
        seq=seq,
        ts=1_000_000 + 1000 * seq if ts is None else ts,
        tank_id="tank-1",
        level_m=level_m,
        outflow_m3s=outflow_m3s,
        pump_state=pump_state,
    )


def test_tank_params_are_read_from_shared_config():
    assert tw.load_tank_params(SHARED_CONFIG) == PARAMS


@pytest.mark.parametrize(
    ("pump_on", "expected_change_m"),
    [(False, -0.004), (True, 0.006)],
)
def test_prediction_follows_mass_balance(pump_on, expected_change_m):
    predicted = tw.predict_level(1.0, 1.0, pump_on, 0.006, PARAMS)
    assert predicted == pytest.approx(1.0 + expected_change_m)


def test_prediction_is_limited_to_tank_height():
    assert tw.predict_level(0.001, 10.0, False, 0.006, PARAMS) == 0.0
    assert tw.predict_level(1.999, 10.0, True, 0.0, PARAMS) == PARAMS.height_m


def test_model_reproduces_simulator_ground_truth():
    rows = [json.loads(line) for line in sample_lines("groundtruth.jsonl")]
    for previous, current in pairwise(rows):
        dt_s = (current["ts"] - previous["ts"]) / 1000.0
        predicted = tw.predict_level(
            previous["level_m"],
            dt_s,
            current["pump_state"] == "ON",
            current["outflow_m3s"],
            PARAMS,
        )
        assert predicted == pytest.approx(current["level_m"], abs=2e-4)


def test_sample_replay_gives_small_unbiased_residuals():
    service = tw.TwinService(PARAMS)
    states = []
    for line in sample_lines("telemetry.jsonl"):
        parsed = tw.parse_telemetry(line.encode())
        states.append(service.handle_telemetry(parsed, now_ms=parsed.ts + 40))
    residuals = [state["residual_m"] for state in states[1:]]
    assert abs(statistics.mean(residuals)) < 0.002
    assert max(abs(value) for value in residuals) < 0.03
    assert all(state["missed_messages"] == 0 for state in states)
    assert [state["seq"] for state in states] == list(range(len(states)))


def test_twin_state_has_exactly_the_contract_fields():
    expected_keys = set(json.loads(sample_lines("twin_state.jsonl")[0]))
    service = tw.TwinService(PARAMS)
    state = service.handle_telemetry(telemetry(0, 1.0), now_ms=1_000_042)
    assert set(state) == expected_keys
    assert state["schema_version"] == "0.1"
    assert state["source"] == "twin"
    assert state["sync_lag_ms"] == 42
    assert state["health"] == "OK"
    json.dumps(state, allow_nan=False)


def test_first_message_initialises_the_twin():
    service = tw.TwinService(PARAMS)
    state = service.handle_telemetry(telemetry(5, 0.8), now_ms=0)
    assert state["level_pred_m"] == 0.8
    assert state["residual_m"] == 0.0
    assert state["missed_messages"] == 0


def test_sequence_gaps_are_counted_once():
    service = tw.TwinService(PARAMS)
    missed = {}
    for seq in (0, 1, 2, 3, 4, 8, 9, 11):
        state = service.handle_telemetry(telemetry(seq, 1.0), now_ms=0)
        missed[seq] = state["missed_messages"]
    assert missed == {0: 0, 1: 0, 2: 0, 3: 0, 4: 0, 8: 3, 9: 0, 11: 1}


def test_prediction_spans_the_gap_after_lost_messages():
    service = tw.TwinService(PARAMS)
    service.handle_telemetry(telemetry(0, 1.0), now_ms=0)
    state = service.handle_telemetry(telemetry(5, 0.98), now_ms=0)
    assert state["level_pred_m"] == pytest.approx(1.0 - 5 * 0.004)
    assert state["residual_m"] == pytest.approx(0.0, abs=1e-4)


def test_stale_or_duplicate_telemetry_is_ignored():
    service = tw.TwinService(PARAMS)
    service.handle_telemetry(telemetry(10, 1.0), now_ms=0)
    assert service.handle_telemetry(telemetry(10, 1.0), now_ms=0) is None
    assert service.handle_telemetry(telemetry(9, 1.0), now_ms=0) is None


def test_publisher_restart_resets_the_twin():
    service = tw.TwinService(PARAMS)
    service.handle_telemetry(telemetry(50, 1.0), now_ms=0)
    restarted = telemetry(0, 0.7, ts=1_000_000 + 1000 * 51)
    state = service.handle_telemetry(restarted, now_ms=0)
    assert state["level_pred_m"] == 0.7
    assert state["residual_m"] == 0.0
    assert state["missed_messages"] == 0


def test_commanded_pump_state_is_used_for_prediction():
    service = tw.TwinService(PARAMS)
    service.handle_telemetry(telemetry(0, 1.0, pump_state="OFF"), now_ms=0)
    service.handle_pump_command("ON")
    state = service.handle_telemetry(
        telemetry(1, 1.006, pump_state="OFF"), now_ms=0
    )
    assert state["level_pred_m"] == pytest.approx(1.006)


@pytest.mark.parametrize(
    "payload",
    [
        b"not json",
        b"[]",
        b'{"seq": 1, "ts": 5, "level_m": 1.0, "outflow_m3s": 0.006}',
        b'{"seq": 1.5, "ts": 5, "level_m": 1, "outflow_m3s": 0, "pump_state": "ON"}',
        b'{"seq": 1, "ts": 5, "level_m": NaN, "outflow_m3s": 0, "pump_state": "ON"}',
        b'{"seq": 1, "ts": 5, "level_m": 1, "outflow_m3s": true, "pump_state": "ON"}',
        b'{"seq": 1, "ts": 5, "level_m": 1, "outflow_m3s": 0, "pump_state": "on"}',
    ],
)
def test_invalid_telemetry_is_rejected(payload):
    assert tw.parse_telemetry(payload) is None


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        (b'{"command": "ON", "reason": "LOW_THRESHOLD"}', "ON"),
        (b'{"command": "OFF"}', "OFF"),
        (b'{"command": "STOP"}', None),
        (b"garbage", None),
    ],
)
def test_pump_command_parsing(payload, expected):
    assert tw.parse_pump_command(payload) == expected
