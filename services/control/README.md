# Control Service

**Owner:** Role B · **Image:** built from this folder · **Entry point:** `python control_service.py`

Switches the virtual pump with hysteresis-based feedback control. The input is the **measured** level from `tank/telemetry` (decision D-009); the thresholds come from `config/tank_params.yaml` (`control.low_threshold_m`, `control.high_threshold_m`).

## Control rule

| Reported pump state | Measured level | Command | `reason` |
|---|---|---|---|
| `OFF` | `level_m ≤ low_threshold_m` (0.6 m) | `ON` | `LOW_THRESHOLD` |
| `ON` | `level_m ≥ high_threshold_m` (1.4 m) | `OFF` | `HIGH_THRESHOLD` |
| any | between the thresholds | none | – |

A command is published only when the pump has to switch. After a command, the same command is not repeated while telemetry still reports the old pump state, unless that state has not changed after `COMMAND_RETRY_S` (5 s), for example because the command was lost.

## MQTT interface (see `CONTRACT.md`)

| Direction | Topic | QoS |
|---|---|---|
| Subscribe | `tank/telemetry` | 0 |
| Publish | `pump/command` | 1 |

## Robustness

| Situation | Behaviour |
|---|---|
| Invalid telemetry (invalid JSON, missing fields, non-finite numbers, unknown pump state) | Logged and ignored |
| Duplicate or out-of-order telemetry (`ts` not newer than the last accepted message) | Ignored |
| Stale telemetry (`ts` more than `MAX_TELEMETRY_AGE_S` = 3 s behind the control service's clock) | Ignored, with a warning; the pump is not switched on old data |
| Telemetry resumes after more than `GAP_WARNING_S` = 5 s | Warning with the length of the gap |
| Publisher restart (`seq` starts again, `ts` later) | Accepted, because only `ts` is compared |

The 3 s limit is well above the largest delay of the network scenarios (N2: 500 ± 150 ms, D-023). The age check compares the telemetry `ts` (simulator clock) with the control service's clock, so both must run on hosts with synchronized clocks; in Docker Compose they share the host clock. The `TELEMETRY_TIMEOUT` alert for missing telemetry is raised by the twin (CONTRACT 3.5), not by the control service.

## Known limitation: manual pump commands

The dashboard may publish `pump/command` with `reason: "MANUAL"` (CONTRACT 3.3), but the control service does not subscribe to `pump/command` (CONTRACT Section 2). It sees a manual switch only through the reported `pump_state` in telemetry and applies the hysteresis rule again on the next message. A manual `OFF` while the level is at or below `low_threshold_m` is therefore switched back `ON` within about one second, and a manual `ON` above `high_threshold_m` is switched back `OFF`. Between the thresholds a manual command is kept. Supporting a manual override period requires a contract change (control subscribing to `pump/command`); this is tracked as a GitHub issue.

## Configuration (D-014)

| Variable | Default | Description |
|---|---|---|
| `MQTT_HOST` | `localhost` (image: `mosquitto`) | Broker host |
| `MQTT_PORT` | `1883`, or `MQTT_PORT` from the local `.env` | Broker port |
| `MQTT_CLIENT_ID` | `control` | Must be unique on the broker |
| `CONFIG_PATH` | `config/tank_params.yaml` (image: `/app/config/tank_params.yaml`) | Shared parameters |
| `LOG_LEVEL` | `INFO` | Log level |
| `RUN_DURATION_S` | `0` | Stop after this many seconds; `0` runs until stopped |

## Run on the host

The service imports the shared helpers from `services/common` (`wt_common`). Run these commands from the repository root. The second command is needed only once per virtual environment: it adds `services/common` to the import path of `.venv` with a `.pth` file.

```powershell
.venv\Scripts\python.exe -m pip install -r services\control\requirements.txt
.venv\Scripts\python.exe -c "import pathlib, sysconfig; pathlib.Path(sysconfig.get_paths()['purelib'], 'wt_common.pth').write_text(str(pathlib.Path('services/common').resolve()))"
.venv\Scripts\python.exe services\control\control_service.py
```

## Tests

The tests find `wt_common` through `pythonpath` in `pytest.ini`; no installation is needed.

```powershell
Set-Location services\control
..\..\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
..\..\.venv\Scripts\python.exe -m pytest
```

The tests cover the hysteresis rule, invalid input, command suppression and retry, the runtime settings, and a replay of `samples/telemetry.jsonl` that must produce exactly the command in `samples/pump_command.jsonl`.

## Docker

The image installs hash-locked wheels only (D-017). After a change in `requirements.txt`, regenerate `requirements.lock` as described in `services/simulator/README.md`.

The build uses this folder as its context and `services/common` as an additional named context `common`, from which `wt_common` is copied:

```powershell
docker build --build-context common=services\common -t wt-control:dev services\control
```

## Compose integration (for Role C)

```yaml
  control:
    build:
      context: ./services/control
      additional_contexts:
        common: ./services/common
    container_name: wt-control
    restart: unless-stopped
    environment:
      MQTT_HOST: mosquitto
      MQTT_PORT: "1883"
      MQTT_CLIENT_ID: control
      CONFIG_PATH: /app/config/tank_params.yaml
      LOG_LEVEL: INFO
    volumes:
      - ./config:/app/config:ro
    depends_on:
      mosquitto:
        condition: service_healthy
    networks:
      - iot-net
```
