# Related Work – Role C (Messaging, Storage, Visualization)

> **Author:** Role C (Ceyda Erginyürek) · **Status:** Draft for team review · **Basis:** Full text of [C1]–[C3] and [C5]–[C10] (author, publisher or open-access copies; [C9] is the two-page conference abstract); [C4] read from the arXiv version (Sections 1–6.1) and [C8] up to Section VII.B. Details are cited only from parts that were read.
> This file is a working source for the *Literature and Technical Background* section of the final report, next to `related_work_A.md` and `related_work_B.md`; the sections are merged in Phase 6.

---

## 1. Scope

This part of the review covers the three areas that the infrastructure, data and visualization side of the project depends on:

1. **Publish/subscribe messaging and MQTT** – why a broker-based publish/subscribe protocol connects the services, and what MQTT's topics and quality-of-service levels guarantee.
2. **Time-series storage** – what a time-series management system is and how InfluxDB compares with other databases for sensor data.
3. **Prototyping and visualization** – how open-source flow-based tools are used to build IoT monitoring dashboards on top of MQTT and a time-series database.
4. **Architecture, deployment and measurement** – where our services sit in a reference IoT architecture, why MQTT was chosen over other messaging protocols, what running every service in a container costs, and why latency is reported by its tail ([C7]–[C10]).

Simulation, fault injection, network impairment and container reproducibility (Role A, including MQTT QoS under loss [A10] and Docker [A9]) and twin, estimation and fault detection (Role B) are reviewed separately.

---

## 2. Reviewed Works

### 2.1 [C1] Eugster et al. (2003) – The many faces of publish/subscribe

- **Problem.** Many publish/subscribe variants exist, each adapted to one application or network model. The authors look for their common basis and compare them with other interaction paradigms.
- **Approach.** A survey built on three dimensions of decoupling (Section 2): *space* (publishers and subscribers do not need to know each other), *time* (they do not need to be active at the same time) and *synchronization* (publishers are not blocked, subscribers are notified asynchronously). Message passing, remote procedure calls, notifications, shared spaces and message queuing are compared along these dimensions (Section 3); only publish/subscribe decouples all three (Table I).
- **Subscription schemes (Section 4).** Topic-based (named channels; hierarchical topics and wildcards cover sets of topics), content-based (filters on event properties; more expressive but costlier to filter and route) and type-based. Topics are static and cheap; content filters add runtime overhead.
- **Implementation (Section 5).** Centralized brokers give strong reliability and persistence but limited throughput; distributed designs avoid the bottleneck. Qualities of service discussed are persistence, priorities, transactions and reliability.
- **Findings.** Publish/subscribe suits scalable, loosely coupled systems, but scalability conflicts with expressiveness, reliability and performance (Section 6).
- **Relevance to our project.** It gives the architectural argument for connecting all services through a broker: the simulator, twin, control, fault injection, writer and dashboard only know topic names from `CONTRACT.md`, not each other (space decoupling), and services can be added (`influx_writer`, the dashboard) without changing the publishers. We use the cheap topic-based scheme with a fixed topic hierarchy. The retained `network/config` message (D-005) adds a form of time decoupling for late subscribers. Its trade-off also names a limitation: a single central broker is a single point of failure.

### 2.2 [C2] Hunkeler, Truong and Stanford-Clark (2008) – MQTT-S

- **Problem.** Wireless sensor networks have battery-powered nodes with little memory, changing addresses and unreliable links. Data-centric publish/subscribe lets applications use topics instead of device addresses (Sections I–II).
- **MQTT as described (Section III-B).** A broker routes messages between clients and carries most of the complexity. Topics are hierarchical strings separated by `/`, with the single-level wildcard `+`. QoS 0 is best effort, QoS 1 is retransmitted until acknowledged (duplicates possible) and QoS 2 aims at exactly-once delivery. Each client connects with a client identifier; keep-alive messages let the broker detect dead connections, and a *Will* message is published if a client disconnects abnormally.
- **Approach (Section IV).** MQTT-S adapts MQTT to sensor networks: two-byte topic IDs replace topic names, the connect message is split into smaller messages, and gateways (transparent or aggregating) connect the sensor network to a normal MQTT broker; clients discover gateways by broadcast.
- **Setup and results (Section V).** Clients on ZigBee devices and TinyOS motes, a Java gateway and a standard MQTT broker. No quantitative measurements are reported; the implementation ran stably for several weeks on a multi-hop test network.
- **Limitations (stated by the authors).** The gateway cannot trigger Will messages or forward QoS 1/2 messages to clients; sleeping clients are not handled; only a small number of devices was tested.
- **Relevance to our project.** It describes the MQTT semantics that our contract relies on: the hierarchical topic names, unique client identifiers, and the QoS levels behind D-005 (telemetry and twin state at QoS 0 so that loss stays visible, commands and alerts at QoS 1). The keep-alive and Will mechanisms detect a dead *connection*; our twin's `TELEMETRY_TIMEOUT` alert (D-027) detects missing *data* at the application level, which also covers losses that MQTT does not see. Its gateway design is not needed here because all our clients use plain MQTT over TCP inside the Docker network.

### 2.3 [C3] Light (2017) – Mosquitto

- **Problem.** Lightweight messaging is needed on constrained devices such as microcontrollers in remote IoT sensors.
- **Approach.** Mosquitto, an Eclipse project, consists of a standards-compliant MQTT broker, the command-line clients `mosquitto_pub` and `mosquitto_sub`, and a C client library with a C++ wrapper.
- **Evidence of use.** The paper lists research that used Mosquitto (comparisons of MQTT and CoAP, OAuth for MQTT, smart-city services, environmental monitoring, remote laboratory control) and open-source and commercial products built on it. It reports no performance figures.
- **Relevance to our project.** It is the citable reference for our broker (Eclipse Mosquitto 2.0 in Docker, D-002) and shows that the same broker is used in comparable monitoring and research systems. The command-line clients are the simplest way to inspect topics while the stack runs. As the paper gives no benchmarks, our broker performance is covered by our own measurements (synchronization lag p95 of 3 ms under the normal network, D-022).

### 2.4 [C4] Jensen, Pedersen and Thomsen (2017) – Time series management systems

- **Problem.** Sensor data volumes grow fast, and general-purpose databases do not handle time series efficiently. The authors survey systems built for storing and querying time series.
- **Approach.** A *time series management system* (TSMS) is any system developed or extended for storing and querying data in the form of time series (Section 1). Systems are grouped by how storage and processing are connected (Section 2): *internal stores* (one integrated application), *external stores* (processing on top of an existing DBMS or distributed file system) and *RDBMS extensions*. They are compared on architecture, scale, API, approximation, stream processing and storage layout (Table 1), and on supported queries (Table 2).
- **Findings.** Many systems reuse existing storage engines and use dedicated compression (e.g., delta and XOR encoding in Gorilla); distributed designs dominate; support for stream processing is weak in most systems, and approximate query processing appears mainly in research systems. InfluxDB is mentioned only as a popular example and is not part of the classification.
- **Relevance to our project.** It justifies storing every topic in a dedicated time-series database (D-018, D-019) and supports a design choice we made implicitly: because databases offer little stream processing, all real-time processing (twin, detection, control) runs in the services on the MQTT stream, and InfluxDB is used only for history, the dashboard and offline evaluation (`analysis/export_runs.py`, `analysis/metrics.py`).

### 2.5 [C5] Grzesik and Mrozek (2020) – Time-series databases on an edge device

- **Problem.** Which database should an edge device use to store and analyse sensor data in a low-power sensor network?
- **Setup.** TimescaleDB 1.5.1, InfluxDB 1.7.9, Riak TS 1.5.2, PostgreSQL 11.5 and SQLite 3.27.2 on a Raspberry Pi 4 (4 GB RAM, SD card). A generator simulated 10 environmental sensors, one reading every 15 s for 24 h (28,800 points), inserted one point at a time and in batches of 10. Three queries (average per location, minimum/maximum, count above a threshold) were run 5,000 times each.
- **Findings.** Single-point inserts: PostgreSQL 260, TimescaleDB 230, Riak TS 191, InfluxDB 54 and SQLite 8 points/s; batching ten points raised InfluxDB's rate most (8.65 times, to 474 points/s). InfluxDB was fastest on the time-aggregation query (24 ms) and second on the other two. PostgreSQL performed best in most cases; the authors suggest TimescaleDB or InfluxDB when retention policies, time bucketing or automatic aggregation are essential.
- **Limitations (stated by the authors).** Simulated data and a single single-board computer; CPU, memory and disk use were not reported.
- **Relevance to our project.** It places InfluxDB among the alternatives with measured numbers. Our write load is small: four topics at 1 Hz plus a few event messages, so a few points per second, well below the single-point rate measured even on a Raspberry Pi (on an older InfluxDB version). Of the features the authors name as the reason to choose a time-series database (retention, time windows, aggregation), we use an explicit bucket retention (infinite, D-018) and time-range queries per run window (`export_runs.py`). It also shows that a relational database would have been a valid alternative at our scale; we preferred InfluxDB for its time-series model, built-in UI and client support (D-018).

### 2.6 [C6] Rizzardi, Sicari and Coen-Porisini (2024) – Rapid prototyping of monitoring applications

- **Problem.** Building and testing remote monitoring systems is slow, and simulators often cannot connect to real devices and gateways. The authors propose open tools that bridge design and deployment (Section 1).
- **Approach.** Node-RED flows, MQTT with a Mosquitto broker, InfluxDB and MongoDB for storage, Grafana for visualization, and OpenHAB and Ignition SCADA in one case (Section 3). Four case studies: smart agriculture, hydroponics, smart office and domotics (Section 4), most with simulated sensors.
- **Findings (Section 5).** Node-RED on a Raspberry Pi 3 B, with sensors emulated over Wi-Fi for 24 h at 10 and 20 packets/s: average latency about 6–15 ms, packet delivery ratio above 94 %, CPU load below 30 %. In a survey of 52 master's students most rated Node-RED as easy to use; Node-RED is described as more intuitive and easier to set up than OpenHAB (a qualitative comparison).
- **Limitations (stated by the authors).** Scalability not evaluated; security only partly addressed (encrypted messages, but no access control or authorization); simulated power consumption; small, self-reported usability survey.
- **Relevance to our project.** It is the closest precedent for our technology stack (Mosquitto, Node-RED, InfluxDB) and supports choosing Node-RED for the dashboard (D-026) when the goal is a working prototype rather than a product. Unlike their Grafana setup, our dashboard subscribes to MQTT directly, so it shows live state without a database round trip, while history stays in InfluxDB. Their security limitation applies to us as well: the Node-RED editor has no login and the credentials in `.env.example` are for local development only (D-018, D-026).

### 2.7 [C7] Naik (2017) – Choosing a messaging protocol for IoT systems

- **Problem.** No single messaging protocol fits every IoT system, and the choice depends on the system's requirements.
- **Approach.** A qualitative comparison of MQTT, CoAP, AMQP and HTTP based on the literature (Sections III–IV), with relative "lower/higher" rankings for message size and overhead, power and resource needs, bandwidth and latency, reliability and QoS, interoperability, security, standardization and licensing. The author assumes static components and no retransmissions.
- **Findings.** MQTT has a small (2-byte) header but TCP connection overhead; it ranks highest of the four for reliability and QoS (three levels) and lowest for interoperability and security (mainly TLS and username/password). It carries no message labelling, so clients must agree on the message format in advance. MQTT suits many small devices that are monitored or controlled from a back-end over the Internet; it is not designed for device-to-device transfer or multicast (Section V).
- **Limitations (stated by the author).** Static, qualitative evaluation without experiments; dynamic network conditions and retransmission overhead are excluded.
- **Relevance to our project.** It supports MQTT as the protocol of the proposal: our services report to a central back-end, need per-topic QoS choices (D-005) and run on a reliable local network. Its main MQTT weakness – no agreed message format – is exactly what `CONTRACT.md` adds: a JSON envelope with `schema_version`, `source`, `seq` and `ts` on every topic. The weak security it notes is listed as a limitation (no TLS or authentication inside the Docker network).

### 2.8 [C8] Al-Fuqaha et al. (2015) – IoT enabling technologies, protocols and applications

- **Problem.** The IoT combines many technologies and protocols; the authors give a horizontal overview of how they fit together.
- **Architecture (Section III).** Four reference models are shown (three-layer, middleware-based, SOA-based, five-layer). The five-layer model has an *objects* (perception) layer of sensors and actuators, an *object abstraction* layer that transfers the data, a *service management* (middleware) layer that processes data and pairs services with requesters, an *application* layer and a *business* layer for system management and decisions. The authors consider the five-layer model the most applicable to IoT applications.
- **Protocols (Section V.A).** MQTT is described as publish/subscribe with publisher, subscriber and broker, built on TCP with three QoS levels and standardized by OASIS in 2013; CoAP, XMPP, AMQP and DDS are described for comparison. Citing another study, the authors note that MQTT has lower delay at low packet loss, while CoAP performs better at high loss.
- **Challenges (Sections VI–VII).** Interoperability between heterogeneous platforms, missing common security standards, scalability, and the processing of large IoT data volumes.
- **Relevance to our project.** The five-layer model gives the report a standard way to place our services: simulator (objects), MQTT broker and network relay (object abstraction), twin, control and `influx_writer` (service management), Node-RED dashboard (application) and the analysis scripts (business). The note on MQTT under high loss supports treating N2 (10 % loss) as the harsh end of our network levels.

### 2.9 [C9] Felter et al. (2015) – Performance of virtual machines and Linux containers

- **Problem.** Virtual machines isolate cloud workloads at a performance cost; do Linux containers do better?
- **Setup.** KVM and Docker 1.0 on a 16-core server, compared with native execution; micro-benchmarks for CPU, memory, network and I/O and two applications. The two-page conference version details MySQL; the full results are in the authors' technical report.
- **Findings.** Containers and virtual machines add almost no CPU and memory overhead except in extreme cases. Docker stays close to native for MySQL (gap approaching 2 % at high concurrency), while KVM loses more than 40 %. Docker's NAT networking adds overhead that matters for workloads with high packet rates; host networking removes it at the cost of network isolation. With tuning, Docker equals or exceeds KVM in every case tested.
- **Relevance to our project.** All services run as Docker containers on one host and talk through Docker's bridge network. The paper supports that this adds negligible processing overhead, and our load is far from the high packet rates where NAT overhead matters: under the normal network the end-to-end synchronization lag had a mean of about 2 ms and a p95 of at most 3 ms. It complements [A9], which covers containers for reproducibility rather than performance.

### 2.10 [C10] Dean and Barroso (2013) – The tail at scale

- **Problem.** Interactive services must respond quickly, and rare slow responses, not the average, decide how responsive a system feels.
- **Findings.** When a request waits for many components, rare delays add up: if one server is slow for 1 in 100 requests and a request needs 100 such servers, about 63 % of requests are slow. In a Google service the 99th-percentile latency of a single leaf request was 10 ms, but 140 ms for all leaf requests to finish. Variability comes from shared resources, background work, queueing, garbage collection and hardware power management.
- **Techniques.** Tail-tolerant designs, for example hedged requests sent to a second replica once the first exceeds the 95th-percentile latency, tied requests, micro-partitions, selective replication and returning good-enough partial results.
- **Relevance to our project.** It justifies reporting synchronization lag by its tail (p95, with the maximum over runs) and not only its mean (D-021, `analysis/metrics.py`). Our pipeline is a chain (simulator → relay → broker → twin), so a delay at any stage reaches the twin. The relay's jitter in N1 and N2 shows up in the tail: mean about 202 ms and 502 ms, p95 about 247 ms and 639 ms in the evaluation batch.

---

## 3. Comparison with Our Project

| Aspect | [C1] Eugster 2003 | [C2] Hunkeler 2008 | [C3] Light 2017 | [C4] Jensen 2017 | [C5] Grzesik 2020 | [C6] Rizzardi 2024 | **This project** |
|---|---|---|---|---|---|---|---|
| Type | Survey | Protocol design | Software paper | Survey | Benchmark | Case studies | Prototype with evaluation |
| Messaging | Pub/sub in general | MQTT, MQTT-S | MQTT (Mosquitto) | – | – | MQTT (Mosquitto) | **MQTT (Mosquitto 2.0)** |
| Storage | – | – | – | TSMS in general | InfluxDB, TimescaleDB, PostgreSQL, others | InfluxDB, MongoDB | **InfluxDB 2.7** |
| Visualization | – | – | – | – | – | Node-RED, Grafana, OpenHAB | **Node-RED Dashboard 2.0** |
| Deployment | – | ZigBee, TinyOS | Embedded to server | – | Raspberry Pi 4 | Raspberry Pi, VPS | **Docker Compose** |
| Measured performance | – | No | No | – | Insert rate, query time | Latency, delivery ratio, CPU | **Sync lag, message loss, state error, detection** |

The works [C7]–[C10] are not alternatives to our system but support single design and reporting choices:

| Work | Topic | What our project takes from it |
|---|---|---|
| [C7] Naik 2017 | MQTT vs CoAP, AMQP, HTTP | MQTT for back-end monitoring with per-topic QoS; a shared message envelope in `CONTRACT.md` |
| [C8] Al-Fuqaha 2015 | IoT architecture and protocols | Five-layer model to place our services in the report |
| [C9] Felter 2015 | Container performance | Docker adds negligible overhead at our message rates |
| [C10] Dean 2013 | Tail latency | Synchronization lag reported as p95 and maximum, not only the mean |

**Positioning.** These works justify the building blocks of our infrastructure rather than compete with it: publish/subscribe and MQTT for loosely coupled services ([C1], [C2]), Mosquitto as the broker ([C3]), a dedicated time-series database for the history ([C4], [C5]) and Node-RED for fast dashboard prototyping ([C6]). What they do not provide is an evaluation of the whole pipeline under controlled network impairment; [C6] measures latency only under normal conditions and [C3] reports no performance at all. Our evaluation measures synchronization lag and message loss end to end under three network levels.

---

## 4. Implications for Our Design

| Insight | Source | Action in our project |
|---|---|---|
| Space-decoupled services only share topic names | [C1] | All services communicate through the topics of `CONTRACT.md`; new subscribers need no change to publishers |
| Topic-based subscriptions are cheap; content filters cost more | [C1] | Fixed topic hierarchy; filtering by fields (e.g., `source`, `state`) is done by the subscriber |
| A central broker is a single point of failure | [C1] | One Mosquitto container with a healthcheck (D-002); listed as a limitation |
| QoS 0 is best effort, QoS 1 retransmits until acknowledged | [C2] | Telemetry and twin state at QoS 0, commands and alerts at QoS 1 (D-005) |
| Keep-alive detects dead connections, not missing data | [C2] | Application-level `TELEMETRY_TIMEOUT` alert in the twin (D-027) |
| Mosquitto is an established open-source broker but has no published benchmark | [C3] | Pinned Mosquitto image (D-002); broker latency covered by our own sync-lag measurement (D-022) |
| Time-series databases offer little stream processing | [C4] | Real-time logic in the services; InfluxDB for history and offline evaluation |
| InfluxDB writes are slower than PostgreSQL but fast enough at low rates; batching helps | [C5] | Our load is a few points per second; `influx_writer` already writes in batches (up to 500 points or once per second) |
| Choose a time-series database when retention, time windows and aggregation matter | [C5] | Explicit bucket retention and run-window queries (D-018, `export_runs.py`) |
| Node-RED speeds up prototyping of monitoring dashboards | [C6] | Node-RED Dashboard 2.0 with the flow kept in the repository (D-026) |
| Prototyping stacks often leave access control open | [C6], [C7] | Editor without login, no MQTT authentication or TLS, development credentials: listed as security limitations |
| MQTT has no message labelling; clients must agree on the format | [C7] | JSON envelope with `schema_version`, `source`, `seq`, `ts` (`CONTRACT.md`) |
| A layered reference model helps to explain an IoT system | [C8] | Architecture section of the report maps services to the five layers |
| Container overhead is negligible except at high packet rates with NAT | [C9] | All services in one Docker bridge network; overhead covered by the measured lag |
| The tail of the latency distribution, not the mean, decides responsiveness | [C10] | Sync lag reported as p95 and maximum (D-021); p99 can be added from the same data |

---

## 5. References (IEEE)

[C1] P. Th. Eugster, P. A. Felber, R. Guerraoui, and A.-M. Kermarrec, "The many faces of publish/subscribe," *ACM Comput. Surv.*, vol. 35, no. 2, pp. 114–131, Jun. 2003, doi: 10.1145/857076.857078.

[C2] U. Hunkeler, H. L. Truong, and A. Stanford-Clark, "MQTT-S — A publish/subscribe protocol for wireless sensor networks," in *Proc. 3rd Int. Conf. Commun. Syst. Softw. Middleware Workshops (COMSWARE)*, 2008, pp. 791–798, doi: 10.1109/COMSWA.2008.4554519.

[C3] R. A. Light, "Mosquitto: Server and client implementation of the MQTT protocol," *J. Open Source Softw.*, vol. 2, no. 13, Art. no. 265, May 2017, doi: 10.21105/joss.00265.

[C4] S. K. Jensen, T. B. Pedersen, and C. Thomsen, "Time series management systems: A survey," *IEEE Trans. Knowl. Data Eng.*, vol. 29, no. 11, pp. 2581–2600, Nov. 2017, doi: 10.1109/TKDE.2017.2740932.

[C5] P. Grzesik and D. Mrozek, "Comparative analysis of time series databases in the context of edge computing for low power sensor networks," in *Computational Science – ICCS 2020* (Lecture Notes in Computer Science, vol. 12141). Cham, Switzerland: Springer, 2020, pp. 371–383, doi: 10.1007/978-3-030-50426-7_28.

[C6] A. Rizzardi, S. Sicari, and A. Coen-Porisini, "Towards rapid modeling and prototyping of indoor and outdoor monitoring applications," *Sustain. Comput. Inform. Syst.*, vol. 41, Art. no. 100951, Jan. 2024, doi: 10.1016/j.suscom.2023.100951.

[C7] N. Naik, "Choice of effective messaging protocols for IoT systems: MQTT, CoAP, AMQP and HTTP," in *Proc. IEEE Int. Syst. Eng. Symp. (ISSE)*, Vienna, Austria, 2017, pp. 1–7, doi: 10.1109/SysEng.2017.8088251.

[C8] A. Al-Fuqaha, M. Guizani, M. Mohammadi, M. Aledhari, and M. Ayyash, "Internet of Things: A survey on enabling technologies, protocols, and applications," *IEEE Commun. Surveys Tuts.*, vol. 17, no. 4, pp. 2347–2376, 4th Quart. 2015, doi: 10.1109/COMST.2015.2444095.

[C9] W. Felter, A. Ferreira, R. Rajamony, and J. Rubio, "An updated performance comparison of virtual machines and Linux containers," in *Proc. IEEE Int. Symp. Perform. Anal. Syst. Softw. (ISPASS)*, 2015, pp. 171–172, doi: 10.1109/ISPASS.2015.7095802.

[C10] J. Dean and L. A. Barroso, "The tail at scale," *Commun. ACM*, vol. 56, no. 2, pp. 74–80, Feb. 2013, doi: 10.1145/2408776.2408794.
