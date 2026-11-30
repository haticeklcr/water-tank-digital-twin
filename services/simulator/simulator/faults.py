"""Applies fault commands to the tank and sensor models and tracks active faults."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from simulator.config import SimulatorConfig
from simulator.messages import FaultCommand
from simulator.model import TankModel
from simulator.sensor import SensorModel

log = logging.getLogger("simulator")

ALLOWED_PARAMS = {
    "LEAK": {"max_rate_m3s", "ramp_s"},
    "STUCK_SENSOR": set(),
    "PUMP_FAILURE": {"delivered_flow_ratio"},
}


@dataclass(frozen=True)
class FaultTransition:
    fault_id: str
    type: str
    event: str


class FaultManager:
    def __init__(self, config: SimulatorConfig, model: TankModel, sensor: SensorModel) -> None:
        self._defaults = config.faults
        self._model = model
        self._sensor = sensor
        self._active: dict[str, str] = {}

    @property
    def active_faults(self) -> list[str]:
        return sorted(self._active)

    def apply(self, command: FaultCommand) -> FaultTransition | None:
        unknown = set(command.params) - ALLOWED_PARAMS[command.type]
        if unknown:
            log.warning("Ignoring fault command %s: unknown params %s", command.fault_id, sorted(unknown))
            return None
        if command.action == "START":
            return self._start(command)
        return self._stop(command)

    def _start(self, command: FaultCommand) -> FaultTransition | None:
        if command.type in self._active:
            log.warning(
                "Ignoring START of %s (%s): fault %s of this type is already active",
                command.type, command.fault_id, self._active[command.type],
            )
            return None
        try:
            if command.type == "LEAK":
                self._model.start_leak(
                    max_rate_m3s=command.params.get("max_rate_m3s", self._defaults.leak.max_rate_m3s),
                    ramp_s=command.params.get("ramp_s", self._defaults.leak.ramp_s),
                )
            elif command.type == "STUCK_SENSOR":
                self._sensor.set_stuck(True)
            elif command.type == "PUMP_FAILURE":
                self._model.set_pump_delivered_ratio(
                    command.params.get("delivered_flow_ratio", self._defaults.pump_failure_delivered_flow_ratio)
                )
        except ValueError as exc:
            log.warning("Ignoring START of %s (%s): %s", command.type, command.fault_id, exc)
            return None
        self._active[command.type] = command.fault_id
        log.info("Fault STARTED: %s (%s) params=%s", command.type, command.fault_id, command.params)
        return FaultTransition(command.fault_id, command.type, "STARTED")

    def _stop(self, command: FaultCommand) -> FaultTransition | None:
        active_id = self._active.get(command.type)
        if active_id != command.fault_id:
            log.warning(
                "Ignoring STOP of %s (%s): active fault of this type is %s",
                command.type, command.fault_id, active_id,
            )
            return None
        if command.type == "LEAK":
            self._model.stop_leak()
        elif command.type == "STUCK_SENSOR":
            self._sensor.set_stuck(False)
        elif command.type == "PUMP_FAILURE":
            self._model.set_pump_delivered_ratio(1.0)
        del self._active[command.type]
        log.info("Fault STOPPED: %s (%s)", command.type, command.fault_id)
        return FaultTransition(command.fault_id, command.type, "STOPPED")
