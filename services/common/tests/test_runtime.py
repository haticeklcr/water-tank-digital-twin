import logging
import threading

import pytest
from wt_common import runtime


@pytest.fixture
def clean_env(monkeypatch):
    for name in ("MQTT_HOST", "MQTT_PORT", "MQTT_CLIENT_ID", "RUN_DURATION_S"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_env_file_is_parsed(tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("# comment\n\nMQTT_PORT = 1884\nBROKEN\nA=b=c\n", encoding="utf-8")
    assert runtime.read_env_file(env_file) == {"MQTT_PORT": "1884", "A": "b=c"}


def test_missing_env_file_gives_no_values(tmp_path):
    assert runtime.read_env_file(tmp_path / "missing.env") == {}


def test_defaults_use_the_service_name(clean_env, tmp_path):
    settings = runtime.load_runtime_settings("twin", tmp_path / "missing.env")
    assert settings == runtime.RuntimeSettings("localhost", 1883, "twin", 0.0)


def test_environment_overrides_env_file(clean_env, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("MQTT_PORT=1884\nMQTT_HOST=filehost\n", encoding="utf-8")
    clean_env.setenv("MQTT_HOST", "mosquitto")
    clean_env.setenv("MQTT_CLIENT_ID", "custom")
    clean_env.setenv("RUN_DURATION_S", "12.5")
    settings = runtime.load_runtime_settings("control", env_file)
    assert settings == runtime.RuntimeSettings("mosquitto", 1884, "custom", 12.5)


@pytest.mark.parametrize(
    ("name", "value"),
    [("MQTT_PORT", "abc"), ("RUN_DURATION_S", "-1"), ("RUN_DURATION_S", "inf")],
)
def test_invalid_settings_are_rejected(clean_env, tmp_path, name, value):
    clean_env.setenv(name, value)
    with pytest.raises(ValueError):
        runtime.load_runtime_settings("twin", tmp_path / "missing.env")


def test_logging_uses_log_level(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "WARNING")
    root = logging.getLogger()
    saved = root.handlers[:], root.level
    root.handlers.clear()
    try:
        runtime.configure_logging()
        assert root.level == logging.WARNING
    finally:
        root.handlers[:], _ = saved
        root.setLevel(saved[1])


def test_periodic_action_runs_until_stopped():
    stopped = threading.Event()
    calls = []
    enough = threading.Event()

    def action():
        calls.append(1)
        if len(calls) >= 3:
            enough.set()

    thread = runtime.start_periodic(0.01, action, stopped)
    assert enough.wait(2)
    stopped.set()
    thread.join(2)
    assert not thread.is_alive()
    assert len(calls) >= 3
