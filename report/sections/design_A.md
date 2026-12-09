# System Design and Methodology – Role A (Simulation, Fault Injection, Network Impairment)

> **Author:** Role A (Hatice Kılıçer) · **Status:** Draft for team review · **Basis:** `DECISIONS.md`, `CONTRACT.md`, `config/tank_params.yaml` and the service code on `main`.
> This file is a working source for the *System Design and Methodology* section of the final report. Roles B and C describe the twin, control, storage and dashboard in their own files; the sections are merged in Phase 6. References `[A1]`–`[A5]` are listed in `related_work_A.md` and `report/references.bib`.

---

## 1. Scope and Position in the Architecture

Role A provides the parts of the system that stand in for the physical world and for the network: a tank simulator with a sensor model, a fault injection service that replays experiment scenarios, and a relay that impairs the telemetry stream. All services exchange JSON messages over an Eclipse Mosquitto broker and run in Docker Compose (D-002, D-014).

| Topic | Publisher | Purpose |
|---|---|---|
| `tank/telemetry/raw` | simulator | Noisy sensor readings, 1 Hz, before the network |
| `tank/telemetry` | network_impairment | The same readings after delay and loss; the only sensor input of the twin and the control service |
| `tank/groundtruth` | simulator | True state with the same `seq` as the telemetry; used only for evaluation |
| `faults/control` | fault_injection | Requests to start or stop a fault |
| `faults/events` | simulator | The moment a fault actually takes effect |
| `network/config` | fault_injection | Delay, jitter and loss of the relay (retained) |

Two separations shape the design. First, the true tank state is published on its own topic that the twin and the control service must not subscribe to (D-004), so the twin works only with what a real deployment would observe while the evaluation can still compare it with the truth. Second, a fault request and its effect are different events: the fault injection service asks for a fault, and the simulator reports when it was applied, together with the first affected telemetry sequence number (D-007). Detection times are therefore measured from the moment the tank changed, not from the moment the request was sent. The pump failure is the exception: a failed pump has no effect while it is off, so its detection time is measured from the first pump `ON` command inside the fault window, and the time from the fault start is reported as well (D-021).

## 2. Tank Model

The simulator models a single open tank with a constant inflow, a pump, a consumer outflow and an optional leak. The level follows the mass balance

dh/dt = (Q_in + Q_pump − Q_out − Q_leak) / A,

which is integrated with an explicit Euler step of 1 s. The parameters are shared by all services through `config/tank_params.yaml` (D-010):

| Parameter | Value |
|---|---|
| Cross-section A | 1.0 m² |
| Height | 2.0 m, initial level 1.0 m |
| Inflow Q_in | 2 L/s (constant) |
| Pump flow Q_pump | 10 L/s when the pump is on |
| Outflow Q_out | 6 L/s mean, standard deviation 0.5 L/s per step |
| Hysteresis thresholds (control) | pump on below 0.6 m, off above 1.4 m |
| Safety limits | dry run at 0.2 m, overflow at 1.8 m |

With these values the level rises by about 6 mm/s while the pump runs and falls by about 4 mm/s while it is off. Between the two thresholds this gives a control cycle of roughly 5.5 minutes (133 s filling, 200 s draining), which is slow enough to observe in a live demonstration and long enough for detection windows of several tens of seconds.

The outflow represents consumer demand. It is drawn from a Gaussian distribution at every step and limited to non-negative values, so consecutive runs with different seeds differ in the timing of the control cycle. Because the outflow does not depend on the level, the right-hand side of the mass balance is constant within a step and the Euler step introduces no integration error; the only discretization is that flows change once per second. The level is limited to the physical range of the tank, and when the tank is close to empty the outflow and the leak are scaled down to the water that is actually available. The ground truth carries two flags, `overflow` and `dry_run`, which mark violations of the safety limits for the threshold-violation metric.

The model is deliberately simpler than the three-tank benchmark Sim3Tanks [A4], from which the fault classes in Section 4 are taken: one tank is enough to exercise the IoT pipeline, the twin and the control loop, which are the focus of this project.

## 3. Sensor Model

The simulator publishes what a real device would report, not the true state. Following the additive noise model of [A3], the level reading is the true level plus Gaussian noise with a standard deviation of 5 mm, limited to the sensor range of 0–2 m. The outflow reading carries Gaussian noise with a standard deviation of 0.2 L/s. The pump state is reported as commanded.

The leak flow is not measured (D-006). A real tank usually has a flow meter on the consumer outlet but no direct measurement of a leak, so the twin has to infer a leak from the difference between the measured level and the level its model predicts. This residual is the basis of the detection method of Role B. The true leak flow is available only in `tank/groundtruth`.

The model and the sensor draw from two independent random streams derived from the run seed, so the same seed reproduces both the demand and the noise. The seed is set per run through `RANDOM_SEED` and logged at startup.

## 4. Fault Models

The project injects one fault of each class in the taxonomy of [A4]: a plant fault, a sensor fault and an actuator fault. Default magnitudes are defined in `config/tank_params.yaml`; a scenario may override them.

| Fault | Class | Model | Effect with the default parameters |
|---|---|---|---|
| Leak | Plant | An additional outflow that ramps linearly from 0 to 2 L/s within 30 s, then stays constant until the fault stops | The net level decrease with the pump off grows from 4 mm/s to 6 mm/s (+50 %) |
| Stuck sensor | Sensor | The level reading freezes at its last value; the outflow reading and the true tank are not affected | The reported level stays constant while the true level keeps changing |
| Pump failure | Actuator | The pump delivers a fraction of its nominal flow; the scenarios use 0 % | With the pump commanded on, the level falls by about 4 mm/s instead of rising by 6 mm/s |

The leak ramps up instead of appearing abruptly because incipient faults are harder to detect and closer to a developing leak [A4]; its magnitude is large enough to change the system behaviour measurably, which [A2] identifies as a requirement for conclusive fault-injection experiments. The stuck sensor is the fixed-value fault that [A3] describes and that Sim3Tanks, with its purely multiplicative sensor faults, does not cover [A4]. It removes the measurement noise entirely, and because the control service reads the frozen value, it can also cause a threshold violation. The pump failure keeps the pump state reported as "on", so it cannot be seen in the commanded state, only in the level trend.

Faults are requested on `faults/control` and applied at the next simulation step. When a fault starts or stops, the simulator publishes a `faults/events` message with the first affected telemetry sequence number and the list of active faults in the ground truth changes accordingly. These messages are the reference for all detection-time measurements (D-007).

## 5. Network Impairment Model

Delay and loss are applied by a relay between `tank/telemetry/raw` and `tank/telemetry` (D-008), in the same way as message-level fault injection at a broker [A2] and the network emulation used to evaluate digital twin entanglement [A5]. Two alternatives were rejected: Linux traffic control (`tc netem`) needs the `NET_ADMIN` capability, affects all traffic of a container including ground truth and commands, is harder to change at runtime, and its realized jitter can differ from the configured value [A7]; impairing messages inside the simulator would mix the device model with the network model. Only the telemetry stream is impaired; ground truth, pump commands and all other topics are not touched, so the evaluation data and the control commands stay reliable. Telemetry uses MQTT QoS 0 so that a dropped message is not retransmitted and the loss reaches the twin (D-005).

The relay turns the three settings of `network/config` into the fate of each message (D-022):

| Aspect | Rule |
|---|---|
| Loss | Each message is dropped independently with probability `loss_pct / 100` (Bernoulli) |
| Delay | Each forwarded message is delayed by `delay_ms` plus a value drawn uniformly from [−`jitter_ms`, +`jitter_ms`], limited at 0 |
| Order | Messages leave in arrival order, as on a single TCP connection |
| Random numbers | One random stream seeded from the run seed, independent of the simulator's streams |
| Runtime changes | A new retained `network/config` message applies to every following message; an invalid message is logged and ignored |

The relay was validated live against acceptance criteria fixed before the measurement. An observer subscribed to both topics, paired the messages by `seq` and measured the delay as the difference of the two arrival times, so no clock synchronization was needed. In the first run the observer ran on the Windows host; one of 14 checks failed because the host port forwarding added up to about 22 ms of arrival spread, which made one delay sample appear too short. The thresholds were kept and the observer was moved into the Docker network, where all 14 checks passed. Both runs are recorded in D-022.

| Setting | Messages delivered | Loss | Mean delay above the pass-through baseline | Delay range |
|---|---|---|---|---|
| Pass-through | 600 of 600 | 0.00 % | baseline: p95 1.1 ms | – |
| N1: 200 ± 50 ms, 5 % | 572 of 600 | 4.67 % | 199.3 ms | 149.5–249.6 ms |
| N2: 500 ± 150 ms, 10 % | 525 of 600 | 12.50 % | 503.2 ms | 349.7–649.4 ms |

Both loss values lie within three standard deviations of the binomial expectation, and a change of the settings during a run took effect for the next message. In an end-to-end check with all services, the twin reported a synchronization lag with a p95 of 3 ms on the normal network and a mean of 203.8 ms (p95 247 ms) under N1, and it counted exactly the 21 messages that the relay had dropped.

## 6. Scenario Design

Experiments are defined as scenario files in `experiments/scenarios/`, which the fault injection service replays: at `t = 0` it publishes the network settings, then each fault start and stop at its scheduled time. Scenario set v1 contains one baseline and one scenario per fault class (D-016):

| ID | Fault | Window | Duration | Purpose |
|---|---|---|---|---|
| S0 | None | – | 1800 s | False alarm rate, steady-state error and lag; reference for all other scenarios |
| S1 | Leak, ramp to 2 L/s in 30 s | 300–600 s | 900 s | Detection of an incipient plant fault, and whether the alert clears after the repair |
| S2 | Stuck level sensor | 300–450 s | 900 s | The true level changes by 0.6–0.9 m while the reading is frozen |
| S3 | Pump failure, 0 % delivered flow | 300–700 s | 1000 s | The window overlaps a pump-on period for at least 200 s regardless of the cycle phase |

Each fault window is followed by a fault-free period, so the evaluation can also check whether alerts clear and whether false alarms follow. Set v2 repeats every v1 scenario at two network levels, N1 (200 ± 50 ms, 5 % loss) and N2 (500 ± 150 ms, 10 % loss), with identical fault events (D-023). Both levels keep the delay plus jitter below the 1 s telemetry period, so messages cannot overtake each other and the lag of each message remains measurable. They are engineering choices for the experiment rather than values from a standard; for comparison, [A1] measured a median latency of 44 ms with isolated peaks of 923 ms on a real cloud MQTT path.

Every scenario has 3 calibration seeds and 5 evaluation seeds. Detection thresholds and windows are tuned on calibration runs only and frozen before any evaluation run, so the reported results are not fitted to the runs they are computed on; this also addresses the bias of faults chosen by the same team that designs the detector, which [A2] points out. Different seeds place the fault in different phases of the control cycle. A network variant reuses the seeds of its base scenario, so paired runs share the same demand and noise and their difference is caused by the network (paired comparison). The scenario sets were frozen before tuning, and the measurable objectives — state error, detection rate and time per fault type, false alarms and synchronization lag — were fixed before any evaluation run (D-021). `python -m fault_injection --validate` checks every scenario file and the seed rules.

## 7. Experiment Procedure

The runs are executed one after another by a runner on the host (`experiments/runner/`, D-024), so that a batch of several hours needs no supervision. Before a batch it rebuilds the images, validates all scenario files and the seed rules, and starts the broker and the database. Each run then follows the same steps:

1. The retained `network/config` is cleared, so the relay starts with the normal-network values from `config/tank_params.yaml` instead of the previous run's settings.
2. The relay, the twin and the control service are recreated with `RANDOM_SEED` set to the run seed, followed by the simulator. Every run therefore starts at the initial level of 1.0 m with fresh twin and control state, and the runs can be treated as independent repetitions.
3. The runner reads the environment of the simulator and relay containers and does not start the run if the seed is missing, so a configuration error cannot silently produce runs with the default seed.
4. The fault injection service replays the scenario. A run counts as valid only if it exits normally and lasts at least the scenario duration.
5. One row is appended to a manifest with the run identifier, the scenario, the seed, the network settings, the wall-clock window and the status.

The data stored in InfluxDB carry no run identifier; the manifest windows assign them to runs. Within a window, scenario time `t = 0` is the `network/config` message of the fault injection service, and fault times come from `faults/events` (Section 1). A batch can be resumed with the same command, which skips the runs that are already valid, and it stops after three failed runs in a row. On Windows the runner also keeps the host from going to sleep.

A pilot run of S1 with seed 111 on the complete stack confirmed the procedure: the run was valid after 903.5 s, the simulator reported the run seed, the leak started and stopped at 300 s and 600 s of scenario time, and the relay returned to the normal network after the batch.

Detection thresholds are tuned on the 12 calibration runs of the normal network (S0–S3, 3 seeds each, about 4 h) and frozen before the 60 evaluation runs (S0–S3 at the normal network, N1 and N2, 5 seeds each, about 20 h), as required by D-016.

## 8. Limitations (Role A)

- **Model fidelity.** The tank is a single, linear mass balance with demand-driven outflow and a 1 s time step. Faults and pump switches take effect at step boundaries, and gravity-driven outflow, pipe dynamics and multiple tanks are not modelled [A4].
- **Synthetic faults.** Each fault is a single-factor model with fixed magnitude. Real sensor failures often combine noise, bias and gain changes, so detection results on synthetic faults may be optimistic [A3].
- **Alignment of random sequences.** The simulator starts a few seconds before scenario time `t = 0` (3.1 s in the pilot run), and the offset varies from run to run. A seed therefore fixes the demand and noise sequences but not their exact position relative to the fault window, so paired runs (D-023) are comparable statistically rather than sample by sample (D-024).
- **Network model.** Loss is independent per message (no bursts, as a Gilbert-Elliott model would produce [A8]), jitter is uniform and bounded, and only the telemetry stream is impaired. Delay and loss are drawn independently, whereas measurements on real networks show them to be strongly correlated [A10]. The pass-through baseline showed isolated delay spikes of up to 48.8 ms whose source (relay, broker or Docker Desktop scheduling) was not isolated (D-022).
