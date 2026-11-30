"""Network impairment model (D-022): Bernoulli loss, uniform jitter, order-preserving delay."""

from __future__ import annotations

import math
import random
from dataclasses import dataclass
from typing import Any

RNG_STREAM = "network_impairment"


def _integer_ms(data: dict[str, Any], key: str) -> int:
    value = data.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"'{key}' must be a number")
    if not math.isfinite(value) or value != int(value):
        raise ValueError(f"'{key}' must be an integer")
    if value < 0:
        raise ValueError(f"'{key}' must be >= 0")
    return int(value)


@dataclass(frozen=True)
class NetworkSettings:
    delay_ms: int = 0
    jitter_ms: int = 0
    loss_pct: float = 0.0

    @classmethod
    def from_mapping(cls, data: Any) -> NetworkSettings:
        if not isinstance(data, dict):
            raise ValueError("network settings must be an object")
        loss = data.get("loss_pct")
        if isinstance(loss, bool) or not isinstance(loss, (int, float)):
            raise ValueError("'loss_pct' must be a number")
        if not math.isfinite(loss) or not 0.0 <= loss <= 100.0:
            raise ValueError("'loss_pct' must be within [0, 100]")
        return cls(
            delay_ms=_integer_ms(data, "delay_ms"),
            jitter_ms=_integer_ms(data, "jitter_ms"),
            loss_pct=float(loss),
        )

    def describe(self) -> str:
        return f"delay_ms={self.delay_ms} jitter_ms={self.jitter_ms} loss_pct={self.loss_pct:g}"


def make_rng(seed: int) -> random.Random:
    return random.Random(f"{RNG_STREAM}:{seed}")


class ImpairmentModel:
    """Decides, for each arriving message, whether it is dropped and when it is released."""

    def __init__(self, settings: NetworkSettings, rng: random.Random) -> None:
        self._settings = settings
        self._rng = rng
        self._last_release_s = -math.inf

    @property
    def settings(self) -> NetworkSettings:
        return self._settings

    def update(self, settings: NetworkSettings) -> None:
        self._settings = settings

    def schedule(self, arrival_s: float) -> float | None:
        """Return the release time in seconds, or None if the message is dropped."""
        loss_draw = self._rng.random()
        jitter_draw = self._rng.random()
        settings = self._settings
        if loss_draw * 100.0 < settings.loss_pct:
            return None
        offset_ms = (2.0 * jitter_draw - 1.0) * settings.jitter_ms
        delay_s = max(0.0, settings.delay_ms + offset_ms) / 1000.0
        release_s = max(arrival_s + delay_s, self._last_release_s)
        self._last_release_s = release_s
        return release_s
