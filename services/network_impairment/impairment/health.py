"""Heartbeat file written by the relay and the container health check that reads it.

Health check entry point: python -m impairment.health
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

DEFAULT_HEALTH_FILE = str(Path(tempfile.gettempdir()) / "network_impairment.health")
DEFAULT_MAX_AGE_S = 15.0


class Heartbeat:
    def __init__(self, path: Path | str) -> None:
        self._path = Path(path)

    @property
    def path(self) -> Path:
        return self._path

    def beat(self, now: float | None = None) -> None:
        stamp = time.time() if now is None else now
        temp = self._path.with_name(self._path.name + ".tmp")
        temp.write_text(f"{stamp:.3f}\n", encoding="utf-8")
        os.replace(temp, self._path)

    def clear(self) -> None:
        self._path.unlink(missing_ok=True)


def check(path: Path | str, max_age_s: float, now: float | None = None) -> tuple[bool, str]:
    target = Path(path)
    try:
        stamp = float(target.read_text(encoding="utf-8").strip())
    except FileNotFoundError:
        return False, f"no heartbeat file at {target}"
    except (OSError, ValueError) as exc:
        return False, f"unreadable heartbeat file {target}: {exc}"
    age_s = (time.time() if now is None else now) - stamp
    if age_s > max_age_s:
        return False, f"heartbeat is {age_s:.1f} s old (limit {max_age_s:g} s)"
    return True, f"heartbeat is {age_s:.1f} s old"


def main() -> int:
    path = os.environ.get("HEALTH_FILE", DEFAULT_HEALTH_FILE)
    try:
        max_age_s = float(os.environ.get("HEALTH_MAX_AGE_S", str(DEFAULT_MAX_AGE_S)))
    except ValueError:
        print("HEALTH_MAX_AGE_S must be a number", file=sys.stderr)
        return 1
    healthy, message = check(path, max_age_s)
    print(("healthy: " if healthy else "unhealthy: ") + message)
    return 0 if healthy else 1


if __name__ == "__main__":
    sys.exit(main())
