"""Live validation of the relay against the acceptance criteria of D-022.

Run inside the Docker network with the stack running (broker, relay, simulator); see the README:
    python -m validation.measure [--phases baseline,n1,n2,switch] [--duration 600]

Network settings are set by the fault_injection service (network block of the S0 scenario of each level),
so this tool only observes MQTT traffic.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import json
import os
import subprocess
import sys
import threading
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

import paho.mqtt.client as mqtt

from impairment.network import NetworkSettings
from validation.evaluate import Check, PhaseResult, evaluate_phase, evaluate_switch

TOPIC_RAW = "tank/telemetry/raw"
TOPIC_DELIVERED = "tank/telemetry"
TOPIC_CONFIG = "network/config"
REPO_ROOT = Path(__file__).resolve().parents[3]
FAULT_INJECTION_DIR = REPO_ROOT / "services" / "fault_injection"

LEVELS = {
    "baseline": ("s0_baseline.yaml", NetworkSettings(0, 0, 0.0)),
    "n1": ("n1_s0_baseline.yaml", NetworkSettings(200, 50, 5.0)),
    "n2": ("n2_s0_baseline.yaml", NetworkSettings(500, 150, 10.0)),
}
PHASE_ORDER = ("baseline", "n1", "n2", "switch")
SETTLE_S = 3.0
DRAIN_EXTRA_S = 2.0


class Recorder:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counting = False
        self.raw: dict[int, float] = {}
        self.delivered: dict[int, float] = {}
        self.delivered_order: list[int] = []
        self.configs: list[tuple[float, NetworkSettings]] = []
        self.last_raw_s: float | None = None

    def reset(self) -> None:
        with self._lock:
            self.raw, self.delivered, self.delivered_order = {}, {}, []

    def set_counting(self, counting: bool) -> None:
        with self._lock:
            self._counting = counting

    def on_message(self, topic: str, payload: bytes) -> None:
        now = time.monotonic()
        try:
            message = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            return
        if not isinstance(message, dict):
            return
        with self._lock:
            if topic == TOPIC_CONFIG:
                with contextlib.suppress(ValueError):
                    self.configs.append((now, NetworkSettings.from_mapping(message)))
                return
            seq = message.get("seq")
            if not isinstance(seq, int) or isinstance(seq, bool):
                return
            if topic == TOPIC_RAW:
                self.last_raw_s = now
                if self._counting:
                    self.raw.setdefault(seq, now)
            elif topic == TOPIC_DELIVERED and seq not in self.delivered:
                self.delivered[seq] = now
                self.delivered_order.append(seq)

    def snapshot(self) -> tuple[dict[int, float], dict[int, float], list[int]]:
        with self._lock:
            return dict(self.raw), dict(self.delivered), list(self.delivered_order)

    def config_since(self, since_s: float) -> tuple[float, NetworkSettings] | None:
        with self._lock:
            for arrival, settings in self.configs:
                if arrival >= since_s:
                    return arrival, settings
        return None


def connect(host: str, port: int, recorder: Recorder) -> mqtt.Client:
    ready = threading.Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="relay_validation")
    client.on_connect = lambda c, u, f, rc, p: c.subscribe([(TOPIC_RAW, 0), (TOPIC_DELIVERED, 0), (TOPIC_CONFIG, 1)])
    client.on_subscribe = lambda c, u, mid, codes, p: ready.set()
    client.on_message = lambda c, u, m: recorder.on_message(m.topic, m.payload)
    client.connect(host, port, keepalive=30)
    client.loop_start()
    if not ready.wait(10):
        raise RuntimeError(f"no subscription confirmed by the broker at {host}:{port}")
    return client


def set_network(level: str, recorder: Recorder, port: int) -> float:
    scenario, expected = LEVELS[level]
    started = time.monotonic()
    env = dict(os.environ, MQTT_PORT=str(port), MQTT_CLIENT_ID="fault_injection", LOG_LEVEL="WARNING")
    completed = subprocess.run(
        [sys.executable, "-m", "fault_injection", "--scenario", scenario, "--no-wait-end"],
        cwd=FAULT_INJECTION_DIR,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(f"fault_injection failed for {scenario}: {completed.stdout}{completed.stderr}")
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        seen = recorder.config_since(started)
        if seen is not None:
            if seen[1] != expected:
                raise RuntimeError(f"network/config shows {seen[1]}, expected {expected}")
            return seen[0]
        time.sleep(0.05)
    raise RuntimeError(f"network/config for {scenario} not observed")


def record(recorder: Recorder, seconds: float, drain_s: float) -> tuple[dict[int, float], dict[int, float], list[int]]:
    recorder.reset()
    recorder.set_counting(True)
    time.sleep(seconds)
    recorder.set_counting(False)
    time.sleep(drain_s)
    return recorder.snapshot()


def drain_seconds(settings: NetworkSettings) -> float:
    return (settings.delay_ms + settings.jitter_ms) / 1000.0 + DRAIN_EXTRA_S


def write_csv(path: Path, raw: dict[int, float], delivered: dict[int, float]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(["seq", "raw_arrival_s", "delivered_arrival_s", "delay_ms"])
        for seq in sorted(raw):
            out = delivered.get(seq)
            delay = "" if out is None else f"{(out - raw[seq]) * 1000.0:.3f}"
            writer.writerow([seq, f"{raw[seq]:.6f}", "" if out is None else f"{out:.6f}", delay])


def print_checks(title: str, checks: list[Check]) -> None:
    print(f"\n== {title}")
    for check in checks:
        print(f"  {'PASS' if check.passed else 'FAIL'}  {check.name:<28} {check.detail}")


def result_entry(result: PhaseResult) -> dict:
    return {
        "phase": result.name,
        "settings": asdict(result.settings),
        "sent": result.sent,
        "delivered": result.delivered,
        "loss_pct": round(result.loss_pct, 3),
        "baseline_ms": round(result.baseline_ms, 3),
        "delay_stats_ms": {key: round(value, 3) for key, value in result.stats().items()},
        "checks": [asdict(check) for check in result.checks],
        "passed": result.passed,
    }


def parse_args(argv: list[str]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Live validation of the network impairment relay (D-022).")
    parser.add_argument("--phases", default=",".join(PHASE_ORDER), help="Comma-separated: baseline,n1,n2,switch")
    parser.add_argument("--duration", type=float, default=600.0, help="Seconds per phase")
    parser.add_argument("--switch-half", type=float, default=60.0, help="Seconds before and after the switch")
    parser.add_argument("--output-dir", type=Path, default=None)
    args = parser.parse_args(argv)
    args.phases = [phase.strip() for phase in args.phases.split(",") if phase.strip()]
    unknown = [phase for phase in args.phases if phase not in PHASE_ORDER]
    if unknown:
        parser.error(f"unknown phase(s): {', '.join(unknown)}")
    return args


def main(argv: list[str] | None = None) -> int:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    host = os.environ.get("MQTT_HOST", "localhost")
    port = int(os.environ.get("MQTT_PORT", "1883"))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    out_dir = args.output_dir or REPO_ROOT / "experiments" / "results" / f"relay_validation_{stamp}"
    out_dir.mkdir(parents=True, exist_ok=True)

    recorder = Recorder()
    client = connect(host, port, recorder)
    summary: dict = {"started_utc": stamp, "broker": f"{host}:{port}", "phases": [], "switch": None}
    all_passed = True
    try:
        time.sleep(3)
        if recorder.last_raw_s is None:
            print(f"No telemetry on {TOPIC_RAW}; start the simulator first.", file=sys.stderr)
            return 2
        baseline_ms = 0.0
        for phase in [p for p in PHASE_ORDER if p in args.phases and p != "switch"]:
            settings = LEVELS[phase][1]
            set_network(phase, recorder, port)
            time.sleep(SETTLE_S)
            print(f"[{datetime.now():%H:%M:%S}] {phase}: {settings.describe()}, recording {args.duration:.0f} s ...")
            raw, delivered, order = record(recorder, args.duration, drain_seconds(settings))
            write_csv(out_dir / f"{phase}.csv", raw, delivered)
            result = evaluate_phase(phase, settings, raw, delivered, order, baseline_ms)
            if phase == "baseline" and result.delays_ms:
                baseline_ms = result.stats()["mean_ms"]
            print_checks(f"{phase}  ({settings.describe()})", result.checks)
            summary["phases"].append(result_entry(result))
            all_passed &= result.passed
        if "switch" in args.phases:
            set_network("baseline", recorder, port)
            time.sleep(SETTLE_S)
            print(f"[{datetime.now():%H:%M:%S}] switch: baseline -> n2 after {args.switch_half:.0f} s ...")
            recorder.reset()
            recorder.set_counting(True)
            time.sleep(args.switch_half)
            switch_s = set_network("n2", recorder, port)
            time.sleep(args.switch_half)
            recorder.set_counting(False)
            time.sleep(drain_seconds(LEVELS["n2"][1]))
            raw, delivered, _ = recorder.snapshot()
            write_csv(out_dir / "switch.csv", raw, delivered)
            checks = evaluate_switch(raw, delivered, switch_s, LEVELS["n2"][1], baseline_ms)
            print_checks("switch  (baseline -> n2 during the run)", checks)
            summary["switch"] = {"checks": [asdict(check) for check in checks], "passed": all(c.passed for c in checks)}
            all_passed &= summary["switch"]["passed"]
    finally:
        try:
            set_network("baseline", recorder, port)
        except RuntimeError as exc:
            print(f"Could not restore the baseline network settings: {exc}", file=sys.stderr)
        client.disconnect()
        client.loop_stop()
        summary["passed"] = all_passed
        (out_dir / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nOverall: {'PASS' if all_passed else 'FAIL'}  (results in {out_dir})")
    return 0 if all_passed else 1


if __name__ == "__main__":
    sys.exit(main())
