"""Replays a scenario: publishes network/config at start and faults/control at scheduled times."""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Any, Callable, Protocol

from fault_injection.scenario import Scenario, ScheduledEvent

log = logging.getLogger("fault_injection")

SCHEMA_VERSION = "0.1"
TOPIC_FAULTS_CONTROL = "faults/control"
TOPIC_NETWORK_CONFIG = "network/config"
QOS = 1


class Publisher(Protocol):
    def publish(self, topic: str, payload: str, qos: int = 0, retain: bool = False) -> Any: ...


class ScenarioRunner:
    def __init__(
        self,
        scenario: Scenario,
        publisher: Publisher,
        source: str = "fault_injection",
        clock: Callable[[], float] = time.monotonic,
        wall_clock_ms: Callable[[], int] = lambda: int(time.time() * 1000),
        wait: Callable[[float], object] | None = None,
    ) -> None:
        self._scenario = scenario
        self._publisher = publisher
        self._source = source
        self._clock = clock
        self._wall_clock_ms = wall_clock_ms
        self._stop = threading.Event()
        self._wait = wait if wait is not None else self._stop.wait
        self._fault_seq = 0
        self._network_seq = 0
        self._pending: list[Any] = []

    def stop(self) -> None:
        self._stop.set()

    def run(self, wait_for_end: bool = True) -> int:
        scenario = self._scenario
        log.info(
            "Scenario %s (%s): %d event(s), %.0f s; calibration seeds %s, evaluation seeds %s",
            scenario.scenario_id, scenario.name, len(scenario.events), scenario.duration_s,
            list(scenario.calibration_seeds), list(scenario.evaluation_seeds),
        )
        start = self._clock()
        self._publish_network()
        published = 0
        for event in scenario.events:
            if not self._wait_until(start + event.at_s):
                log.info("Scenario stopped early after %d event(s)", published)
                return published
            self._publish_fault(event)
            published += 1
        if wait_for_end and not self._wait_until(start + scenario.duration_s):
            log.info("Scenario stopped early after %d event(s)", published)
            return published
        log.info("Scenario %s finished: %d event(s) published", scenario.scenario_id, published)
        return published

    def wait_for_delivery(self, timeout_s: float) -> bool:
        """Wait until every published message has been handed to the broker; False on timeout or failure."""
        deadline = time.monotonic() + timeout_s
        for info in self._pending:
            wait_for_publish = getattr(info, "wait_for_publish", None)
            if wait_for_publish is None:
                continue
            try:
                wait_for_publish(max(0.0, deadline - time.monotonic()))
            except (RuntimeError, ValueError):
                return False
            if not info.is_published():
                return False
        self._pending.clear()
        return True

    def _wait_until(self, target: float) -> bool:
        while not self._stop.is_set():
            remaining = target - self._clock()
            if remaining <= 0:
                return True
            self._wait(remaining)
        return False

    def _envelope(self, seq: int) -> dict[str, Any]:
        return {"schema_version": SCHEMA_VERSION, "ts": self._wall_clock_ms(), "source": self._source, "seq": seq}

    def _publish_network(self) -> None:
        network = self._scenario.network
        payload = self._envelope(self._network_seq)
        payload.update(delay_ms=network.delay_ms, jitter_ms=network.jitter_ms, loss_pct=network.loss_pct)
        info = self._publisher.publish(
            TOPIC_NETWORK_CONFIG, json.dumps(payload, separators=(",", ":")), qos=QOS, retain=True
        )
        self._pending.append(info)
        self._network_seq += 1
        log.info("network/config: delay=%d ms jitter=%d ms loss=%.1f %%",
                 network.delay_ms, network.jitter_ms, network.loss_pct)

    def _publish_fault(self, event: ScheduledEvent) -> None:
        payload = self._envelope(self._fault_seq)
        payload.update(fault_id=event.fault_id, type=event.type, action=event.action, params=dict(event.params))
        self._pending.append(
            self._publisher.publish(TOPIC_FAULTS_CONTROL, json.dumps(payload, separators=(",", ":")), qos=QOS)
        )
        self._fault_seq += 1
        log.info("t=%.0f s faults/control: %s %s (%s) params=%s",
                 event.at_s, event.action, event.type, event.fault_id, dict(event.params))
