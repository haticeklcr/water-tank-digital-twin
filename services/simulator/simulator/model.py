"""Physical model of a single water tank (no I/O)."""

from __future__ import annotations

import random
from dataclasses import dataclass

from simulator.config import SimulatorConfig

PUMP_STATES = ("ON", "OFF")


@dataclass(frozen=True)
class TankState:
    level_m: float
    pump_state: str
    inflow_m3s: float
    pump_flow_m3s: float
    outflow_m3s: float
    leak_flow_m3s: float
    overflow: bool
    dry_run: bool


class TankModel:
    """Mass balance dh/dt = (Q_in + Q_pump - Q_out - Q_leak) / A, integrated with explicit Euler."""

    def __init__(self, config: SimulatorConfig, rng: random.Random | None = None) -> None:
        self._config = config
        self._rng = rng if rng is not None else random.Random(config.simulation.random_seed)
        self._level_m = config.tank.initial_level_m
        self._pump_state = config.simulation.initial_pump_state
        self._pump_delivered_ratio = 1.0
        self._leak_max_rate_m3s = 0.0
        self._leak_ramp_s = 0.0
        self._leak_elapsed_s = 0.0
        self._leak_active = False
        self._state = self._snapshot(
            inflow=config.flows.inflow_nominal_m3s,
            pump_flow=self._current_pump_flow(),
            outflow=config.flows.outflow_nominal_m3s,
            leak=0.0,
        )

    @property
    def state(self) -> TankState:
        return self._state

    @property
    def pump_state(self) -> str:
        return self._pump_state

    def set_pump(self, command: str) -> None:
        command = command.upper()
        if command not in PUMP_STATES:
            raise ValueError(f"Pump command must be one of {PUMP_STATES}, got '{command}'")
        self._pump_state = command

    def set_pump_delivered_ratio(self, ratio: float) -> None:
        if not 0.0 <= ratio <= 1.0:
            raise ValueError(f"Delivered flow ratio must be within [0, 1], got {ratio}")
        self._pump_delivered_ratio = ratio

    def start_leak(self, max_rate_m3s: float, ramp_s: float) -> None:
        if max_rate_m3s < 0 or ramp_s < 0:
            raise ValueError("Leak rate and ramp time must be >= 0")
        self._leak_max_rate_m3s = max_rate_m3s
        self._leak_ramp_s = ramp_s
        self._leak_elapsed_s = 0.0
        self._leak_active = True

    def stop_leak(self) -> None:
        self._leak_active = False
        self._leak_max_rate_m3s = 0.0
        self._leak_elapsed_s = 0.0

    def step(self, dt_s: float | None = None) -> TankState:
        dt = self._config.simulation.step_s if dt_s is None else dt_s
        if dt <= 0:
            raise ValueError(f"Time step must be > 0, got {dt}")

        flows = self._config.flows
        area = self._config.tank.area_m2
        height = self._config.tank.height_m

        inflow = flows.inflow_nominal_m3s
        pump_flow = self._current_pump_flow()
        outflow = max(0.0, self._rng.gauss(flows.outflow_nominal_m3s, flows.outflow_variation_std_m3s))
        leak = self._current_leak_flow(dt)

        available_m3 = self._level_m * area + (inflow + pump_flow) * dt
        demand_m3 = (outflow + leak) * dt
        if demand_m3 > available_m3 and demand_m3 > 0:
            scale = available_m3 / demand_m3
            outflow *= scale
            leak *= scale

        level = self._level_m + (inflow + pump_flow - outflow - leak) * dt / area
        self._level_m = min(max(level, 0.0), height)

        self._state = self._snapshot(inflow=inflow, pump_flow=pump_flow, outflow=outflow, leak=leak)
        return self._state

    def _current_pump_flow(self) -> float:
        if self._pump_state != "ON":
            return 0.0
        return self._config.flows.pump_flow_m3s * self._pump_delivered_ratio

    def _current_leak_flow(self, dt: float) -> float:
        if not self._leak_active:
            return 0.0
        self._leak_elapsed_s += dt
        if self._leak_ramp_s == 0:
            return self._leak_max_rate_m3s
        fraction = min(self._leak_elapsed_s / self._leak_ramp_s, 1.0)
        return self._leak_max_rate_m3s * fraction

    def _snapshot(self, inflow: float, pump_flow: float, outflow: float, leak: float) -> TankState:
        limits = self._config.safety
        return TankState(
            level_m=self._level_m,
            pump_state=self._pump_state,
            inflow_m3s=inflow,
            pump_flow_m3s=pump_flow,
            outflow_m3s=outflow,
            leak_flow_m3s=leak,
            overflow=self._level_m >= limits.overflow_level_m,
            dry_run=self._level_m <= limits.dry_run_level_m,
        )
