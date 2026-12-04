# Related Work – Role B (Digital Twin, State Estimation, Fault Detection, Control)

> **Author:** Role B (Esma Polat) · **Status:** Draft for team review · **Basis:** Full text of [B7], [B8], [B10] and [B11]; abstract, publisher page and the sections named under each entry for the others. Details are cited only from parts that were read.
> This file is a working source for the *Literature and Technical Background* section of the final report, next to `related_work_A.md` and `related_work_C.md`; the sections are merged in Phase 6.

---

## 1. Scope

This part of the review covers the four areas that the twin and control side of the project depends on:

1. **What a digital twin is** – which name our system deserves and which parts a twin should have.
2. **State estimation over a network** – how the twin estimates the level from noisy, delayed and partly lost measurements.
3. **Model-based fault detection** – how a model running next to the process turns differences into alarms and tells faults apart.
4. **Twins that detect faults in water and other systems** – how close existing work is to ours.

Simulation, fault injection and network impairment (Role A) and broker, storage and dashboard technologies (Role C) are reviewed separately. Six works are reviewed in detail (Section 2); six further works give the background for single design choices (Section 3).

---

## 2. Reviewed Works

### 2.1 [B1] Kritzinger et al. (2018) – Digital model, digital shadow and digital twin

- **Problem.** "Digital twin" is used for very different systems, which makes results hard to compare.
- **Approach.** A categorical review of digital-twin papers in manufacturing that sorts them by the direction and the automation of the data flow between the physical object and its digital copy.
- **Classification.** *Digital model:* data flows by hand in both directions. *Digital shadow:* data flows automatically from the physical to the digital object, but not back. *Digital twin:* data flows automatically in both directions, so the digital object can act on the physical one.
- **Relevance to our project.** Our twin receives telemetry automatically and publishes state and alerts, but the pump is switched by the control service from the *measured* level (D-009), not from the twin. By this definition our system is a **digital shadow with automatic alerts**, and the report should use this term. A control fallback to the twin estimate during a stuck sensor would close the loop (open idea in D-027).

### 2.2 [B3] Kalman (1960) – Recursive optimal state estimation

- **Problem.** How to get the best estimate of a quantity that cannot be measured exactly, from a sequence of noisy measurements.
- **Approach.** The system is written as a state with a state-transition equation driven by white noise. Each step has a *prediction* with the model, which increases the uncertainty, and a *correction* that moves the estimate towards the new measurement by a gain K. K depends on the predicted uncertainty and on the measurement noise.
- **Relevance to our project.** D-025 is this filter with one state, the level. The process noise comes from `sensor.outflow_noise_std_m3s` and the measurement noise from `sensor.level_noise_std_m`; with these values K settles at about 0.039, so the twin relies mostly on its mass-balance model. The difference between measurement and prediction (the innovation) is the residual on which the leak detection of D-027 is built.

### 2.3 [B8] Sinopoli et al. (2004) – Kalman filtering with intermittent observations

- **Problem.** When measurements travel over an unreliable network, some never arrive. How does this change a Kalman filter?
- **Approach.** The arrival of each measurement is modelled as a random event with probability λ (Sec. II). When a measurement is missing, the correction is skipped and the uncertainty keeps growing with the prediction.
- **Findings.** There is a critical arrival rate λ_c: above it the expected estimation error stays bounded, at or below it the error can grow without limit (Theorem 2). The critical rate matters for unstable systems; their scalar example has λ_c ≈ 0.36.
- **Relevance to our project.** Our twin follows the same rule: a lost telemetry message means no correction, and the next one is predicted over the longer interval with a larger gain. A tank level is not an unstable system, and the worst network level keeps 90 % of the messages (N2), so the twin's error stays small under loss; the development runs gave about 1 mm mean state error under N2 (D-025).

### 2.4 [B2] Isermann (2005) – Model-based fault detection and diagnosis

- **Problem.** Overview of methods that detect faults by comparing a process with a model of it, and of their applications.
- **Approach.** *Detection* finds that something is wrong; *diagnosis* finds which fault it is. Detection methods are parameter estimation, state observers (such as the Kalman filter) and parity equations. Their outputs are *symptoms*, which a diagnosis step maps to faults with classification or inference rules.
- **Relevance to our project.** Our twin is the parallel model and the Kalman filter is the observer. D-027 follows the same chain: residual and level trend give symptoms (no sensor noise, a falling level with the pump on, a negative mean residual), and fixed rules map them to STUCK_SENSOR, PUMP_FAILURE and LEAK.

### 2.5 [B9] Gómez-Coronel et al. (2023) – Digital twin of a hydraulic system with leak diagnosis

*(Entry `gomezcoronel2023hydraulic` is in the Role A block of `references.bib`, where A listed it as a backup suggested for Role B.)*

- **Problem.** Leaks in water distribution networks waste water and are hard to locate.
- **Approach.** A twin of a laboratory water network with a pump, valves, pressure and flow sensors and five valves that emulate leaks. A leak is detected when the flows into and out of the network and the measured and simulated pressures stop matching. It is located by a genetic algorithm that changes candidate leak flows in an EPANET simulation until simulated and measured pressures agree (Sec. 3.3). Data reach a cloud platform over Modbus TCP and Wi-Fi every 5–15 s (Sec. 3.2).
- **Findings.** In three scenarios with two simultaneous leaks, the leaking nodes and their flows were identified.
- **Relevance to our project.** The physical idea of our leak check is the same: water that the model expects but that does not arrive. With one tank we only need detection, which runs in real time on the twin's residual instead of an offline optimisation; and we evaluate it together with two other faults and under controlled network impairment, which the paper does not.

### 2.6 [B6] Sayghe et al. (2026) – Twin residual and deep learning for attack detection

- **Problem.** Detecting cyber attacks on industrial control systems with little delay at the edge.
- **Approach.** A physics-based twin (state-space model with an extended Kalman filter) produces a residual when measurements disagree with its prediction; the residual is combined with three learning models into one anomaly score. Evaluation on public water-treatment (SWaT), water-distribution (WADI) and chemical-process (Tennessee Eastman) data.
- **Findings (as reported by the authors).** About 97.6 % precision, 96.2 % recall and less than 50 ms inference time.
- **Relevance to our project.** It confirms that the Kalman residual of a twin is a strong detection signal in water systems. We keep only the physics-based part with fixed, explainable rules: our fault set is small and known, and a learning model would need far more labelled runs than our 12 calibration runs (D-016).

---

## 3. Background for Single Design Choices

| Ref. | Work | Point used in our design |
|---|---|---|
| [B7] | Tao et al. (2019), digital twin in industry | A twin has five dimensions: physical part, virtual part, connection, data and service (Sec. II.A); prognostics and health management is the most common use (Sec. IV.A.3); cyber–physical fusion, including fault tolerance and communication, is the hardest open problem (Sec. V.C). Our network experiments address the connection dimension. |
| [B11] | Hespanha et al. (2007), networked control systems | Delay and packet dropouts are the main network effects (Sec. I); re-sending old data rarely helps control, and time stamps let the receiver compensate delay. Basis for QoS 0 telemetry, `ts` on every message and prediction to the measurement time. |
| [B10] | Venkatasubramanian et al. (2003), review Part I | A fast detector reacts to noise and raises more false alarms (Sec. 2.1); robustness may require conservative thresholds (Sec. 2.3); Kalman-filter detection monitors the innovation (Sec. 5.2.4). Basis for setting both detection-time and false-alarm targets (D-021) and for tuning on calibration runs only. |
| [B12] | Gao, Cecati and Ding (2015), survey Part I | Fault diagnosis is either model-based or signal-based. Our leak check is model-based (residual), our stuck-sensor check signal-based (variance of the readings). |
| [B4] | Page (1954), CUSUM | Accumulating small deviations reveals a shift that no single sample shows. Considered as alternative (b) in D-027; a window mean of the residual is used instead. |
| [B5] | Bhagavathi et al. (2023), fault diagnosis for autonomous surface vehicles | A live twin with an adaptive extended Kalman filter estimates the size of an actuator fault on a real vehicle. Our pump failure is the same kind of fault; we detect and classify it but do not estimate its size. |

---

## 4. Comparison with Our Project

| Aspect | [B9] Gómez-Coronel 2023 | [B6] Sayghe 2026 | [B5] Bhagavathi 2023 | **This project** |
|---|---|---|---|---|
| Domain | Water network (lab) | Water treatment and distribution (datasets) | Surface vessel | Water tank |
| Twin runs a physical model | Yes (EPANET) | Yes (state space) | Yes | **Yes (mass balance)** |
| State estimation | – | Extended Kalman filter | Adaptive extended Kalman filter | **Scalar Kalman filter (D-025)** |
| Faults | Leaks | Cyber attacks | Actuator fault | **Leak, stuck sensor, pump failure** |
| Detection method | Flow and pressure mismatch, then genetic algorithm | Residual + deep-learning ensemble | Fault-size estimation | **Signature rules on residual and level trend (D-027)** |
| Network delay and loss | Not studied | Not studied | Not studied | **Injected (N1, N2)** |
| Separate calibration and evaluation data | – | Train / test split | – | **Yes (D-016)** |

**Positioning.** None of the methods we use is new: the Kalman filter [B3], residual-based detection and diagnosis [B2], [B10], [B12] and the handling of lost measurements [B8], [B11] are established. The reviewed twins detect leaks [B9], attacks [B6] or actuator faults [B5], but none evaluates detection under controlled network delay and loss. Our contribution is applying these methods together in one IoT twin and measuring them under such conditions, with targets fixed before the results (D-021) and thresholds frozen before the evaluation runs (D-016, D-027). By the classification of [B1], the system is a digital shadow with automatic alerts.

---

## 5. Implications for Our Design

| Insight | Source | Action in our project |
|---|---|---|
| A twin that does not act on the process is a digital shadow | [B1] | Name the system accordingly in the report; control fallback to the twin estimate noted as future work (D-027) |
| A Kalman filter weights model and measurement by their noise | [B3] | Scalar filter with noise values from `config/tank_params.yaml` (D-025) |
| Skip the correction for a lost measurement and predict across the gap | [B8], [B11] | Implemented in the twin; checked under N1 and N2 |
| Time stamps let the receiver compensate delay | [B11] | Prediction to `ts`; pump switch aligned to the tank step (D-025 correction) |
| Use the innovation of the filter as the detection residual | [B2], [B6], [B10] | `residual_m` in `twin/state`; leak check on its 30 s mean (D-027) |
| Faster detection costs more false alarms | [B10] | Detection-time and false-alarm targets in D-021; margins measured on the calibration runs (D-027) |
| Tell faults apart by their signatures; combine model- and signal-based checks | [B2], [B12] | Fixed order: stuck sensor (signal-based), pump failure (trend), leak (residual) |
| Accumulating small deviations reveals small persistent faults | [B4] | Window mean of the residual instead of single samples |
| Leaks show as water that the model expects but that does not arrive | [B9] | Leak check on the negative mean residual |

---

## 6. References (IEEE)

[B1] W. Kritzinger, M. Karner, G. Traar, J. Henjes, and W. Sihn, "Digital twin in manufacturing: A categorical literature review and classification," *IFAC-PapersOnLine*, vol. 51, no. 11, pp. 1016–1022, 2018, doi: 10.1016/j.ifacol.2018.08.474.

[B2] R. Isermann, "Model-based fault-detection and diagnosis – status and applications," *Annu. Rev. Control*, vol. 29, no. 1, pp. 71–85, 2005, doi: 10.1016/j.arcontrol.2004.12.002.

[B3] R. E. Kalman, "A new approach to linear filtering and prediction problems," *J. Basic Eng.*, vol. 82, no. 1, pp. 35–45, 1960, doi: 10.1115/1.3662552.

[B4] E. S. Page, "Continuous inspection schemes," *Biometrika*, vol. 41, no. 1–2, pp. 100–115, 1954, doi: 10.1093/biomet/41.1-2.100.

[B5] R. Bhagavathi, D. K. M. Kufoalor, and A. Hasan, "Digital twin-driven fault diagnosis for autonomous surface vehicles," *IEEE Access*, vol. 11, pp. 41096–41104, 2023, doi: 10.1109/ACCESS.2023.3268711.

[B6] A. Sayghe, M. D. Alahmadi, and A. A. Gharawi, "A digital twin and deep-learning ensemble for cyber attack detection in industrial control systems at the IoT edge," *Sci. Rep.*, vol. 16, Art. no. 23318, 2026, doi: 10.1038/s41598-026-53863-z.

[B7] F. Tao, H. Zhang, A. Liu, and A. Y. C. Nee, "Digital twin in industry: State-of-the-art," *IEEE Trans. Ind. Informat.*, vol. 15, no. 4, pp. 2405–2415, 2019, doi: 10.1109/TII.2018.2873186.

[B8] B. Sinopoli, L. Schenato, M. Franceschetti, K. Poolla, M. I. Jordan, and S. S. Sastry, "Kalman filtering with intermittent observations," *IEEE Trans. Autom. Control*, vol. 49, no. 9, pp. 1453–1464, 2004, doi: 10.1109/TAC.2004.834121.

[B9] L. Gómez-Coronel, I. Santos-Ruiz, L. Torres, F.-R. López-Estrada, S. Gómez-Peñate, and E. Escobar-Gómez, "Digital twin of a hydraulic system with leak diagnosis applications," *Processes*, vol. 11, no. 10, Art. no. 3009, 2023, doi: 10.3390/pr11103009.

[B10] V. Venkatasubramanian, R. Rengaswamy, K. Yin, and S. N. Kavuri, "A review of process fault detection and diagnosis: Part I: Quantitative model-based methods," *Comput. Chem. Eng.*, vol. 27, no. 3, pp. 293–311, 2003, doi: 10.1016/S0098-1354(02)00160-6.

[B11] J. P. Hespanha, P. Naghshtabrizi, and Y. Xu, "A survey of recent results in networked control systems," *Proc. IEEE*, vol. 95, no. 1, pp. 138–162, 2007, doi: 10.1109/JPROC.2006.887288.

[B12] Z. Gao, C. Cecati, and S. X. Ding, "A survey of fault diagnosis and fault-tolerant techniques—Part I: Fault diagnosis with model-based and signal-based approaches," *IEEE Trans. Ind. Electron.*, vol. 62, no. 6, pp. 3757–3767, 2015, doi: 10.1109/TIE.2015.2417501.

BibTeX keys in `report/references.bib` (Role B block): `kritzinger2018digitaltwin`, `isermann2005fdi`, `kalman1960filtering`, `page1954cusum`, `bhagavathi2023asv`, `sayghe2026ics`, `tao2019digitaltwin`, `sinopoli2004intermittent`, `venkatasubramanian2003review`, `hespanha2007ncs`, `gao2015survey`; [B9] uses `gomezcoronel2023hydraulic` from the Role A block.
