import json
import math
import random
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
    level_noise_std_m=0.005,
    outflow_noise_std_m3s=0.0002,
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
    first = telemetry(0, 1.0, pump_state="OFF")
    service.handle_telemetry(first, now_ms=0)
    service.handle_pump_command(tw.PumpCommand(ts=first.ts, command="ON"))
    state = service.handle_telemetry(
        telemetry(1, 1.006, pump_state="OFF"), now_ms=0
    )
    assert state["level_pred_m"] == pytest.approx(1.006)


def test_prediction_is_split_at_the_pump_switch_time():
    service = tw.TwinService(PARAMS)
    first = telemetry(0, 1.0)
    service.handle_telemetry(first, now_ms=0)
    service.handle_pump_command(tw.PumpCommand(ts=first.ts + 3000, command="ON"))
    state = service.handle_telemetry(telemetry(4, 0.994), now_ms=0)
    assert state["level_pred_m"] == pytest.approx(1.0 - 3 * 0.004 + 1 * 0.006)
    assert state["missed_messages"] == 3


def test_late_pump_command_applies_to_the_next_interval():
    service = tw.TwinService(PARAMS)
    first = telemetry(0, 1.0)
    service.handle_telemetry(first, now_ms=0)
    service.handle_telemetry(telemetry(1, 0.996), now_ms=0)
    service.handle_pump_command(tw.PumpCommand(ts=first.ts + 500, command="ON"))
    state = service.handle_telemetry(telemetry(2, 1.002), now_ms=0)
    assert state["level_pred_m"] == pytest.approx(service.level_est, abs=0.001)
    assert service.pump_state == "ON"


def test_delayed_pump_command_applies_from_the_start_of_its_step():
    service = tw.TwinService(PARAMS)
    first = telemetry(0, 1.0)
    service.handle_telemetry(first, now_ms=0)
    # Control reacts to telemetry 0 that arrived 300 ms late (network delay).
    service.handle_pump_command(tw.PumpCommand(ts=first.ts + 300, command="ON"))
    assert service.pump_events[0].ts == first.ts
    state = service.handle_telemetry(telemetry(1, 1.006), now_ms=0)
    assert state["level_pred_m"] == pytest.approx(1.006)


def test_pump_command_during_a_gap_snaps_to_a_step_boundary():
    service = tw.TwinService(PARAMS)
    first = telemetry(0, 1.0)
    service.handle_telemetry(first, now_ms=0)
    service.handle_pump_command(tw.PumpCommand(ts=first.ts + 2450, command="ON"))
    assert service.pump_events[0].ts == first.ts + 2000


def test_future_pump_command_waits_for_its_time():
    service = tw.TwinService(PARAMS)
    first = telemetry(0, 1.0)
    service.handle_telemetry(first, now_ms=0)
    service.handle_pump_command(tw.PumpCommand(ts=first.ts + 5000, command="ON"))
    state = service.handle_telemetry(telemetry(1, 0.996), now_ms=0)
    assert state["level_pred_m"] == pytest.approx(1.0 - 0.004)
    assert len(service.pump_events) == 1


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
        (b'{"ts": 7, "command": "ON", "reason": "LOW_THRESHOLD"}', tw.PumpCommand(7, "ON")),
        (b'{"ts": 8, "command": "OFF"}', tw.PumpCommand(8, "OFF")),
        (b'{"command": "ON"}', None),
        (b'{"ts": 1.5, "command": "ON"}', None),
        (b'{"ts": 9, "command": "STOP"}', None),
        (b"garbage", None),
    ],
)
def test_pump_command_parsing(payload, expected):
    assert tw.parse_pump_command(payload) == expected


def steady_state_gain(params):
    q = (params.outflow_noise_std_m3s / params.area_m2) ** 2
    r = params.level_noise_std_m**2
    prior = (q + math.sqrt(q * q + 4 * q * r)) / 2
    return prior / (prior + r)


def test_gain_converges_to_the_steady_state_kalman_gain():
    service = tw.TwinService(PARAMS)
    for seq in range(300):
        service.handle_telemetry(telemetry(seq, 1.0), now_ms=0)
    assert service.last_gain == pytest.approx(steady_state_gain(PARAMS), rel=1e-3)
    assert 0.03 < service.last_gain < 0.05


def test_gain_grows_after_a_telemetry_gap():
    service = tw.TwinService(PARAMS)
    for seq in range(300):
        service.handle_telemetry(telemetry(seq, 1.0), now_ms=0)
    steady = service.last_gain
    service.handle_telemetry(telemetry(330, 1.0), now_ms=0)
    assert service.last_gain > 5 * steady


def test_correction_reduces_measurement_noise():
    rng = random.Random(1)
    service = tw.TwinService(PARAMS)
    errors = []
    for seq in range(600):
        true_level = 1.0 - 0.004 * seq / 10
        noisy = true_level + rng.gauss(0.0, PARAMS.level_noise_std_m)
        service.handle_telemetry(
            telemetry(seq, noisy, ts=1_000_000 + 100 * seq), now_ms=0
        )
        errors.append(abs(service.level_est - true_level))
    assert statistics.mean(errors[100:]) < PARAMS.level_noise_std_m / 3


def test_estimate_tracks_simulator_ground_truth():
    service = tw.TwinService(PARAMS)
    truth = {
        row["telemetry_seq"]: row["level_m"]
        for row in (json.loads(line) for line in sample_lines("groundtruth.jsonl"))
    }
    errors = []
    for line in sample_lines("telemetry.jsonl"):
        parsed = tw.parse_telemetry(line.encode())
        state = service.handle_telemetry(parsed, now_ms=parsed.ts)
        errors.append(abs(state["level_est_m"] - truth[parsed.seq]))
    assert statistics.mean(errors[20:]) < 0.003
    assert max(errors[20:]) < 0.01


# ----- fault detection in the service (D-027) -------------------------------

DETECTION = tw.dt.DetectionParams(
    residual_window_s=30,
    leak_residual_threshold_m=0.015,
    stuck_window_s=4,
    stuck_variance_threshold_m2=1e-10,
    pump_check_window_s=15,
    pump_slope_tolerance_ratio=0.25,
    clear_after_s=10,
    telemetry_timeout_s=10,
    overflow_level_m=1.8,
    dry_run_level_m=0.2,
    height_m=2.0,
    expected_pump_rise_m_s=0.006,
)


class FakeClient:
    def __init__(self):
        self.published = []

    def publish(self, topic, payload, qos=0):
        self.published.append((topic, json.loads(payload), qos))


def detecting_service():
    return tw.TwinService(PARAMS, tw.dt.FaultDetector(DETECTION))


def noisy_level(seed, base=1.0, slope=-0.004):
    rng = random.Random(seed)
    return lambda seq: round(base + slope * seq + rng.gauss(0.0, 0.005), 4)


def run_service(service, seqs, level):
    states = []
    for seq in seqs:
        value = level(seq) if callable(level) else level
        states.append(service.handle_telemetry(telemetry(seq, value), now_ms=0))
    return states


def test_shared_config_starts_a_detector():
    params = tw.dt.load_detection_params(SHARED_CONFIG)
    service = tw.TwinService(tw.load_tank_params(SHARED_CONFIG), tw.dt.FaultDetector(params))
    assert service.handle_telemetry(telemetry(0, 1.0), now_ms=0)["health"] == "OK"


def test_service_without_fault_reports_ok_and_no_alerts():
    service = detecting_service()
    states = run_service(service, range(200), noisy_level(1))
    assert {state["health"] for state in states} == {"OK"}
    assert service.take_alerts() == []


def test_stuck_reading_gives_fault_health_and_an_alert_with_envelope():
    service = detecting_service()
    run_service(service, range(20), noisy_level(2))
    states = run_service(service, range(20, 30), 0.92)
    assert states[-1]["health"] == "FAULT"
    alerts = service.take_alerts()
    assert len(alerts) == 1
    alert = alerts[0]
    assert alert["type"] == "STUCK_SENSOR"
    assert alert["state"] == "RAISED"
    assert alert["source"] == "twin"
    assert alert["schema_version"] == "0.1"
    assert alert["seq"] == 0
    assert service.take_alerts() == []


def test_twin_is_reinitialised_when_a_stuck_sensor_clears():
    service = detecting_service()
    run_service(service, range(20), noisy_level(3))
    run_service(service, range(20, 40), 0.92)
    service.take_alerts()
    states = run_service(service, range(40, 60), noisy_level(4, base=0.85, slope=0.0))
    cleared = service.take_alerts()
    assert [(a["type"], a["state"], a["seq"]) for a in cleared] == [
        ("STUCK_SENSOR", "CLEARED", 1)
    ]
    after_clear = next(
        i for i, state in enumerate(states) if state["health"] == "OK"
    )
    restart = states[after_clear + 1]
    assert restart["residual_m"] == 0.0


def test_pump_commands_reach_the_detector():
    service = detecting_service()
    service.handle_pump_command(tw.PumpCommand(ts=1_000_000, command="ON"))
    assert service.detector.pump_on_since_ms == 1_000_000


def test_timeout_check_queues_and_publishes_an_alert():
    service = detecting_service()
    now_ms = int(tw.time.time() * 1000)
    service.handle_telemetry(telemetry(0, 1.0, ts=now_ms - 300), now_ms=now_ms)
    client = FakeClient()
    check = tw.make_timeout_check(service, tw.threading.Lock())
    check(client)
    assert client.published == []
    service.check_timeout(now_ms + 11_000)
    tw.publish_alerts(client, service)
    topic, alert, qos = client.published[0]
    assert (topic, qos) == ("alerts", 1)
    assert alert["type"] == "TELEMETRY_TIMEOUT"
    assert alert["severity"] == "WARNING"


def test_message_handler_publishes_state_and_alerts():
    service = detecting_service()
    client = FakeClient()
    on_message = tw.make_message_handler(service, tw.threading.Lock())
    for seq in range(6):
        payload = json.dumps(
            {
                "seq": seq,
                "ts": 1_000_000 + 1000 * seq,
                "tank_id": "tank-1",
                "level_m": 1.85,
                "outflow_m3s": 0.006,
                "pump_state": "OFF",
            }
        ).encode()
        on_message(client, "tank/telemetry", payload)
    topics = [(topic, qos) for topic, _, qos in client.published]
    assert topics.count(("twin/state", 0)) == 6
    alerts = [msg for topic, msg, _ in client.published if topic == "alerts"]
    assert [a["type"] for a in alerts][:1] == ["OVERFLOW"]


def test_twin_predicts_only_while_the_sensor_is_stuck():
    service = detecting_service()
    run_service(service, range(20), noisy_level(5))
    states = run_service(service, range(20, 40), 0.92)
    stuck_from = next(i for i, state in enumerate(states) if state["health"] == "FAULT")
    later = states[stuck_from + 1 :]
    # The model keeps falling at 4 mm/s while the reading stays at 0.92 m.
    drops = [a["level_est_m"] - b["level_est_m"] for a, b in pairwise(later)]
    assert all(drop == pytest.approx(0.004, abs=1e-4) for drop in drops)
    assert service.last_gain == 0.0
