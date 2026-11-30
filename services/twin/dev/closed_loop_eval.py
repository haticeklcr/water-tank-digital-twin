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
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[3]
SERVICE_FOLDERS = ("services/simulator", "services/control", "services/twin", "services/common")
CONFIG = REPO_ROOT / "config" / "tank_params.yaml"
START_MS = 1_000_000
WARMUP_STEPS = 5


def run(
    seed: int,
    duration_s: int,
    loss: float,
    leak: tuple[int, int] | None,
    fixed_gain: float | None = None,
    ignore_switch_time: bool = False,
) -> dict:
    """Run one closed loop and return error and residual statistics in mm."""
    for folder in SERVICE_FOLDERS:
        sys.path.insert(0, str(REPO_ROOT / folder))
    import control_service as cs
    import twin_service as tw
    from simulator.config import load_config
    from simulator.model import TankModel
    from simulator.sensor import SensorModel

    sim_config = load_config(CONFIG)
    params = tw.load_tank_params(CONFIG)
    model = TankModel(sim_config, random.Random(seed))
    sensor = SensorModel(sim_config, random.Random(seed + 1))
    loss_rng = random.Random(seed + 7)
    control = cs.ControlService(cs.load_thresholds(CONFIG))
    twin = tw.TwinService(params)
    if fixed_gain is not None:
        def correct_with_fixed_gain(level_pred, level_measured, dt_s):
            estimate = level_pred + fixed_gain * (level_measured - level_pred)
            twin.level_est = min(max(estimate, 0.0), params.height_m)
            twin.last_gain = fixed_gain

        twin.correct = correct_with_fixed_gain
    limits = sim_config.safety
    errors, residuals, leak_residuals = [], [], []
    violations = 0
    for step in range(duration_s):
        if leak and step == leak[0]:
            model.start_leak(sim_config.faults.leak.max_rate_m3s, sim_config.faults.leak.ramp_s)
        if leak and step == leak[1]:
            model.stop_leak()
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
            if step >= WARMUP_STEPS:
                errors.append(abs(state.level_m - twin_state["level_est_m"]))
                fault_active = leak and leak[0] <= step < leak[1]
                (leak_residuals if fault_active else residuals).append(twin_state["residual_m"])
        if state.level_m >= limits.overflow_level_m or state.level_m <= limits.dry_run_level_m:
            violations += 1
        command = control.handle_telemetry(
            cs.Telemetry(
                seq=step, level_m=telemetry.level_m, pump_state=reading.pump_state, ts=ts
            ),
            ts / 1000.0,
        )
        if command is not None:
            model.set_pump(command["command"])
            command_ts = 0 if ignore_switch_time else command["ts"]
            twin.handle_pump_command(tw.PumpCommand(ts=command_ts, command=command["command"]))
    result = {
        "mae_mm": statistics.mean(errors) * 1000,
        "max_mm": max(errors) * 1000,
        "residual_sd_mm": statistics.pstdev(residuals) * 1000,
        "violation_steps": violations,
        "final_gain": twin.last_gain,
    }
    if leak_residuals:
        result["leak_residual_mean_mm"] = statistics.mean(leak_residuals) * 1000
    return result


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
