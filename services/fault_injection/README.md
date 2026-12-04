# Fault Injection Service

**Owner:** Role A · **Image:** built from this folder · **Entry point:** `python -m fault_injection`

Replays an experiment scenario from `experiments/scenarios/` over MQTT. It is a one-shot job: it starts, publishes the scenario's messages at their scheduled times and exits after `duration_s`.

## Behaviour

1. Loads and validates the scenario file (format: `experiments/scenarios/README.md`). Only files directly inside the scenarios folder are accepted. Invalid files are rejected before anything is published: events outside `(0, duration_s)`, unknown fault types or actions, a `STOP` without a matching `START`, two overlapping faults of the same type, duplicate seeds, or out-of-range network values.
2. At `t = 0` publishes the scenario's network settings on `network/config` (retained).
3. Publishes each event on `faults/control` at `t = at_s`, using an absolute schedule so that delays do not accumulate.
4. Waits until `duration_s` and exits (or right after the last event with `--no-wait-end`). Before exiting it waits up to 5 s until the broker has confirmed every published message (QoS 1), so a short run such as `--no-wait-end` on an S0 scenario still delivers its `network/config`.

The simulator applies each fault at its next step and publishes the authoritative fault time on `faults/events` (D-007). The scenario seeds are logged for reference; the seed of a run is passed to the simulator through `RANDOM_SEED`.

## MQTT interface (see `CONTRACT.md`)

| Direction | Topic | QoS | Retained |
|---|---|---|---|
| Publish | `network/config` | 1 | Yes |
| Publish | `faults/control` | 1 | No |

## Usage

```powershell
# Validate all scenarios and the seed rules (no broker needed)
..\..\.venv\Scripts\python.exe -m fault_injection --validate

# Run a scenario against the broker on the host
$env:MQTT_PORT = "11883"
..\..\.venv\Scripts\python.exe -m fault_injection --scenario ..\..\experiments\scenarios\s1_leak.yaml
```

| Option / variable | Default | Description |
|---|---|---|
| `--scenario` / `SCENARIO_PATH` | – | Scenario file to run; a file name or a path inside the scenarios folder |
| `--validate [file]` | – | Validate one file, or every `*.yaml` in the scenarios folder plus the seed rules (D-023) if no file is given, and exit |
| `SCENARIOS_DIR` | `/app/experiments/scenarios` in the image, `experiments/scenarios` of the repository on the host | Folder from which scenario files may be loaded |
| `--no-wait-end` | off | Exit after the last event |
| `MQTT_HOST` | `localhost` (image: `mosquitto`) | Broker host |
| `MQTT_PORT` | `1883` | Broker port |
| `MQTT_CLIENT_ID` | `fault_injection` | Must be unique on the broker; also used as `source` |
| `LOG_LEVEL` | `INFO` | Log level |

## Docker

The image's entry point is `python -m fault_injection`; without arguments it validates `/app/experiments/scenarios`. The service has the compose profile `experiment`, so `docker compose up` does not start it; it is run as a one-shot job:

```bash
# Role A overlay (until Role C integrates the services)
docker compose -f docker-compose.yml -f services/simulator/compose.dev.yml --profile experiment run --rm fault_injection
docker compose -f docker-compose.yml -f services/simulator/compose.dev.yml --profile experiment run --rm fault_injection --scenario /app/experiments/scenarios/s1_leak.yaml
```

### Compose integration (for Role C)

```yaml
  fault_injection:
    build: ./services/fault_injection
    profiles:
      - experiment
    restart: "no"
    environment:
      MQTT_HOST: mosquitto
      MQTT_PORT: "1883"
      MQTT_CLIENT_ID: fault_injection
      LOG_LEVEL: INFO
    volumes:
      - ./experiments:/app/experiments:ro
    depends_on:
      mosquitto:
        condition: service_healthy
    networks:
      - iot-net
```

## Tests

```powershell
Set-Location services\fault_injection
..\..\.venv\Scripts\python.exe -m pytest
```
