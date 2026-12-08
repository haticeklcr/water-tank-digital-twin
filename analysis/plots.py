"""Draw the evaluation figures of a batch from its CSV export and metrics.

Usage (from the repository root, after export_runs.py and metrics.py):

    python analysis/plots.py evaluation_normal-N1-N2
    python analysis/plots.py evaluation_normal-N1-N2 --example-runs eval-S1-211 eval-S3-231

The figures are written to experiments/results/<batch>/plots/ as PNG files.
They are drawn in black and grey only, so they stay readable when printed.
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import matplotlib
from matplotlib.figure import Figure

from export_runs import EXPORT_DIR_NAME, MANIFEST_NAME, RUN_ID_PATTERN, STATUS_OK, batch_dir
from metrics import (
    FAULT_ALERTS,
    METRICS_DIR_NAME,
    WARMUP_S,
    RunInfo,
    flag,
    in_window,
    number,
    read_csv,
    read_manifest,
    state_errors,
)

PLOTS_DIR_NAME = "plots"
DPI = 200
LEVELS = ("normal", "N1", "N2")
SCENARIOS = ("S0", "S1", "S2", "S3")
FAULT_ORDER = ("LEAK", "STUCK_SENSOR", "PUMP_FAILURE")
FAULT_LABELS = {"LEAK": "Leak", "STUCK_SENSOR": "Stuck sensor", "PUMP_FAILURE": "Pump failure"}
EXAMPLE_SCENARIOS = ("S1", "S2", "S3")
LEVEL_STYLES = {"normal": ("-", "black"), "N1": ("--", "0.35"), "N2": (":", "0.55")}
STATE_ERROR_MAE_TARGET_MM = 10.0
STATE_ERROR_MAX_TARGET_MM = 30.0
STATE_ERROR_FLOOR_MM = 0.1
OVERFLOW_LIMIT_M = 1.8
DRY_RUN_LIMIT_M = 0.2
RAISED = "RAISED"
NETWORK_LEVEL = "Network level"

matplotlib.rcParams.update(
    {
        "font.size": 9,
        "axes.titlesize": 9,
        "axes.labelsize": 9,
        "legend.fontsize": 8,
        "axes.grid": True,
        "grid.color": "0.85",
        "grid.linewidth": 0.6,
        "axes.axisbelow": True,
        "savefig.bbox": "tight",
    }
)


@dataclass(frozen=True)
class RunData:
    info: RunInfo
    folder: Path

    def rows(self, measurement: str) -> list[dict[str, str]]:
        """Rows of one measurement inside the run window [0, duration_s]."""
        return in_window(read_csv(self.folder / f"{measurement}.csv"), 0.0, self.info.duration_s)


# ----- data preparation ------------------------------------------------------


def load_runs(folder: Path) -> list[RunData]:
    runs = []
    for info in read_manifest(folder / MANIFEST_NAME):
        export = folder / EXPORT_DIR_NAME / info.run_id
        if export.is_dir():
            runs.append(RunData(info, export))
        else:
            print(f"WARNING {info.run_id}: no export in {export}")
    return runs


def detection_times(detections: list[dict[str, str]]) -> dict[str, dict[str, list[float]]]:
    """Detection times in seconds by fault type and network level (detected faults only)."""
    result: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for row in detections:
        value = number(row.get("detection_time_s"))
        if flag(row.get("detected")) and value is not None:
            result[row["fault_type"]][row["level"]].append(value)
    return result


def sync_lags(runs: list[RunData]) -> dict[str, list[float]]:
    """All sync_lag_ms samples of twin/state by network level."""
    result: dict[str, list[float]] = defaultdict(list)
    for run in runs:
        for row in run.rows("twin_state"):
            value = number(row.get("sync_lag_ms"))
            if value is not None:
                result[run.info.level].append(value)
    return result


def message_losses(metrics_runs: list[dict[str, str]]) -> dict[str, list[float]]:
    result: dict[str, list[float]] = defaultdict(list)
    for row in metrics_runs:
        value = number(row.get("message_loss_pct"))
        if value is not None:
            result[row["level"]].append(value)
    return result


def configured_loss(manifest: list[dict[str, str]]) -> dict[str, float]:
    """Packet loss set by the network scenario, per level."""
    result = {}
    for row in manifest:
        if row.get("status") == STATUS_OK and number(row.get("loss_pct")) is not None:
            result[row["level"]] = float(row["loss_pct"])
    return result


def state_errors_mm(runs: list[RunData]) -> dict[tuple[str, str], list[float]]:
    """Per-sample state error in mm by (scenario, level), after the warm-up."""
    result: dict[tuple[str, str], list[float]] = defaultdict(list)
    for run in runs:
        start, end = WARMUP_S, run.info.duration_s
        truth = in_window(read_csv(run.folder / "tank_groundtruth.csv"), start, end)
        twin = in_window(read_csv(run.folder / "twin_state.csv"), start, end)
        errors, _ = state_errors(truth, twin)
        result[(base_scenario(run.info.scenario_id), run.info.level)].extend(e * 1000 for e in errors)
    return result


def base_scenario(scenario_id: str) -> str:
    """Scenario without the network prefix: 'N1-S0' -> 'S0'."""
    return scenario_id.rsplit("-", 1)[-1]


def ecdf(values: list[float]) -> tuple[list[float], list[float]]:
    ordered = sorted(values)
    count = len(ordered)
    return ordered, [(i + 1) / count for i in range(count)]


def default_examples(runs: list[RunData]) -> list[RunData]:
    """First run of S1, S2 and S3 under the normal network."""
    chosen = []
    for scenario in EXAMPLE_SCENARIOS:
        match = next((r for r in runs if r.info.scenario_id == scenario and r.info.level == "normal"), None)
        if match is not None:
            chosen.append(match)
    return chosen


def series(rows: list[dict[str, str]], column: str) -> tuple[list[float], list[float]]:
    xs, ys = [], []
    for row in rows:
        x, y = number(row.get("t_s")), number(row.get(column))
        if x is not None and y is not None:
            xs.append(x)
            ys.append(y)
    return xs, ys


def fault_windows(events: list[dict[str, str]], end_s: float) -> list[tuple[str, float, float]]:
    """(type, start_s, stop_s) of every injected fault; open faults end at the run end."""
    starts: dict[str, tuple[str, float]] = {}
    windows = []
    for row in events:
        t_s = number(row.get("t_s"))
        if t_s is None:
            continue
        if row.get("event") == "STARTED":
            starts[row["fault_id"]] = (row.get("type", ""), t_s)
        elif row.get("event") == "STOPPED" and row["fault_id"] in starts:
            kind, start = starts.pop(row["fault_id"])
            windows.append((kind, start, t_s))
    windows.extend((kind, start, end_s) for kind, start in starts.values())
    return windows


def raised_alerts(alerts: list[dict[str, str]]) -> list[tuple[str, float]]:
    result = []
    for row in alerts:
        t_s = number(row.get("t_s"))
        if row.get("state") == RAISED and t_s is not None:
            result.append((row.get("type", ""), t_s))
    return result


def pump_steps(groundtruth: list[dict[str, str]]) -> tuple[list[float], list[float]]:
    xs, ys = [], []
    for row in groundtruth:
        t_s = number(row.get("t_s"))
        if t_s is not None:
            xs.append(t_s)
            ys.append(1.0 if row.get("pump_state") == "ON" else 0.0)
    return xs, ys


# ----- figures ---------------------------------------------------------------


def _levels_present(groups: dict[str, list[float]]) -> list[str]:
    return [level for level in LEVELS if groups.get(level)]


def _boxes(ax, groups: list[list[float]], labels: list[str]) -> None:
    ax.boxplot(
        groups,
        tick_labels=labels,
        widths=0.5,
        showfliers=False,
        medianprops={"color": "black"},
        boxprops={"color": "black"},
        whiskerprops={"color": "black"},
        capprops={"color": "black"},
    )
    for index, values in enumerate(groups, start=1):
        offsets = [index + 0.12 * ((i % 5) - 2) / 2 for i in range(len(values))]
        ax.scatter(offsets, values, s=12, facecolors="white", edgecolors="black", linewidths=0.8, zorder=3)


def plot_detection_times(times: dict[str, dict[str, list[float]]], out: Path) -> Path | None:
    kinds = [kind for kind in FAULT_ORDER if times.get(kind)]
    if not kinds:
        return None
    fig = Figure(figsize=(2.4 * len(kinds) + 0.6, 2.8))
    axes = fig.subplots(1, len(kinds), squeeze=False)
    for ax, kind in zip(axes[0], kinds):
        levels = _levels_present(times[kind])
        _boxes(ax, [times[kind][level] for level in levels], levels)
        ax.set_title(FAULT_LABELS[kind])
        ax.set_xlabel(NETWORK_LEVEL)
        ax.set_ylim(bottom=0)
    axes[0][0].set_ylabel("Detection time (s)")
    fig.tight_layout()
    return save(fig, out / "detection_time.png")


def plot_sync_lag(lags: dict[str, list[float]], out: Path) -> Path | None:
    levels = _levels_present(lags)
    if not levels:
        return None
    fig = Figure(figsize=(4.6, 2.8))
    ax = fig.subplots()
    for level in levels:
        xs, ys = ecdf([max(v, 1.0) for v in lags[level]])
        style, colour = LEVEL_STYLES[level]
        ax.step(xs, ys, where="post", linestyle=style, color=colour, linewidth=1.4, label=level)
    ax.axhline(0.95, color="0.5", linewidth=0.8, linestyle="-.")
    ax.text(1.1, 0.955, "p95", fontsize=7, color="0.3", va="bottom")
    ax.set_xscale("log")
    ax.set_xlabel("Synchronization lag (ms, log scale; values < 1 ms drawn at 1 ms)")
    ax.set_ylabel("Share of twin updates")
    ax.set_ylim(0, 1.02)
    ax.legend(title=NETWORK_LEVEL, loc="lower right")
    fig.tight_layout()
    return save(fig, out / "sync_lag_cdf.png")


def plot_message_loss(losses: dict[str, list[float]], configured: dict[str, float], out: Path) -> Path | None:
    levels = _levels_present(losses)
    if not levels:
        return None
    fig = Figure(figsize=(3.8, 2.8))
    ax = fig.subplots()
    _boxes(ax, [losses[level] for level in levels], levels)
    for index, level in enumerate(levels, start=1):
        if level in configured:
            ax.hlines(configured[level], index - 0.35, index + 0.35, colors="black", linestyles="--", linewidth=1)
    ax.plot([], [], "k--", linewidth=1, label="Configured loss")
    ax.legend(loc="upper left")
    ax.set_xlabel(NETWORK_LEVEL)
    ax.set_ylabel("Message loss per run (%)")
    ax.set_ylim(bottom=0)
    fig.tight_layout()
    return save(fig, out / "message_loss.png")


def plot_state_error(errors: dict[tuple[str, str], list[float]], out: Path) -> Path | None:
    keys = [(s, lv) for s in SCENARIOS for lv in LEVELS if errors.get((s, lv))]
    if not keys:
        return None
    fig = Figure(figsize=(7.2, 3.2))
    ax = fig.subplots()
    groups = [[max(v, STATE_ERROR_FLOOR_MM) for v in errors[key]] for key in keys]
    labels = [f"{s}\n{lv}" for s, lv in keys]
    ax.boxplot(
        groups,
        tick_labels=labels,
        widths=0.55,
        whis=(0, 100),
        medianprops={"color": "black"},
        boxprops={"color": "black"},
        whiskerprops={"color": "black"},
        capprops={"color": "black"},
    )
    ax.axhline(STATE_ERROR_MAX_TARGET_MM, color="black", linestyle="--", linewidth=1, label="S0 target: max 30 mm")
    ax.axhline(STATE_ERROR_MAE_TARGET_MM, color="0.4", linestyle=":", linewidth=1.2, label="S0 target: MAE 10 mm")
    ax.set_yscale("log")
    ax.set_ylabel("|h_true − h_twin| (mm, log scale)")
    ax.set_xlabel("Scenario and network level (whiskers: min and max; values < 0.1 mm drawn at 0.1 mm)")
    ax.legend(loc="upper left")
    fig.tight_layout()
    return save(fig, out / "state_error.png")


def plot_example(run: RunData, out: Path) -> Path | None:
    truth = run.rows("tank_groundtruth")
    if not truth:
        return None
    fig = Figure(figsize=(6.6, 3.6))
    top, bottom = fig.subplots(2, 1, sharex=True, gridspec_kw={"height_ratios": [3, 1]})
    _draw_levels(top, run, truth)
    _draw_events(top, bottom, run)
    xs, ys = pump_steps(truth)
    bottom.step(xs, ys, where="post", color="black", linewidth=1)
    bottom.set_yticks([0, 1], ["OFF", "ON"])
    bottom.set_ylim(-0.2, 1.2)
    bottom.set_ylabel("Pump")
    bottom.set_xlabel("Scenario time (s)")
    bottom.set_xlim(0, run.info.duration_s)
    fig.suptitle(f"{run.info.run_id} ({run.info.scenario_id}, {run.info.level} network, seed {run.info.seed})")
    fig.tight_layout()
    return save(fig, out / f"example_{run.info.run_id}.png")


def _draw_levels(ax, run: RunData, truth: list[dict[str, str]]) -> None:
    ax.plot(*series(truth, "level_m"), color="black", linewidth=1.3, label="True level")
    ax.plot(*series(run.rows("tank_telemetry"), "level_m"), color="0.55", linewidth=0.8, label="Measured level")
    ax.plot(
        *series(run.rows("twin_state"), "level_est_m"),
        color="black",
        linestyle="--",
        linewidth=0.9,
        label="Twin estimate",
    )
    ax.axhline(OVERFLOW_LIMIT_M, color="0.4", linestyle=":", linewidth=0.8)
    ax.axhline(DRY_RUN_LIMIT_M, color="0.4", linestyle=":", linewidth=0.8)
    ax.set_ylabel("Level (m)")
    ax.set_ylim(0, 2.0)
    ax.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=3, frameon=False)


def _draw_events(top, bottom, run: RunData) -> None:
    for kind, start, stop in fault_windows(run.rows("faults_events"), run.info.duration_s):
        for ax in (top, bottom):
            ax.axvspan(start, stop, facecolor="0.9", edgecolor="0.6", hatch="///", linewidth=0)
        top.text(
            start + 5,
            1.97,
            f"{FAULT_LABELS.get(kind, kind)} injected",
            fontsize=7,
            va="top",
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 1},
        )
    for kind, t_s in raised_alerts(run.rows("alerts")):
        width = 1.3 if kind in FAULT_ALERTS else 0.8
        top.axvline(t_s, color="black", linewidth=width)
        top.text(t_s + 5, 0.05, f"{kind} alert", fontsize=7, rotation=90, va="bottom")


def save(fig: Figure, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=DPI)
    return path


# ----- batch -----------------------------------------------------------------


def draw_batch(folder: Path, example_ids: list[str] | None = None) -> list[Path]:
    runs = load_runs(folder)
    metrics_dir = folder / METRICS_DIR_NAME
    out = folder / PLOTS_DIR_NAME
    written = [
        plot_detection_times(detection_times(read_csv(metrics_dir / "metrics_detections.csv")), out),
        plot_sync_lag(sync_lags(runs), out),
        plot_message_loss(
            message_losses(read_csv(metrics_dir / "metrics_runs.csv")),
            configured_loss(read_csv(folder / MANIFEST_NAME)),
            out,
        ),
        plot_state_error(state_errors_mm(runs), out),
    ]
    written.extend(plot_example(run, out) for run in select_examples(runs, example_ids))
    return [path for path in written if path is not None]


def select_examples(runs: list[RunData], example_ids: list[str] | None) -> list[RunData]:
    if not example_ids:
        return default_examples(runs)
    for run_id in example_ids:
        if not RUN_ID_PATTERN.fullmatch(run_id):
            raise ValueError(f"invalid run ID '{run_id}'")
    wanted = set(example_ids)
    return [run for run in runs if run.info.run_id in wanted]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draw the evaluation figures of a batch.")
    parser.add_argument("batch", help="Batch name, i.e. a folder in experiments/results")
    parser.add_argument("--example-runs", nargs="+", metavar="RUN_ID", help="Runs for the time-series figures")
    args = parser.parse_args(sys.argv[1:] if argv is None else argv)
    try:
        folder = batch_dir(args.batch)
        written = draw_batch(folder, args.example_runs)
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR: {exc}")
        return 1
    if not written:
        print(f"No figures drawn for batch {folder.name}; run export_runs.py and metrics.py first")
        return 1
    for path in written:
        print(f"Wrote {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
