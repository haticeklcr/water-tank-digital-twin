"""Keeps a Windows host from sleeping while a batch runs; no effect on other systems."""

from __future__ import annotations

import sys
from types import TracebackType

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001


class KeepAwake:
    def __init__(self, platform: str = sys.platform) -> None:
        self._kernel32 = None
        if platform == "win32":
            import ctypes

            self._kernel32 = ctypes.windll.kernel32

    @property
    def active(self) -> bool:
        return self._kernel32 is not None

    def __enter__(self) -> KeepAwake:
        if self._kernel32 is not None:
            self._kernel32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        if self._kernel32 is not None:
            self._kernel32.SetThreadExecutionState(ES_CONTINUOUS)
