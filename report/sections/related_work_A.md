# Related Work – Role A (Simulation, Fault Injection, Network Impairment)

> **Author:** Role A (Hatice Kılıçer) · **Status:** Draft for team review · **Basis:** Full text of all ten papers ([A1]–[A10]).
> This file is a working source for the *Literature and Technical Background* section of the final report. Roles B and C add their own files (`related_work_B.md`, `related_work_C.md`); the sections are merged in Phase 6.

---

## 1. Scope

This part of the review covers the three areas that the simulation and fault-injection side of the project depends on:

1. **Process simulation of water tanks** – how tank dynamics and their faults are modelled.
2. **Fault injection in IoT systems** – how sensor, actuator and communication faults are reproduced in a controlled way.
3. **Digital twin synchronization under network impairment** – how delay and message loss affect the alignment between a physical system and its twin, and how this alignment is measured.
4. **Experimental method** – how faults are injected in general, how accurate network emulation and loss models are, how MQTT quality-of-service levels affect delay and loss, and how a containerized setup keeps experiments reproducible ([A6]–[A10]).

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
- **Note.** Older than five years; it is included as the established benchmark for tank simulation. The other older references ([A6]–[A10]) are foundational works on experimental method.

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

### 2.6 [A6] Hsueh, Tsai and Iyer (1997) – Fault injection techniques and tools

- **Problem.** Failures of complex systems are rare and hard to reproduce in operation, so dependability has to be studied with experiments that create faults on purpose.
- **Approach.** A survey of fault-injection methods. The authors distinguish three experimental approaches – simulation-based fault injection in the design phase, prototype-based fault injection, and measurement of operational systems – and two families of injection techniques: hardware-implemented (with or without physical contact) and software-implemented (at compile time or at runtime).
- **Reference architecture.** A fault-injection environment consists of the target system and a fault injector, a fault library, a workload generator and workload library, a controller, a monitor, a data collector and a data analyzer. Runtime injection is triggered by a time-out, an exception or trap, or inserted code.
- **Findings.** Simulation-based injection is cheap and suits the design phase but rests on assumed fault distributions; software-implemented injection is flexible and inexpensive but perturbs the target and cannot reach every fault location; fault injection studies emulated faults only and does not yield measures such as the mean time between failures. The tools reviewed (for example FERRARI, FTAPE, DOCTOR and Xception) show that error detection depends strongly on the fault type.
- **Limitations.** A survey of hardware and operating-system level tools of the 1990s; it gives no guidance for message-based IoT systems.
- **Relevance to our project.** Our fault-injection pipeline maps onto this reference architecture: the fault injection service is the controller and injector, the scenario files are the fault library, the simulator with its random demand is the target and workload, `faults/events` is the monitor, `influx_writer` is the data collector and `analysis/metrics.py` is the data analyzer. Scheduled events at fixed scenario times are time-out triggers. Our approach is simulation-based fault injection, which also explains a limitation of the evaluation: it measures detection of emulated faults, not field failure rates.

### 2.7 [A7] Jurgelionis et al. (2011) – Accuracy of the NetEm network emulator

- **Problem.** NetEm, the network emulator of the Linux kernel, is widely used in testbeds, but few studies check whether the impairments it produces match its configuration.
- **Approach.** A three-laptop testbed with NetEm as a bridge between two endpoints, constant-bit-rate UDP traffic (300 packets per second) and GPS-synchronized one-way delay measurements. Delay, jitter with normal, Pareto and Pareto-normal distributions, and uncorrelated loss were configured in steps and compared with the realized values.
- **Findings.** Constant delay was emulated with an average error of about 0.5 ms, caused by the 100 Hz kernel timer, so an error below 1 % was reached only for delays above 50 ms. Jitter did not behave as configured: the realized standard deviation was clearly lower than the configured value, and the delay was shifted above the base delay (a mean of about 296 ms for a 256 ms base delay with 32 ms jitter). Uncorrelated loss stayed within 99 % accuracy up to 4 % and became less accurate at higher rates; correlated loss had already been reported as faulty.
- **Limitations.** One kernel version and one hardware setup; correlated loss was not tested.
- **Relevance to our project.** It supports two of our decisions. First, we did not use `tc netem` (D-008); our relay draws delay, jitter and loss in application code with a seeded random number generator, so its behaviour is known exactly. Second, an emulator has to be validated against its configuration before experiments depend on it, which is what our relay validation with criteria fixed in advance did (D-022). Our method also avoids clock synchronization, because one observer receives both the raw and the delayed message.

### 2.8 [A8] Gilbert (1960) – The burst-noise channel model

- **Problem.** Errors on real communication channels arrive in bursts, but the classical binary channel assumes independent errors.
- **Approach.** A two-state Markov chain: in the good state G no error occurs; in the bad state B a digit is transmitted correctly only with probability `h`. Small transition probabilities `P` (G to B) and `p` (B to G) make both states persist, so errors group into bursts; the lengths of the G and B periods are geometrically distributed. The error probability is `P(1) = (1 − h)·P / (p + P)`.
- **Findings.** The model can be fitted to measured run-length statistics, as shown for two telephone circuits, and a channel with bursts has a higher capacity than a memoryless channel with the same error probability, although the difference is often small.
- **Limitations.** The geometric length of the bad periods is chosen for mathematical simplicity, and the parameters are hard to estimate from short samples.
- **Relevance to our project.** It is the reference for a limitation of our network model: the relay drops each message independently with probability `loss_pct / 100` (D-022), which is the memoryless case. A Gilbert-type model, known as the Gilbert-Elliott model in its later form, would add bursts of consecutive losses. Such bursts would hit the twin's residual window and the telemetry timeout differently, so the relay could be extended with this model in future work.

### 2.9 [A9] Boettiger (2015) – Docker for reproducible research

- **Problem.** Code published with research often cannot be run or extended by others.
- **Approach.** The author names four technical obstacles – dependency problems ("dependency hell"), imprecise documentation, "code rot" through changing dependencies, and barriers to adopting new tools – and shows how Docker addresses them: images contain the complete software environment, a Dockerfile is a short script that documents every dependency down to the operating system, images can be versioned and archived, and a host folder can be mounted into a container.
- **Findings.** Docker is lighter than a full virtual machine and fits local workflows. The author also warns that rebuilding the same Dockerfile later installs newer package versions unless the package managers are pinned, so two builds of one Dockerfile are not necessarily identical.
- **Limitations.** A position paper with examples from the R environment; no quantitative evaluation.
- **Relevance to our project.** It supports our deployment: every service has its own Dockerfile and the whole system starts with one Docker Compose command (D-002, D-014). The warning about later builds is exactly the problem that our hash-locked requirement files solve (D-017), and it explains why the experiment runner rebuilds the images before every batch (D-024) without the risk of silently changing package versions. The configuration folder is mounted into the containers in the same way as described in the paper.

### 2.10 [A10] Lee et al. (2013) – MQTT loss and delay by QoS level

- **Problem.** MQTT offers three quality-of-service levels, but their effect on delay and message loss in real networks was mostly known from simulations.
- **Approach.** A Mosquitto broker on CentOS with publish and subscribe clients on a commercial wired network and on a 3G mobile network. Messages with payloads from 1,000 to 16,000 bytes were sent at QoS 0, 1 and 2; packets were captured for five minutes per setting to measure end-to-end delay and loss.
- **Findings.** QoS 0 sends a message once without checking delivery; QoS 1 confirms delivery with an acknowledgement and can therefore deliver duplicates; QoS 2 delivers exactly once with a four-way handshake and has the longest delay. On the wired network, QoS 2 reduced loss by about 1.57 times compared with QoS 0 and 1. Loss and delay grew with the payload size, especially above 4,000 bytes, and were strongly correlated at every QoS level (correlation coefficients 0.77 to 0.99).
- **Limitations.** A short, four-page study with one broker and one network of each type; loss was estimated from retransmission requests.
- **Relevance to our project.** It supports the QoS choices of the contract: telemetry uses QoS 0 (D-005), so a dropped message is not retransmitted and the loss reaches the twin unchanged, while alerts use QoS 1 so that every alert is delivered at least once. Our payloads are below 1 KB, so the payload effect does not apply. The strong correlation of delay and loss also marks a limitation: our relay draws delay and loss independently.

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

The works [A6]–[A10] are not alternatives to our system but the methodological basis of its experiments:

| Work | Topic | What our project takes from it |
|---|---|---|
| [A6] Hsueh 1997 | Fault-injection techniques | Reference architecture of the fault-injection pipeline; simulation-based injection of emulated faults |
| [A7] Jurgelionis 2011 | Accuracy of NetEm | Reason to implement and validate our own relay instead of using `tc netem` |
| [A8] Gilbert 1960 | Burst-noise channel | Our independent loss is the memoryless special case; bursts as future work |
| [A9] Boettiger 2015 | Docker for reproducibility | Dockerfiles, Docker Compose and pinned dependencies for repeatable runs |
| [A10] Lee 2013 | MQTT QoS, delay and loss | QoS 0 for telemetry, QoS 1 for alerts; correlated delay and loss as a limitation |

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
| A fault-injection environment needs an injector, a fault library, a monitor, a data collector and an analyzer | [A6] | Fault injection service, scenario files, `faults/events`, `influx_writer` and `analysis/metrics.py` (D-007, D-016) |
| A network emulator must be validated against its configuration; NetEm's realized jitter differs from the configured value | [A7] | Own relay with a seeded generator (D-008) and validation with criteria fixed in advance (D-022) |
| Real losses often come in bursts | [A8] | Independent loss in the relay (D-022); listed as a limitation, Gilbert–Elliott loss as future work |
| Later rebuilds of a Dockerfile can install other package versions | [A9] | Hash-locked requirement files (D-017); images rebuilt by the runner before every batch (D-024) |
| QoS 0 does not retransmit; QoS 1 delivers at least once; delay and loss are correlated in real networks | [A10] | Telemetry at QoS 0 (D-005), alerts at QoS 1 (D-027); independent delay and loss listed as a limitation |

---

## 5. References (IEEE)

[A1] A. Bouchra, F.-E. Labchiri, M. Tabaa, A. Ait Elmahjoub, Z. Hidila, A. Fentis, and A. Amana, "An IIoT-based digital twin architecture for remote supervisory water-level control: Design and latency evaluation," *IoT*, vol. 7, no. 4, Art. no. 90, 2026, doi: 10.3390/iot7040090.

[A2] M. Duarte, J. P. Dias, H. S. Ferreira, and A. Restivo, "Evaluation of IoT self-healing mechanisms using fault-injection in message brokers," in *Proc. 4th Int. Workshop Softw. Eng. Res. Pract. IoT (SERP4IoT)*, 2022, pp. 9–16, doi: 10.1145/3528227.3528567.

[A3] S. Attarha and A. Förster, "Sensing the unknowns: A study on data-driven sensor fault modeling and assessing its impact on fault detection for enhanced IoT reliability," in *Proc. 19th Wireless On-Demand Netw. Syst. Serv. Conf. (WONS)*, Chamonix, France, 2024, pp. 33–40, doi: 10.23919/WONS60642.2024.10449602.

[A4] A. O. Farias, G. A. C. Queiroz, I. V. Bessa, R. L. P. Medeiros, L. C. Cordeiro, and R. M. Palhares, "Sim3Tanks: A benchmark model simulator for process control and monitoring," *IEEE Access*, vol. 6, pp. 62234–62254, 2018, doi: 10.1109/ACCESS.2018.2874752.

[A5] P. Bellavista, N. Bicocchi, M. Fogli, C. Giannelli, M. Mamei, and M. Picone, "ODTE: A metric for digital twin entanglement," *IEEE Open J. Commun. Soc.*, vol. 5, pp. 2377–2390, 2024, doi: 10.1109/OJCOMS.2024.3385659.

[A6] M.-C. Hsueh, T. K. Tsai, and R. K. Iyer, "Fault injection techniques and tools," *Computer*, vol. 30, no. 4, pp. 75–82, Apr. 1997, doi: 10.1109/2.585157.

[A7] A. Jurgelionis, J.-P. Laulajainen, M. Hirvonen, and A. I. Wang, "An empirical study of NetEm network emulation functionalities," in *Proc. 20th Int. Conf. Comput. Commun. Netw. (ICCCN)*, 2011, pp. 1–6, doi: 10.1109/ICCCN.2011.6005933.

[A8] E. N. Gilbert, "Capacity of a burst-noise channel," *Bell Syst. Tech. J.*, vol. 39, no. 5, pp. 1253–1265, Sep. 1960, doi: 10.1002/j.1538-7305.1960.tb03959.x.

[A9] C. Boettiger, "An introduction to Docker for reproducible research," *ACM SIGOPS Oper. Syst. Rev.*, vol. 49, no. 1, pp. 71–79, Jan. 2015, doi: 10.1145/2723872.2723882.

[A10] S. Lee, H. Kim, D.-K. Hong, and H. Ju, "Correlation analysis of MQTT loss and delay according to QoS level," in *Proc. Int. Conf. Inf. Netw. (ICOIN)*, Bangkok, Thailand, 2013, pp. 714–717, doi: 10.1109/ICOIN.2013.6496715.

### Backup references (verified, not used above)
- L. V. Çakır, S. Al-Shareeda, S. F. Oktuğ, M. Özdem, M. Broadbent, and B. Canberk, "How to synchronize digital twins? A communication performance analysis," in *Proc. IEEE 28th Int. Workshop Comput. Aided Model. Des. Commun. Links Netw. (CAMAD)*, 2023, pp. 123–127, doi: 10.1109/CAMAD59638.2023.10478422.
- L. Gómez-Coronel, I. Santos-Ruiz, L. Torres, F.-R. López-Estrada, S. Gómez-Peñate, and E. Escobar-Gómez, "Digital twin of a hydraulic system with leak diagnosis applications," *Processes*, vol. 11, no. 10, Art. no. 3009, 2023, doi: 10.3390/pr11103009. *(Suggested for Role B.)*
