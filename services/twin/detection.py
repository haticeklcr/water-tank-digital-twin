"""Fault detection of the digital twin (D-027).

The detector sees only what the twin sees: the received telemetry (measured
level and its ``ts``), the residual of the twin (``measured - predicted``) and
the pump commands. Every fault leaves a different signature:

* STUCK_SENSOR: the level reading stops changing; with 5 mm sensor noise a run
  of identical readings does not happen otherwise.
* PUMP_FAILURE: some time after a pump ON command the measured level does not
  rise as expected.
* LEAK: the mean residual over a window is clearly negative, independent of the
  pump state.
* OVERFLOW / DRY_RUN: the measured level crosses a safety limit.
* TELEMETRY_TIMEOUT: no telemetry for longer than the timeout.

The checks run in this order and a component fault suppresses the checks that
it would also trigger (a stuck reading or a failed pump also makes the residual
negative). An alert is raised as soon as its condition holds and cleared after
the condition has been absent for ``clear_after_s``.

This module has no MQTT code, so it can replay recorded messages offline.
"""

from __future__ import annotations

import statistics
import uuid
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml

LEAK = "LEAK"
STUCK_SENSOR = "STUCK_SENSOR"
PUMP_FAILURE = "PUMP_FAILURE"
OVERFLOW = "OVERFLOW"
DRY_RUN = "DRY_RUN"
TELEMETRY_TIMEOUT = "TELEMETRY_TIMEOUT"
COMPONENT_FAULTS = (STUCK_SENSOR, PUMP_FAILURE, LEAK)
LEVEL_CHECKS = (STUCK_SENSOR, PUMP_FAILURE, LEAK, OVERFLOW, DRY_RUN)

SEVERITY = {
    LEAK: "CRITICAL",
    STUCK_SENSOR: "CRITICAL",
    PUMP_FAILURE: "CRITICAL",
    OVERFLOW: "CRITICAL",
    DRY_RUN: "CRITICAL",
    TELEMETRY_TIMEOUT: "WARNING",
}
MESSAGES = {
    LEAK: "Persistent negative residual detected",
    STUCK_SENSOR: "Level reading does not change",
    PUMP_FAILURE: "Level does not rise while the pump is on",
    OVERFLOW: "Measured level above the overflow limit",
    DRY_RUN: "Measured level below the dry-run limit",
    TELEMETRY_TIMEOUT: "No telemetry received",
}
STUCK_MIN_SAMPLES = 3
EVIDENCE_DECIMALS = 6


@dataclass(frozen=True)
class DetectionParams:
    """Detection settings from the ``twin`` section of the parameter file."""

    residual_window_s: float
    leak_residual_threshold_m: float
    stuck_window_s: float
    stuck_variance_threshold_m2: float
    pump_check_window_s: float
    pump_slope_tolerance_ratio: float
    clear_after_s: float
    telemetry_timeout_s: float
    overflow_level_m: float
    dry_run_level_m: float
    height_m: float
    expected_pump_rise_m_s: float


def load_detection_params(path: Path) -> DetectionParams:
    """Read the detection settings and the limits they depend on."""
    with path.open(encoding="utf-8") as handle:
        config = yaml.safe_load(handle)
    twin = config["twin"]
    flows = config["flows"]
    tank = config["tank"]
    limits = config["safety_limits"]
    rise = (
        float(flows["inflow_nominal_m3s"])
        + float(flows["pump_flow_m3s"])
        - float(flows["outflow_nominal_m3s"])
    ) / float(tank["area_m2"])
    params = DetectionParams(
        residual_window_s=float(twin["residual_window_s"]),
        leak_residual_threshold_m=float(twin["leak_residual_threshold_m"]),
        stuck_window_s=float(twin["stuck_window_s"]),
        stuck_variance_threshold_m2=float(twin["stuck_variance_threshold_m2"]),
        pump_check_window_s=float(twin["pump_check_window_s"]),
        pump_slope_tolerance_ratio=float(twin["pump_slope_tolerance_ratio"]),
        clear_after_s=float(twin["clear_after_s"]),
        telemetry_timeout_s=float(twin["telemetry_timeout_s"]),
        overflow_level_m=float(limits["overflow_level_m"]),
        dry_run_level_m=float(limits["dry_run_level_m"]),
        height_m=float(tank["height_m"]),
        expected_pump_rise_m_s=rise,
    )
    validate(params)
    return params


def validate(params: DetectionParams) -> None:
    """Reject settings that would make a check meaningless."""
    positive = {
        "residual_window_s": params.residual_window_s,
        "leak_residual_threshold_m": params.leak_residual_threshold_m,
        "stuck_window_s": params.stuck_window_s,
        "pump_check_window_s": params.pump_check_window_s,
        "telemetry_timeout_s": params.telemetry_timeout_s,
        "expected_pump_rise_m_s": params.expected_pump_rise_m_s,
    }
    for name, value in positive.items():
        if value <= 0:
            raise ValueError(f"{name} must be positive")
    if params.stuck_variance_threshold_m2 < 0 or params.clear_after_s < 0:
        raise ValueError("stuck_variance_threshold_m2 and clear_after_s must be >= 0")
    if not 0 <= params.pump_slope_tolerance_ratio < 1:
        raise ValueError("pump_slope_tolerance_ratio must be in [0, 1)")
    if not 0 < params.dry_run_level_m < params.overflow_level_m < params.height_m:
        raise ValueError("safety limits must satisfy 0 < dry_run < overflow < height")


@dataclass(frozen=True)
class AlertEvent:
    """One RAISED or CLEARED alert (CONTRACT.md 3.5 without the envelope)."""

    alert_id: str
    type: str
    state: str
    severity: str
    message: str
    evidence: dict

    def payload_fields(self) -> dict:
        return {
            "alert_id": self.alert_id,
            "type": self.type,
            "state": self.state,
            "severity": self.severity,
            "message": self.message,
            "evidence": self.evidence,
        }


@dataclass
class ActiveAlert:
    alert_id: str
    absent_since_ms: int | None = None


@dataclass
class DetectionResult:
    """Alert events of one update and whether the twin should re-initialise."""

    events: list[AlertEvent] = field(default_factory=list)
    reset_twin: bool = False


def least_squares_slope(points: list[tuple[float, float]]) -> float:
    """Slope of y over x; the caller guarantees at least two distinct x."""
    mean_x = statistics.fmean(x for x, _ in points)
    mean_y = statistics.fmean(y for _, y in points)
    numerator = sum((x - mean_x) * (y - mean_y) for x, y in points)
    denominator = sum((x - mean_x) ** 2 for x, _ in points)
    return numerator / denominator


class FaultDetector:
    """Turns telemetry, residuals and pump commands into alert events."""

    def __init__(
        self,
        params: DetectionParams,
        new_id: Callable[[], str] = lambda: str(uuid.uuid4()),
    ) -> None:
        self.params = params
        self.new_id = new_id
        self.levels: deque[tuple[int, float]] = deque()
        self.residuals: deque[tuple[int, float]] = deque()
        self.pump_on_since_ms: int | None = None
        self.last_telemetry_ms: int | None = None
        self.active: dict[str, ActiveAlert] = {}
        self.evidence: dict[str, dict] = {}

    # ----- inputs -----------------------------------------------------------

    def handle_pump_command(self, ts_ms: int, command: str) -> None:
        """Remember when the pump was last switched on."""
        if command == "ON":
            if self.pump_on_since_ms is None:
                self.pump_on_since_ms = ts_ms
        else:
            self.pump_on_since_ms = None

    def update(
        self, ts_ms: int, level_m: float, residual_m: float, received_ms: int | None = None
    ) -> DetectionResult:
        """Process one telemetry message and return the alert changes.

        ``ts_ms`` is the measurement time; ``received_ms`` is the arrival time on the
        clock of ``check_timeout`` (defaults to ``ts_ms``).
        """
        self.last_telemetry_ms = ts_ms if received_ms is None else received_ms
        self._remember(ts_ms, level_m, residual_m)
        conditions = self._level_conditions(ts_ms)
        result = DetectionResult()
        for alert_type in LEVEL_CHECKS:
            event = self._track(alert_type, conditions[alert_type], ts_ms)
            if event is None:
                continue
            result.events.append(event)
            if event.state == "CLEARED" and alert_type in (STUCK_SENSOR, PUMP_FAILURE):
                result.reset_twin = True
        if TELEMETRY_TIMEOUT in self.active:
            result.events.append(self._clear(TELEMETRY_TIMEOUT))
        if result.reset_twin:
            self.residuals.clear()
        return result

    def check_timeout(self, now_ms: int) -> list[AlertEvent]:
        """Raise TELEMETRY_TIMEOUT when telemetry has stopped."""
        if self.last_telemetry_ms is None or TELEMETRY_TIMEOUT in self.active:
            return []
        silence_s = (now_ms - self.last_telemetry_ms) / 1000.0
        if silence_s <= self.params.telemetry_timeout_s:
            return []
        self.evidence[TELEMETRY_TIMEOUT] = {"silence_s": round(silence_s, 1)}
        return [self._raise(TELEMETRY_TIMEOUT)]

    @property
    def health(self) -> str:
        """FAULT with an active component fault, SUSPECT with any other alert."""
        if any(alert_type in self.active for alert_type in COMPONENT_FAULTS):
            return "FAULT"
        return "SUSPECT" if self.active else "OK"

    # ----- conditions -------------------------------------------------------

    def _remember(self, ts_ms: int, level_m: float, residual_m: float) -> None:
        self.levels.append((ts_ms, level_m))
        self.residuals.append((ts_ms, residual_m))
        keep_ms = 1000 * max(
            self.params.stuck_window_s,
            self.params.pump_check_window_s,
            self.params.residual_window_s,
        )
        while self.levels and self.levels[0][0] < ts_ms - keep_ms:
            self.levels.popleft()
        residual_keep_ms = 1000 * self.params.residual_window_s
        while self.residuals and self.residuals[0][0] < ts_ms - residual_keep_ms:
            self.residuals.popleft()

    def _level_conditions(self, ts_ms: int) -> dict[str, bool]:
        level = self.levels[-1][1]
        self.evidence[OVERFLOW] = {"level_m": level, "limit_m": self.params.overflow_level_m}
        self.evidence[DRY_RUN] = {"level_m": level, "limit_m": self.params.dry_run_level_m}
        stuck = self._stuck(ts_ms)
        pump_failure = not stuck and self._pump_failure(ts_ms)
        return {
            STUCK_SENSOR: stuck,
            PUMP_FAILURE: pump_failure,
            LEAK: not self._component_fault(stuck, pump_failure) and self._leak(ts_ms),
            OVERFLOW: level >= self.params.overflow_level_m,
            DRY_RUN: level <= self.params.dry_run_level_m,
        }

    def _component_fault(self, stuck: bool, pump_failure: bool) -> bool:
        """A stuck reading or a failed pump, current or not yet cleared."""
        return (
            stuck
            or pump_failure
            or STUCK_SENSOR in self.active
            or PUMP_FAILURE in self.active
        )

    def _window(self, ts_ms: int, window_s: float) -> list[tuple[int, float]]:
        start_ms = ts_ms - 1000 * window_s
        return [(t, v) for t, v in self.levels if t >= start_ms]

    def _stuck(self, ts_ms: int) -> bool:
        values = [v for _, v in self._window(ts_ms, self.params.stuck_window_s)]
        if len(values) < STUCK_MIN_SAMPLES:
            return False
        # A reading at the end of the sensor range is clipped, not stuck.
        if min(values) <= 0.0 or max(values) >= self.params.height_m:
            return False
        variance = statistics.pvariance(values)
        self.evidence[STUCK_SENSOR] = {
            "variance_m2": variance,
            "samples": len(values),
            "level_m": values[-1],
        }
        return variance <= self.params.stuck_variance_threshold_m2

    def _pump_check_due(self, ts_ms: int) -> bool:
        if self.pump_on_since_ms is None:
            return False
        return ts_ms - self.pump_on_since_ms >= 1000 * self.params.pump_check_window_s

    def _pump_failure(self, ts_ms: int) -> bool:
        if not self._pump_check_due(ts_ms):
            return False
        points = [
            ((t - ts_ms) / 1000.0, v)
            for t, v in self._window(ts_ms, self.params.pump_check_window_s)
            if t >= self.pump_on_since_ms
        ]
        if len(points) < max(2, self.params.pump_check_window_s / 2):
            return False
        slope = least_squares_slope(points)
        limit = self.params.pump_slope_tolerance_ratio * self.params.expected_pump_rise_m_s
        self.evidence[PUMP_FAILURE] = {
            "slope_m_s": slope,
            "expected_m_s": self.params.expected_pump_rise_m_s,
            "window_s": self.params.pump_check_window_s,
        }
        return slope < limit

    def _leak(self, ts_ms: int) -> bool:
        # Right after a pump ON command a failed pump also looks like a leak;
        # wait for the pump check, but keep an active leak alert meanwhile.
        pump_pending = self.pump_on_since_ms is not None and not self._pump_check_due(
            ts_ms
        )
        if pump_pending:
            return LEAK in self.active
        if len(self.residuals) < self.params.residual_window_s / 2:
            return False
        mean_residual = statistics.fmean(r for _, r in self.residuals)
        self.evidence[LEAK] = {
            "mean_residual_m": mean_residual,
            "window_s": self.params.residual_window_s,
        }
        return mean_residual < -self.params.leak_residual_threshold_m

    # ----- alert state ------------------------------------------------------

    def _track(self, alert_type: str, condition: bool, ts_ms: int) -> AlertEvent | None:
        alert = self.active.get(alert_type)
        if condition:
            if alert is None:
                return self._raise(alert_type)
            alert.absent_since_ms = None
            return None
        if alert is None:
            return None
        if alert.absent_since_ms is None:
            alert.absent_since_ms = ts_ms
        if ts_ms - alert.absent_since_ms >= 1000 * self.params.clear_after_s:
            return self._clear(alert_type)
        return None

    def _event(self, alert_type: str, alert_id: str, state: str) -> AlertEvent:
        evidence = {
            key: round(value, EVIDENCE_DECIMALS) if isinstance(value, float) else value
            for key, value in self.evidence.get(alert_type, {}).items()
        }
        return AlertEvent(
            alert_id=alert_id,
            type=alert_type,
            state=state,
            severity=SEVERITY[alert_type],
            message=MESSAGES[alert_type],
            evidence=evidence,
        )

    def _raise(self, alert_type: str) -> AlertEvent:
        alert_id = self.new_id()
        self.active[alert_type] = ActiveAlert(alert_id)
        return self._event(alert_type, alert_id, "RAISED")

    def _clear(self, alert_type: str) -> AlertEvent:
        alert = self.active.pop(alert_type)
        return self._event(alert_type, alert.alert_id, "CLEARED")
