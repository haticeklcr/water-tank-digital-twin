# Network Impairment Relay

**Owner:** Role A · **Image:** built from this folder · **Entry point:** `python -m impairment`

Relays sensor telemetry from `tank/telemetry/raw` to `tank/telemetry` (decision D-008) and applies the delay, jitter and loss set on `network/config` (model: D-022). The payload is forwarded byte for byte; only timing and delivery change.

## Versions

| Version | Phase | Behaviour |
|---|---|---|
| v0 | 1 | Pass-through: every message is forwarded immediately |
| v1 (current) | 4 | Delay, jitter and loss from the retained `network/config` topic |

## Impairment model (D-022)

| Aspect | Behaviour |
|---|---|
| Loss | Each message is dropped independently with probability `loss_pct / 100` |
| Delay | `delay_ms + u`, with `u` uniform in `[−jitter_ms, +jitter_ms]`, clamped at 0 |
| Order | Messages leave in arrival order (release time = max(previous release, arrival + delay)) |
| Random numbers | Seeded with `network_impairment:<seed>`; `<seed>` is `RANDOM_SEED`, otherwise `simulation.random_seed` from the tank parameters |
| Initial settings | `network` section of `config/tank_params.yaml` |
| Runtime changes | A valid `network/config` message applies to every message that arrives afterwards; messages already waiting keep their release time |
| Invalid settings | Logged and ignored; the previous settings stay active |

## MQTT interface (see `CONTRACT.md`)

| Direction | Topic | QoS |
|---|---|---|
| Subscribe | `network/config` (retained) | 1 |
| Subscribe | `tank/telemetry/raw` | 0 |
| Publish | `tank/telemetry` | 0 |

The relay logs the active settings at startup and on every change, and every `STATS_INTERVAL_S` seconds the counters `received`, `forwarded`, `dropped`, `queued`, `config_applied` and `config_rejected` together with the active settings.

## Configuration

| Variable | Default | Description |
|---|---|---|
| `MQTT_HOST` | `localhost` (image: `mosquitto`) | Broker host |
| `MQTT_PORT` | `1883` | Broker port |
| `MQTT_CLIENT_ID` | `network_impairment` | Must be unique on the broker |
| `CONFIG_PATH` | `/app/config/tank_params.yaml` | Shared tank parameters (initial network settings, default seed) |
| `RANDOM_SEED` | – | Seed of the run; overrides `simulation.random_seed` |
| `LOG_LEVEL` | `INFO` | Log level |
| `STATS_INTERVAL_S` | `30` | Interval of the counter log line |
| `RUN_DURATION_S` | `0` | Stop after this many seconds; `0` runs until stopped |
| `HEALTH_FILE` | `<temp dir>/network_impairment.health` (image: `/tmp/network_impairment.health`) | Heartbeat file read by the health check |
| `HEARTBEAT_INTERVAL_S` | `5` | Interval of the heartbeat |
| `HEALTH_MAX_AGE_S` | `15` | Health check only: maximum age of the heartbeat |

## Health check

The relay writes a heartbeat file every `HEARTBEAT_INTERVAL_S` seconds, but only after the broker has confirmed both subscriptions and while the dispatcher thread is running. The image's `HEALTHCHECK` runs `python -m impairment.health`, which reports the container as unhealthy when the heartbeat is missing or older than `HEALTH_MAX_AGE_S`. The simulator waits for this state (`depends_on: condition: service_healthy`), so no raw telemetry is published before the relay can forward it.

```powershell
docker inspect --format "{{.State.Health.Status}}" wt-network-impairment
docker exec wt-network-impairment python -m impairment.health
```

## Stale retained settings

Mosquitto stores retained messages on disk, so the last `network/config` survives broker restarts and is applied again when the relay starts. Scenario runs publish their own settings at `t = 0`. To remove the retained message and return to the values in `config/tank_params.yaml`:

```powershell
docker exec wt-mosquitto mosquitto_pub -t network/config -r -n
docker restart wt-network-impairment
```

The empty message deletes the retained value; the relay logs it as an ignored message and the restart reloads the initial settings.

## Live validation (D-022, Step 4.5)

`validation/measure.py` checks the running relay against the acceptance criteria of D-022. It only observes MQTT traffic (`tank/telemetry/raw`, `tank/telemetry`, `network/config`); the network settings are set by the `fault_injection` service with the S0 scenario of each level (`s0_baseline.yaml`, `n1_s0_baseline.yaml`, `n2_s0_baseline.yaml`). Messages are paired by `seq`, and the delay of a message is the difference of its two arrival times at the observer, so no clock synchronization is needed.

| Phase | Settings | Checks |
|---|---|---|
| `baseline` | 0 ms, 0 ms, 0 % | order, zero loss, p95 delay ≤ 20 ms (its mean is the baseline for the other phases) |
| `n1`, `n2` | N1, N2 (D-023) | order; loss within ±3 binomial standard deviations; mean delay above baseline within ±10 ms of `delay_ms`; every sample within [`delay_ms − jitter_ms − 5`, `delay_ms + jitter_ms + 20`] ms above baseline |
| `switch` | baseline, then N2 during the run | messages before the switch pass through; the first message after the switch, and every later one, is delayed by at least `delay_ms − jitter_ms − 5` ms |

Run the observer inside the Docker network, with the broker, relay and simulator running (about 33 minutes with the default 600 s per phase). The relay image already contains the dependencies; the repository is mounted so that the tool can call `fault_injection` and write its results:

```powershell
docker run --rm --network wt-iot-net `
  -v "${PWD}:/repo" `
  -w /repo/services/network_impairment `
  -e MQTT_HOST=mosquitto -e MQTT_PORT=1883 `
  water-tank-digital-twin-network_impairment `
  python -m validation.measure
```

Do not run the observer on the Windows host: the port forwarding of Docker Desktop delayed single raw messages by up to about 20 ms relative to the relay, which made delays look shorter than they were (D-022, run 1). Per-message CSV files and `summary.json` are written to `experiments/results/relay_validation_<UTC time>/` (not committed). At the end the tool restores the normal network settings.

## Tests

```powershell
Set-Location services\network_impairment
..\..\.venv\Scripts\python.exe -m pytest
```

The tests use a simulated clock, so delay, jitter and loss are checked without waiting in real time.

Docker Compose: the relay is part of the main `docker-compose.yml`; its health check decides when the simulator starts.
