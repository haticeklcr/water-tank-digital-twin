# Related Work – Role A (Simulation, Fault Injection, Network Impairment)

> **Author:** Role A (Hatice Kılıçer) · **Status:** Draft for team review · **Basis:** Full text of all five papers.
> This file is a working source for the *Literature and Technical Background* section of the final report. Roles B and C add their own files (`related_work_B.md`, `related_work_C.md`); the sections are merged in Phase 6.

---

## 1. Scope

This part of the review covers the three areas that the simulation and fault-injection side of the project depends on:

1. **Process simulation of water tanks** – how tank dynamics and their faults are modelled.
2. **Fault injection in IoT systems** – how sensor, actuator and communication faults are reproduced in a controlled way.
3. **Digital twin synchronization under network impairment** – how delay and message loss affect the alignment between a physical system and its twin, and how this alignment is measured.

Twin estimation and fault-detection algorithms (Role B) and broker, storage and dashboard technologies (Role C) are reviewed separately.

---

## 2. Reviewed Works

### 2.1 [A1] Bouchra et al. (2026) – IIoT digital twin for remote water-level control

- **Problem.** Digital twin platforms are often proprietary and costly. The authors ask whether a low-cost, open-source architecture can keep a water reservoir and its twin synchronized well enough for supervisory control.
- **Approach.** A Siemens PLC regulates the level of a real reservoir with on-off hysteresis control. A Raspberry Pi gateway running Node-RED reads the PLC over OPC UA and publishes JSON messages over MQTT (QoS 1, TLS) to a cloud broker. A Unity3D application acts as the twin and can send setpoints back to the PLC.
- **Setup and data.** Several measurement campaigns with more than 33,000 messages at 1 Hz and 9.3 Hz. Clocks were synchronized with NTP to below 0.1 ms. Every message carries a monotonically increasing sequence number, so publisher and receiver logs are paired by sequence number and losses, duplicates and reordering can be detected.
- **Metrics.** Transport latency (median, P95, P99, maximum), loss, duplicates and reordering, and an estimated level-deviation bound (level-change rate multiplied by latency) compared with the controller's hysteresis band.
- **Findings.** In a 5226-message validation session the median latency was 44 ms (P95 49 ms, P99 78 ms), 99.20% of messages arrived within 100 ms, and there was no loss, duplication or reordering. Isolated peaks reached 923 ms. The estimated level deviation stayed within the 0.2% hysteresis band for 99.0% of messages. During the campaigns, two MQTT clients that shared the same client identifier caused about 49% message loss until unique identifiers were enforced.
- **Limitations (stated by the authors).** Robustness under degraded conditions (network or broker outages) was defined but not tested. A comparison with a local Mosquitto broker was not executed. The twin is data-driven: it displays measured values but does not run an independent physical model.
- **Relevance to our project.** This is the closest existing work to ours: water level, hysteresis control, MQTT and Node-RED. Its sequence-number pairing method matches our `seq` field and synchronization-lag measurement, and its client-identifier incident supports the unique client ID rule in `CONTRACT.md`. Most importantly, the two gaps the authors leave open are exactly what our project adds: **a twin that runs its own physical model**, and **experiments under controlled delay, loss and injected faults**.

### 2.2 [A2] Duarte et al. (2022) – Fault injection in an MQTT message broker

- **Problem.** Fault-tolerance mechanisms in IoT systems are rarely exercised under realistic faults, so it is unclear whether they actually work when needed.
- **Approach.** The authors instrument an open-source MQTT broker (Aedes) so that fault-injection rules can be attached to topics. Each rule applies operators to messages in transit: `map` (alter the value, e.g., a stuck or out-of-range reading), `randomDelay` (delay publication), `buffer` (hold messages and release them together) and `randomDrop` (drop messages with a given probability). The system under test is a Node-RED flow with and without self-healing nodes.
- **Setup and data.** Two scenarios based on air-quality sensor readings (120 replayed messages per experiment), each run in four variants: baseline, self-healing, fault injection, and fault injection with self-healing.
- **Metrics.** Behaviour of the system output, measured as the number of alarm-level state transitions, compared with the baseline.
- **Findings.** Injected faults such as a stuck sensor clearly destabilized the baseline system (148 state transitions versus 39 without faults), while the self-healing variant stayed close to its fault-free behaviour (27 versus 25). Some experiments were inconclusive because the injected faults did not change the baseline output enough, which the authors identify as a requirement for meaningful fault-injection experiments.
- **Limitations (stated by the authors).** The dataset was replayed in a simulated environment, so sporadic faults of a physical testbed (e.g., electromagnetic interference, network disruptions) are not covered. The injected faults were hand-picked with prior knowledge of the self-healing mechanisms, which may bias the results. Injecting faults at the broker limits which fault types can be reproduced.
- **Relevance to our project.** This is the direct precedent for our **network impairment relay** (D-008): an intermediate component that delays and drops messages on selected topics. It also supports our experimental design of comparing every degraded scenario against a fault-free baseline, and its lesson on inconclusive experiments guides our choice of fault magnitudes (they must be large enough to change system behaviour measurably).

### 2.3 [A3] Attarha and Förster (2024) – Realistic sensor fault models

- **Problem.** Fault-detection models in IoT are usually trained and tested on synthetic faulty data, because real faulty data are scarce. It is unclear whether common fault models represent real sensor failures.
- **Approach.** The authors model a sensor reading as `s = α·x + β + η`, where `α` is a gain, `β` a bias and `η` Gaussian noise. From this model they derive the standard fault types (drift, spike, bias, precision degradation, gain and stuck, where a stuck fault keeps the output constant) and propose a composite model that combines several fault factors at once.
- **Setup and data.** Real normal and faulty data from several sensor types used in air-monitoring applications; synthetic training sets generated with each fault model; anomaly-detection classifiers trained on synthetic data and tested on real faulty data.
- **Metrics.** Accuracy, precision and F1-score of the classifiers on real faulty data.
- **Findings.** Single-factor fault models do not reproduce real faulty behaviour well. Composite models that combine noise, bias and gain produced better detection performance on real faults.
- **Limitations.** Limited to a narrow set of environmental sensors.
- **Relevance to our project.** It provides the formal basis for our sensor model (Gaussian measurement noise, `level_noise_std_m`) and for the stuck-sensor fault (output frozen at its last value). It also gives an honest limitation for our report: our injected faults are single-factor synthetic faults, so detection results may be optimistic compared with real sensor failures.

### 2.4 [A4] Farias et al. (2018) – Sim3Tanks benchmark simulator

- **Problem.** Research on process control and fault diagnosis needs a realistic, reproducible process model with configurable faults and noise.
- **Approach.** A MATLAB/Simulink simulator of the three-tank benchmark: three interconnected tanks fed by two pumps, with level and flow sensors. Tank dynamics follow mass balance with flows between tanks. The simulator supports process noise, measurement noise and a fault vector with 21 configurable faults.
- **Fault model.** Faults are grouped into three classes: **actuator faults** (the pump delivers only a fraction of its nominal flow, down to total loss), **plant faults** (tank leakage and pipe clogging) and **sensor faults** (modelled as multiplicative attenuation of the measured value). Faults can be abrupt or incipient.
- **Setup.** Four demonstration scenarios: PID level and flow control, fault detection with an unscented Kalman filter and a generalized likelihood ratio test, fault isolation with Bayesian networks, and control reconfiguration.
- **Relevance to our project.** It is the reference for our tank model and parameter choices (D-010) and for our fault taxonomy. Our pump failure (`delivered_flow_ratio`) is an actuator fault in the Sim3Tanks sense, and our leak is a plant fault. Sim3Tanks models only multiplicative sensor faults; the authors note that fixed-value faults also occur in practice, which is the stuck-sensor case we add. Our tank is deliberately simpler (one tank instead of three) because our focus is on the IoT pipeline and synchronization rather than on multivariable control.
- **Note.** This is the only reference older than five years. It is included as the established benchmark for tank simulation.

### 2.5 [A5] Bellavista et al. (2024) – ODTE metric for digital twin entanglement

- **Problem.** Network QoS metrics (latency, jitter, packet loss) do not directly express how well a digital twin mirrors its physical twin for a given application.
- **Approach.** The authors propose the Overall Digital Twin Entanglement metric, `ODTE = T × R × A`, a value between 0 and 1:
  - **Timeliness (T):** the share of state updates, within a time window, whose age (physical event to twin update) is below a desired, application-specific bound.
  - **Reliability (R):** the ratio of received to expected state updates within the window.
  - **Availability (A):** the ratio of received to expected heartbeats, i.e., the up-time of the physical counterpart.
  The metric is computed in both directions (physical to digital, and digital to physical for commands).
- **Setup.** A four-node Kubernetes testbed with an Eclipse Mosquitto broker, emulated industrial machines publishing JSON over MQTT, Prometheus for monitoring and Chaos Mesh to inject latency and packet loss. Four scenarios are evaluated: baseline, physical reconfiguration (halved update rate), digital reconfiguration, and anomaly detection under added latency and packet loss.
- **Findings.** ODTE responds promptly to degraded network conditions and reconfigurations, and makes it possible to judge whether a deployment layer satisfies an application's timeliness requirement.
- **Relevance to our project.** Our two synchronization metrics map directly onto ODTE's components: **synchronization lag** corresponds to timeliness, and **message loss** (from `seq` gaps between `tank/telemetry/raw` and `tank/telemetry`) corresponds to reliability. This lets us place our metrics in an established framework. As an optional extension, an ODTE-style score can be computed from data we already store (proposal for the team, see Section 4).

---

## 3. Comparison with Our Project

| Aspect | [A1] Bouchra 2026 | [A2] Duarte 2022 | [A3] Attarha 2024 | [A4] Sim3Tanks 2018 | [A5] ODTE 2024 | **This project** |
|---|---|---|---|---|---|---|
| Domain | Water reservoir | Air-quality monitoring | Environmental sensors | Three-tank process | Industrial machines | Water tank |
| Physical process | Real reservoir | Replayed readings | Real sensors | Simulated | Emulated | Simulated |
| Twin runs a physical model | No (data-driven 3D) | – | – | Simulator only, no twin | Generic DT library | **Yes** |
| Feedback control | PLC hysteresis | – | – | PID | – | **Hysteresis** |
| Sensor faults | – | Yes (message level) | Yes (models) | Yes (multiplicative) | – | **Yes (stuck, noise)** |
| Actuator / plant faults | – | – | – | Yes | – | **Yes (pump failure, leak)** |
| Network delay and loss | Measured, not injected | Injected (broker) | – | – | Injected (Chaos Mesh) | **Injected (relay)** |
| Automatic fault detection | – | Self-healing reaction | Classifiers | UKF + GLR | – | **Residual-based** |
| Synchronization metrics | Latency, loss (`seq`) | – | – | – | Timeliness, reliability, availability | **Sync lag, message loss, state error** |
| Messaging | MQTT (cloud broker) | MQTT (Aedes) | – | – | MQTT (Mosquitto) | **MQTT (Mosquitto)** |
| Deployment | Raspberry Pi + cloud | Local | – | MATLAB | Kubernetes | **Docker Compose** |

**Positioning.** The reviewed works each cover part of our pipeline: a real water-level twin without fault or impairment experiments [A1], message-level fault injection without a physical process [A2], realistic sensor fault models [A3], a tank simulator with a rich fault model but no IoT twin [A4], and a synchronization metric evaluated under injected network faults [A5]. Our project combines these elements in one reproducible system: a simulated tank with physical, actuator and sensor faults, a model-based twin, controlled network impairment, and a quantitative evaluation of both synchronization quality and fault-detection performance.

---

## 4. Implications for Our Design

| Insight | Source | Action in our project |
|---|---|---|
| Pair publisher and receiver messages by sequence number, not by arrival order | [A1] | Already in `CONTRACT.md` (`seq`, `telemetry_seq`) |
| Every MQTT client needs a unique client ID; duplicates cause heavy message loss | [A1] | Already in `CONTRACT.md` Section 1 |
| Report latency percentiles (P95, P99, maximum), not only the mean | [A1], [A5] | Add P99 and maximum to the sync-lag metric (proposal for Role C) |
| Message-level delay and drop are a valid way to emulate network faults | [A2], [A5] | Supports D-008 (relay service) |
| Compare every degraded scenario with a fault-free baseline; faults must be strong enough to change the baseline output | [A2] | Phase 5 scenario matrix; leak and stuck magnitudes chosen accordingly |
| Model sensor readings with Gaussian noise; stuck faults freeze the output | [A3], [A4] | `sensor.level_noise_std_m`, `faults.stuck_sensor.mode: freeze_last_value` |
| Pump failure is an actuator fault expressed as a fraction of nominal flow; leakage is a plant fault | [A4] | `faults.pump_failure.delivered_flow_ratio`, `faults.leak` |
| Single-factor synthetic faults may overstate detection performance | [A3] | List as a limitation in the report |
| Faults chosen by the same team that designs the detector can bias the evaluation | [A2] | Fix fault scenarios and magnitudes in `experiments/scenarios/` before detection thresholds are tuned; list as a limitation |
| Synchronization can be summarized as timeliness × reliability | [A5] | Optional ODTE-style score from sync lag and `seq`-based loss (proposal for Roles B and C) |

---

## 5. References (IEEE)

[A1] A. Bouchra, F.-E. Labchiri, M. Tabaa, A. Ait Elmahjoub, Z. Hidila, A. Fentis, and A. Amana, "An IIoT-based digital twin architecture for remote supervisory water-level control: Design and latency evaluation," *IoT*, vol. 7, no. 4, Art. no. 90, 2026, doi: 10.3390/iot7040090.

[A2] M. Duarte, J. P. Dias, H. S. Ferreira, and A. Restivo, "Evaluation of IoT self-healing mechanisms using fault-injection in message brokers," in *Proc. 4th Int. Workshop Softw. Eng. Res. Pract. IoT (SERP4IoT)*, 2022, pp. 9–16, doi: 10.1145/3528227.3528567.

[A3] S. Attarha and A. Förster, "Sensing the unknowns: A study on data-driven sensor fault modeling and assessing its impact on fault detection for enhanced IoT reliability," in *Proc. 19th Wireless On-Demand Netw. Syst. Serv. Conf. (WONS)*, Chamonix, France, 2024, pp. 33–40, doi: 10.23919/WONS60642.2024.10449602.

[A4] A. O. Farias, G. A. C. Queiroz, I. V. Bessa, R. L. P. Medeiros, L. C. Cordeiro, and R. M. Palhares, "Sim3Tanks: A benchmark model simulator for process control and monitoring," *IEEE Access*, vol. 6, pp. 62234–62254, 2018, doi: 10.1109/ACCESS.2018.2874752.

[A5] P. Bellavista, N. Bicocchi, M. Fogli, C. Giannelli, M. Mamei, and M. Picone, "ODTE: A metric for digital twin entanglement," *IEEE Open J. Commun. Soc.*, vol. 5, pp. 2377–2390, 2024, doi: 10.1109/OJCOMS.2024.3385659.

### Backup references (verified, not used above)
- L. V. Çakır, S. Al-Shareeda, S. F. Oktuğ, M. Özdem, M. Broadbent, and B. Canberk, "How to synchronize digital twins? A communication performance analysis," in *Proc. IEEE 28th Int. Workshop Comput. Aided Model. Des. Commun. Links Netw. (CAMAD)*, 2023, pp. 123–127, doi: 10.1109/CAMAD59638.2023.10478422.
- L. Gómez-Coronel, I. Santos-Ruiz, L. Torres, F.-R. López-Estrada, S. Gómez-Peñate, and E. Escobar-Gómez, "Digital twin of a hydraulic system with leak diagnosis applications," *Processes*, vol. 11, no. 10, Art. no. 3009, 2023, doi: 10.3390/pr11103009. *(Suggested for Role B.)*
