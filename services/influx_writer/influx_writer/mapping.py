"""Conversion of contract messages (CONTRACT.md v0.1) into InfluxDB points."""

from __future__ import annotations

import json
import math
from typing import Any

TOPIC_QOS: dict[str, int] = {
    "tank/telemetry/raw": 0,
    "tank/telemetry": 0,
    "tank/groundtruth": 1,
    "pump/command": 1,
    "twin/state": 0,
    "alerts": 1,
    "faults/control": 1,
    "faults/events": 1,
    "network/config": 1,
}

TAG_KEYS = frozenset(
    {
        "schema_version",
        "source",
        "tank_id",
        "type",
        "state",
        "severity",
        "event",
        "action",
        "command",
        "reason",
        "health",
        "fault_id",
    }
)

INTEGER_KEYS = frozenset({"seq", "missed_messages"})
INTEGER_SUFFIXES = ("_seq", "_ts", "_ms", "_count")

ENVELOPE_TYPES: dict[str, type] = {"schema_version": str, "ts": int, "source": str, "seq": int}

NS_PER_MS = 1_000_000


class MessageError(ValueError):
    """Raised when a payload cannot be stored."""


def measurement_for(topic: str) -> str:
    return topic.replace("/", "_")


def _reject_constant(name: str) -> Any:
    raise MessageError(f"non-finite number '{name}' is not allowed")


def parse_payload(payload: bytes) -> dict[str, Any]:
    try:
        message = json.loads(payload.decode("utf-8"), parse_constant=_reject_constant)
    except UnicodeDecodeError as exc:
        raise MessageError("payload is not valid UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise MessageError(f"invalid JSON ({exc.msg})") from exc
    if not isinstance(message, dict):
        raise MessageError("payload is not a JSON object")
    for key, expected in ENVELOPE_TYPES.items():
        value = message.get(key)
        if value is None:
            raise MessageError(f"missing envelope field '{key}'")
        if not isinstance(value, expected) or isinstance(value, bool):
            raise MessageError(f"envelope field '{key}' must be {expected.__name__}")
    return message


def _is_integer_key(key: str) -> bool:
    return key in INTEGER_KEYS or key.endswith(INTEGER_SUFFIXES)


def _integer(key: str, value: int | float) -> int:
    if isinstance(value, float):
        if not value.is_integer():
            raise MessageError(f"field '{key}' must be an integer, got {value}")
        return int(value)
    return value


def _number_value(key: str, value: int | float, top_level: bool) -> int | float:
    if isinstance(value, float) and not math.isfinite(value):
        raise MessageError(f"field '{key}' is not a finite number")
    if top_level and _is_integer_key(key):
        return _integer(key, value)
    return float(value)


def _add_list(fields: dict[str, Any], key: str, value: list[Any]) -> None:
    if all(isinstance(item, str) for item in value):
        fields[key] = ",".join(value)
    else:
        fields[key] = json.dumps(value, separators=(",", ":"))
    fields[f"{key}_count"] = len(value)


def _add_value(fields: dict[str, Any], key: str, value: Any, top_level: bool) -> None:
    if value is None:
        return
    if isinstance(value, (bool, str)):
        fields[key] = value
    elif isinstance(value, (int, float)):
        fields[key] = _number_value(key, value, top_level)
    elif isinstance(value, dict):
        for sub_key, sub_value in value.items():
            _add_value(fields, f"{key}_{sub_key}", sub_value, top_level=False)
    elif isinstance(value, list):
        _add_list(fields, key, value)
    else:
        raise MessageError(f"field '{key}' has unsupported type {type(value).__name__}")


def to_point(topic: str, payload: bytes, received_ms: int) -> dict[str, Any]:
    """Build an InfluxDB point dictionary (nanosecond precision) from an MQTT message."""
    message = parse_payload(payload)
    tags: dict[str, str] = {}
    fields: dict[str, Any] = {}
    for key, value in message.items():
        if key == "ts":
            continue
        if key in TAG_KEYS and isinstance(value, str) and value:
            tags[key] = value
        else:
            _add_value(fields, key, value, top_level=True)
    fields["received_ts"] = received_ms
    time_ns = message["ts"] * NS_PER_MS + message["seq"] % NS_PER_MS
    return {
        "measurement": measurement_for(topic),
        "tags": tags,
        "fields": fields,
        "time": time_ns,
    }
