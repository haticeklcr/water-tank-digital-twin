# Implementation and Originality – Role A (Simulator, Fault Injection, Relay, Experiment Runner)

> **Author:** Role A (Hatice Kılıçer) · **Status:** Draft for team review · **Basis:** the code on `main`, the pull request history and `DECISIONS.md`.
> This file is a working source for the *Implementation* and *Originality and Technical Contribution* sections of the final report. It describes how the Role A components are built. The models behind them and the reasons for their design are in `design_A.md`; the overall architecture and technology stack are described in Role C's part.

---

## 1. Overview

| Component | Folder | Responsibility | Modules | Code / test lines | Unit tests |
|---|---|---|---|---|---|
| Simulator | `services/simulator/` | Tank and sensor model, fault effects, 1 Hz telemetry and ground truth | `config`, `model`, `sensor`, `faults`, `messages`, `service` | 894 / 573 | 58 |
| Fault injection | `services/fault_injection/` | Scenario files, their validation and replay | `scenario`, `runner` | 493 / 315 | 51 |
| Network impairment relay | `services/network_impairment/` | Delay, jitter and loss on the telemetry stream; health check; live validation tools | `config`, `network`, `relay`, `health`; `validation/measure`, `validation/evaluate` | 967 / 435 | 41 |
| Experiment runner | `experiments/runner/` | Unattended execution of scenario batches with a run manifest | `plan`, `batch`, `manifest`, `shell`, `keep_awake` | 636 / 363 | 28 |

The three services are written in Python 3.12 and run in containers built from `python:3.12-slim`; the experiment runner runs on the host because it controls Docker Compose. The only third-party libraries are paho-mqtt 2.1.0 (MQTT client, callback API version 2) and PyYAML (configuration and scenario files). All model parameters are read from the shared `config/tank_params.yaml` (D-010), and connection settings come from environment variables (D-014), so the same code runs on the host and in containers.

A common pattern runs through all four components: every part that talks to the outside world (the MQTT client, the clock, the shell) is passed in as a small interface. The core logic can therefore be tested with fakes, and all 178 unit tests run in a few seconds without a broker or Docker.

## 2. Simulator

The `TankModel` integrates the mass balance with a fixed step of 1 s, the `SensorModel` turns the true state into a noisy reading, and the `FaultManager` changes the behaviour of both while a fault is active. The model and the sensor draw from two separate random generators seeded with the run seed and the run seed plus one, so the demand and the measurement noise are reproducible independently of each other.

The `SimulatorService` runs a real-time loop on a monotonic clock: each tick computes the next scheduled time from the previous one rather than from the current time, so the publication rate does not drift, and if the loop falls more than one period behind it skips the missed ticks with a warning instead of publishing a burst of messages. Each tick:

1. applies all pump and fault commands received since the last tick;
2. advances the model by one step and reads the sensor;
3. publishes `tank/telemetry/raw` (QoS 0) and `tank/groundtruth` (QoS 1) with the same sequence number;
4. publishes a `faults/events` message (QoS 1) for every fault that started or stopped in this tick, carrying the sequence number of the first affected telemetry message.

MQTT callbacks run on the client's network thread, so incoming commands are only validated and placed in a thread-safe queue; the simulation thread applies them at the start of the next tick. Invalid commands are logged and ignored instead of stopping the service.

## 3. Fault Injection

A scenario is a YAML file with a duration, network settings, calibration and evaluation seeds, and a list of fault events. `parse_scenario` rejects every inconsistency before a run starts: an unsupported schema version, events outside the duration, a second start of an active fault, a stop without a matching start, and seeds used twice within one scenario. `python -m fault_injection --validate` checks all files of the folder and also the seed rules across files: a seed may appear in several scenarios only with the same role and identical fault events (D-023).

The `ScenarioRunner` publishes the network settings as a retained `network/config` message at scenario time zero and then every fault event at its scheduled time. Before it disconnects, it waits until the broker has confirmed every message, so that the last `STOP` event of a scenario cannot be lost when the container exits. The command-line interface accepts only file names of the scenarios folder; any other path is rejected, which closed a path-traversal finding of SonarCloud. Distinct exit codes (2 for an invalid scenario, 3 for an unreachable broker) are recorded by the experiment runner in its manifest.

## 4. Network Impairment Relay

For every message on `tank/telemetry/raw`, the `ImpairmentModel` draws one number for the loss decision and one for the jitter, so the sequence of random numbers depends only on the number of messages and not on the settings. A forwarded message is scheduled for `max(arrival + delay, previous release time)`; this keeps the original order, as on a single TCP connection, even when jitter would otherwise let a later message overtake an earlier one. Scheduled messages wait in a priority queue (`heapq`) ordered by release time, and a dispatcher thread publishes them on `tank/telemetry` when they are due.

New settings arrive as retained `network/config` messages and apply to every following message; an invalid message is logged, counted and ignored, so a wrong command cannot stop the relay. The relay keeps counters of received, forwarded, dropped and queued messages and of applied and rejected settings, and logs them periodically.

Because a container that is merely running is not necessarily ready, the relay writes a heartbeat file only while it is subscribed to the broker and its dispatcher thread is alive. The Docker health check (`python -m impairment.health`) fails when the heartbeat is older than 15 s, and the simulator starts only after the relay reports healthy, so no telemetry is published before it can be forwarded.

The `validation` package measures the relay live: an observer subscribes to both topics, pairs the messages by sequence number, and `evaluate.py` compares loss, delay range, order and the effect of a settings change with criteria fixed before the measurement (D-022).

## 5. Experiment Runner

The runner builds the list of runs from the scenario files (`plan`), executes them one after another (`batch`) and records each attempt in a CSV manifest (`manifest`). All Docker commands go through a small `Shell` interface; the real implementation calls `subprocess`, and the tests replace it with a fake that records the commands and simulates failures, timeouts and interruptions. Before a batch, a preflight rebuilds the images, validates all scenarios and starts the infrastructure. For each run it clears the retained network settings, recreates the relay, twin and control service and then the simulator with the run seed, checks that the seed is set in the containers, replays the scenario and appends the result to the manifest. Runs that are already valid are skipped when the same command is repeated, the batch stops after three failures in a row, and on Windows the runner keeps the computer awake (D-024).

## 6. Quality Assurance

- **Tests.** 178 unit tests cover the model and sensor equations, fault effects and their timing, scenario validation and seed rules, loss and delay statistics of the relay, order preservation, the health check, and every status and exit code of the runner.
- **Static analysis.** Every pull request is analysed by SonarCloud, and every finding is fixed or justified in the pull request (D-020). Findings fixed in Role A code include the path traversal in scenario selection, cognitive complexity in the runner's command-line entry point, and exception tests with more than one call that could raise. ruff is used locally.
- **Reproducible builds.** Requirement files are locked with hashes, so a later rebuild installs exactly the same packages (D-017) [A9].
- **Review.** `main` is protected: every change goes through a pull request with at least one approval from another team member, and design decisions are recorded in `DECISIONS.md` and accepted by the affected roles.
- **Live checks.** Beyond unit tests, the relay was validated live (D-022), the whole stack was checked end to end, and the runner was checked with a pilot run before the long batches (D-024).

## 7. Originality and Technical Contribution

All Role A code was written for this project; no code was copied from other projects. Apart from the Python standard library, the components use only the MQTT client and the YAML parser; the broker, database and dashboard are off-the-shelf services configured by Role C. The technical contribution of Role A lies in four parts:

1. **A validated, reproducible network impairment relay.** Instead of a general emulator whose realized jitter can differ from its configuration [A7], the relay implements delay, jitter, loss and order preservation in a few hundred lines with a seeded random generator, can be reconfigured at runtime, and was validated against criteria fixed before the measurement. It impairs only the telemetry stream, so ground truth and commands stay reliable.
2. **Separation of fault requests and fault effects.** The simulator reports when a fault actually takes effect and which telemetry message is the first affected one. Detection times are measured from the change in the tank rather than from the request, which makes them exact to one telemetry period.
3. **An unattended, verifiable experiment runner.** Fresh services per run, a check that the seed reached the containers, a manifest of time windows that assigns stored data to runs, and resumable batches made 73 runs (about 23 h) possible without a single repeated run.
4. **Experiment design against biased results.** Scenario sets with separate calibration and evaluation seeds, paired seeds across network levels, and a validator that enforces these rules turn the team's agreement on how to evaluate (D-016, D-021, D-023) into checks that the tools apply automatically.

Following the classification of fault-injection approaches in [A6], the project uses simulation-based injection of emulated faults; the contribution is not a new detection method but a reproducible pipeline in which a model-based twin can be evaluated under controlled faults and network impairment.
