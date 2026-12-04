"""Builds the ordered list of runs for a batch from the scenario files."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import yaml

SETS = ("calibration", "evaluation")
SET_PREFIX = {"calibration": "cal", "evaluation": "eval"}
LEVELS = ("normal", "N1", "N2")
RUN_OVERHEAD_S = 45.0


@dataclass(frozen=True)
class ScenarioInfo:
    file_name: str
    scenario_id: str
    level: str
    duration_s: float
    calibration_seeds: tuple[int, ...]
    evaluation_seeds: tuple[int, ...]
    delay_ms: int
    jitter_ms: int
    loss_pct: float


@dataclass(frozen=True)
class PlannedRun:
    run_id: str
    seed_set: str
    seed: int
    scenario: ScenarioInfo


def level_of(scenario_id: str) -> str:
    prefix, separator, _ = scenario_id.partition("-")
    if not separator:
        return "normal"
    if prefix not in LEVELS:
        raise ValueError(f"Unknown network level in scenario_id '{scenario_id}'")
    return prefix


def _seeds(raw: dict, key: str, file_name: str) -> tuple[int, ...]:
    values = raw.get(key)
    if not isinstance(values, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in values):
        raise ValueError(f"{file_name}: seeds.{key} must be a list of integers")
    return tuple(values)


def load_scenario_info(path: Path) -> ScenarioInfo:
    with path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"{path.name}: not a scenario mapping")
    try:
        scenario_id = str(data["scenario_id"])
        seeds = data["seeds"]
        network = data["network"]
        return ScenarioInfo(
            file_name=path.name,
            scenario_id=scenario_id,
            level=level_of(scenario_id),
            duration_s=float(data["duration_s"]),
            calibration_seeds=_seeds(seeds, "calibration", path.name),
            evaluation_seeds=_seeds(seeds, "evaluation", path.name),
            delay_ms=int(network["delay_ms"]),
            jitter_ms=int(network["jitter_ms"]),
            loss_pct=float(network["loss_pct"]),
        )
    except (KeyError, TypeError) as exc:
        raise ValueError(f"{path.name}: missing or invalid field {exc}") from exc


def load_scenarios(scenarios_dir: Path) -> list[ScenarioInfo]:
    files = sorted(p for p in scenarios_dir.glob("*.yaml") if p.is_file())
    if not files:
        raise ValueError(f"No scenario files found in {scenarios_dir}")
    return [load_scenario_info(p) for p in files]


def _level_rank(level: str) -> int:
    return LEVELS.index(level)


def build_plan(
    scenarios: Iterable[ScenarioInfo],
    seed_set: str,
    levels: Iterable[str],
    files: Iterable[str] = (),
    seeds: Iterable[int] = (),
) -> list[PlannedRun]:
    if seed_set not in SETS:
        raise ValueError(f"seed set must be one of {SETS}, got '{seed_set}'")
    wanted_levels = set(levels)
    unknown = wanted_levels - set(LEVELS)
    if unknown:
        raise ValueError(f"Unknown network level(s): {sorted(unknown)}")
    wanted_files = set(files)
    wanted_seeds = set(seeds)
    selected = [s for s in scenarios if s.level in wanted_levels and (not wanted_files or s.file_name in wanted_files)]
    missing = wanted_files - {s.file_name for s in scenarios}
    if missing:
        raise ValueError(f"Unknown scenario file(s): {sorted(missing)}")
    selected.sort(key=lambda s: (_level_rank(s.level), s.scenario_id))
    runs = []
    for scenario in selected:
        pool = scenario.calibration_seeds if seed_set == "calibration" else scenario.evaluation_seeds
        for seed in pool:
            if wanted_seeds and seed not in wanted_seeds:
                continue
            run_id = f"{SET_PREFIX[seed_set]}-{scenario.scenario_id}-{seed}"
            runs.append(PlannedRun(run_id=run_id, seed_set=seed_set, seed=seed, scenario=scenario))
    if not runs:
        raise ValueError("The selection contains no runs")
    return runs


def estimate_s(runs: Iterable[PlannedRun]) -> float:
    return sum(run.scenario.duration_s + RUN_OVERHEAD_S for run in runs)


def default_batch_name(seed_set: str, levels: Iterable[str]) -> str:
    ordered = sorted(set(levels), key=_level_rank)
    return f"{seed_set}_{'-'.join(ordered)}"
