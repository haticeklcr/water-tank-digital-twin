# Design Decisions

> Every decision that affects architecture, interfaces, parameters or methodology is recorded here. This log is the source for the *Design Decisions* section of the final report.
>
> **Status values:** `Proposed` (awaiting team approval) · `Accepted` · `Superseded by D-xxx` · `Open` (alternatives still under discussion)

| ID | Date | Title | Status | Owner |
|---|---|---|---|---|
| D-001 | 2026-11-29 | Phase 0 skeleton built by Role A | Accepted | A |
| D-002 | 2026-11-29 | Eclipse Mosquitto 2.0 in Docker Compose with a healthcheck | Accepted | A → C |
| D-003 | 2026-11-29 | Host MQTT port configurable through `.env` | Accepted | A → C |
| D-004 | 2026-11-29 | Separate ground-truth topic, hidden from the twin | Accepted | A |
| D-005 | 2026-11-29 | QoS 0 for telemetry, QoS 1 for commands, events and evaluation data | Accepted | All |
| D-006 | 2026-11-29 | Outflow is measured, leak flow is not | Accepted | A, B |
| D-007 | 2026-11-29 | Simulator publishes the authoritative fault start and end times | Accepted | A |
| D-008 | 2026-11-29 | Network impairment method | Accepted | A, C |
| D-009 | 2026-11-29 | Input used by the control service | Accepted | B |
| D-010 | 2026-11-29 | Shared tank parameters | Accepted | A, B |
| D-011 | 2026-11-29 | Sample data and mock publisher for independent development | Accepted | A |
| D-012 | 2026-11-29 | LF line endings enforced through `.gitattributes` | Accepted | A |
| D-013 | 2026-11-29 | Public repository so that branch protection is enforced | Accepted | All |
| D-014 | 2026-11-30 | Runtime configuration convention for all services | Accepted | A, all |
| D-015 | 2026-11-30 | Role A services run through a compose overlay until Role C integrates them | Accepted | A, C |
| D-016 | 2026-11-30 | Fault scenario set v1 frozen; separate calibration and evaluation seeds | Accepted | A, B |
| D-017 | 2026-11-30 | Docker images install hash-locked, pre-built wheels only | Accepted | A, all |
| D-018 | 2026-11-30 | InfluxDB 2.7 as the time-series database | Proposed | C |
| D-019 | 2026-11-30 | Data model written by `influx_writer` | Proposed | C |
| D-020 | 2026-11-30 | SonarCloud runs on every pull request but does not block merging | Accepted | All |
| D-021 | 2026-11-30 | Measurable objectives fixed before evaluation runs | Accepted | A, B |
| D-022 | 2026-11-30 | Network impairment model of the relay | Accepted | A, C |
| D-023 | 2026-11-30 | Network scenario set v2: every fault scenario at two network levels, paired seeds | Accepted | A, all |
| D-024 | 2026-12-04 | Experiment runner: fresh services per run, seed check, run manifest | Accepted | A, C |
| D-025 | 2026-12-04 | Twin state correction: scalar Kalman filter with pump-switch timing | Proposed | B |
| D-026 | 2026-12-04 | Dashboard: FlowFuse Dashboard 2.0 on Node-RED 5, flow kept in the repository | Proposed | C |
| D-027 | 2026-12-04 | Fault detection in the twin: signature checks in a fixed order, provisional thresholds | Proposed | B |

---

## D-001 – Phase 0 skeleton built by Role A

- **Context:** The working rules assign the repository skeleton to Role C. Role A had time available first and the team wanted to start without delay.
- **Decision:** Role A builds the Phase 0 skeleton. Ownership of the infrastructure files (`docker-compose.yml`, `mosquitto/`, `tools/`, `.env.example`) transfers to Role C when the Phase 0 pull request is merged. Role C reviews and approves that pull request.
- **Consequences:** Role C starts Phase 1 by owning files it did not write, so the review of the Phase 0 pull request must be thorough.

## D-002 – Eclipse Mosquitto 2.0 in Docker Compose with a healthcheck

- **Context:** All services communicate through one MQTT broker. Other services must not start before the broker accepts connections.
- **Decision:** Use the official `eclipse-mosquitto:2.0` image with a healthcheck that subscribes to `$SYS/broker/uptime`. Later services declare `depends_on: condition: service_healthy`.
- **Alternatives considered:** EMQX and HiveMQ CE offer more features (dashboards, clustering) but are heavier and unnecessary for a single-tank prototype.
- **Consequences:** Anonymous access is enabled for local development. This is listed as a security limitation in the report.

## D-003 – Host MQTT port configurable through `.env`

- **Context:** On Windows, Hyper-V/WSL can reserve port ranges that include 1883 (observed range `1815–1914`), so Docker cannot publish the port.
- **Decision:** `docker-compose.yml` publishes `${MQTT_PORT:-1883}:1883`. Each member sets `MQTT_PORT` in their own `.env`, which is not committed. Developer tools read the port from `.env`.
- **Consequences:** Containers always use `mosquitto:1883`; only host-side access changes per machine.

## D-004 – Separate ground-truth topic, hidden from the twin

- **Context:** State error and detection time must be measured against the true tank state, which a real system would not have.
- **Decision:** The simulator publishes `tank/groundtruth` alongside `tank/telemetry` with a matching sequence number. Only the evaluation pipeline (InfluxDB writer, analysis) uses it. The twin and the control service must not subscribe to it, and it bypasses network impairment.
- **Consequences:** Evaluation is objective; the twin's results stay realistic.

## D-005 – QoS levels

- **Context:** MQTT QoS 1 retransmits lost messages, which would hide the effect of packet loss.
- **Decision:** `tank/telemetry` and `twin/state` use QoS 0. Commands, alerts, fault messages, network configuration and ground truth use QoS 1. `network/config` is retained so late subscribers receive the current settings.
- **Consequences:** Packet-loss experiments measure real telemetry loss, while evaluation data and commands stay reliable.

## D-006 – Outflow is measured, leak flow is not

- **Context:** A real tank usually has a flow meter on the consumer outlet but no direct measurement of leaks.
- **Decision:** Telemetry includes `outflow_m3s` with sensor noise. The leak flow appears only in the ground truth.
- **Consequences:** The twin must infer leaks from the residual between measured and predicted level, which is the core of the detection method.

## D-007 – Simulator publishes the authoritative fault times

- **Context:** The moment a fault is requested and the moment it affects the tank can differ.
- **Decision:** The fault injection service sends requests on `faults/control`. The simulator publishes `faults/events` when the fault actually takes effect, including the first affected telemetry sequence number.
- **Consequences:** Fault detection time is computed from the true start of the fault.

## D-008 – Network impairment method

- **Context:** Experiments require configurable delay and packet loss on telemetry only.
- **Alternatives:**

| Option | Description | Advantages | Disadvantages |
|---|---|---|---|
| (a) Relay service | Simulator publishes to `tank/telemetry/raw`; a relay applies delay and loss and republishes to `tank/telemetry` | Works on Docker Desktop for Windows without extra privileges; affects telemetry only; delay and loss can be changed at runtime via `network/config` | Adds one extra hop and a small, measurable base latency |
| (b) `tc netem` | Linux traffic control inside a container | Realistic network-level impairment | Needs `NET_ADMIN`; affects all traffic of the container, including ground truth and commands; harder to change at runtime |
| (c) Inside the simulator | Simulator delays or drops messages before publishing | Simplest | Mixes the device model with the network model; harder to justify as a network experiment |

- **Proposal:** Option (a), with the relay's own base latency measured once under normal conditions and reported as part of the baseline.
- **Decision:** Option (a), relay service. Accepted by A and C on 2026-11-29 (PR #1).

## D-009 – Input used by the control service

- **Alternatives:** (1) measured level from `tank/telemetry`; (2) estimated level from `twin/state`.
- **Proposal:** Option (1), so that sensor faults affect control as in a real system and their consequences (threshold violations) can be measured.
- **Decision:** Option (1), measured level from `tank/telemetry`. Accepted by B on 2026-11-29 (PR #1).

## D-010 – Shared tank parameters

- **Decision:** All physical parameters and thresholds live in `config/tank_params.yaml`. Values in v0.1: tank area 1 m², height 2 m, inflow 2 L/s, pump flow 10 L/s, nominal outflow 6 L/s, hysteresis thresholds 0.6 m and 1.4 m, safety limits 0.2 m and 1.8 m.
- **Rationale:** With these values the level rises at about 6 mm/s with the pump on and falls at about 4 mm/s with it off, giving a full control cycle of roughly 5.5 minutes, which is observable during a live demo and long enough for detection windows.
- **Consequences:** Twin detection thresholds (`twin` section) are set by Role B in Phase 3.

## D-011 – Sample data and mock publisher

- **Decision:** `samples/` holds contract-compliant example messages for every topic, generated from the tank model. `tools/mock_publisher.py` replays them with live timestamps and sequence numbers and can validate all sample files.
- **Consequences:** Each role can develop and test without waiting for the services of other roles. Any contract change must update the matching sample file in the same pull request.

## D-012 – LF line endings

- **Context:** Files with Windows CRLF line endings can fail inside Linux containers.
- **Decision:** `.gitattributes` stores all text files with LF, except Windows scripts (`.ps1`, `.bat`).

## D-013 – Public repository so that branch protection is enforced

- **Context:** A `protect-main` ruleset was created (restrict deletions, require a pull request with 1 approval, block force pushes). GitHub does not enforce rulesets on private repositories owned by personal accounts; enforcement requires a paid GitHub Team organization.
- **Alternatives considered:** (1) keep the repository private and enforce the rules only by team agreement; (2) move to a paid GitHub Team organization; (3) make the repository public.
- **Decision:** Option 3. The repository is public and the ruleset is enforced: nobody can push directly to `main`, and every pull request needs at least one approval from another member before it can be merged.
- **Consequences:** The code is visible to others. Authorship is evidenced by the commit history and pull request timeline. No license file is added, so default copyright applies and reuse is not permitted. Secrets are never committed (`.env` is ignored).

## D-014 – Runtime configuration convention for all services

- **Context:** Six Python services are written by three members and run both on the host (development) and in containers. Inconsistent setting names would make `docker-compose.yml` hard to maintain.
- **Decision (proposed by A):** Every service reads `MQTT_HOST`, `MQTT_PORT`, `MQTT_CLIENT_ID` (equal to the service name), `LOG_LEVEL` and, if it needs shared parameters, `CONFIG_PATH`. In containers `MQTT_HOST=mosquitto`, `MQTT_PORT=1883`, and `./config` is mounted read-only at `/app/config`. Optional `RUN_DURATION_S` stops a service after a given time (`0` = run until stopped). Services log to stdout, handle SIGTERM for a clean shutdown, and run as a non-root user on `python:3.12-slim`.
- **Consequences:** The same code runs unchanged on the host and in Docker. Unique client IDs prevent the message loss reported in [A1]. Accepted by B (PR #3 review) and C on 2026-11-30.

## D-015 – Role A services run through a compose overlay until Role C integrates them

- **Context:** `docker-compose.yml` is owned by Role C (D-001), who is extending it in parallel.
- **Decision:** `services/simulator/compose.dev.yml` adds `simulator` and `network_impairment` on top of the main file (`docker compose -f docker-compose.yml -f services/simulator/compose.dev.yml up -d --build`). A ready-to-use snippet for the main file is in `services/simulator/README.md`. The overlay is deleted once Role C adds both services.
- **Consequences:** Role A can test in containers without editing Role C's file and without merge conflicts. The overlay was removed on 2026-12-04 after Role C added the services to `docker-compose.yml` (PR #7).

## D-016 – Fault scenario set v1 frozen; separate calibration and evaluation seeds

- **Context:** If the faults are chosen or adjusted by the same team that tunes the detector, the evaluation can be biased [A2]. Running every scenario with a single seed would also always place the fault in the same phase of the control cycle.
- **Decision (proposed by A):** `experiments/scenarios/` defines scenario set v1 (S0 baseline, S1 leak, S2 stuck sensor, S3 pump failure) with fixed fault windows and magnitudes, frozen before detection thresholds are tuned. Each scenario has 3 calibration seeds and 5 evaluation seeds, unique across scenarios. Detection thresholds and windows (Role B) are tuned on calibration runs only; all reported results use evaluation runs only. Changes to set v1 require approval from A, B and C.
- **Clarification (requested by B in the PR #4 review):** Seeds outside scenario set v1 (for example the default `42`) and the `samples/` and mock data may be used freely for development and debugging. Only the thresholds and windows that are finally reported are tuned on the calibration seeds alone, and they are frozen before any evaluation run.
- **Rationale for magnitudes:** see `experiments/scenarios/README.md` (leak +50 % net decrease, stuck sensor 150 s, pump failure 400 s overlapping at least 200 s of pump-on time).
- **Consequences:** Results are less likely to be over-fitted to the evaluated runs, and different seeds place the faults in different phases of the control cycle. Accepted by B on 2026-11-30 (PR #4 review).
- **Amendment (D-023, accepted on 2026-12-04):** the rule "unique across scenarios" is narrowed so that a network variant may reuse the seeds of the fault scenario it is based on.

## D-017 – Docker images install hash-locked, pre-built wheels only

- **Context:** SonarCloud flagged the Dockerfiles of PR #3: dependencies were pinned by version but not locked by content, and pip could build packages from source and run their setup scripts.
- **Decision (applied to Role A services, proposed for all):** Each service keeps `requirements.txt` for local development and adds `requirements.lock` with SHA-256 hashes of the Linux CPython 3.12 wheels (x86_64 and aarch64). Images run `pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock`; a hash mismatch stops the build.
- **Consequences:** Images are reproducible and protected against tampered packages. When a dependency changes, both files must be updated; the regeneration steps are in `services/simulator/README.md`. Accepted by C and B on 2026-11-30 (B: PR #4 review). Role B adds `requirements.lock` files for `twin` and `control` in her Phase 1 pull request.

## D-018 – InfluxDB 2.7 as the time-series database

- **Context:** Every contract topic must be stored for the dashboard history and for the evaluation in Phase 5. InfluxData announced that the `latest` tag of the official InfluxDB Docker image moves from InfluxDB 2 to InfluxDB 3 Core. The announced date differs between sources: 27 May 2026 in the community announcement (https://community.influxdata.com/t/influxdb-docker-latest-tag-is-changing-to-influxdb-3-core/58254) and 15 September 2026 on the documentation home page (https://docs.influxdata.com/). On 30 November 2026 Docker Hub (https://hub.docker.com/_/influxdb) still listed `latest` among the v2 tags. Because the target of `latest` can change at any time, the major version has to be chosen and pinned explicitly.
- **Alternatives:**

| Option | Advantages | Disadvantages |
|---|---|---|
| (a) InfluxDB 2.7 (`influxdb:2.7`) | Single container with a built-in web UI; automatic first-time setup through `DOCKER_INFLUXDB_INIT_*` variables; mature Python client and Node-RED nodes; no limit on querying historical ranges | Previous generation; queries in Flux or InfluxQL instead of SQL |
| (b) InfluxDB 3 Core (`influxdb:3-core`) | Current generation; SQL queries | Needs a separate container (InfluxDB 3 Explorer) for a UI; token created by a manual command; long historical range queries are an Enterprise feature; fewer client examples |

- **Decision:** Option (a). The image tag is pinned to `influxdb:2.7`. User, organization (`n22`), bucket (`water_tank`, infinite retention) and API token are created on first start from the local `.env` (D-003, D-013). A healthcheck (`influx ping`) lets dependent services wait with `condition: service_healthy`.
- **Consequences:** One extra container with a UI for inspecting raw data during development. The values in `.env.example` are local development credentials and are listed as a security limitation in the report. The setup variables only apply to an empty data volume; changing them later requires `docker compose down -v`, which deletes all stored data.

## D-019 – Data model written by `influx_writer`

- **Context:** Metrics in Phase 5 (state error, synchronization lag, message loss, detection time, false alarms) are computed from the stored data, so the mapping from MQTT messages to InfluxDB points must be fixed before experiments start. InfluxDB fixes the type of a field when it is first written, and two points with the same measurement, tag set and timestamp overwrite each other.
- **Decision:** `influx_writer` subscribes to all nine topics of `CONTRACT.md` Section 2 with the contract QoS and maps each message to one point:
  - **Measurement:** topic with `/` replaced by `_` (`tank/telemetry/raw` → `tank_telemetry_raw`).
  - **Time:** `ts × 10⁶ + (seq mod 10⁶)` in nanoseconds. Truncating to milliseconds returns the payload `ts` exactly; the offset prevents two messages with the same `ts` (e.g. two alerts in the same millisecond) from overwriting each other.
  - **Tags:** string values of `schema_version`, `source`, `tank_id`, `type`, `state`, `severity`, `event`, `action`, `command`, `reason`, `health`, `fault_id`.
  - **Fields:** every other payload field, plus `received_ts` (writer receive time, epoch ms).
  - **Types:** top-level `seq`, `missed_messages` and keys ending in `_seq`, `_ts`, `_ms`, `_count` are integers; every other number is a float. Booleans and strings are kept.
  - **Nested objects and lists:** `evidence` and `params` are flattened with `_` (values always float); lists of strings are joined with `,` and counted in `<key>_count` (`active_faults`, `active_faults_count`).
  - **Invalid messages:** invalid JSON, non-finite numbers or a missing envelope field are logged, counted and skipped.
- **Alternatives considered:** Storing the raw JSON payload as one string field (simple, but every query would need to parse JSON); using `seq` as a tag (avoids overwrites, but creates one series per message).
- **Consequences:** `tank_telemetry_raw` and `tank_telemetry` can be compared by `seq` to measure message loss, and `received_ts − ts` gives the delivery delay. Unknown fields are stored without code changes. The retained `network/config` message is delivered again when the writer reconnects; it has the same `ts` and `seq`, so it overwrites the existing point and only `received_ts` changes, which is why metrics use `ts` for this measurement. Details and the full topic table are in `services/influx_writer/README.md`.

## D-020 – SonarCloud runs on every pull request but does not block merging

- **Context:** SonarQube Cloud analyses every pull request and reports a quality gate. A false positive close to the submission deadline should not lock `main`. *(Note: D-018 and D-019 are reserved by Role C for InfluxDB decisions.)*
- **Decision (proposed by C, agreed by A):** The analysis runs on every pull request, but it is not a required status check in `protect-main`. Every finding is either fixed in the same pull request or explained in the pull request with a justification (for example, a security hotspot marked *Safe* in SonarQube Cloud with its reason).
- **Consequences:** Code quality stays visible and reviewed without blocking merges. Accepted by B on 2026-11-30 (PR #4 review).

## D-021 – Measurable objectives fixed before evaluation runs

- **Context:** The rubric (*Problem Definition and Objectives*) requires measurable objectives. Only a state error target had been proposed (open issue 8). If targets are set after the results are known, the evaluation loses its value; D-016 already separates calibration and evaluation runs for the same reason.
- **Decision (proposed by A, to be agreed with B):** The following targets are fixed before any evaluation run. They are checked on the evaluation seeds of each scenario (5 runs per scenario).

| Objective | Target | Scenarios |
|---|---|---|
| State error | MAE < 1 cm, max < 3 cm of `\|h_true − level_est_m\|`; normal network only, under degradation the error is a measured result (agreed by B, open issue 8) | S0 |
| Detection rate | All three fault types detected in 15 of 15 evaluation runs | S1–S3 |
| Leak detection time | Mean ≤ 60 s, max ≤ 90 s (includes the 30 s ramp) | S1 |
| Stuck sensor detection time | Mean ≤ 20 s, max ≤ 30 s | S2 |
| Pump failure detection time | Mean ≤ 30 s, max ≤ 60 s, measured from the first pump `ON` command inside the fault window | S3 |
| False alarms | 0 alerts in S0 (2.5 h, i.e. < 0.4 per hour); precision ≥ 0.9 | S0; S1–S3 |
| Synchronization lag, normal network | p95 < 100 ms | S0 |
| Degraded network | Detection rate stays 15 of 15 under N1; N2 is reported without a target | N1–N2 |

- **Rationale:** With the D-010 parameters a full leak adds 2 mm/s to the level decrease; with a sensor noise of 5 mm (`level_noise_std_m`), averaging over a 30 s window reduces the noise of the mean residual to about 0.9 mm, so detection within about 30 s after the ramp is feasible. A stuck sensor reduces the measurement variance to exactly zero. A failed pump turns an expected rise of about 6 mm/s into a fall of about 4 mm/s. In S3 the fault may start while the pump is off, and the pump may then stay off for up to about 200 s; a detection time measured from the fault start would mostly measure the control cycle, so the pump-failure target is measured from the first `ON` command inside the fault window. The conventional value `t_alert − t_fault_start` is reported as well.
- **Consequences:** The pump-failure measurement refines the detection-time definition and requires the agreement of C, who computes the metrics. Role B tunes detection only on calibration runs (D-016); if a target cannot be met, the shortfall is reported, not the target changed. Accepted by B on 2026-12-04. Clarification by B: alerts of type `OVERFLOW` and `DRY_RUN` report real threshold violations (S2 and S3 can cause them through the control loop, D-009), so they are not false alarms; `TELEMETRY_TIMEOUT` alerts are communication alerts and are counted separately. Precision is computed over the fault alerts `LEAK`, `STUCK_SENSOR` and `PUMP_FAILURE`. In S0 the target of 0 alerts applies to all alert types. Correction on 2026-12-04: the scenario column of the last row read "N1–N3"; only N1 and N2 exist (D-023), the target is unchanged. C confirmed on 2026-12-04 that every objective can be computed from the stored data, including the pump-failure time from the first `ON` command in the fault window (`faults/events`, `pump/command`, `alerts`).
- **Outcome (2026-12-05, evaluation batch `evaluation_normal-N1-N2`, 60 of 60 runs):** All objectives met. S0 state error MAE 0.82 mm, max 3.8 mm; 15 of 15 faults detected under the normal network, N1 and N2; leak mean 38.6 s, max 39.0 s; stuck sensor mean and max 3.0 s; pump failure from the first `ON` mean and max 16.0 s; 0 alerts in S0 and precision 1.0 at every network level; synchronization lag p95 3 ms. Details in `report/sections/evaluation_C.md`, Section 2.

## D-022 – Network impairment model of the relay

- **Context:** D-008 selected a relay between `tank/telemetry/raw` and `tank/telemetry`. `CONTRACT.md` §3.8 defines `delay_ms`, `jitter_ms` and `loss_pct` but not how the relay turns them into the fate of each message. Experiments must be reproducible, and the settings must be changeable at runtime (Phase 4 Definition of Done).
- **Decision (proposed by A):**

| Aspect | Rule |
|---|---|
| Scope | Only the `tank/telemetry/raw` → `tank/telemetry` stream is impaired. `tank/groundtruth`, `pump/command` and all other topics are not touched (D-004, D-005). |
| Loss | Each message is dropped independently with probability `loss_pct / 100` (Bernoulli). The decision is made when the message arrives at the relay. |
| Delay | Each forwarded message gets `d = delay_ms + u`, where `u` is drawn uniformly from `[−jitter_ms, +jitter_ms]`; `d` is clamped at 0. |
| Order | Messages leave in arrival order: release time = max(previous release time, arrival time + `d`). An MQTT connection runs over TCP and does not reorder messages, so the relay does not either. |
| Random numbers | One `random.Random` instance seeded with the string `network_impairment:<seed>`. `<seed>` is `RANDOM_SEED` if set, otherwise `simulation.random_seed` from `config/tank_params.yaml`. The same run seed drives the simulator and the relay, but the streams are independent. |
| Initial settings | The `network` section of `config/tank_params.yaml` (read through `CONFIG_PATH`), until a retained `network/config` message arrives. |
| Runtime changes | A valid `network/config` message replaces the settings for every message that arrives afterwards. Messages already waiting keep their release time. An invalid message (missing or non-numeric field, negative delay or jitter, `loss_pct` outside 0–100) is logged and ignored; the previous settings stay active. |
| Observability | The relay logs the active settings at startup and on every change (with `source` and `seq` of the message), and the counters `received`, `forwarded`, `dropped` and `queued`. |

- **Alternatives considered:** Gaussian jitter (unbounded, so it needs truncation, and `jitter_ms` would then mean a standard deviation instead of a range); burst loss with a Gilbert-Elliott model (more realistic for wireless links, but two extra parameters that the contract does not define; listed as a limitation); allowing reordering (not possible on a single TCP connection).
- **Note on order:** Telemetry arrives once per second. With the planned jitter ranges (±50 ms and ±150 ms) two messages can never swap, so the order rule does not change the measured delay distribution. It only guarantees correct behaviour for larger jitter values.
- **Validation (Step 4.5):** An observer subscribes to both topics and pairs messages by `seq`. Delay is the difference of the two arrival times at the same observer, so no clock synchronization is needed. Each setting runs for 600 s. Acceptance:
  - Order: `seq` on `tank/telemetry` never decreases.
  - Loss: the measured share of missing `seq` values lies within ±3 standard deviations of the binomial expectation, i.e. ±3·√(p(1−p)/n) (about ±2.7 percentage points for 5 % and ±3.7 for 10 % with n = 600).
  - Delay: mean delay minus the pass-through baseline lies within ±10 ms of `delay_ms`; every sample lies between `delay_ms − jitter_ms − 5` ms and `delay_ms + jitter_ms + 20` ms above the baseline.
  - Runtime change: a new `network/config` published during a run takes effect for the next telemetry message.
- **Consequences:** The relay gains a dependency on PyYAML (same pinned version as the simulator) and reads `CONFIG_PATH` and `RANDOM_SEED` like the simulator (D-014). Because Mosquitto keeps retained messages on disk (`persistence true`), the last `network/config` survives restarts; scenario runs republish it at `t = 0`, and the relay README documents how to clear it. Accepted by C on 2026-12-04.
- **Live validation (Step 4.5, 2026-11-30):** Each phase ran for 600 s at 1 Hz on Docker Desktop for Windows with the tool in `services/network_impairment/validation/`, which sets the levels through `fault_injection` (S0 scenarios of each level) and only observes MQTT. One criterion was added for the pass-through baseline, which the list above did not cover: p95 delay ≤ 20 ms (the 95th percentile rather than the maximum, so that single scheduling spikes of the host do not decide the result).
  - Run 1, observer on the Windows host (`localhost:11883`): 13 of 14 checks passed. N1 *delay range* failed: one of 564 samples was 140.0 ms above baseline (bound 145 ms). Root cause: relative to the 1 s publish grid, the observer received that raw message 18.7 ms later than its neighbours (host-side arrival spread −22.6 to +22.2 ms), so the delay was measured too short; the relay cannot release a message before its scheduled time. The thresholds were kept and the observer was moved into the Docker network.
  - Run 2, observer in the `wt-iot-net` network (`relay_validation_20261130T170505Z`): all 14 checks passed; raw arrival spread p99 0.7 ms (N1) and 0.8 ms (N2).
  - Correction (A, 2026-12-09): earlier versions of this entry gave 16 checks. The tool runs 14 (baseline 3, N1 4, N2 4, switch 3), as recorded in `summary.json` of the run; the results are unchanged.

| Phase | Delivered / sent | Loss (expected ± tolerance) | Mean delay above baseline | Observed delay range |
|---|---|---|---|---|
| Baseline (0, 0, 0 %) | 600 / 600 | 0.00 % | baseline itself: p95 1.1 ms, max 48.8 ms | – |
| N1 (200, 50, 5 %) | 572 / 600 | 4.67 % (5 ± 2.67) | 199.3 ms | 149.5–249.6 ms |
| N2 (500, 150, 10 %) | 525 / 600 | 12.50 % (10 ± 3.67) | 503.2 ms | 349.7–649.4 ms |
| Switch 0 → N2 during the run | – | – | first message after the switch 530.2 ms | all 56 later messages ≥ 353.2 ms |

- **Observation:** the pass-through baseline showed isolated spikes up to 48.8 ms (44.8 ms before the switch) while its p95 stayed at 1.1 ms. Their source (relay, broker or Docker Desktop scheduling) was not isolated; this is listed as a limitation. The per-message data stay in `experiments/results/` (not committed) and can be shared on request.
- **End-to-end check (2026-12-04, `main` at PR #8 with all seven services):** an observer in the Docker network recorded `twin/state` while `fault_injection` set the levels.

| Setting | Duration | Telemetry lost | Twin `missed_messages` | Twin `sync_lag_ms` mean / p95 / max / min |
|---|---|---|---|---|
| Normal (0, 0, 0 %) | 120 s | 0 of 119 | 0 | 2.5 / 3 / 3 / 2 ms |
| N1 (200, 50, 5 %) | 300 s | 21 of 299 (7.02 %, within 5 ± 3.78) | 21 | 203.8 / 247 / 270 / 154 ms |

  The twin counted exactly the messages that the relay dropped, and the control loop kept switching the pump under N1. The N1 maximum of 270 ms includes the broker hop from the relay to the twin; the relay's own bound in the validation above is 250 + 20 ms.

## D-023 – Network scenario set v2: every fault scenario at two network levels, paired seeds

- **Context:** The proposal promises experiments under normal and degraded network conditions, Phase 5 asks for a matrix of network levels and fault types, and D-021 sets a detection target under network level N1 for all three fault types. The first plan (two fault-free network scenarios and one leak scenario) could not measure that target.
- **Decision (proposed by A):** Scenario set v2 adds every v1 scenario at two network levels. Only the `network` block and the `fault_id` prefix differ from the base scenario; fault events, magnitudes and durations are identical. Set v1 is not changed.

| Level | `delay_ms` | `jitter_ms` | `loss_pct` | Scenarios | Files |
|---|---|---|---|---|---|
| Normal (v1) | 0 | 0 | 0 | S0, S1, S2, S3 | `s*_*.yaml` |
| N1 | 200 | 50 | 5.0 | N1-S0, N1-S1, N1-S2, N1-S3 | `n1_s*_*.yaml` |
| N2 | 500 | 150 | 10.0 | N2-S0, N2-S1, N2-S2, N2-S3 | `n2_s*_*.yaml` |

- **Paired seeds:** A network variant uses the same calibration and evaluation seeds as its base scenario (for example N1-S1 and N2-S1 use the seeds of S1). The same seed gives the same outflow variation and sensor noise and places the fault in the same phase of the control cycle, so the difference between paired runs is caused by the network (paired comparison). This amends D-016: a seed may appear in several scenarios only with the same role (calibration or evaluation) and the same fault events and duration. `python -m fault_injection --validate` checks this rule for the whole folder.
- **Rationale for the levels:** Both levels keep the delay plus jitter below the 1 s telemetry period, so messages cannot overtake each other and each message's synchronization lag stays measurable. N1 is a moderately degraded link; N2 is a strongly degraded link with half a telemetry period of mean delay. For comparison, [A1] measured a median latency of 44 ms with isolated peaks of 923 ms on a real cloud MQTT path. The levels are engineering choices for the experiment, not values taken from a standard.
- **Effort:** Evaluation runs (5 seeds) take about 6.4 h per network level (4600 s per seed), 12.8 h for N1 and N2 together, in addition to the v1 runs. Calibration runs of the network variants are optional; they are needed only if Role B tunes network-specific behaviour.
- **Alternatives considered:** (a) separate delay-only and loss-only levels (separates the two effects, but doubles the matrix; can be added later as new files); (b) new, unique seeds for the variants (keeps D-016 unchanged, but mixes the network effect with seed-to-seed variation); (c) only the fault-free scenarios and one leak scenario under degradation (cannot measure the D-021 target).
- **Consequences:** 8 new scenario files. Set v2 is frozen like v1 once accepted. The experiment runner (open issue 11) must start the simulator and the relay with the run seed. Accepted by A, B and C on 2026-12-04, including the amendment of D-016. C noted that the evaluation runs exceed 13 h in total, so the experiment runner must work unattended (open issue 11).

## D-024 – Experiment runner: fresh services per run, seed check, run manifest

- **Context:** Open issue 11: each evaluation run must use its own seed in the simulator and the relay, and the 60 evaluation runs take about 19 h (5 seeds × 4600 s per network level, three levels, D-023), so they must run unattended. InfluxDB stores the data without a run tag, and services such as the twin and the control loop keep state between runs.
- **Decision (proposed by A):** A host-side runner in `experiments/runner/` executes the runs of a batch one after another:
  - Before each run the retained `network/config` is cleared, `network_impairment`, `twin` and `control` are recreated with `RANDOM_SEED=<seed>`, then `simulator`. Every run therefore starts at `initial_level_m` with fresh twin and control state; Mosquitto, InfluxDB and `influx_writer` keep running.
  - The runner reads the environment of the simulator and relay containers and does not start a run whose seed was not applied.
  - `fault_injection` replays the scenario; a run is `ok` only if it exits with code 0 and lasted at least `duration_s`.
  - Every attempt appends a row to `experiments/results/<batch>/manifest.csv` with the run ID, the selection, the scenario settings, the wall-clock window and the status. Metric scripts use only rows with `status = ok`; scenario time `t = 0` is the `network/config` message from `fault_injection`, fault times come from `faults/events` (D-007).
  - Rerunning the same command resumes a batch; the batch stops after three failed runs in a row; on Windows the runner keeps the host awake.
- **Rationale:** Recreating the stateful services makes the runs independent of each other, so the 5 evaluation runs per scenario can be treated as repetitions. The seed check turns a silent configuration error (all runs with the default seed `42`) into a failed run. A manifest with time windows separates the runs without changing the InfluxDB data model (D-019).
- **Alternatives considered:** (a) a `run_id` tag written by `influx_writer` (changes D-019 and the contract, and the writer would have to learn the current run); (b) one long run with all scenarios after each other (twin and control state would carry over, and one failure would invalidate the whole batch); (c) running the runner in a container with the Docker socket mounted (more setup on Windows, no gain for a single host).
- **Limitations:** The simulator starts a few seconds before `fault_injection`, and this offset varies from run to run, so a seed fixes the random sequences but not their exact alignment with scenario time. The pairing of D-023 therefore holds statistically, not sample by sample.
- **Consequences:** Requires `RANDOM_SEED: ${RANDOM_SEED:-}` in the `environment` of `simulator` and `network_impairment` in `docker-compose.yml` (C, open issue 13); without a value the services fall back to `simulation.random_seed` as before. The metric scripts (C) select data by the manifest windows. Accepted by C on 2026-12-04 (PR #15, which also added the `RANDOM_SEED` lines).
- **Pilot run (2026-12-04, `main` at PR #15):** S1 with calibration seed 111 as batch `pilot` (not used for tuning). Preflight passed (build, validation of all scenarios, infrastructure); the run ended with status `ok` after 903.5 s; the simulator logged `Random seed: 111`; `fault_injection` published the network settings and the leak start and stop at 300 s and 600 s; after the batch the retained `network/config` was cleared and the relay restarted with the settings from `config/tank_params.yaml`. The simulator started 3.1 s before scenario time `t = 0`, the offset described under *Limitations*.

## D-025 – Twin state correction: scalar Kalman filter with pump-switch timing

- **Context:** In Phase 1 the twin set its estimate to the measurement (`level_est = level_measured`). The estimate therefore carried the full sensor noise (5 mm), and the residual carried the noise of two measurements (σ ≈ √2 · 5 mm; noted by A in the PR #6 review). A fault such as a leak was also absorbed into the estimate at every step, so it appeared in the residual only with its per-step size (about 2 mm against about 7 mm of noise). *(D-024 is the experiment runner of Role A.)*
- **Alternatives:**

| Option | Description | Advantages | Disadvantages |
|---|---|---|---|
| (a) No correction | `level_est = level_measured` (Phase 1) | Simplest | Estimate as noisy as the sensor; faults absorbed |
| (b) Complementary blend, hand-tuned gain | `level_est = level_pred + K · residual` with a chosen constant `K` | Simple | No justification for the value of `K`; same `K` after a telemetry gap as in steady state |
| (c) Steady-state Kalman gain | As (b), `K` computed once from the noise parameters | Justified value | Slow convergence after start and after gaps |
| (d) Scalar Kalman filter [B3] | Prediction variance grows with the elapsed time, gain recomputed for every message | Justified gain; fast start; trusts the measurement more after lost messages | Three more lines than (c) |

- **Decision:** Option (d). The twin keeps the estimate `x` and its variance `P`. For each telemetry message after `Δt` seconds:
  - Prediction: `x⁻` from the mass balance (unchanged from Phase 1), `P⁻ = P + q · Δt²` with `q = (outflow_noise_std_m3s / area_m2)²`, because the only uncertain model input is the measured outflow.
  - Update: `K = P⁻ / (P⁻ + r)` with `r = level_noise_std_m²`; `x = x⁻ + K · (z − x⁻)`; `P = (1 − K) · P⁻`.
  - Both variances come from `config/tank_params.yaml` (`sensor` section); no new parameter is introduced. With the v0.1 values the gain converges to **K ≈ 0.039**.
  - `residual_m` keeps its contract definition `z − x⁻` (CONTRACT 3.4).
- **Pump-switch timing (addition):** the twin stores each `pump/command` with its `ts` and splits the prediction at that time, so a switch inside a telemetry gap is applied only to the part of the interval after the command. Without this, a switch during lost messages was applied to the whole gap.
- **Development evidence** (not a reported result): `services/twin/dev/closed_loop_eval.py` runs Role A's tank and sensor models, the control service and the twin in one process for 1800 s with seed 42 (outside scenario set v1, as allowed by D-016). The leak column is the mean residual over the leak window 300–600 s (2 L/s, 30 s ramp, `--leak 300 600`).

| Variant | Command option | MAE of `\|h_true − level_est_m\|` | Max | Residual σ | Mean residual during the leak |
|---|---|---|---|---|---|
| (a) No correction | `--fixed-gain 1` | 4.1 mm | 17.8 mm | 7.4 mm | −1.9 mm |
| (b) Hand-tuned gain | `--fixed-gain 0.1` | 0.9 mm | 3.7 mm | 5.3 mm | −18.6 mm |
| (c) Steady-state gain | `--fixed-gain 0.0392` | 0.8 mm | 5.6 mm | 5.2 mm | −44.7 mm |
| **(d) Kalman** | *(default)* | **0.8 mm** | **3.3 mm** | **5.2 mm** | **−44.7 mm** |

  With 10 % telemetry loss (`--loss 0.1`), (d) reached MAE 1.0 mm and max 4.2 mm; applying each pump command to the whole next interval instead (`--loss 0.1 --ignore-switch-time`) gave max 28.7 mm. A live MQTT run of 120 s with the simulator and relay v0 gave MAE 0.87 mm and max 2.3 mm.
- **Consequences:**
  - The S0 state error target of D-021 (MAE < 1 cm, max < 3 cm) is expected to be met with a large margin; it is confirmed in the Phase 2 S0 run.
  - During an unmodelled fault the estimate follows the model, so it drifts away from the true level (about 5 cm during the S1 leak) while the residual grows. This is intended: the residual becomes the fault signal for Phase 3. State error is evaluated in fault-free runs only (D-021).
  - A pump command that reaches the simulator after its next step (delay above about 1 s) is applied one step later than the twin assumes; this affects only the Phase 4 runs with large delays and is reported as a limitation.
  - References: [B3] Kalman (1960) for the filter; [B6] Sayghe et al. (2026) for a Kalman-corrected twin of a water process whose innovation residual drives detection.
- **Correction (B, 2026-12-04, Phase 3):** The development tool used for the evidence above applied telemetry loss to the twin only; the control service still received every message. In the system the relay drops a message for both, because both subscribe to `tank/telemetry`. With the loss applied to both, a pump command always follows a telemetry message that the twin also received, so the row "10 % loss, switch timing ignored: max 28.7 mm" does not describe the real system and is withdrawn. The tool was also extended with network delay (D-022). This showed that splitting the prediction exactly at the command `ts` is slightly wrong: the simulator applies a command at its next step for the whole step, so under delay the twin switched the pump `delay` too late. The twin now moves the switch time back to the start of the step in which the command arrived (`switch_time_ms`; step length from `simulation.step_s`). Development evidence, scenario files S0, N1-S0 and N2-S0, seeds 1–20, `--scenario <id> --seeds 1-20` with and without `--raw-switch-time`:

| Network | Mean MAE, aligned switch time | Mean MAE, raw command ts | Largest error, aligned | Largest error, raw |
|---|---|---|---|---|
| Normal | 0.78 mm | 0.78 mm | 4.8 mm | 4.8 mm |
| N1 (200 ± 50 ms, 5 %) | 0.92 mm | 0.99 mm | 5.3 mm | 5.8 mm |
| N2 (500 ± 150 ms, 10 %) | 1.01 mm | 1.34 mm | 5.8 mm | 10.0 mm |

  Both variants meet the S0 target of D-021; the aligned switch time is kept. The other rows of the evidence table and the seed-42 command lines are unchanged.

## D-026 – Dashboard: FlowFuse Dashboard 2.0 on Node-RED 5, flow kept in the repository

- **Context:** The proposal names Node-RED for the dashboard (P8). The original dashboard package `node-red-dashboard` is marked on npm as no longer maintained and points to `@flowfuse/node-red-dashboard` or `node-red-contrib-uibuilder` as alternatives. The flow must be reproducible from the repository and editable by the team.
- **Alternatives:**

| Option | Advantages | Disadvantages |
|---|---|---|
| (a) `node-red-dashboard` (Dashboard 1) | Many examples | No longer maintained; built on AngularJS, which has reached end of life |
| (b) `@flowfuse/node-red-dashboard` (Dashboard 2.0) | Maintained successor named by the Dashboard 1 deprecation notice; chart, gauge and text widgets cover Phases 1 and 3 | Fewer examples than Dashboard 1 |
| (c) `node-red-contrib-uibuilder` | Full control over the page | Requires writing the front end in HTML/JavaScript ourselves |

- **Decision:** Option (b), version 1.38.0, on the official image `nodered/node-red:5.0.9-24` (Node-RED 5.0.9, Node.js 24). `package.json` and `package-lock.json` in `nodered/` pin both packages; the image installs them with `npm ci`, which checks the integrity hash of every package (the npm counterpart of D-017). `nodered/flows.json` is the source of truth: `./nodered` is mounted at `/flows` and `FLOWS=/flows/flows.json`, so a deploy in the editor writes directly into the repository file; runtime files stay in the named volume `nodered-data`. The broker node uses `${MQTT_HOST}` and `${MQTT_PORT}` (D-014). The dashboard only subscribes.
- **Consequences:** The dashboard is at `http://localhost:1880/dashboard`. The editor has no login and is meant for local development only (security limitation in the report). Threshold values shown in the gauge are copied from `config/tank_params.yaml` and have to be kept in sync manually.

## D-027 – Fault detection in the twin: signature checks in a fixed order, provisional thresholds

- **Context:** Phase 3 adds the alerts of CONTRACT 3.5 and the `health` field of `twin/state`. The twin sees only `tank/telemetry` and `pump/command` (D-004); the leak flow is not measured (D-006). With the Kalman correction of D-025 the residual `z − x⁻` stays at about 5 mm of noise without a fault and grows to a steady offset of about the per-step level error divided by the gain (K ≈ 0.039) during a fault. *(D-026 is the dashboard decision of Role C.)*
- **Signatures** (development runs, see below):

| Fault | What the twin sees | Residual |
|---|---|---|
| Leak (2 L/s) | Level changes 2 mm/s less than predicted, with the pump on or off | Mean −45 to −50 mm |
| Stuck sensor | Identical readings; the 5 mm noise disappears | About ±0.1 m; the sign depends on the pump state |
| Pump failure (0 %) | After an ON command the level falls about 4 mm/s instead of rising 6 mm/s | Mean −150 to −180 mm, up to −0.27 m |

- **Alternatives:**

| Option | Description | Advantages | Disadvantages |
|---|---|---|---|
| (a) One threshold on the residual | Alert when `\|r\|` exceeds a limit | Simplest | Cannot tell the three faults apart; a stuck sensor and a failed pump also produce a leak alert |
| (b) CUSUM on the residual [B4] | Accumulate the residual beyond a drift allowance | Fast for small persistent shifts | Still one signal for three faults; two parameters without a direct physical meaning |
| (c) Signature checks in a fixed order | One check per fault on the signal that only this fault changes; earlier checks suppress later ones | Tells the faults apart; every threshold has a physical meaning; uses the keys reserved in `config/tank_params.yaml` | More rules to test |

- **Decision:** Option (c), implemented in `services/twin/detection.py` without MQTT code, so recorded runs can be replayed offline. Checks for every received telemetry message, in this order:
  1. **STUCK_SENSOR:** all readings of the last `stuck_window_s` (at least 3) have a variance ≤ `stuck_variance_threshold_m2`. Readings at 0 m or at the tank height are clipped, not stuck, and are excluded.
  2. **PUMP_FAILURE:** at least `pump_check_window_s` after the pump ON command, the least-squares slope of the measured level since that command is below `pump_slope_tolerance_ratio` × the expected rise `(inflow + pump − nominal outflow) / area` (6 mm/s).
  3. **LEAK:** the mean residual over `residual_window_s` (at least half of the window received) is below `−leak_residual_threshold_m`. The check waits during the first `pump_check_window_s` after an ON command, when a failed pump looks the same, and keeps an active leak alert meanwhile. It is suppressed while a stuck-sensor or pump-failure alert is active.
  4. **OVERFLOW / DRY_RUN:** the measured level is at or beyond the safety limits of `config/tank_params.yaml`.
  5. **TELEMETRY_TIMEOUT:** no telemetry for more than `telemetry_timeout_s`; cleared by the next message.
  - An alert is raised as soon as its condition holds and cleared with the same `alert_id` after the condition has been absent for `clear_after_s`. When a stuck-sensor or pump-failure alert clears, the twin re-initialises its estimate from the next measurement, because the estimate followed the frozen reading or the wrong pump model during the fault.
  - `health` is `FAULT` while a LEAK, STUCK_SENSOR or PUMP_FAILURE alert is active, `SUSPECT` while only another alert is active, and `OK` otherwise.
  - **Prediction only during a stuck sensor:** while a STUCK_SENSOR alert is active, the twin skips the Kalman correction and keeps the model prediction, which uses the outflow reading that a stuck level sensor does not affect. Without this, the estimate followed the frozen reading. In S2 (seeds 1–20) the mean error of `level_est_m` during the fault window fell from 219.2 mm to 1.6 mm (largest error 509.2 mm → 7.1 mm); under N2 from 223.7 mm to 2.6 mm (513.7 mm → 11.7 mm). The control service still uses the measured level (D-009).
  - **Fixed before the calibration runs (D-016):** the residual, the estimate and the detection logic of this entry are frozen with the pull request that introduces it. Between the calibration and the evaluation runs only the values in the `twin` section of `config/tank_params.yaml` may change, so the calibration data represent the twin that is evaluated.
- **Provisional values** (`twin` section of `config/tank_params.yaml`): `residual_window_s` 30, `leak_residual_threshold_m` 0.015, `stuck_window_s` 4, `stuck_variance_threshold_m2` 1e-10, `pump_check_window_s` 15, `pump_slope_tolerance_ratio` 0.25, `clear_after_s` 10, `telemetry_timeout_s` 10. They come from development seeds 1–20 only. They are tuned on the calibration runs and frozen before any evaluation run (D-016); the frozen values and their evidence are added to this entry.
- **Frozen values (B, 2026-12-04, Step 3.5):** the provisional values above are frozen **unchanged** for the evaluation runs. Basis: the calibration batch `calibration_normal` (12 runs, normal network, seeds 101–103, 111–113, 121–123, 131–133, all `status = ok`), replayed offline with `services/twin/dev/calibrate.py calibration_normal`; the replay reproduced the live alerts of every run (12 of 12 runs: same number of RAISED alerts as in `alerts.csv`).

| Scenario | Runs | Missed | Unexpected fault alerts | Detection time (mean / max) | D-021 target |
|---|---|---|---|---|---|
| S0 | 3 | – | 0 (no alert of any type) | – | 0 alerts |
| S1 leak | 3 | 0 | 0 | 38.0 / 39.0 s | ≤ 60 / 90 s |
| S2 stuck sensor | 3 | 0 | 0 | 3.0 / 3.0 s | ≤ 20 / 30 s |
| S3 pump failure | 3 | 0 | 0 | 16.0 / 16.0 s from the first ON | ≤ 30 / 60 s |

  S3 also raised one DRY_RUN per run, each confirmed by the ground truth (the tank ran dry with the failed pump). The state error in S0 (Role C's `analysis/metrics.py`) was 0.78 mm mean, 3.1 mm largest (target < 10 mm / < 30 mm).

  **Margins** (one setting swept at a time with `--sweep`, the others at their values; "works" = 0 missed and 0 unexpected alerts in all 12 runs and the D-021 times met):

| Setting | Value | Range that works | Fails at | Why this value |
|---|---|---|---|---|
| `leak_residual_threshold_m` | 0.015 | 0.004 – 0.040 | 0.045 (mean 84 s > 60 s) | The most negative fault-free 30 s mean residual in all runs was −3.2 mm, so 15 mm is about 4.7 times the worst noise, while detection stays at 38 s, 22 s inside the target |
| `residual_window_s` | 30 | 10 – 60 | – | Middle of the range; 60 s brings the leak time to 50 s, close to the target |
| `pump_check_window_s` | 15 | 10 – 30 | 5 (unexpected alerts in S1 and S3) | Clear of the failing value, detection 16 s of 30 s |
| `pump_slope_tolerance_ratio` | 0.25 | 0.25 – 0.5 | 0.0 (S3), 0.6 (S1) | Limit 1.5 mm/s: 5.5 mm/s above a failed pump (−4 mm/s), 2.5 mm/s below a pump with a leak (+4 mm/s) |
| `stuck_window_s` | 4 | 3 – 10 | 2 (an unexpected alert in S2) | One step clear of the smallest working value |
| `clear_after_s` | 10 | 3 – 20 | – | No effect on detection; kept |
| `stuck_variance_threshold_m2`, `telemetry_timeout_s` | 1e-10, 10 | not swept | – | A stuck reading repeats exactly (readings have 0.1 mm resolution); no timeout occurred, and 9 lost messages in a row would be needed at 10 % loss |

  The calibration runs use the normal network only; behaviour under N1 and N2 rests on the development runs above. From this entry on, the residual, estimate, detection logic and these values are fixed until the evaluation batch is complete.
- **Development evidence** (not a reported result; seeds 1–20, which do not overlap with the calibration seeds 101–133 or the evaluation seeds 201–235 of scenario sets v1 and v2; the tool refuses seeds 100–299): `services/twin/dev/closed_loop_eval.py --scenario <id> --seeds 1-20` runs Role A's tank, sensor and fault models, the control service, the twin and the detector in one process with the fault windows and network settings of the scenario files, but with development seeds 1–20 (outside scenario sets v1 and v2). Loss and delay are applied to the telemetry of both the twin and the control service, as in the relay. Detection time is measured from the fault start, for the pump failure from the first ON command in the fault window (D-021).

| Network | S0 alerts | LEAK (mean / max) | STUCK_SENSOR (mean / max) | PUMP_FAILURE (mean / max) | Missed | Other alerts |
|---|---|---|---|---|---|---|
| Normal | 0 | 38.0 / 40.0 s | 3.0 / 3.0 s | 15.0 / 15.0 s | 0 of 60 | DRY_RUN in every S3 run |
| N1 | 0 | 38.2 / 41.2 s | 3.2 / 4.2 s | 16.0 / 16.1 s | 0 of 60 | Same |
| N2 | 0 | 38.5 / 40.6 s | 3.4 / 4.6 s | 16.0 / 17.1 s | 0 of 60 | Same |

  The DRY_RUN alerts are real threshold violations: with the pump failed, the tank runs dry (D-021 clarification). Each fault alert was raised once per run and cleared after the fault ended.
- **Consequences:**
  - All three fault types are detected well inside the D-021 targets in development; the calibration runs add network delay and the seeds of scenario set v1.
  - The control service still follows the frozen reading during a stuck sensor (D-009); the twin's alert does not change the pump command. A fallback to the twin estimate would change D-009 and needs a team decision.
  - A stuck sensor at exactly the tank height or at 0 m is not detected (the reading is then indistinguishable from a clipped one); the overflow or dry-run alert covers these cases.
  - References: [B2] Isermann (2005) for residual-based detection and fault isolation by signatures; [B4] Page (1954) for CUSUM as the rejected alternative (b).
