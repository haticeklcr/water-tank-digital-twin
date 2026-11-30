"""Entry point: python -m impairment"""

from __future__ import annotations

import logging
import signal
import sys
import threading
import time

from impairment.config import RuntimeSettings, load_initial_config
from impairment.network import ImpairmentModel, make_rng
from impairment.relay import TOPIC_CONFIG, TOPIC_IN, TOPIC_OUT, Relay, create_client

log = logging.getLogger("network_impairment")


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
        initial = load_initial_config(settings.config_path)
    except (OSError, ValueError) as exc:
        log.exception("Cannot load tank parameters: %s", exc)
        return 2

    seed = settings.random_seed if settings.random_seed is not None else initial.random_seed
    model = ImpairmentModel(initial.network, make_rng(seed))
    log.info("Random seed: %d", seed)
    log.info("Initial network settings from %s: %s", settings.config_path, initial.network.describe())

    stop = threading.Event()
    connected = threading.Event()
    relay_ref: dict[str, Relay] = {}
    client = create_client(settings, relay_ref, connected)
    relay = Relay(client, model)
    relay_ref["relay"] = relay

    def request_stop(signum, frame):
        log.info("Received signal %s, stopping", signum)
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_stop)

    dispatcher = threading.Thread(target=relay.run, name="dispatcher", daemon=True)
    dispatcher.start()
    client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
    client.loop_start()
    log.info("Relaying %s -> %s, settings from %s", TOPIC_IN, TOPIC_OUT, TOPIC_CONFIG)

    started = time.monotonic()
    try:
        while not stop.is_set():
            wait_s = settings.stats_interval_s
            if settings.duration_s:
                remaining = settings.duration_s - (time.monotonic() - started)
                if remaining <= 0:
                    break
                wait_s = min(wait_s, remaining)
            if stop.wait(wait_s):
                break
            log.info("%s | %s", relay.snapshot().describe(), relay.settings.describe())
    finally:
        relay.stop()
        dispatcher.join(timeout=5)
        log.info("Final: %s", relay.snapshot().describe())
        client.loop_stop()
        client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
