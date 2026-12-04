# Digital Twin Service

**Owner:** Role B · **Image:** built from this folder · **Entry point:** `python twin_service.py`

Mirrors the tank with its own model and compares the model with every telemetry message. It uses only `tank/telemetry`, `pump/command` and the nominal parameters in `config/tank_params.yaml`; it never reads `tank/groundtruth` (CONTRACT.md Section 4).

## Model and correction (D-025)

For each telemetry message `k` the twin predicts the level from its last estimate with an explicit Euler step of the mass balance, then corrects the prediction with a scalar Kalman filter:

```
level_pred(k) = level_est(k-1) + Δt · (Q_in,nominal + Q_pump · pump_on − Q_out,measured(k)) / A
P⁻            = P(k-1) + q · Δt²                  q = (outflow_noise_std_m3s / A)²
K             = P⁻ / (P⁻ + r)                     r = level_noise_std_m²
level_est(k)  = level_pred(k) + K · (level_measured(k) − level_pred(k))
P(k)          = (1 − K) · P⁻
residual(k)   = level_measured(k) − level_pred(k)
```

- `Δt` is taken from the telemetry timestamps, so a gap after lost messages is predicted over its full length, and the larger `P⁻` makes the twin trust the next measurement more.
- `pump_on` follows the commands on `pump/command`. The simulator applies a command at its next step for the whole step, so the twin moves the command `ts` back to the start of the step in which it arrived (`simulation.step_s`) and splits the prediction there when the pump switches inside a telemetry gap. Before the first command the reported `pump_state` is used.
- The noise values come from the `sensor` section of `config/tank_params.yaml`; with the v0.1 values the gain converges to about 0.039. The log shows the current gain every 10 messages.
- The prediction and the estimate are limited to `0 … height_m`.

`sync_lag_ms` is the publish time of `twin/state` minus the `ts` of the telemetry message. `missed_messages` counts the `seq` values missing since the previous `twin/state`. A lower `seq` with a later `ts` is treated as a publisher restart and re-initialises the twin; an older or duplicate message is ignored. `health` is always `"OK"` until fault detection and alerts are added in Phase 3.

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

The tests cover the mass balance, a step-by-step comparison with `samples/groundtruth.jsonl`, the Kalman gain (steady state and after gaps), the estimate error against the sample ground truth, pump-switch timing, the `twin/state` fields of `samples/twin_state.jsonl`, sequence gaps, duplicates, publisher restarts and invalid input.

## Development evaluation

`dev/closed_loop_eval.py` runs Role A's tank and sensor models, the control service and the twin together without MQTT and prints the state error against the true level and the alerts of the fault detector (D-016: use seeds outside the scenario sets; seeds 100–299 are refused). Loss and delay are applied to the telemetry of both the twin and the control service, as in the relay. Options: `--seed`, `--seeds 1-20` (batch summary), `--scenario <scenario_id>` (duration, faults and network of a file in `experiments/scenarios/`, e.g. `S1` or `N2-S3`), `--duration`, `--loss`, `--delay-ms`, `--jitter-ms`, `--leak START STOP`, `--stuck START STOP`, `--pump-failure START STOP`, `--fixed-gain K`, `--raw-switch-time`.

```powershell
.venv\Scripts\python.exe services\twin\dev\closed_loop_eval.py
.venv\Scripts\python.exe services\twin\dev\closed_loop_eval.py --scenario N2-S3 --seeds 1-20
```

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
