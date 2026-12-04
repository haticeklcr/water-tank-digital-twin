"""Offline closed-loop evaluation of the twin against the simulator's ground truth.

Development tool (D-016: use seeds outside scenario set v1). It runs Role A's tank
and sensor models, the control service and the twin in one process, without MQTT,
and reports the state error |h_true - level_est| and the residual statistics.

Examples (from the repository root):
    .venv\\Scripts\\python.exe services\\twin\\dev\\closed_loop_eval.py
    .venv\\Scripts\\python.exe services\\twin\\dev\\closed_loop_eval.py --loss 0.1
    .venv\\Scripts\\python.exe services\\twin\\dev\\closed_loop_eval.py --leak 300 600
    .venv\\Scripts\\python.exe services\\twin\\dev\\closed_loop_eval.py --fixed-gain 1
"""

from __future__ import annotations

import argparse
import random
import statistics
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_FOLDERS = ("services/simulator", "services/control", "services/twin", "services/common")
CONFIG = REPO_ROOT / "config" / "tank_params.yaml"
START_MS = 1_000_000
WARMUP_STEPS = 5


@dataclass
class LoopStats:
    """Errors and residuals collected during one closed loop."""

    errors: list[float] = field(default_factory=list)
    residuals: list[float] = field(default_factory=list)
    leak_residuals: list[float] = field(default_factory=list)
    violations: int = 0

    def record_twin(
        self, step: int, true_level: float, twin_state: dict, leak: tuple[int, int] | None
    ) -> None:
        if step < WARMUP_STEPS:
            return
        self.errors.append(abs(true_level - twin_state["level_est_m"]))
        fault_active = leak is not None and leak[0] <= step < leak[1]
        target = self.leak_residuals if fault_active else self.residuals
        target.append(twin_state["residual_m"])

    def summary(self, final_gain: float) -> dict:
        result = {
            "mae_mm": statistics.mean(self.errors) * 1000,
            "max_mm": max(self.errors) * 1000,
            "residual_sd_mm": statistics.pstdev(self.residuals) * 1000,
            "violation_steps": self.violations,
            "final_gain": final_gain,
        }
        if self.leak_residuals:
            result["leak_residual_mean_mm"] = statistics.mean(self.leak_residuals) * 1000
        return result


def import_services():
    """Import the services from their folders (they are not installed packages)."""
    for folder in SERVICE_FOLDERS:
        sys.path.insert(0, str(REPO_ROOT / folder))
    import control_service
    import twin_service
    from simulator import config, model, sensor

    return control_service, twin_service, config, model, sensor


def use_fixed_gain(twin, gain: float, height_m: float) -> None:
    """Replace the Kalman correction of ``twin`` with a constant gain."""

    def correct_with_fixed_gain(level_pred, level_measured, dt_s):
        estimate = level_pred + gain * (level_measured - level_pred)
        twin.level_est = min(max(estimate, 0.0), height_m)
        twin.last_gain = gain

    twin.correct = correct_with_fixed_gain


def apply_leak_schedule(model, faults, leak: tuple[int, int] | None, step: int) -> None:
    if leak is None:
        return
    if step == leak[0]:
        model.start_leak(faults.leak.max_rate_m3s, faults.leak.ramp_s)
    elif step == leak[1]:
        model.stop_leak()


def pump_command_for_twin(tw, command: dict, ignore_switch_time: bool):
    """Pass the command to the twin; ts 0 applies it to the whole next interval."""
    command_ts = 0 if ignore_switch_time else command["ts"]
    return tw.PumpCommand(ts=command_ts, command=command["command"])


def run(
    seed: int,
    duration_s: int,
    loss: float,
    leak: tuple[int, int] | None,
    fixed_gain: float | None = None,
    ignore_switch_time: bool = False,
) -> dict:
    """Run one closed loop and return error and residual statistics in mm."""
    cs, tw, sim_config_module, sim_model, sim_sensor = import_services()
    sim_config = sim_config_module.load_config(CONFIG)
    params = tw.load_tank_params(CONFIG)
    model = sim_model.TankModel(sim_config, random.Random(seed))
    sensor = sim_sensor.SensorModel(sim_config, random.Random(seed + 1))
    loss_rng = random.Random(seed + 7)
    control = cs.ControlService(cs.load_thresholds(CONFIG))
    twin = tw.TwinService(params)
    if fixed_gain is not None:
        use_fixed_gain(twin, fixed_gain, params.height_m)
    limits = sim_config.safety
    stats = LoopStats()
    for step in range(duration_s):
        apply_leak_schedule(model, sim_config.faults, leak, step)
        state = model.step()
        reading = sensor.read(state)
        ts = START_MS + 1000 * step
        telemetry = tw.Telemetry(
            seq=step,
            ts=ts,
            tank_id=params.tank_id,
            level_m=round(reading.level_m, 4),
            outflow_m3s=round(reading.outflow_m3s, 6),
            pump_state=reading.pump_state,
        )
        if loss_rng.random() >= loss:
            twin_state = twin.handle_telemetry(telemetry, ts)
            stats.record_twin(step, state.level_m, twin_state, leak)
        if not limits.dry_run_level_m < state.level_m < limits.overflow_level_m:
            stats.violations += 1
        command = control.handle_telemetry(
            cs.Telemetry(
                seq=step, level_m=telemetry.level_m, pump_state=reading.pump_state, ts=ts
            ),
            ts / 1000.0,
        )
        if command is not None:
            model.set_pump(command["command"])
            twin.handle_pump_command(pump_command_for_twin(tw, command, ignore_switch_time))
    return stats.summary(twin.last_gain)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--duration", type=int, default=1800, help="seconds (default 1800)")
    parser.add_argument("--loss", type=float, default=0.0, help="telemetry loss share 0-1")
    parser.add_argument("--leak", type=int, nargs=2, metavar=("START_S", "STOP_S"))
    parser.add_argument(
        "--fixed-gain", type=float, help="use a constant gain instead of the Kalman gain"
    )
    parser.add_argument(
        "--ignore-switch-time",
        action="store_true",
        help="apply each pump command to the whole next interval (no split)",
    )
    args = parser.parse_args()
    result = run(
        args.seed,
        args.duration,
        args.loss,
        tuple(args.leak) if args.leak else None,
        args.fixed_gain,
        args.ignore_switch_time,
    )
    print(
        f"seed={args.seed} duration={args.duration}s loss={args.loss:.0%} leak={args.leak} "
        f"fixed_gain={args.fixed_gain} ignore_switch_time={args.ignore_switch_time}"
    )
    for key, value in result.items():
        print(f"  {key:<24}{value:.4f}" if isinstance(value, float) else f"  {key:<24}{value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
