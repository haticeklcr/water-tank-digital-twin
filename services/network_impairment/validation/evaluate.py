"""Acceptance checks of D-022 applied to recorded arrival times."""

from __future__ import annotations

import math
import statistics
from dataclasses import dataclass, field

from impairment.network import NetworkSettings

MEAN_TOLERANCE_MS = 10.0
LOWER_SLACK_MS = 5.0
UPPER_SLACK_MS = 20.0
SWITCH_GUARD_BEFORE_S = 0.1
SWITCH_GUARD_AFTER_S = 0.2
PASS_THROUGH_LIMIT_MS = 20.0


@dataclass
class Check:
    name: str
    passed: bool
    detail: str


@dataclass
class PhaseResult:
    name: str
    settings: NetworkSettings
    sent: int
    delivered: int
    loss_pct: float
    delays_ms: list[float]
    baseline_ms: float
    checks: list[Check] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    def stats(self) -> dict[str, float]:
        if not self.delays_ms:
            return {}
        return {
            "mean_ms": statistics.fmean(self.delays_ms),
            "min_ms": min(self.delays_ms),
            "p95_ms": p95(self.delays_ms),
            "max_ms": max(self.delays_ms),
        }


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)]


def delays_ms(raw: dict[int, float], delivered: dict[int, float]) -> dict[int, float]:
    return {seq: (delivered[seq] - raw[seq]) * 1000.0 for seq in raw if seq in delivered}


def order_check(raw: dict[int, float], delivered_order: list[int]) -> Check:
    counted = [seq for seq in delivered_order if seq in raw]
    inversions = sum(1 for a, b in zip(counted, counted[1:], strict=False) if b < a)
    return Check("order", inversions == 0, f"{inversions} inversion(s) in {len(counted)} delivered message(s)")


def loss_check(sent: int, delivered: int, loss_pct: float) -> Check:
    p = loss_pct / 100.0
    measured = 1.0 - delivered / sent if sent else 0.0
    tolerance = 3.0 * math.sqrt(p * (1.0 - p) / sent) if sent else 0.0
    passed = sent > 0 and abs(measured - p) <= tolerance + 1e-12
    return Check(
        "loss",
        passed,
        f"measured {measured * 100:.2f} %, expected {loss_pct:g} % ± {tolerance * 100:.2f} (n = {sent})",
    )


def delay_checks(values: list[float], settings: NetworkSettings, baseline_ms: float) -> list[Check]:
    if not values:
        return [Check("delay", False, "no delivered messages")]
    net = [value - baseline_ms for value in values]
    mean = statistics.fmean(net)
    lower = max(0.0, settings.delay_ms - settings.jitter_ms) - LOWER_SLACK_MS
    upper = settings.delay_ms + settings.jitter_ms + UPPER_SLACK_MS
    outside = sum(1 for value in net if value < lower or value > upper)
    return [
        Check(
            "mean delay",
            abs(mean - settings.delay_ms) <= MEAN_TOLERANCE_MS,
            f"{mean:.1f} ms above baseline, expected {settings.delay_ms} ± {MEAN_TOLERANCE_MS:g} ms",
        ),
        Check(
            "delay range",
            outside == 0,
            f"{outside} sample(s) outside [{lower:g}, {upper:g}] ms; observed [{min(net):.1f}, {max(net):.1f}] ms",
        ),
    ]


def pass_through_check(name: str, values: list[float]) -> Check:
    if not values:
        return Check(name, False, "no delivered messages")
    return Check(
        name,
        p95(values) <= PASS_THROUGH_LIMIT_MS,
        f"p95 {p95(values):.1f} ms (limit {PASS_THROUGH_LIMIT_MS:g} ms), max {max(values):.1f} ms, n = {len(values)}",
    )


def evaluate_phase(
    name: str,
    settings: NetworkSettings,
    raw: dict[int, float],
    delivered: dict[int, float],
    delivered_order: list[int],
    baseline_ms: float,
) -> PhaseResult:
    per_message = delays_ms(raw, delivered)
    values = [per_message[seq] for seq in sorted(per_message)]
    result = PhaseResult(
        name=name,
        settings=settings,
        sent=len(raw),
        delivered=len(values),
        loss_pct=(1.0 - len(values) / len(raw)) * 100.0 if raw else 0.0,
        delays_ms=values,
        baseline_ms=baseline_ms,
    )
    result.checks.append(order_check(raw, delivered_order))
    result.checks.append(loss_check(len(raw), len(values), settings.loss_pct))
    if settings.delay_ms or settings.jitter_ms:
        result.checks.extend(delay_checks(values, settings, baseline_ms))
    else:
        result.checks.append(pass_through_check("pass-through delay", values))
    return result


def evaluate_switch(
    raw: dict[int, float],
    delivered: dict[int, float],
    switch_s: float,
    after: NetworkSettings,
    baseline_ms: float,
) -> list[Check]:
    per_message = delays_ms(raw, delivered)
    before = [per_message[seq] for seq in per_message if raw[seq] < switch_s - SWITCH_GUARD_BEFORE_S]
    later = sorted((raw[seq], per_message[seq]) for seq in per_message if raw[seq] >= switch_s + SWITCH_GUARD_AFTER_S)
    lower = max(0.0, after.delay_ms - after.jitter_ms) - LOWER_SLACK_MS
    first_ok = bool(later) and later[0][1] - baseline_ms >= lower
    all_ok = bool(later) and all(delay - baseline_ms >= lower for _, delay in later)
    return [
        pass_through_check("before switch", before),
        Check(
            "first message after switch",
            first_ok,
            f"{later[0][1] - baseline_ms:.1f} ms, expected >= {lower:g} ms" if later else "no message after switch",
        ),
        Check(
            "all messages after switch",
            all_ok,
            f"{len(later)} message(s), min {min(d for _, d in later) - baseline_ms:.1f} ms" if later else "none",
        ),
    ]
