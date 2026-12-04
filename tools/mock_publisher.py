"""Replay contract-compliant sample messages to the MQTT broker.

Examples:
    python tools/mock_publisher.py --validate
    python tools/mock_publisher.py --file samples/telemetry.jsonl
    python tools/mock_publisher.py --file samples/alerts.jsonl --rate 0.2 --loop
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import paho.mqtt.client as mqtt

REPO_ROOT = Path(__file__).resolve().parent.parent
SAMPLES_DIR = REPO_ROOT / "samples"
ENV_FILE = REPO_ROOT / ".env"

NETWORK_CONFIG_TOPIC = "network/config"

TOPIC_BY_FILE = {
    "telemetry": "tank/telemetry",
    "groundtruth": "tank/groundtruth",
    "pump_command": "pump/command",
    "twin_state": "twin/state",
    "alerts": "alerts",
    "faults_control": "faults/control",
    "faults_events": "faults/events",
    "network_config": NETWORK_CONFIG_TOPIC,
}

QOS_BY_TOPIC = {
    "tank/telemetry": 0,
    "tank/groundtruth": 1,
    "pump/command": 1,
    "twin/state": 0,
    "alerts": 1,
    "faults/control": 1,
    "faults/events": 1,
    NETWORK_CONFIG_TOPIC: 1,
}

RETAINED_TOPICS = {NETWORK_CONFIG_TOPIC}

SAMPLE_FILES = {stem: SAMPLES_DIR / f"{stem}.jsonl" for stem in TOPIC_BY_FILE}

ENVELOPE_FIELDS = {"schema_version": str, "ts": int, "source": str, "seq": int}


def read_env_port(default: int = 1883) -> int:
    if not ENV_FILE.exists():
        return default
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line.startswith("MQTT_PORT="):
            value = line.split("=", 1)[1].strip()
            if value.isdigit():
                return int(value)
    return default


def parse_line(file_name: str, line_no: int, raw: str) -> dict:
    """Parse one JSONL line and check the contract envelope."""
    location = f"{file_name}:{line_no}"
    try:
        message = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise ValueError(f"{location}: invalid JSON ({exc.msg})") from exc
    if not isinstance(message, dict):
        raise ValueError(f"{location}: message is not a JSON object")
    for field, expected_type in ENVELOPE_FIELDS.items():
        if field not in message:
            raise ValueError(f"{location}: missing envelope field '{field}'")
        value = message[field]
        if not isinstance(value, expected_type) or isinstance(value, bool):
            raise ValueError(f"{location}: field '{field}' must be {expected_type.__name__}")
    return message


def load_messages(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as handle:
        messages = [
            parse_line(path.name, line_no, raw.strip()) for line_no, raw in enumerate(handle, start=1) if raw.strip()
        ]
    if not messages:
        raise ValueError(f"{path.name}: file contains no messages")
    return messages


def topic_for(path: Path) -> str:
    key = path.stem
    if key not in TOPIC_BY_FILE:
        known = ", ".join(sorted(TOPIC_BY_FILE))
        raise ValueError(f"Unknown sample file '{path.name}'. Expected one of: {known}")
    return TOPIC_BY_FILE[key]


def validate_all() -> int:
    files = sorted(SAMPLES_DIR.glob("*.jsonl"))
    if not files:
        print(f"No sample files found in {SAMPLES_DIR}")
        return 1
    failures = 0
    for path in files:
        try:
            topic = topic_for(path)
            count = len(load_messages(path))
            print(f"OK    {path.name:<22} {count:>4} messages -> {topic}")
        except ValueError as exc:
            failures += 1
            print(f"FAIL  {exc}")
    print(f"\n{len(files) - failures}/{len(files)} sample files valid")
    return 0 if failures == 0 else 1


def resolve_sample_file(argument: str) -> Path:
    """Map a --file argument to one of the known files in samples/."""
    requested = Path(argument)
    key = requested.stem if requested.suffix == ".jsonl" else requested.name
    if key not in SAMPLE_FILES:
        known = ", ".join(sorted(SAMPLE_FILES))
        raise ValueError(f"Unknown sample file '{argument}'. Expected one of: {known}")
    sample = SAMPLE_FILES[key]
    if len(requested.parts) > 1:
        candidate = requested if requested.is_absolute() else Path.cwd() / requested
        if candidate.resolve() != sample.resolve():
            raise ValueError(f"Only files in {SAMPLES_DIR} can be replayed, got '{argument}'")
    return sample


def publish(args: argparse.Namespace) -> None:
    path = resolve_sample_file(args.file)
    topic = args.topic or topic_for(path)
    messages = load_messages(path)
    qos = QOS_BY_TOPIC.get(topic, 0) if args.qos is None else args.qos
    retain = topic in RETAINED_TOPICS
    port = args.port or read_env_port()

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id=f"mock-{path.stem}")
    client.connect(args.host, port, keepalive=30)
    client.loop_start()
    print(f"Connected to {args.host}:{port} | topic={topic} qos={qos} retain={retain} | {len(messages)} messages")

    try:
        replay(client, topic, qos, retain, messages, args)
    except KeyboardInterrupt:
        print("\nStopped by user")
    finally:
        client.loop_stop()
        client.disconnect()


def live_message(template: dict, seq: int, keep_original: bool) -> dict:
    message = dict(template)
    if not keep_original:
        message["ts"] = int(time.time() * 1000)
        message["seq"] = seq
    return message


def replay(
    client: mqtt.Client, topic: str, qos: int, retain: bool, messages: list[dict], args: argparse.Namespace
) -> None:
    interval = 1.0 / args.rate
    sent = 0
    while True:
        for template in messages:
            message = live_message(template, sent, args.keep_original)
            payload = json.dumps(message, separators=(",", ":"))
            client.publish(topic, payload, qos=qos, retain=retain).wait_for_publish()
            sent += 1
            print(f"[{sent:>5}] {topic} seq={message['seq']}")
            if args.count and sent >= args.count:
                return
            time.sleep(interval)
        if not args.loop:
            return


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Replay sample messages to the MQTT broker.")
    parser.add_argument("--validate", action="store_true", help="Check all files in samples/ and exit")
    parser.add_argument("--file", help="Sample file to replay, e.g. samples/telemetry.jsonl")
    parser.add_argument("--topic", help="Override the topic derived from the file name")
    parser.add_argument("--host", default="localhost", help="Broker host (default: localhost)")
    parser.add_argument("--port", type=int, help="Broker port (default: MQTT_PORT from .env, else 1883)")
    parser.add_argument("--rate", type=float, default=1.0, help="Messages per second (default: 1.0)")
    parser.add_argument("--count", type=int, default=0, help="Stop after this many messages (default: all)")
    parser.add_argument("--loop", action="store_true", help="Repeat the file until stopped")
    parser.add_argument("--qos", type=int, choices=[0, 1, 2], help="Override the contract QoS")
    parser.add_argument("--keep-original", action="store_true", help="Do not replace ts and seq with live values")
    args = parser.parse_args(argv)
    if not args.validate and not args.file:
        parser.error("either --validate or --file is required")
    if args.rate <= 0:
        parser.error("--rate must be greater than 0")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    if args.validate:
        return validate_all()
    try:
        publish(args)
    except (ValueError, OSError) as exc:
        print(f"ERROR: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
