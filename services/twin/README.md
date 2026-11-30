# Digital Twin Service

**Owner:** Role B · **Image:** built from this folder · **Entry point:** `python twin_service.py`

Mirrors the tank with its own model and compares the model with every telemetry message. It uses only `tank/telemetry`, `pump/command` and the nominal parameters in `config/tank_params.yaml`; it never reads `tank/groundtruth` (CONTRACT.md Section 4).

## Model (Phase 1)

For each telemetry message `k` the twin advances its last estimate by one explicit Euler step of the mass balance:

```
level_pred(k) = level_est(k-1) + Δt · (Q_in,nominal + Q_pump · pump_on − Q_out,measured(k)) / A
residual(k)   = level_measured(k) − level_pred(k)
```

- `Δt` is taken from the telemetry timestamps, so a gap after lost messages is predicted over its full length.
- `pump_on` is the last command on `pump/command`; before the first command the reported `pump_state` is used.
- The prediction is limited to `0 … height_m`.
- Phase 1 has no state correction: `level_est(k) = level_measured(k)`. The correction method is chosen in Phase 2.

`sync_lag_ms` is the publish time of `twin/state` minus the `ts` of the telemetry message. `missed_messages` counts the `seq` values missing since the previous `twin/state`. A lower `seq` with a later `ts` is treated as a publisher restart and re-initialises the twin; an older or duplicate message is ignored. `health` is always `"OK"` in Phase 1; fault detection and alerts follow in Phase 3.

## MQTT interface (see `CONTRACT.md`)

| Direction | Topic | QoS |
|---|---|---|
| Subscribe | `tank/telemetry` | 0 |
| Subscribe | `pump/command` | 1 |
| Publish | `twin/state` (one per telemetry message) | 0 |

## Configuration (D-014)

| Variable | Default | Description |
|---|---|---|
| `MQTT_HOST` | `localhost` (image: `mosquitto`) | Broker host |
| `MQTT_PORT` | `1883`, or `MQTT_PORT` from the local `.env` | Broker port |
| `MQTT_CLIENT_ID` | `twin` | Must be unique on the broker |
| `CONFIG_PATH` | `config/tank_params.yaml` (image: `/app/config/tank_params.yaml`) | Shared parameters |
| `LOG_LEVEL` | `INFO` | Log level |
| `RUN_DURATION_S` | `0` | Stop after this many seconds; `0` runs until stopped |

## Run on the host

The service imports the shared helpers from `services/common` (`wt_common`). Run these commands from the repository root. The second command is needed only once per virtual environment: it adds `services/common` to the import path of `.venv` with a `.pth` file.

```powershell
.venv\Scripts\python.exe -m pip install -r services\twin\requirements.txt
.venv\Scripts\python.exe -c "import pathlib, sysconfig; pathlib.Path(sysconfig.get_paths()['purelib'], 'wt_common.pth').write_text(str(pathlib.Path('services/common').resolve()))"
.venv\Scripts\python.exe services\twin\twin_service.py
```

## Tests

The tests find `wt_common` through `pythonpath` in `pytest.ini`; no installation is needed.

```powershell
Set-Location services\twin
..\..\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
..\..\.venv\Scripts\python.exe -m pytest
```

The tests cover the mass balance, a step-by-step comparison with `samples/groundtruth.jsonl`, the `twin/state` fields of `samples/twin_state.jsonl`, sequence gaps, duplicates, publisher restarts and invalid input.

## Docker

The image installs hash-locked wheels only (D-017). After a change in `requirements.txt`, regenerate `requirements.lock` as described in `services/simulator/README.md`.

The build uses this folder as its context and `services/common` as an additional named context `common`, from which `wt_common` is copied:

```powershell
docker build --build-context common=services\common -t wt-twin:dev services\twin
```

## Compose integration (for Role C)

```yaml
  twin:
    build:
      context: ./services/twin
      additional_contexts:
        common: ./services/common
    container_name: wt-twin
    restart: unless-stopped
    environment:
      MQTT_HOST: mosquitto
      MQTT_PORT: "1883"
      MQTT_CLIENT_ID: twin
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
