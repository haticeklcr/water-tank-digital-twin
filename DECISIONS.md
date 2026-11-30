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
| D-016 | 2026-11-30 | Fault scenario set v1 frozen; separate calibration and evaluation seeds | Proposed | A, B |
| D-017 | 2026-11-30 | Docker images install hash-locked, pre-built wheels only | Proposed | A, all |
| D-018 | 2026-11-30 | InfluxDB 2.7 as the time-series database | Proposed | C |
| D-019 | 2026-11-30 | Data model written by `influx_writer` | Proposed | C |
| D-020 | 2026-11-30 | SonarCloud runs on every pull request but does not block merging | Proposed | All |
| D-024 | 2026-11-30 | Twin state correction: scalar Kalman filter with pump-switch timing | Proposed | B |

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
- **Consequences:** Role A can test in containers without editing Role C's file and without merge conflicts.

## D-016 – Fault scenario set v1 frozen; separate calibration and evaluation seeds

- **Context:** If the faults are chosen or adjusted by the same team that tunes the detector, the evaluation can be biased [A2]. Running every scenario with a single seed would also always place the fault in the same phase of the control cycle.
- **Decision (proposed by A):** `experiments/scenarios/` defines scenario set v1 (S0 baseline, S1 leak, S2 stuck sensor, S3 pump failure) with fixed fault windows and magnitudes, frozen before detection thresholds are tuned. Each scenario has 3 calibration seeds and 5 evaluation seeds, unique across scenarios. Detection thresholds and windows (Role B) are tuned on calibration runs only; all reported results use evaluation runs only. Changes to set v1 require approval from A, B and C.
- **Rationale for magnitudes:** see `experiments/scenarios/README.md` (leak +50 % net decrease, stuck sensor 150 s, pump failure 400 s overlapping at least 200 s of pump-on time).
- **Consequences:** Results are less likely to be over-fitted to the evaluated runs, and different seeds place the faults in different phases of the control cycle. Requires acceptance by B.

## D-017 – Docker images install hash-locked, pre-built wheels only

- **Context:** SonarCloud flagged the Dockerfiles of PR #3: dependencies were pinned by version but not locked by content, and pip could build packages from source and run their setup scripts.
- **Decision (applied to Role A services, proposed for all):** Each service keeps `requirements.txt` for local development and adds `requirements.lock` with SHA-256 hashes of the Linux CPython 3.12 wheels (x86_64 and aarch64). Images run `pip install --no-cache-dir --require-hashes --only-binary=:all: -r requirements.lock`; a hash mismatch stops the build.
- **Consequences:** Images are reproducible and protected against tampered packages. When a dependency changes, both files must be updated; the regeneration steps are in `services/simulator/README.md`. Accepted by C on 2026-11-30; acceptance by B pending.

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
- **Consequences:** Code quality stays visible and reviewed without blocking merges. Requires acceptance by B.

## D-024 – Twin state correction: scalar Kalman filter with pump-switch timing

- **Context:** In Phase 1 the twin set its estimate to the measurement (`level_est = level_measured`). The estimate therefore carried the full sensor noise (5 mm), and the residual carried the noise of two measurements (σ ≈ √2 · 5 mm; noted by A in the PR #6 review). A fault such as a leak was also absorbed into the estimate at every step, so it appeared in the residual only with its per-step size (about 2 mm against about 7 mm of noise). *(D-021 to D-023 are used on Role A's open network branch.)*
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

