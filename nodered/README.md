# Node-RED Dashboard

**Owner:** Role C · **Container:** `wt-nodered` · **Dashboard:** `http://localhost:<NODERED_PORT>/dashboard` (default port `1880`)

Live view of the tank and its digital twin, built with FlowFuse Dashboard 2.0 (`@flowfuse/node-red-dashboard`) on Node-RED 5 (D-026).

## Contents of the dashboard

| Group | Widget | Source |
|---|---|---|
| Water level | Line chart, last 10 minutes: measured level and twin estimate | `tank/telemetry` → `level_m`, `twin/state` → `level_est_m` |
| Status | Gauge of the measured level (0 to `height_m` = 2 m; red below the dry-run limit and above the overflow limit, yellow outside the control band, green between 0.6 m and 1.4 m) | `tank/telemetry` → `level_m` |
| Status | Pump state | `tank/telemetry` → `pump_state` |
| Status | Twin residual (mm) | `twin/state` → `residual_m` |
| Status | Synchronization lag (ms) | `twin/state` → `sync_lag_ms` |
| Status | Twin health | `twin/state` → `health` |
| Faults and alerts | Active alerts of the twin: raised time, type, severity, message, evidence; a `CLEARED` alert leaves the table | `alerts` |
| Faults and alerts | Injected faults (ground truth): faults currently applied by the simulator | `faults/events` |
| Faults and alerts | Alert history: the last 15 `RAISED` and `CLEARED` events | `alerts` |
| Pop-up | Notification for every `RAISED` alert | `alerts` |

The dashboard only subscribes; it publishes nothing. The three tables are cleared when a new scenario starts, i.e. on the first `network/config` message of a `fault_injection` run (`source = fault_injection`, `seq = 0`), so alerts of a previous run do not stay on screen when the experiment runner recreates the twin (D-024). Their state lives in the flow context and is lost when Node-RED restarts. Clock times use the time zone in `TZ` (default `Europe/Istanbul`, set in `.env`). The broker address comes from `MQTT_HOST` and `MQTT_PORT` (D-014), referenced as `${MQTT_HOST}` and `${MQTT_PORT}` in the broker configuration node. The limits shown in the gauge are copied from `config/tank_params.yaml` and must be updated there if the parameters change.

## Files

| File | Purpose |
|---|---|
| `flows.json` | The flow; source of truth in the repository |
| `Dockerfile` | Official image `nodered/node-red:5.0.9-24` plus the dashboard package |
| `package.json`, `package-lock.json` | Pinned Node-RED and dashboard versions; `npm ci` installs exactly the locked versions with their integrity hashes (D-017 equivalent for npm). Install scripts are disabled (`--ignore-scripts`); none of the locked packages needs one. The copied files stay owned by root, and the container runs as the unprivileged user `node-red` |

In the container, `./nodered` is mounted at `/flows` and Node-RED reads and writes `/flows/flows.json`. Runtime files (settings, context) live in the named volume `nodered-data` and are not part of the repository.

## Editing the flow

1. Open the editor at `http://localhost:1880`, change the flow and press **Deploy**.
2. Node-RED writes the change straight into `nodered/flows.json`; commit that file on a feature branch.

The editor has no login. It is reachable only on the local machine and is meant for development; this is listed as a security limitation.

## Updating the dependencies

Run in `nodered/` with Node.js 22.9 or newer, after changing the versions in `package.json`:

```powershell
npm install --package-lock-only --omit=dev
```

Then rebuild: `docker compose up -d --build nodered`.
