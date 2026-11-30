"""Entry point: python -m influx_writer"""

from __future__ import annotations

import logging
import signal
import sys
import threading
import time

from influx_writer.config import RuntimeSettings
from influx_writer.mapping import TOPIC_QOS
from influx_writer.service import InfluxSink, MessageHandler, StatsCounter, create_client

log = logging.getLogger("influx_writer")

INFLUX_READY_TIMEOUT_S = 60


def _log_stats(prefix: str, stats: StatsCounter) -> None:
    s = stats.snapshot()
    log.info(
        "%sreceived=%d queued=%d rejected=%d written=%d write_errors=%d",
        prefix,
        s.received,
        s.queued,
        s.rejected,
        s.written,
        s.write_errors,
    )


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

    def request_stop(signum, frame):
        log.info("Received signal %s, stopping", signum)
        stop.set()

    signal.signal(signal.SIGINT, request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_stop)

    stats = StatsCounter()
    sink = InfluxSink(settings, stats)
    if not sink.wait_until_ready(INFLUX_READY_TIMEOUT_S, stop):
        log.error("InfluxDB not reachable at %s", settings.influx_url)
        sink.close()
        return 1

    client = create_client(settings, MessageHandler(sink, stats))
    client.connect_async(settings.mqtt_host, settings.mqtt_port, keepalive=30)
    client.loop_start()
    log.info("Storing %d topics in bucket '%s'", len(TOPIC_QOS), settings.influx_bucket)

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
            _log_stats("", stats)
    finally:
        client.loop_stop()
        client.disconnect()
        sink.close()
        _log_stats("Final: ", stats)
    return 0


if __name__ == "__main__":
    sys.exit(main())
