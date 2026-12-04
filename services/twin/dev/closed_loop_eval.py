"""Offline closed-loop evaluation of the twin and its fault detection.

Development tool (D-016: use seeds outside the scenario sets). It runs Role A's
tank, sensor and fault models, the control service, the twin and the fault
detector (D-027) in one process, without MQTT, and reports the state error
|h_true - level_est|, the residual statistics and the alerts.

Network delay is applied to the telemetry only, as in the relay (D-008, D-022):
a message of step k reaches the twin and the control service at
t_k + delay +/- jitter, or not at all. A pump command takes effect at the next
simulator step, as in the simulator service.

Examples (from the repository root):
    .venv\\Scripts\\python.exe services\\twin\\dev\\closed_loop_eval.py
    .venv\\Scripts\\python.exe services\\twin\\dev\\closed_loop_eval.py --loss 0.1
    .venv\\Scripts\\python.exe services\\twin\\dev\\closed_loop_eval.py --leak 300 600
    .venv\\Scripts\\python.exe services\\twin\\dev\\closed_loop_eval.py --fixed-gain 1
    .venv\\Scripts\\python.exe services\\twin\\dev\\closed_loop_eval.py --scenario N1-S3 --seeds 1-20
"""

from __future__ import annotations

import argparse
import random
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_FOLDERS = (
    "services/simulator",
    "services/fault_injection",
    "services/control",
    "services/twin",
    "services/common",
)
CONFIG = REPO_ROOT / "config" / "tank_params.yaml"
SCENARIOS = REPO_ROOT / "experiments" / "scenarios"
START_MS = 1_000_000
WARMUP_STEPS = 5
LIMIT_ALERTS = ("OVERFLOW", "DRY_RUN")
RESERVED_SEEDS = range(100, 300)


@dataclass(frozen=True)
class FaultWindow:
    """One fault of the run: type, start and stop step, simulator parameters."""

    type: str
    start_s: int
    stop_s: int
    params: dict = field(default_factory=dict)


@dataclass(frozen=True)
class RunSettings:
    """Everything that defines one closed-loop run except the seed."""

    duration_s: int = 1800
    loss: float = 0.0
    delay_ms: int = 0
    jitter_ms: int = 0
    faults: tuple[FaultWindow, ...] = ()
    fixed_gain: float | None = None
    raw_switch_time: bool = False


@dataclass
class LoopStats:
    """Errors, residuals and alerts collected during one closed loop."""

    errors: list[float] = field(default_factory=list)
    residuals: list[float] = field(default_factory=list)
    fault_residuals: list[float] = field(default_factory=list)
    fault_errors: list[float] = field(default_factory=list)
    violations: int = 0
    alerts: list[tuple[float, str, str]] = field(default_factory=list)
    first_on_in_fault_s: dict[str, float] = field(default_factory=dict)
    final_gain: float = 1.0

    def record_twin(
        self, step: int, true_level: float, twin_state: dict, fault_active: bool
    ) -> None:
        if step < WARMUP_STEPS:
            return
        error = abs(true_level - twin_state["level_est_m"])
        self.errors.append(error)
        if fault_active:
            self.fault_errors.append(error)
            self.fault_residuals.append(twin_state["residual_m"])
        else:
            self.residuals.append(twin_state["residual_m"])

    def record_command(self, command: dict, window: FaultWindow | None) -> None:
        """Remember the first pump ON inside a fault window (D-021, pump failure)."""
        if window is not None and command["command"] == "ON":
            on_s = (command["ts"] - START_MS) / 1000.0
            self.first_on_in_fault_s.setdefault(window.type, on_s)

    def record_alerts(self, time_s: float, alerts: list[dict]) -> None:
        for alert in alerts:
            self.alerts.append((time_s, alert["type"], alert["state"]))

    def summary(self, final_gain: float) -> dict:
        result = {
            "mae_mm": statistics.mean(self.errors) * 1000,
            "max_mm": max(self.errors) * 1000,
            "residual_sd_mm": statistics.pstdev(self.residuals) * 1000,
            "violation_steps": self.violations,
            "final_gain": final_gain,
        }
        if self.fault_residuals:
            result["fault_residual_mean_mm"] = statistics.mean(self.fault_residuals) * 1000
            result["fault_mae_mm"] = statistics.mean(self.fault_errors) * 1000
            result["fault_max_mm"] = max(self.fault_errors) * 1000
        return result


def import_services():
    """Import the services from their folders (they are not installed packages)."""
    for folder in SERVICE_FOLDERS:
        sys.path.insert(0, str(REPO_ROOT / folder))
    import control_service
    import detection
    import twin_service
    from fault_injection import scenario
    from simulator import config, faults, messages, model, sensor

    return (
        control_service,
        twin_service,
        detection,
        (config, model, sensor, faults, messages),
        scenario,
    )


def use_fixed_gain(twin, gain: float, height_m: float) -> None:
    """Replace the Kalman correction of ``twin`` with a constant gain."""

    def correct_with_fixed_gain(level_pred, level_measured, dt_s):
        estimate = level_pred + gain * (level_measured - level_pred)
        twin.level_est = min(max(estimate, 0.0), height_m)
        twin.last_gain = gain

    twin.correct = correct_with_fixed_gain


def pass_command_to_twin(twin, tw, command: dict, raw_switch_time: bool) -> None:
    """Give the command to the twin; with raw_switch_time skip the step alignment (D-025)."""
    pump_command = tw.PumpCommand(ts=command["ts"], command=command["command"])
    if raw_switch_time:
        twin.pump_events.append(pump_command)
        twin.pump_events.sort(key=lambda event: event.ts)
        twin.detector.handle_pump_command(pump_command.ts, pump_command.command)
    else:
        twin.handle_pump_command(pump_command)


def settings_from_scenario(scenario_id: str, scenario_module) -> RunSettings:
    """Duration, network and fault windows of a scenario file (D-016, D-023)."""
    scenarios = [
        scenario_module.load_scenario(path)
        for path in scenario_module.scenario_files(SCENARIOS).values()
    ]
    by_id = {scenario.scenario_id: scenario for scenario in scenarios}
    if scenario_id not in by_id:
        raise SystemExit(f"unknown scenario {scenario_id}; choose from {sorted(by_id)}")
    scenario = by_id[scenario_id]
    starts = {e.fault_id: e for e in scenario.events if e.action == "START"}
    windows = tuple(
        FaultWindow(e.type, int(starts[e.fault_id].at_s), int(e.at_s), starts[e.fault_id].params)
        for e in scenario.events
        if e.action == "STOP"
    )
    return RunSettings(
        duration_s=int(scenario.duration_s),
        loss=scenario.network.loss_pct / 100.0,
        delay_ms=scenario.network.delay_ms,
        jitter_ms=scenario.network.jitter_ms,
        faults=windows,
    )


def apply_fault_schedule(manager, messages, windows, step: int) -> None:
    """Start and stop faults at their scheduled step, like the fault injection service."""
    for window in windows:
        fault_id = f"dev-{window.type.lower()}"
        if step == window.start_s:
            manager.apply(
                messages.FaultCommand(fault_id, window.type, "START", dict(window.params))
            )
        elif step == window.stop_s:
            manager.apply(messages.FaultCommand(fault_id, window.type, "STOP", {}))


def active_window(windows, step: int) -> FaultWindow | None:
    return next((w for w in windows if w.start_s <= step < w.stop_s), None)


def arrival_offset_ms(delay_rng, settings: RunSettings) -> int:
    """Delay of one forwarded message (D-022: uniform jitter, limited at 0)."""
    if settings.delay_ms == 0 and settings.jitter_ms == 0:
        return 0
    jitter = delay_rng.uniform(-settings.jitter_ms, settings.jitter_ms)
    return max(0, round(settings.delay_ms + jitter))


def run(seed: int, settings: RunSettings) -> LoopStats:
    """Run one closed loop and return its statistics and alerts."""
    cs, tw, dt, sim, _ = import_services()
    sim_config_module, sim_model, sim_sensor, sim_faults, sim_messages = sim
    sim_config = sim_config_module.load_config(CONFIG)
    params = tw.load_tank_params(CONFIG)
    model = sim_model.TankModel(sim_config, random.Random(seed))
    sensor = sim_sensor.SensorModel(sim_config, random.Random(seed + 1))
    manager = sim_faults.FaultManager(sim_config, model, sensor)
    loss_rng = random.Random(seed + 7)
    delay_rng = random.Random(seed + 11)
    control = cs.ControlService(cs.load_thresholds(CONFIG))
    twin = tw.TwinService(params, dt.FaultDetector(dt.load_detection_params(CONFIG)))
    if settings.fixed_gain is not None:
        use_fixed_gain(twin, settings.fixed_gain, params.height_m)
    limits = sim_config.safety
    stats = LoopStats()
    for step in range(settings.duration_s):
        apply_fault_schedule(manager, sim_messages, settings.faults, step)
        state = model.step()
        reading = sensor.read(state)
        ts = START_MS + 1000 * step
        if not limits.dry_run_level_m < state.level_m < limits.overflow_level_m:
            stats.violations += 1
        twin.check_timeout(ts)
        stats.record_alerts(step, twin.take_alerts())
        if loss_rng.random() < settings.loss:
            continue
        now_ms = ts + arrival_offset_ms(delay_rng, settings)
        telemetry = tw.Telemetry(
            seq=step,
            ts=ts,
            tank_id=params.tank_id,
            level_m=round(reading.level_m, 4),
            outflow_m3s=round(reading.outflow_m3s, 6),
            pump_state=reading.pump_state,
        )
        window = active_window(settings.faults, step)
        twin_state = twin.handle_telemetry(telemetry, now_ms)
        stats.record_twin(step, state.level_m, twin_state, window is not None)
        stats.record_alerts(step + (now_ms - ts) / 1000.0, twin.take_alerts())
        command = control.handle_telemetry(
            cs.Telemetry(seq=step, level_m=telemetry.level_m, pump_state=reading.pump_state, ts=ts),
            now_ms / 1000.0,
        )
        if command is not None:
            model.set_pump(command["command"])
            pass_command_to_twin(twin, tw, command, settings.raw_switch_time)
            stats.record_command(command, window)
    stats.final_gain = twin.last_gain
    return stats


def first_raise(stats: LoopStats, window: FaultWindow) -> tuple[float, int] | None:
    """Time and index of the first alert of the window's type raised during the window."""
    late_end = window.stop_s + 30
    for index, (time_s, kind, state) in enumerate(stats.alerts):
        if kind == window.type and state == "RAISED" and window.start_s <= time_s < late_end:
            return time_s, index
    return None


def first_clear_after(stats: LoopStats, kind: str, after_s: float) -> float | None:
    for time_s, alert_kind, state in stats.alerts:
        if alert_kind == kind and state == "CLEARED" and time_s > after_s:
            return time_s
    return None


def detection_reference_s(stats: LoopStats, window: FaultWindow) -> float:
    """Fault start; for a pump failure the first ON command in the window (D-021)."""
    if window.type == "PUMP_FAILURE":
        return stats.first_on_in_fault_s.get(window.type, window.start_s)
    return window.start_s


def detection_report(stats: LoopStats, settings: RunSettings) -> dict:
    """Detection time per injected fault, clear time, and alerts that do not belong to a fault."""
    report = {"detection_s": {}, "cleared_after_stop_s": {}, "unexpected": [], "limit_alerts": []}
    matched = set()
    for window in settings.faults:
        found = first_raise(stats, window)
        if found is None:
            continue
        time_s, index = found
        matched.add(index)
        report["detection_s"][window.type] = round(time_s - detection_reference_s(stats, window), 1)
        cleared = first_clear_after(stats, window.type, time_s)
        if cleared is not None:
            report["cleared_after_stop_s"][window.type] = round(cleared - window.stop_s, 1)
    for index, (time_s, kind, state) in enumerate(stats.alerts):
        if state == "RAISED" and index not in matched:
            key = "limit_alerts" if kind in LIMIT_ALERTS else "unexpected"
            report[key].append((round(time_s, 1), kind))
    return report


def parse_seeds(text: str) -> list[int]:
    if "-" in text:
        first, last = text.split("-", 1)
        return list(range(int(first), int(last) + 1))
    return [int(part) for part in text.split(",")]


def settings_from_args(args, scenario_module) -> RunSettings:
    if args.scenario:
        base = settings_from_scenario(args.scenario, scenario_module)
    else:
        faults = []
        for kind, window in (
            ("LEAK", args.leak),
            ("STUCK_SENSOR", args.stuck),
            ("PUMP_FAILURE", args.pump_failure),
        ):
            if window:
                faults.append(FaultWindow(kind, window[0], window[1]))
        base = RunSettings(
            duration_s=args.duration,
            loss=args.loss,
            delay_ms=args.delay_ms,
            jitter_ms=args.jitter_ms,
            faults=tuple(faults),
        )
    return RunSettings(
        duration_s=base.duration_s,
        loss=base.loss,
        delay_ms=base.delay_ms,
        jitter_ms=base.jitter_ms,
        faults=base.faults,
        fixed_gain=args.fixed_gain,
        raw_switch_time=args.raw_switch_time,
    )


def print_single(seed: int, settings: RunSettings, stats: LoopStats) -> None:
    print(
        f"seed={seed} duration={settings.duration_s}s loss={settings.loss:.0%} "
        f"delay={settings.delay_ms}+-{settings.jitter_ms}ms "
        f"faults={[(w.type, w.start_s, w.stop_s) for w in settings.faults]} "
        f"fixed_gain={settings.fixed_gain} raw_switch_time={settings.raw_switch_time}"
    )
    for key, value in stats.summary(stats.final_gain).items():
        print(f"  {key:<24}{value:.4f}" if isinstance(value, float) else f"  {key:<24}{value}")
    for key, value in detection_report(stats, settings).items():
        print(f"  {key:<24}{value}")


def print_batch(seeds: list[int], settings: RunSettings) -> None:
    times: dict[str, list[float]] = {w.type: [] for w in settings.faults}
    missed = unexpected = limit = 0
    for seed in seeds:
        report = detection_report(run(seed, settings), settings)
        for kind, values in times.items():
            if kind in report["detection_s"]:
                values.append(report["detection_s"][kind])
            else:
                missed += 1
        unexpected += len(report["unexpected"])
        limit += len(report["limit_alerts"])
        print(f"  seed {seed:>3}: {report}")
    print(f"runs={len(seeds)} missed={missed} unexpected_alerts={unexpected} limit_alerts={limit}")
    for kind, values in times.items():
        if values:
            print(
                f"  {kind:<14} detection mean {statistics.mean(values):.1f} s  max {max(values):.1f} s"
            )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--seeds", help="batch over development seeds, e.g. 1-20 or 1,2,5")
    parser.add_argument(
        "--scenario", help="scenario_id of a file in experiments/scenarios, e.g. S1 or N2-S3"
    )
    parser.add_argument("--duration", type=int, default=1800, help="seconds (default 1800)")
    parser.add_argument("--loss", type=float, default=0.0, help="telemetry loss share 0-1")
    parser.add_argument("--delay-ms", type=int, default=0)
    parser.add_argument("--jitter-ms", type=int, default=0)
    parser.add_argument("--leak", type=int, nargs=2, metavar=("START_S", "STOP_S"))
    parser.add_argument("--stuck", type=int, nargs=2, metavar=("START_S", "STOP_S"))
    parser.add_argument("--pump-failure", type=int, nargs=2, metavar=("START_S", "STOP_S"))
    parser.add_argument(
        "--fixed-gain", type=float, help="use a constant gain instead of the Kalman gain"
    )
    parser.add_argument(
        "--raw-switch-time",
        action="store_true",
        help="use the command ts as the switch time, without aligning it to the tank step",
    )
    args = parser.parse_args()
    *_, scenario_module = import_services()
    settings = settings_from_args(args, scenario_module)
    seeds = parse_seeds(args.seeds) if args.seeds else [args.seed]
    if any(seed in RESERVED_SEEDS for seed in seeds):
        parser.error("seeds 100-299 are calibration or evaluation seeds (D-016); use others")
    if args.seeds:
        print_batch(seeds, settings)
    else:
        print_single(seeds[0], settings, run(seeds[0], settings))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
