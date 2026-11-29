# Interface Contract

> **Version:** 0.1 · **Status:** APPROVED on 2026-11-29 (PR #1) – changes only through the change process below.
> **Change process:** open a GitHub issue using the *Contract change* template → approval from A, B and C → update this file and the matching `samples/` files in the same pull request → bump the version.

---

## 1. General Conventions

| Item | Rule |
|---|---|
| Transport | MQTT 3.1.1 over TCP |
| Broker address | `mosquitto:1883` inside the Docker network. From the host: `localhost:<MQTT_PORT>`, where `MQTT_PORT` is set in each member's local `.env` (default `1883`). |
| Payload format | JSON, UTF-8, one object per message. `NaN` and `Infinity` are not allowed. |
| Field names | `snake_case` |
| Units | SI units. The unit is part of the field name: `_m` (metres), `_m3s` (cubic metres per second), `_ms` (milliseconds), `_s` (seconds). |
| Enumerations | Upper-case strings, e.g. `"ON"`, `"LEAK"` |
| Timestamps | `ts` is Unix epoch time in **milliseconds**, UTC, integer. Every service takes `ts` from the system clock at the moment of publishing. |
| Sequence numbers | `seq` is an integer that starts at `0` when a service starts and increases by `1` for every message the service publishes on that topic. A decrease in `seq` together with an increase in `ts` means the publisher restarted. |
| Unknown fields | Consumers must ignore fields they do not know. This lets the contract grow without breaking existing services. |
| Client IDs | Each service uses a fixed, unique MQTT client ID equal to its service name (e.g. `simulator`, `twin`). |
| Shared parameters | All services read physical parameters and thresholds from `config/tank_params.yaml`. No service hard-codes these values. |

### 1.1 Common envelope

Every payload contains these fields:

| Field | Type | Description |
|---|---|---|
| `schema_version` | string | Contract version, currently `"0.1"` |
| `ts` | integer | Publish time (epoch ms, UTC) |
| `source` | string | Name of the publishing service |
| `seq` | integer | Per-topic sequence number of the publisher |

---

## 2. Topic Overview

| Topic | Publisher | Subscribers | QoS | Retained | Rate |
|---|---|---|---|---|---|
| `tank/telemetry/raw` | simulator | network_impairment, influx_writer | 0 | No | 1 Hz |
| `tank/telemetry` | network_impairment | twin, control, influx_writer, dashboard | 0 | No | 1 Hz |
| `tank/groundtruth` | simulator | influx_writer | 1 | No | 1 Hz |
| `pump/command` | control, dashboard | simulator, twin, influx_writer, dashboard | 1 | No | On change |
| `twin/state` | twin | influx_writer, dashboard | 0 | No | 1 Hz |
| `alerts` | twin | influx_writer, dashboard | 1 | No | On event |
| `faults/control` | fault_injection, dashboard | simulator | 1 | No | On event |
| `faults/events` | simulator | influx_writer, dashboard | 1 | No | On event |
| `network/config` | fault_injection, dashboard | network_impairment, influx_writer | 1 | Yes | On change |

**Network impairment (D-008):** The simulator publishes raw telemetry to `tank/telemetry/raw`. The `network_impairment` relay applies the delay and loss from `network/config` and republishes the unchanged payload to `tank/telemetry`. With `delay_ms = 0` and `loss_pct = 0` the relay forwards every message immediately. Comparing both topics gives the actual message loss.

---

## 3. Payload Schemas

### 3.1 `tank/telemetry`

Sensor readings as a real device would report them. Values contain sensor noise and may be affected by injected faults. The leak flow is **not** measured.

| Field | Type | Description |
|---|---|---|
| `tank_id` | string | Tank identifier |
| `level_m` | number | Measured water level |
| `outflow_m3s` | number | Measured consumer outflow (flow meter on the outlet) |
| `pump_state` | string | Reported pump relay state: `"ON"` or `"OFF"` |

```json
{"schema_version": "0.1", "ts": 1764424800000, "source": "simulator", "seq": 120, "tank_id": "tank-1", "level_m": 1.0132, "outflow_m3s": 0.0061, "pump_state": "OFF"}
```

### 3.2 `tank/groundtruth`

The true internal state of the simulated tank. It is **used only for evaluation**. The twin and the control service must never subscribe to this topic. It never passes through network impairment.

| Field | Type | Description |
|---|---|---|
| `tank_id` | string | Tank identifier |
| `telemetry_seq` | integer | `seq` of the telemetry message generated in the same simulation step |
| `level_m` | number | True water level |
| `inflow_m3s` | number | True inflow |
| `pump_flow_m3s` | number | Flow actually delivered by the pump |
| `outflow_m3s` | number | True consumer outflow |
| `leak_flow_m3s` | number | True leak flow (`0` when no leak is active) |
| `pump_state` | string | Commanded pump state: `"ON"` or `"OFF"` |
| `active_faults` | array of string | Active fault types, e.g. `["LEAK"]`; empty when none |
| `overflow` | boolean | `true` when `level_m` ≥ `overflow_level_m` |
| `dry_run` | boolean | `true` when `level_m` ≤ `dry_run_level_m` |

```json
{"schema_version": "0.1", "ts": 1764424800000, "source": "simulator", "seq": 120, "tank_id": "tank-1", "telemetry_seq": 120, "level_m": 1.0105, "inflow_m3s": 0.002, "pump_flow_m3s": 0.0, "outflow_m3s": 0.0059, "leak_flow_m3s": 0.0, "pump_state": "OFF", "active_faults": [], "overflow": false, "dry_run": false}
```

### 3.3 `pump/command`

| Field | Type | Description |
|---|---|---|
| `command` | string | `"ON"` or `"OFF"` |
| `reason` | string | `"LOW_THRESHOLD"`, `"HIGH_THRESHOLD"` or `"MANUAL"` |
| `level_m` | number | Level value the decision was based on |

```json
{"schema_version": "0.1", "ts": 1764424860000, "source": "control", "seq": 4, "command": "ON", "reason": "LOW_THRESHOLD", "level_m": 0.5981}
```

### 3.4 `twin/state`

| Field | Type | Description |
|---|---|---|
| `tank_id` | string | Tank identifier |
| `telemetry_seq` | integer | `seq` of the last telemetry message applied |
| `telemetry_ts` | integer | `ts` of the last telemetry message applied |
| `level_pred_m` | number | Level predicted by the model before the correction |
| `level_est_m` | number | Twin's estimated level after the correction |
| `residual_m` | number | `level_measured − level_pred` |
| `sync_lag_ms` | integer | `ts` of this message minus `telemetry_ts` |
| `missed_messages` | integer | Telemetry messages missing since the previous `twin/state` (from `seq` gaps) |
| `health` | string | `"OK"`, `"SUSPECT"` or `"FAULT"` |

```json
{"schema_version": "0.1", "ts": 1764424800042, "source": "twin", "seq": 120, "tank_id": "tank-1", "telemetry_seq": 120, "telemetry_ts": 1764424800000, "level_pred_m": 1.0098, "level_est_m": 1.0115, "residual_m": 0.0034, "sync_lag_ms": 42, "missed_messages": 0, "health": "OK"}
```

### 3.5 `alerts`

| Field | Type | Description |
|---|---|---|
| `alert_id` | string | UUID. The same ID is used when the alert is cleared. |
| `type` | string | `"LEAK"`, `"STUCK_SENSOR"`, `"PUMP_FAILURE"`, `"OVERFLOW"`, `"DRY_RUN"`, `"TELEMETRY_TIMEOUT"` |
| `state` | string | `"RAISED"` or `"CLEARED"` |
| `severity` | string | `"WARNING"` or `"CRITICAL"` |
| `message` | string | Short human-readable description |
| `evidence` | object | Values that triggered the alert (free-form, numbers only) |

```json
{"schema_version": "0.1", "ts": 1764424930000, "source": "twin", "seq": 0, "alert_id": "3f2a9c1e-7b4d-4e8a-9a51-0c6d2e8f1b77", "type": "LEAK", "state": "RAISED", "severity": "CRITICAL", "message": "Persistent negative residual detected", "evidence": {"mean_residual_m": -0.031, "window_s": 20}}
```

### 3.6 `faults/control`

A request to start or stop a fault. The simulator applies it.

| Field | Type | Description |
|---|---|---|
| `fault_id` | string | Unique fault identifier chosen by the requester |
| `type` | string | `"LEAK"`, `"STUCK_SENSOR"` or `"PUMP_FAILURE"` |
| `action` | string | `"START"` or `"STOP"` |
| `params` | object | Optional overrides for `faults` values in `config/tank_params.yaml` |

```json
{"schema_version": "0.1", "ts": 1764424900000, "source": "fault_injection", "seq": 0, "fault_id": "exp01-leak", "type": "LEAK", "action": "START", "params": {"max_rate_m3s": 0.002, "ramp_s": 30}}
```

### 3.7 `faults/events`

Published by the simulator at the moment a fault is **actually applied or removed**. This `ts` is the authoritative fault start or end time for computing detection time.

| Field | Type | Description |
|---|---|---|
| `fault_id` | string | Same as in `faults/control` |
| `type` | string | Fault type |
| `event` | string | `"STARTED"` or `"STOPPED"` |
| `telemetry_seq` | integer | `seq` of the first telemetry message affected (or no longer affected) |

```json
{"schema_version": "0.1", "ts": 1764424900100, "source": "simulator", "seq": 0, "fault_id": "exp01-leak", "type": "LEAK", "event": "STARTED", "telemetry_seq": 221}
```

### 3.8 `network/config`

Retained message holding the current impairment settings.

| Field | Type | Description |
|---|---|---|
| `delay_ms` | integer | Added one-way delay |
| `jitter_ms` | integer | Random variation added to the delay |
| `loss_pct` | number | Share of telemetry messages dropped, 0–100 |

```json
{"schema_version": "0.1", "ts": 1764424700000, "source": "fault_injection", "seq": 0, "delay_ms": 200, "jitter_ms": 20, "loss_pct": 5.0}
```

---

## 4. Rules for Each Service

| Service | Must | Must not |
|---|---|---|
| simulator | Publish `tank/telemetry/raw` and `tank/groundtruth` in the same step with matching `seq`; publish `faults/events` when a fault takes effect | Read anything from the twin |
| twin | Use only `tank/telemetry`, known nominal parameters and `pump/command` | Subscribe to `tank/groundtruth` |
| control | Decide using the hysteresis thresholds in `config/tank_params.yaml` | Subscribe to `tank/groundtruth` |
| network_impairment | Relay `tank/telemetry/raw` to `tank/telemetry` and apply delay and loss only to this stream | Change payload content |
| influx_writer | Store every topic in Section 2 | Modify or republish messages |

---

## 5. Resolved Questions

| # | Question | Resolution | Reference |
|---|---|---|---|
| 1 | Control input | The control service uses the measured level from `tank/telemetry` | D-009 |
| 2 | Pump command as twin input | The twin subscribes to `pump/command` and uses it as a known model input | Section 2 |
| 3 | Network impairment method | Relay service: `tank/telemetry/raw` to `network_impairment` to `tank/telemetry` | D-008 |
| 4 | QoS levels | QoS 0 for `tank/telemetry/raw`, `tank/telemetry` and `twin/state`; QoS 1 for all other topics | D-005 |
---

## 6. Approval

| Role | Member | Approved (date) |
|---|---|---|
| A | Hatice Kılıçer | 2026-11-29 |
| B | Esma (EsmaPlt) | 2026-11-29 |
| C | Ceyda (CeydaErginyurek) | 2026-11-29 |
