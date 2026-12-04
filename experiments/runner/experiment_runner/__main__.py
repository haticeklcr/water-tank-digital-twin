"""Entry point: python -m experiment_runner --set calibration|evaluation --level normal [N1 N2] [options]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from experiment_runner.batch import BatchRunner
from experiment_runner.keep_awake import KeepAwake
from experiment_runner.manifest import Manifest
from experiment_runner.plan import (
    LEVELS,
    SETS,
    PlannedRun,
    build_plan,
    default_batch_name,
    estimate_s,
    load_scenarios,
)
from experiment_runner.shell import SubprocessShell

REPO_ROOT = Path(__file__).resolve().parent.parent.parent.parent


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run a batch of experiment scenarios on the Docker Compose stack.")
    parser.add_argument("--set", dest="seed_set", required=True, choices=SETS, help="Seed set to run")
    parser.add_argument("--level", nargs="+", required=True, choices=LEVELS, help="Network level(s)")
    parser.add_argument("--scenario", nargs="+", default=[], help="Only these scenario files")
    parser.add_argument("--seed", nargs="+", type=int, default=[], help="Only these seeds")
    parser.add_argument("--batch", help="Batch name (default: <set>_<levels>); rerun with the same name to resume")
    parser.add_argument("--dry-run", action="store_true", help="Print the plan and the estimated time, then exit")
    parser.add_argument("--skip-build", action="store_true", help="Do not rebuild the images before the batch")
    parser.add_argument("--repo", type=Path, default=REPO_ROOT, help="Repository root (default: detected)")
    return parser.parse_args(argv)


def format_hours(seconds: float) -> str:
    return f"{seconds / 3600:.1f} h"


def print_plan(runs: list[PlannedRun], done: set[str]) -> None:
    for run in runs:
        state = "ok" if run.run_id in done else "pending"
        print(f"  {run.run_id:<20} {run.scenario.file_name:<24} seed {run.seed:<5} {state}")


def execute(runner: BatchRunner, runs: list[PlannedRun], build: bool) -> int:
    error = runner.preflight(build=build)
    if error:
        print(f"Preflight failed: {error}")
        return 2
    keep_awake = KeepAwake()
    if not keep_awake.active:
        print("Note: sleep prevention is only available on Windows")
    with keep_awake:
        summary = runner.run_all(runs)
    runner.restore()
    print(f"Done: {summary.ok} ok, {summary.skipped} skipped, {len(summary.failed)} not ok")
    for run_id in summary.failed:
        print(f"  not ok: {run_id}")
    if summary.interrupted:
        return 130
    return 1 if summary.failed else 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    repo = args.repo.resolve()
    if not (repo / "docker-compose.yml").is_file():
        print(f"docker-compose.yml not found in {repo}")
        return 2
    batch = args.batch or default_batch_name(args.seed_set, args.level)
    batch_dir = repo / "experiments" / "results" / batch
    manifest = Manifest(batch_dir / "manifest.csv")
    try:
        runs = build_plan(
            load_scenarios(repo / "experiments" / "scenarios"), args.seed_set, args.level, args.scenario, args.seed
        )
        done = manifest.completed_run_ids()
    except (OSError, ValueError) as exc:
        print(f"Invalid selection: {exc}")
        return 2

    pending = [run for run in runs if run.run_id not in done]
    print(f"Batch {batch}: {len(runs)} run(s), {len(runs) - len(pending)} already ok, {len(pending)} to run")
    print(f"Estimated time: {format_hours(estimate_s(pending))}")
    print(f"Manifest: {manifest.path}")
    if args.dry_run:
        print_plan(runs, done)
        return 0
    runner = BatchRunner(SubprocessShell(repo), manifest, batch, batch_dir / "logs")
    return execute(runner, runs, build=not args.skip_build)


if __name__ == "__main__":
    sys.exit(main())
