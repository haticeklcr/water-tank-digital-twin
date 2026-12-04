"""Append-only CSV manifest: one row per attempted run."""

from __future__ import annotations

import csv
from dataclasses import asdict, dataclass, fields
from pathlib import Path

STATUS_OK = "ok"
STATUS_FAILED = "failed"
STATUS_TIMEOUT = "timeout"
STATUS_INCOMPLETE = "incomplete"
STATUS_INTERRUPTED = "interrupted"


@dataclass
class RunRecord:
    run_id: str
    batch: str
    seed_set: str
    scenario_file: str
    scenario_id: str
    level: str
    seed: int
    delay_ms: int
    jitter_ms: int
    loss_pct: float
    duration_s: float
    start_ms: int = 0
    end_ms: int = 0
    status: str = ""
    exit_code: str = ""
    note: str = ""


COLUMNS = [f.name for f in fields(RunRecord)]


class Manifest:
    def __init__(self, path: Path) -> None:
        self.path = path

    def completed_run_ids(self) -> set[str]:
        if not self.path.exists():
            return set()
        with self.path.open(newline="", encoding="utf-8") as handle:
            reader = csv.DictReader(handle)
            if reader.fieldnames != COLUMNS:
                raise ValueError(f"{self.path} has unexpected columns: {reader.fieldnames}")
            return {row["run_id"] for row in reader if row["status"] == STATUS_OK}

    def append(self, record: RunRecord) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not self.path.exists() or self.path.stat().st_size == 0
        with self.path.open("a", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=COLUMNS, lineterminator="\n")
            if new_file:
                writer.writeheader()
            writer.writerow(asdict(record))
            handle.flush()
