"""Entry point: python -m fault_injection --scenario <file> | --validate [<file or scenarios folder>]"""

from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
from pathlib import Path

import paho.mqtt.client as mqtt

from fault_injection.runner import ScenarioRunner
from fault_injection.scenario import (
    check_seed_reuse,
    default_scenarios_dir,
    is_scenarios_dir,
    load_scenario,
    resolve_scenario_file,
    scenario_files,
)

log = logging.getLogger("fault_injection")

DELIVERY_TIMEOUT_S = 5.0


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Replay an experiment scenario over MQTT.")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--scenario", help="Scenario file in the scenarios folder (default: SCENARIO_PATH environment variable)"
    )
    group.add_argument(
        "--validate",
        nargs="?",
        const="",
        help="Validate one scenario file, or every scenario file and the seed rules if no file is given, then exit",
    )
    parser.add_argument("--no-wait-end", action="store_true", help="Exit after the last event instead of at duration_s")
    args = parser.parse_args(argv)
    if args.validate is None and not args.scenario:
        args.scenario = os.environ.get("SCENARIO_PATH")
        if not args.scenario:
            parser.error("--scenario, --validate or SCENARIO_PATH is required")
    return args


def validate(target: str | None, base_dir: Path | None = None) -> int:
    base = default_scenarios_dir() if base_dir is None else base_dir
    whole_folder = not target or is_scenarios_dir(target, base)
    try:
        files = list(scenario_files(base).values()) if whole_folder else [resolve_scenario_file(target, base)]
    except ValueError as exc:
        print(f"FAIL  {exc}")
        return 1
    if not files:
        print(f"No scenario files found in {Path(base).resolve()}")
        return 1
    failures = 0
    loaded = {}
    for file in files:
        try:
            scenario = load_scenario(file)
            loaded[file.name] = scenario
            network = scenario.network
            print(
                f"OK    {file.name:<24} {scenario.scenario_id:<6} {len(scenario.events)} event(s), "
                f"{scenario.duration_s:.0f} s, "
                f"seeds {len(scenario.calibration_seeds)}+{len(scenario.evaluation_seeds)}, "
                f"network {network.delay_ms}+/-{network.jitter_ms} ms, {network.loss_pct:g} %"
            )
        except (OSError, ValueError) as exc:
            failures += 1
            print(f"FAIL  {file.name:<24} {exc}")
    print(f"\n{len(files) - failures}/{len(files)} scenario files valid")
    if whole_folder:
        seed_errors = check_seed_reuse(loaded)
        for error in seed_errors:
            print(f"FAIL  seeds: {error}")
        print("Seed rules: OK" if not seed_errors else f"Seed rules: {len(seed_errors)} violation(s)")
        failures += len(seed_errors)
    return 0 if failures == 0 else 1


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.validate is not None:
        return validate(args.validate)

    logging.basicConfig(
        level=getattr(logging, os.environ.get("LOG_LEVEL", "INFO").upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
    try:
        scenario = load_scenario(resolve_scenario_file(args.scenario, default_scenarios_dir()))
    except (OSError, ValueError) as exc:
        log.exception("Invalid scenario: %s", exc)
        return 2

    host = os.environ.get("MQTT_HOST", "localhost")
    port_text = os.environ.get("MQTT_PORT", "1883")
    if not port_text.isdigit():
        log.error("MQTT_PORT must be an integer, got '%s'", port_text)
        return 2
    client_id = os.environ.get("MQTT_CLIENT_ID", "fault_injection")

    connected = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=client_id)
    client.reconnect_delay_set(min_delay=1, max_delay=30)

    def on_connect(client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log.error("Connection to broker refused: %s", reason_code)
            return
        log.info("Connected to %s:%s as '%s'", host, port_text, client_id)
        connected.set()

    client.on_connect = on_connect
    client.connect_async(host, int(port_text), keepalive=30)
    client.loop_start()
    if not connected.wait(timeout=15):
        log.error("Broker not reachable at %s:%s; scenario not started", host, port_text)
        client.loop_stop()
        return 3

    runner = ScenarioRunner(scenario, client, source=client_id)

    def request_stop(signum, frame):
        log.info("Received signal %s, stopping", signum)
        runner.stop()

    signal.signal(signal.SIGINT, request_stop)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_stop)

    try:
        runner.run(wait_for_end=not args.no_wait_end)
    finally:
        if not runner.wait_for_delivery(DELIVERY_TIMEOUT_S):
            log.warning("Not every message was confirmed by the broker within %.0f s", DELIVERY_TIMEOUT_S)
        client.disconnect()
        client.loop_stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
