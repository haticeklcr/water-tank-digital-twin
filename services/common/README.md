# Shared Runtime Helpers (`wt_common`)

**Owner:** Role B · **Used by:** `services/control`, `services/twin`

Code that both Role B services need in exactly the same form, kept in one place:

| Function | Purpose |
|---|---|
| `read_env_file` | Reads `KEY=VALUE` lines from the local `.env` (host runs only) |
| `load_runtime_settings` | D-014 settings: `MQTT_HOST`, `MQTT_PORT`, `MQTT_CLIENT_ID` (defaults to the service name), `RUN_DURATION_S` |
| `configure_logging` | Logs to stdout with the level from `LOG_LEVEL` |
| `run_mqtt_service` | Connects, subscribes, dispatches each message to the service's handler, reconnects automatically, stops cleanly on SIGINT/SIGTERM or after `RUN_DURATION_S` |

The services keep all domain logic (hysteresis, twin model, payloads) in their own folders.

## Use

- **Host:** run once from the repository root, so that `.venv` finds `wt_common` (adds a `wt_common.pth` file to the virtual environment; nothing is installed):

  ```powershell
  .venv\Scripts\python.exe -c "import pathlib, sysconfig; pathlib.Path(sysconfig.get_paths()['purelib'], 'wt_common.pth').write_text(str(pathlib.Path('services/common').resolve()))"
  ```

  `wt_common` has no packaging metadata of its own; its only dependency, `paho-mqtt`, is pinned and hash-locked in each service's `requirements.txt` and `requirements.lock` (D-017).
- **Docker:** each service image copies `wt_common` from the named build context `common` (see the service READMEs). No extra package installation is needed in the image.
- **Tests of the services:** `pytest.ini` adds `../common` to `pythonpath`.

## Tests

```powershell
Set-Location services\common
..\..\.venv\Scripts\python.exe -m pytest
```
