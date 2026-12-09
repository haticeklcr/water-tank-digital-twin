"""Loading and validation of experiment scenario files."""

from __future__ import annotations

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SUPPORTED_SCHEMA_VERSIONS = {"0.1"}
FAULT_TYPES = ("LEAK", "STUCK_SENSOR", "PUMP_FAILURE")
FAULT_ACTIONS = ("START", "STOP")
PACKAGE_ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class NetworkSettings:
    delay_ms: int
    jitter_ms: int
    loss_pct: float


@dataclass(frozen=True)
class ScheduledEvent:
    at_s: float
    fault_id: str
    type: str
    action: str
    params: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Scenario:
    schema_version: str
    scenario_id: str
    name: str
    description: str
    duration_s: float
    calibration_seeds: tuple[int, ...]
    evaluation_seeds: tuple[int, ...]
    network: NetworkSettings
    events: tuple[ScheduledEvent, ...]


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _number(value: Any, name: str) -> float:
    _require(
        not isinstance(value, bool) and isinstance(value, (int, float)),
        f"'{name}' must be a number, got {value!r}",
    )
    return float(value)


def _seeds(value: Any, name: str) -> tuple[int, ...]:
    _require(isinstance(value, list) and len(value) > 0, f"'{name}' must be a non-empty list of integers")
    for seed in value:
        _require(isinstance(seed, int) and not isinstance(seed, bool), f"'{name}' contains a non-integer seed {seed!r}")
    return tuple(value)


def _network(data: Any) -> NetworkSettings:
    _require(isinstance(data, dict), "'network' must be a mapping")
    delay = _number(data.get("delay_ms", 0), "network.delay_ms")
    jitter = _number(data.get("jitter_ms", 0), "network.jitter_ms")
    loss = _number(data.get("loss_pct", 0.0), "network.loss_pct")
    _require(delay >= 0 and delay == int(delay), "network.delay_ms must be a non-negative integer")
    _require(jitter >= 0 and jitter == int(jitter), "network.jitter_ms must be a non-negative integer")
    _require(0.0 <= loss <= 100.0, "network.loss_pct must be within [0, 100]")
    return NetworkSettings(delay_ms=int(delay), jitter_ms=int(jitter), loss_pct=loss)


def _event(data: Any, index: int, duration_s: float) -> ScheduledEvent:
    where = f"events[{index}]"
    _require(isinstance(data, dict), f"{where} must be a mapping")
    at_s = _number(data.get("at_s"), f"{where}.at_s")
    _require(0 < at_s < duration_s, f"{where}.at_s must be within (0, duration_s)")
    fault_id = data.get("fault_id")
    _require(isinstance(fault_id, str) and bool(fault_id), f"{where}.fault_id must be a non-empty string")
    fault_type = data.get("type")
    _require(fault_type in FAULT_TYPES, f"{where}.type must be one of {FAULT_TYPES}, got {fault_type!r}")
    action = data.get("action")
    _require(action in FAULT_ACTIONS, f"{where}.action must be one of {FAULT_ACTIONS}, got {action!r}")
    params = data.get("params") or {}
    _require(isinstance(params, dict), f"{where}.params must be a mapping")
    return ScheduledEvent(
        at_s=at_s,
        fault_id=fault_id,
        type=fault_type,
        action=action,
        params={key: _number(value, f"{where}.params.{key}") for key, value in params.items()},
    )


def _check_sequence(events: tuple[ScheduledEvent, ...]) -> None:
    active: dict[str, str] = {}
    for event in events:
        if event.action == "START":
            _require(
                event.type not in active,
                f"START of {event.type} '{event.fault_id}' at {event.at_s} s "
                f"while '{active.get(event.type)}' is active",
            )
            active[event.type] = event.fault_id
        else:
            _require(
                active.get(event.type) == event.fault_id,
                f"STOP of {event.type} '{event.fault_id}' at {event.at_s} s has no matching START",
            )
            del active[event.type]


def parse_scenario(data: Any) -> Scenario:
    _require(isinstance(data, dict), "Scenario file must be a mapping")
    schema_version = str(data.get("schema_version", ""))
    _require(schema_version in SUPPORTED_SCHEMA_VERSIONS, f"Unsupported schema_version '{schema_version}'")
    scenario_id = data.get("scenario_id")
    _require(isinstance(scenario_id, str) and bool(scenario_id), "'scenario_id' must be a non-empty string")
    duration_s = _number(data.get("duration_s"), "duration_s")
    _require(duration_s > 0, "'duration_s' must be > 0")

    seeds = data.get("seeds")
    _require(isinstance(seeds, dict), "'seeds' must be a mapping with 'calibration' and 'evaluation'")
    calibration = _seeds(seeds.get("calibration"), "seeds.calibration")
    evaluation = _seeds(seeds.get("evaluation"), "seeds.evaluation")
    all_seeds = calibration + evaluation
    _require(len(set(all_seeds)) == len(all_seeds), "Seeds must be unique within a scenario")

    raw_events = data.get("events") or []
    _require(isinstance(raw_events, list), "'events' must be a list")
    events = tuple(
        sorted((_event(item, i, duration_s) for i, item in enumerate(raw_events)), key=lambda e: e.at_s)
    )
    _check_sequence(events)

    return Scenario(
        schema_version=schema_version,
        scenario_id=scenario_id,
        name=str(data.get("name", "")),
        description=str(data.get("description", "")).strip(),
        duration_s=duration_s,
        calibration_seeds=calibration,
        evaluation_seeds=evaluation,
        network=_network(data.get("network", {})),
        events=events,
    )


def load_scenario(path: Path | str) -> Scenario:
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError(f"Scenario file not found: {path}")
    with path.open(encoding="utf-8") as handle:
        return parse_scenario(yaml.safe_load(handle))


def scenario_dir_candidates(package_root: Path) -> tuple[Path, Path]:
    """Image layout (/app/experiments) first, then the repository layout (services/<service>/../../experiments)."""
    return (
        package_root / "experiments" / "scenarios",
        package_root.parent.parent / "experiments" / "scenarios",
    )


def default_scenarios_dir(package_root: Path = PACKAGE_ROOT) -> Path:
    configured = os.environ.get("SCENARIOS_DIR")
    if configured:
        return Path(configured)
    candidates = scenario_dir_candidates(package_root)
    for candidate in candidates:
        if candidate.is_dir():
            return candidate
    return candidates[0]


def scenario_files(base_dir: Path | str) -> dict[str, Path]:
    base = Path(base_dir).resolve()
    return {path.name: path for path in sorted(base.glob("*.yaml"))}


def resolve_scenario_file(target: Path | str, base_dir: Path | str) -> Path:
    """Return the scenario file named by target; only files directly inside base_dir are allowed."""
    base = Path(base_dir).resolve()
    requested = Path(target)
    if len(requested.parts) > 1 and requested.resolve().parent != base:
        raise ValueError(f"Scenario files must be located in {base}")
    files = scenario_files(base)
    if requested.name not in files:
        raise ValueError(f"Unknown scenario file '{requested.name}' in {base}")
    return files[requested.name]


def is_scenarios_dir(target: Path | str, base_dir: Path | str) -> bool:
    return Path(target).resolve() == Path(base_dir).resolve()


def fault_signature(scenario: Scenario) -> tuple[Any, ...]:
    events = tuple(
        (event.at_s, event.type, event.action, tuple(sorted(event.params.items()))) for event in scenario.events
    )
    return scenario.duration_s, events


def check_seed_reuse(scenarios: Mapping[str, Scenario]) -> list[str]:
    """A seed may appear in several scenarios only with the same role and the same fault events (D-023)."""
    owners: dict[int, tuple[str, str, tuple[Any, ...]]] = {}
    errors: list[str] = []
    for name, scenario in scenarios.items():
        signature = fault_signature(scenario)
        for role, seeds in (("calibration", scenario.calibration_seeds), ("evaluation", scenario.evaluation_seeds)):
            for seed in seeds:
                owner_name, owner_role, owner_signature = owners.setdefault(seed, (name, role, signature))
                if owner_name == name:
                    continue
                if owner_role != role:
                    errors.append(f"seed {seed} is a {role} seed in {name} but a {owner_role} seed in {owner_name}")
                elif owner_signature != signature:
                    errors.append(
                        f"seed {seed} is shared by {owner_name} and {name}, which have different fault events"
                    )
    return errors
