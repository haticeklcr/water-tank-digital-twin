"""Entry point: python -m impairment"""

from __future__ import annotations

import logging
import signal
import sys
import threading
import time

from impairment.config import RuntimeSettings
from impairment.relay import TOPIC_IN, TOPIC_OUT, Relay, create_client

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

    stop = threading.Event()
    connected = threading.Event()
    relay_ref: dict[str, Relay] = {}
    client = create_client(settings, relay_ref, connected)
    relay = Relay(client)
    relay_ref["relay"] = relay

    def request_stop(signum, frame):
        log.info("Received signal %s, stopping", signum)
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_stop)

    client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
    client.loop_start()
    log.info("Relaying %s -> %s (pass-through)", TOPIC_IN, TOPIC_OUT)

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
            stats = relay.snapshot()
            log.info("received=%d forwarded=%d dropped=%d", stats.received, stats.forwarded, stats.dropped)
    finally:
        stats = relay.snapshot()
        log.info("Final: received=%d forwarded=%d dropped=%d", stats.received, stats.forwarded, stats.dropped)
        client.loop_stop()
        client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
