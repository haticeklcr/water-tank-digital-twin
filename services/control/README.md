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

Invalid telemetry (invalid JSON, missing fields, non-finite numbers, unknown pump state) is logged and ignored.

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
