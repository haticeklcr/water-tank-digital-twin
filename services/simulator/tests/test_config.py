from pathlib import Path

import pytest
import yaml

from simulator.config import RuntimeSettings, load_config, parse_config

REPO_ROOT = Path(__file__).resolve().parents[3]
SHARED_CONFIG = REPO_ROOT / "config" / "tank_params.yaml"


@pytest.fixture
def raw_config() -> dict:
    with SHARED_CONFIG.open(encoding="utf-8") as handle:
        return yaml.safe_load(handle)


def test_shared_config_loads_with_expected_values():
    config = load_config(SHARED_CONFIG)
    assert config.schema_version == "0.1"
    assert config.tank.tank_id == "tank-1"
    assert config.tank.area_m2 == pytest.approx(1.0)
    assert config.tank.height_m == pytest.approx(2.0)
    assert config.flows.pump_flow_m3s == pytest.approx(0.010)
    assert config.safety.dry_run_level_m < config.safety.overflow_level_m
    assert config.simulation.initial_pump_state == "OFF"
    assert config.faults.pump_failure_delivered_flow_ratio == pytest.approx(0.0)


def test_twin_section_with_tbd_values_is_ignored(raw_config):
    raw_config["twin"] = {"residual_window_s": "TBD"}
    assert parse_config(raw_config).tank.tank_id == "tank-1"


@pytest.mark.parametrize(
    "section, key, value, message",
    [
        ("tank", "area_m2", 0, "area_m2"),
        ("tank", "initial_level_m", 5.0, "initial_level_m"),
        ("flows", "pump_flow_m3s", "fast", "must be a number"),
        ("safety_limits", "dry_run_level_m", 1.9, "safety_limits"),
        ("simulation", "step_s", -1, "step_s"),
        ("control", "initial_pump_state", "MAYBE", "initial_pump_state"),
    ],
)
def test_invalid_values_are_rejected(raw_config, section, key, value, message):
    raw_config[section][key] = value
    with pytest.raises(ValueError, match=message):
        parse_config(raw_config)


def test_missing_section_is_rejected(raw_config):
    del raw_config["sensor"]
    with pytest.raises(ValueError, match="sensor"):
        parse_config(raw_config)


def test_unsupported_schema_version_is_rejected(raw_config):
    raw_config["schema_version"] = "9.9"
    with pytest.raises(ValueError, match="schema_version"):
        parse_config(raw_config)


def test_missing_file_is_reported(tmp_path):
    with pytest.raises(FileNotFoundError):
        load_config(tmp_path / "nope.yaml")


def test_runtime_settings_defaults():
    settings = RuntimeSettings.from_env({})
    assert settings.mqtt_host == "localhost"
    assert settings.mqtt_port == 1883
    assert settings.client_id == "simulator"
    assert settings.config_path == Path("/app/config/tank_params.yaml")


def test_runtime_settings_from_env():
    settings = RuntimeSettings.from_env(
        {"MQTT_HOST": "mosquitto", "MQTT_PORT": "11883", "CONFIG_PATH": "/tmp/p.yaml", "LOG_LEVEL": "debug"}
    )
    assert settings.mqtt_host == "mosquitto"
    assert settings.mqtt_port == 11883
    assert settings.log_level == "DEBUG"


def test_runtime_settings_rejects_bad_port():
    with pytest.raises(ValueError, match="MQTT_PORT"):
        RuntimeSettings.from_env({"MQTT_PORT": "abc"})
