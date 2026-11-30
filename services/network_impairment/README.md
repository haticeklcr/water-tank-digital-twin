# Network Impairment Relay

**Owner:** Role A · **Image:** built from this folder · **Entry point:** `python -m impairment`

Relays sensor telemetry from `tank/telemetry/raw` to `tank/telemetry` (decision D-008). The payload is forwarded byte for byte; only timing and delivery can change.

## Versions

| Version | Phase | Behaviour |
|---|---|---|
| v0 (current) | 1 | Pass-through: every message is forwarded immediately |
| v1 (planned) | 4 | Delay, jitter and loss from the retained `network/config` topic |

The forwarding decision is made by a policy object (`plan()` returns a delay in seconds, or `None` to drop), so v1 only adds a new policy.

## MQTT interface (see `CONTRACT.md`)

| Direction | Topic | QoS |
|---|---|---|
| Subscribe | `tank/telemetry/raw` | 0 |
| Publish | `tank/telemetry` | 0 |

The relay logs `received`, `forwarded` and `dropped` counters every `STATS_INTERVAL_S` seconds and once at shutdown.

## Configuration

| Variable | Default | Description |
|---|---|---|
| `MQTT_HOST` | `localhost` (image: `mosquitto`) | Broker host |
| `MQTT_PORT` | `1883` | Broker port |
| `MQTT_CLIENT_ID` | `network_impairment` | Must be unique on the broker |
| `LOG_LEVEL` | `INFO` | Log level |
| `STATS_INTERVAL_S` | `30` | Interval of the counter log line |
| `RUN_DURATION_S` | `0` | Stop after this many seconds; `0` runs until stopped |

## Tests

```powershell
Set-Location services\network_impairment
..\..\.venv\Scripts\python.exe -m pytest
```

Docker and compose integration: see `services/simulator/README.md`.
