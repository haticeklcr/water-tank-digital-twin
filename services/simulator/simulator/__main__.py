"""Entry point: python -m simulator"""

from __future__ import annotations

import logging
import signal
import sys

from simulator.config import RuntimeSettings, load_config, with_seed
from simulator.service import SimulatorService, create_client

log = logging.getLogger("simulator")


def main() -> int:
    try:
        settings = RuntimeSettings.from_env()
    except ValueError as exc:
        print(f"Invalid settings: {exc}", file=sys.stderr)
        return 2

    logging.basicConfig(
        level=getattr(logging, settings.log_level, logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )

    try:
        config = with_seed(load_config(settings.config_path), settings.random_seed)
    except (OSError, ValueError) as exc:
        log.exception("Cannot load tank parameters: %s", exc)
        return 2

    log.info("Random seed: %d", config.simulation.random_seed)
    service_ref: dict[str, SimulatorService] = {}
    client = create_client(settings, service_ref)
    service = SimulatorService(config, client)
    service_ref["service"] = service

    def request_stop(signum, frame):
        log.info("Received signal %s, stopping", signum)
        service.stop()

    signal.signal(signal.SIGINT, request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_stop)

    client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
    client.loop_start()
    if not service.connected.wait(timeout=15):
        log.warning("Broker not reachable yet at %s:%d; simulation starts and keeps retrying",
                    settings.mqtt_host, settings.mqtt_port)

    try:
        service.run(duration_s=settings.duration_s)
    finally:
        client.loop_stop()
        client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
