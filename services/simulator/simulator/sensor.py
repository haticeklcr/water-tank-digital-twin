"""Sensor model: turns the true tank state into noisy, possibly faulty readings."""

from __future__ import annotations

import random
from dataclasses import dataclass

from simulator.config import SimulatorConfig
from simulator.model import TankState


@dataclass(frozen=True)
class SensorReading:
    level_m: float
    outflow_m3s: float
    pump_state: str


class SensorModel:
    """Level reading = true level + Gaussian noise, limited to the physical range of the sensor."""

    def __init__(self, config: SimulatorConfig, rng: random.Random | None = None) -> None:
        self._config = config
        self._rng = rng if rng is not None else random.Random(config.simulation.random_seed + 1)
        self._stuck = False
        self._last_level_m: float | None = None

    @property
    def stuck(self) -> bool:
        return self._stuck

    def set_stuck(self, stuck: bool) -> None:
        self._stuck = stuck

    def read(self, state: TankState) -> SensorReading:
        sensor = self._config.sensor
        height = self._config.tank.height_m

        if self._stuck and self._last_level_m is not None:
            level = self._last_level_m
        else:
            level = state.level_m + self._rng.gauss(0.0, sensor.level_noise_std_m)
            level = min(max(level, 0.0), height)
            self._last_level_m = level

        outflow = max(0.0, state.outflow_m3s + self._rng.gauss(0.0, sensor.outflow_noise_std_m3s))
        return SensorReading(level_m=level, outflow_m3s=outflow, pump_state=state.pump_state)
