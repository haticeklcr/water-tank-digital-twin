# InfluxDB Writer Service

**Owner:** Role C · **Image:** built from this folder · **Entry point:** `python -m influx_writer`

Subscribes to every topic in `CONTRACT.md` Section 2 and stores each message as one point in the InfluxDB 2.7 bucket. It never modifies or republishes messages (`CONTRACT.md` Section 4).

## Data model

| Element | Rule |
|---|---|
| Measurement | Topic with `/` replaced by `_`, e.g. `tank/telemetry/raw` → `tank_telemetry_raw` |
| Timestamp | Payload `ts` (publish time, ms) stored with nanosecond precision as `ts × 10⁶ + (seq mod 10⁶)`. Truncating to milliseconds gives `ts` exactly; the `seq` offset keeps two messages with the same `ts` from overwriting each other. |
| Tags | String values of `schema_version`, `source`, `tank_id`, `type`, `state`, `severity`, `event`, `action`, `command`, `reason`, `health`, `fault_id` |
| Fields | All other payload fields, plus `received_ts` (writer receive time, epoch ms) |
| Integer fields | Top-level `seq`, `missed_messages` and keys ending in `_seq`, `_ts`, `_ms`, `_count` |
| Float fields | All other numbers, so that a value such as `1` and `1.0132` never cause a field type conflict |
| Nested objects | Flattened with `_`, e.g. `evidence.window_s` → `evidence_window_s` (always float) |
| Lists | Strings joined with `,` (`active_faults` → `"LEAK,STUCK_SENSOR"`) plus `<key>_count` |
| Invalid messages | Invalid JSON, `NaN`/`Infinity`, or a missing or wrongly typed envelope field: logged as a warning and skipped |

| Topic | Measurement | Subscription QoS |
|---|---|---|
| `tank/telemetry/raw` | `tank_telemetry_raw` | 0 |
| `tank/telemetry` | `tank_telemetry` | 0 |
| `tank/groundtruth` | `tank_groundtruth` | 1 |
| `pump/command` | `pump_command` | 1 |
| `twin/state` | `twin_state` | 0 |
| `alerts` | `alerts` | 1 |
| `faults/control` | `faults_control` | 1 |
| `faults/events` | `faults_events` | 1 |
| `network/config` | `network_config` | 1 |

## Settings

| Variable | Default | Description |
|---|---|---|
| `MQTT_HOST` | `localhost` (image: `mosquitto`) | Broker host |
| `MQTT_PORT` | `1883` | Broker port |
| `MQTT_CLIENT_ID` | `influx_writer` | Must be unique on the broker |
| `LOG_LEVEL` | `INFO` | Log level |
| `INFLUX_URL` | `http://localhost:8086` (image: `http://influxdb:8086`) | InfluxDB address |
| `INFLUX_TOKEN` | – (required) | API token |
| `INFLUX_ORG` | – (required) | Organization |
| `INFLUX_BUCKET` | – (required) | Bucket |
| `INFLUX_FLUSH_INTERVAL_MS` | `1000` | Maximum time a point waits in the write batch |
| `STATS_INTERVAL_S` | `30` | Interval of the statistics log line |
| `RUN_DURATION_S` | `0` | Stop after this many seconds (`0` = run until stopped) |

Every `STATS_INTERVAL_S` the service logs `received`, `queued`, `rejected`, `written` and `write_errors`.

## Usage

```powershell
docker compose up -d --build
docker compose logs -f influx_writer
```

Run on the host against the containers (from the repository root, values from `.env`):

```powershell
.venv\Scripts\python.exe -m pip install -r services\influx_writer\requirements-dev.txt
$env:INFLUX_TOKEN = "<INFLUX_TOKEN from .env>"; $env:INFLUX_ORG = "n22"; $env:INFLUX_BUCKET = "water_tank"
Set-Location services\influx_writer
..\..\.venv\Scripts\python.exe -m influx_writer
```

## Dependencies

`requirements.txt` is used for local development. `requirements.lock` pins every package for the Docker image with SHA-256 hashes (D-017). All dependencies are pure-Python wheels, so the same hashes apply to x86_64 and aarch64.

## Tests

```powershell
Set-Location services\influx_writer
..\..\.venv\Scripts\python.exe -m pytest
```
