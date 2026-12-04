import itertools
import random
from dataclasses import replace
from pathlib import Path

import detection as dt
import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
SHARED_CONFIG = REPO_ROOT / "config" / "tank_params.yaml"
T0 = 1_000_000

PARAMS = dt.DetectionParams(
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


def make_detector(params=PARAMS):
    counter = itertools.count(1)
    return dt.FaultDetector(params, new_id=lambda: f"id-{next(counter)}")


def ts(step):
    return T0 + 1000 * step


def feed(detector, steps, level, residual=0.0):
    """Feed telemetry for the given steps; level and residual may be callables."""
    events = []
    resets = 0
    for step in steps:
        value = level(step) if callable(level) else level
        res = residual(step) if callable(residual) else residual
        result = detector.update(ts(step), value, res)
        events += [(step, event) for event in result.events]
        resets += result.reset_twin
    return events, resets


def kinds(events):
    return [(event.type, event.state) for _, event in events]


def noisy(seed, base=1.0, slope=0.0):
    rng = random.Random(seed)
    return lambda step: round(base + slope * step + rng.gauss(0.0, 0.005), 4)


# ----- parameters -----------------------------------------------------------


def test_shared_config_loads_and_derives_the_pump_rise():
    params = dt.load_detection_params(SHARED_CONFIG)
    assert params.expected_pump_rise_m_s == pytest.approx(0.006)
    assert params.dry_run_level_m < params.overflow_level_m < params.height_m


@pytest.mark.parametrize(
    "field, value",
    [
        ("residual_window_s", 0),
        ("leak_residual_threshold_m", -0.01),
        ("pump_slope_tolerance_ratio", 1.0),
        ("stuck_variance_threshold_m2", -1.0),
        ("dry_run_level_m", 1.9),
    ],
)
def test_invalid_settings_are_rejected(field, value):
    with pytest.raises(ValueError):
        dt.validate(replace(PARAMS, **{field: value}))


# ----- no fault -------------------------------------------------------------


def test_noise_alone_raises_no_alert():
    detector = make_detector()
    rng = random.Random(3)
    events, _ = feed(
        detector,
        range(1800),
        noisy(1),
        residual=lambda _: rng.gauss(0.0, 0.0052),
    )
    assert events == []
    assert detector.health == "OK"


def test_normal_pump_on_period_raises_no_alert():
    detector = make_detector()
    detector.handle_pump_command(ts(0), "ON")
    events, _ = feed(detector, range(120), noisy(2, base=0.6, slope=0.006))
    assert events == []


# ----- stuck sensor ---------------------------------------------------------


def test_identical_readings_raise_stuck_sensor_and_clear_with_reset():
    detector = make_detector()
    feed(detector, range(10), noisy(4))
    frozen, _ = feed(detector, range(10, 30), 0.9871)
    assert kinds(frozen) == [("STUCK_SENSOR", "RAISED")]
    assert frozen[0][0] == 14  # the whole 4 s window holds the frozen value
    assert detector.health == "FAULT"
    after, resets = feed(detector, range(30, 50), noisy(5))
    assert kinds(after) == [("STUCK_SENSOR", "CLEARED")]
    assert after[0][1].alert_id == frozen[0][1].alert_id
    assert resets == 1


def test_clipped_reading_at_the_sensor_limit_is_not_stuck():
    detector = make_detector()
    events, _ = feed(detector, range(20), 0.0)
    assert ("STUCK_SENSOR", "RAISED") not in kinds(events)
    assert ("DRY_RUN", "RAISED") in kinds(events)


def test_stuck_reading_does_not_also_raise_a_leak():
    detector = make_detector()
    feed(detector, range(5), noisy(6))
    events, _ = feed(detector, range(5, 80), 1.0, residual=-0.1)
    assert kinds(events) == [("STUCK_SENSOR", "RAISED")]


# ----- pump failure ---------------------------------------------------------


def test_falling_level_after_pump_on_raises_pump_failure():
    detector = make_detector()
    detector.handle_pump_command(ts(0), "ON")
    events, _ = feed(detector, range(40), noisy(7, base=0.6, slope=-0.004), -0.1)
    assert kinds(events) == [("PUMP_FAILURE", "RAISED")]
    assert events[0][0] == 15
    assert events[0][1].evidence["slope_m_s"] < 0


def test_pump_failure_clears_with_reset_and_no_leak_follows():
    detector = make_detector()
    detector.handle_pump_command(ts(0), "ON")
    feed(detector, range(40), noisy(8, base=0.6, slope=-0.004), -0.2)
    # After the repair the twin is re-initialised, so its residual is back to noise.
    events, resets = feed(detector, range(40, 80), noisy(9, base=0.2, slope=0.006))
    assert kinds(events) == [("PUMP_FAILURE", "CLEARED")]
    assert resets == 1


def test_pump_off_command_stops_the_pump_check():
    detector = make_detector()
    detector.handle_pump_command(ts(0), "ON")
    detector.handle_pump_command(ts(5), "OFF")
    events, _ = feed(detector, range(40), noisy(10, slope=-0.004))
    assert ("PUMP_FAILURE", "RAISED") not in kinds(events)


def test_repeated_on_command_keeps_the_first_switch_time():
    detector = make_detector()
    detector.handle_pump_command(ts(0), "ON")
    detector.handle_pump_command(ts(5), "ON")
    assert detector.pump_on_since_ms == ts(0)


# ----- leak -----------------------------------------------------------------


def test_negative_mean_residual_raises_and_clears_a_leak():
    detector = make_detector()
    rng = random.Random(11)
    events, _ = feed(
        detector, range(60), noisy(12), lambda _: -0.03 + rng.gauss(0, 0.005)
    )
    assert kinds(events) == [("LEAK", "RAISED")]
    assert events[0][1].evidence["mean_residual_m"] < -0.015
    assert detector.health == "FAULT"
    cleared, resets = feed(
        detector, range(60, 140), noisy(13), lambda _: rng.gauss(0, 0.005)
    )
    assert kinds(cleared) == [("LEAK", "CLEARED")]
    assert cleared[0][1].alert_id == events[0][1].alert_id
    assert resets == 0


def test_leak_waits_for_the_pump_check_after_pump_on():
    detector = make_detector()
    feed(detector, range(5), noisy(14))
    detector.handle_pump_command(ts(5), "ON")
    events, _ = feed(detector, range(5, 19), noisy(15, slope=0.004), -0.05)
    assert events == []
    later, _ = feed(detector, range(19, 40), noisy(16, base=1.06, slope=0.004), -0.05)
    assert kinds(later) == [("LEAK", "RAISED")]


def test_active_leak_is_kept_during_the_pump_check():
    detector = make_detector()
    feed(detector, range(40), noisy(17), -0.05)
    assert "LEAK" in detector.active
    detector.handle_pump_command(ts(40), "ON")
    events, _ = feed(detector, range(40, 54), noisy(18, slope=0.004), 0.0)
    assert events == []


# ----- safety limits and timeout ------------------------------------------


def test_overflow_raises_and_clears():
    detector = make_detector()
    events, _ = feed(detector, range(5), noisy(21, base=1.85))
    assert kinds(events) == [("OVERFLOW", "RAISED")]
    assert detector.health == "SUSPECT"
    cleared, _ = feed(detector, range(5, 20), noisy(19, base=1.7))
    assert kinds(cleared) == [("OVERFLOW", "CLEARED")]


def test_telemetry_timeout_raises_once_and_clears_on_the_next_message():
    detector = make_detector()
    assert detector.check_timeout(ts(0)) == []
    feed(detector, range(3), noisy(20))
    assert detector.check_timeout(ts(12)) == []
    raised = detector.check_timeout(ts(13))
    assert [(e.type, e.state) for e in raised] == [("TELEMETRY_TIMEOUT", "RAISED")]
    assert raised[0].severity == "WARNING"
    assert detector.check_timeout(ts(20)) == []
    events, _ = feed(detector, [21], 1.0)
    assert kinds(events) == [("TELEMETRY_TIMEOUT", "CLEARED")]


def test_alert_event_has_the_contract_fields():
    detector = make_detector()
    events, _ = feed(detector, range(2), 1.85)
    fields = events[0][1].payload_fields()
    assert set(fields) == {"alert_id", "type", "state", "severity", "message", "evidence"}
    assert all(isinstance(v, (int, float)) for v in fields["evidence"].values())


def test_timeout_uses_the_arrival_time_when_given():
    detector = make_detector()
    detector.update(ts(0), 1.0, 0.0, received_ms=5_000_000)
    assert detector.check_timeout(5_000_000 + 9_000) == []
    assert len(detector.check_timeout(5_000_000 + 10_500)) == 1
