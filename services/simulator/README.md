# Tank Simulator Service

**Owner:** Role A · **Image:** built from this folder · **Entry point:** `python -m simulator`

Simulates a single water tank in real time and publishes sensor telemetry and ground truth every second.

## Behaviour

- Mass balance `dh/dt = (Q_in + Q_pump − Q_out − Q_leak) / A`, explicit Euler with `simulation.step_s`.
- Level is limited to `[0, tank.height_m]`. When the tank is empty, outflow and leak are reduced so that mass balance holds.
- Sensor reading = true level + Gaussian noise (`sensor.level_noise_std_m`), limited to the sensor range.
- Fixed-rate loop (`simulation.publish_period_s`); late ticks are logged and caught up.
- Keeps simulating while the broker is unavailable and reconnects automatically (1–30 s back-off).
- Fault hooks for Phase 3 are implemented in the model (leak ramp, pump delivered-flow ratio, stuck sensor) but not yet connected to MQTT.

## MQTT interface (see `CONTRACT.md`)

| Direction | Topic | QoS | Notes |
|---|---|---|---|
| Publish | `tank/telemetry/raw` | 0 | Sensor readings; relayed to `tank/telemetry` by `network_impairment` |
| Publish | `tank/groundtruth` | 1 | True state, same `seq` and `ts` as the telemetry of the same step |
| Subscribe | `pump/command` | 1 | `command` = `ON` / `OFF`; applied at the start of the next step; invalid payloads are logged and ignored |

## Configuration

| Variable | Default | Description |
|---|---|---|
| `MQTT_HOST` | `localhost` (image: `mosquitto`) | Broker host |
| `MQTT_PORT` | `1883` | Broker port |
| `MQTT_CLIENT_ID` | `simulator` | Must be unique on the broker |
| `CONFIG_PATH` | `/app/config/tank_params.yaml` | Shared tank parameters |
| `LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING`, `ERROR` |
| `RUN_DURATION_S` | `0` | Stop after this many seconds; `0` runs until stopped |

The service validates `config/tank_params.yaml` at start-up and exits with a clear message if a value is invalid.

## Run and test locally (Windows, from the repository root)

```powershell
.\.venv\Scripts\python.exe -m pip install -r services\simulator\requirements-dev.txt
Set-Location services\simulator
..\..\.venv\Scripts\python.exe -m pytest
$env:MQTT_PORT = "11883"; $env:CONFIG_PATH = "..\..\config\tank_params.yaml"; $env:RUN_DURATION_S = "20"
..\..\.venv\Scripts\python.exe -m simulator
```

## Run in Docker (Role A development setup)

`compose.dev.yml` adds this service and `network_impairment` on top of the main `docker-compose.yml` without modifying it:

```bash
docker compose -f docker-compose.yml -f services/simulator/compose.dev.yml up -d --build
```

## Compose integration (for Role C)

Proposed service definitions for the main `docker-compose.yml`. They assume the broker service is called `mosquitto` and the network is called `iot-net`.

```yaml
  network_impairment:
    build: ./services/network_impairment
    container_name: wt-network-impairment
    restart: unless-stopped
    environment:
      MQTT_HOST: mosquitto
      MQTT_PORT: "1883"
      MQTT_CLIENT_ID: network_impairment
      LOG_LEVEL: INFO
      STATS_INTERVAL_S: "30"
    depends_on:
      mosquitto:
        condition: service_healthy
    networks:
      - iot-net

  simulator:
    build: ./services/simulator
    container_name: wt-simulator
    restart: unless-stopped
    environment:
      MQTT_HOST: mosquitto
      MQTT_PORT: "1883"
      MQTT_CLIENT_ID: simulator
      CONFIG_PATH: /app/config/tank_params.yaml
      LOG_LEVEL: INFO
    volumes:
      - ./config:/app/config:ro
    depends_on:
      mosquitto:
        condition: service_healthy
      network_impairment:
        condition: service_started
    networks:
      - iot-net
```

Once these definitions are in the main `docker-compose.yml`, `compose.dev.yml` will be removed.
