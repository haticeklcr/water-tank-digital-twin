"""Thin wrapper around subprocess so that the batch logic can be tested without Docker."""

from __future__ import annotations

import os
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True)
class Result:
    returncode: int | None
    output: str = ""

    @property
    def ok(self) -> bool:
        return self.returncode == 0

    @property
    def timed_out(self) -> bool:
        return self.returncode is None


class Shell(Protocol):
    def run(self, args: list[str], env: Mapping[str, str] | None = None, timeout_s: float | None = None) -> Result: ...

    def run_logged(
        self, args: list[str], log_path: Path, env: Mapping[str, str] | None = None, timeout_s: float | None = None
    ) -> Result: ...


class SubprocessShell:
    def __init__(self, cwd: Path) -> None:
        self._cwd = cwd

    def _env(self, env: Mapping[str, str] | None) -> dict[str, str]:
        merged = dict(os.environ)
        if env:
            merged.update(env)
        return merged

    def run(self, args: list[str], env: Mapping[str, str] | None = None, timeout_s: float | None = None) -> Result:
        try:
            completed = subprocess.run(
                args,
                cwd=self._cwd,
                env=self._env(env),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return Result(None, "")
        except FileNotFoundError as exc:
            return Result(127, str(exc))
        return Result(completed.returncode, (completed.stdout or "") + (completed.stderr or ""))

    def run_logged(
        self, args: list[str], log_path: Path, env: Mapping[str, str] | None = None, timeout_s: float | None = None
    ) -> Result:
        log_path.parent.mkdir(parents=True, exist_ok=True)
        with log_path.open("w", encoding="utf-8") as handle:
            try:
                completed = subprocess.run(
                    args,
                    cwd=self._cwd,
                    env=self._env(env),
                    stdout=handle,
                    stderr=subprocess.STDOUT,
                    timeout=timeout_s,
                    check=False,
                )
            except subprocess.TimeoutExpired:
                return Result(None)
            except FileNotFoundError as exc:
                handle.write(str(exc))
                return Result(127)
        return Result(completed.returncode)
