"""Real-time simulation loop connected to the MQTT broker."""

from __future__ import annotations

import logging
import queue
import threading
import time
from typing import Any, Callable, Protocol

import paho.mqtt.client as mqtt

from simulator.config import RuntimeSettings, SimulatorConfig
from simulator.faults import FaultManager, FaultTransition
from simulator.messages import (
    QOS_FAULTS,
    QOS_GROUNDTRUTH,
    QOS_PUMP_COMMAND,
    QOS_TELEMETRY,
    TOPIC_FAULTS_CONTROL,
    TOPIC_FAULTS_EVENTS,
    TOPIC_GROUNDTRUTH,
    TOPIC_PUMP_COMMAND,
    TOPIC_TELEMETRY_RAW,
    FaultCommand,
    build_fault_event,
    build_groundtruth,
    build_telemetry,
    encode,
    parse_fault_command,
    parse_pump_command,
)
from simulator.model import TankModel
from simulator.sensor import SensorModel

log = logging.getLogger("simulator")


class Publisher(Protocol):
    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> Any: ...


class SimulatorService:
    def __init__(
        self,
        config: SimulatorConfig,
        publisher: Publisher,
        clock: Callable[[], float] = time.monotonic,
        wall_clock_ms: Callable[[], int] = lambda: int(time.time() * 1000),
        sleep: Callable[[float], object] | None = None,
    ) -> None:
        self._config = config
        self._publisher = publisher
        self._clock = clock
        self._wall_clock_ms = wall_clock_ms
        self._stop = threading.Event()
        self._sleep = sleep if sleep is not None else self._stop.wait
        self.model = TankModel(config)
        self.sensor = SensorModel(config)
        self.faults = FaultManager(config, self.model, self.sensor)
        self._commands: queue.Queue[tuple[str, str | FaultCommand]] = queue.Queue()
        self._seq = 0
        self._fault_event_seq = 0
        self.connected = threading.Event()

    @property
    def seq(self) -> int:
        return self._seq

    def stop(self) -> None:
        self._stop.set()

    def handle_pump_command(self, raw: bytes | str) -> None:
        try:
            command = parse_pump_command(raw)
        except ValueError as exc:
            log.warning("Ignoring invalid pump command: %s", exc)
            return
        self._commands.put(("pump", command))

    def handle_fault_command(self, raw: bytes | str) -> None:
        try:
            command = parse_fault_command(raw)
        except ValueError as exc:
            log.warning("Ignoring invalid fault command: %s", exc)
            return
        self._commands.put(("fault", command))

    def tick(self) -> None:
        transitions = self._apply_pending_commands()

        state = self.model.step(self._config.simulation.step_s)
        reading = self.sensor.read(state)
        ts_ms = self._wall_clock_ms()
        seq = self._seq
        tank_id = self._config.tank.tank_id

        telemetry = build_telemetry(tank_id, reading, ts_ms, seq)
        groundtruth = build_groundtruth(
            tank_id, state, self.faults.active_faults, ts_ms, seq, telemetry_seq=seq
        )
        self._publish(TOPIC_TELEMETRY_RAW, encode(telemetry), QOS_TELEMETRY)
        self._publish(TOPIC_GROUNDTRUTH, encode(groundtruth), QOS_GROUNDTRUTH)
        for transition in transitions:
            event = build_fault_event(
                transition.fault_id, transition.type, transition.event,
                telemetry_seq=seq, ts_ms=ts_ms, seq=self._fault_event_seq,
            )
            self._publish(TOPIC_FAULTS_EVENTS, encode(event), QOS_FAULTS)
            self._fault_event_seq += 1
        self._seq += 1

        if seq % 10 == 0:
            log.info(
                "seq=%d level=%.4f m (measured %.4f m) pump=%s faults=%s",
                seq, state.level_m, reading.level_m, state.pump_state, self.faults.active_faults,
            )

    def run(self, duration_s: float = 0.0) -> int:
        period = self._config.simulation.publish_period_s
        start = self._clock()
        next_tick = start
        while not self._stop.is_set():
            if duration_s and self._clock() - start >= duration_s:
                break
            self.tick()
            next_tick += period
            delay = next_tick - self._clock()
            if delay < -period:
                skipped = int(-delay // period)
                log.warning("Loop is %.2f s behind schedule, skipping %d tick(s)", -delay, skipped)
                next_tick += skipped * period
                delay = next_tick - self._clock()
            if delay > 0:
                self._sleep(delay)
        log.info("Simulation stopped after %d steps", self._seq)
        return self._seq

    def _apply_pending_commands(self) -> list[FaultTransition]:
        transitions: list[FaultTransition] = []
        while True:
            try:
                kind, command = self._commands.get_nowait()
            except queue.Empty:
                return transitions
            if kind == "pump":
                if command != self.model.pump_state:
                    log.info("Pump %s -> %s", self.model.pump_state, command)
                self.model.set_pump(command)
            else:
                transition = self.faults.apply(command)
                if transition is not None:
                    transitions.append(transition)

    def _publish(self, topic: str, payload: str, qos: int) -> None:
        result = self._publisher.publish(topic, payload, qos=qos)
        rc = getattr(result, "rc", mqtt.MQTT_ERR_SUCCESS)
        if rc != mqtt.MQTT_ERR_SUCCESS:
            log.debug("Publish to %s not sent (rc=%s); broker unavailable", topic, rc)


def create_client(settings: RuntimeSettings, service_ref: dict[str, SimulatorService]) -> mqtt.Client:
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=settings.client_id)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Connection to broker refused: %s", reason_code)
            return
        log.info("Connected to %s:%d as '%s'", settings.mqtt_host, settings.mqtt_port, settings.client_id)
        client.subscribe([(TOPIC_PUMP_COMMAND, QOS_PUMP_COMMAND), (TOPIC_FAULTS_CONTROL, QOS_FAULTS)])
        service_ref["service"].connected.set()

    def on_disconnect(client, userdata, flags, reason_code, properties):
        service_ref["service"].connected.clear()
        if reason_code.is_failure:
            log.warning("Disconnected from broker (%s); reconnecting", reason_code)
        else:
            log.info("Disconnected from broker")

    def on_message(client, userdata, message):
        if message.topic == TOPIC_PUMP_COMMAND:
            service_ref["service"].handle_pump_command(message.payload)
        elif message.topic == TOPIC_FAULTS_CONTROL:
            service_ref["service"].handle_fault_command(message.payload)

    client.on_connect = on_connect
    client.on_disconnect = on_disconnect
    client.on_message = on_message
    return client
