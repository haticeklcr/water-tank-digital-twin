import threading

import pytest
from paho.mqtt.packettypes import PacketTypes
from paho.mqtt.reasoncodes import ReasonCode

from impairment import health
from impairment.config import RuntimeSettings
from impairment.health import Heartbeat, check
from impairment.relay import create_client


def test_heartbeat_writes_and_clears_file(tmp_path):
    beat = Heartbeat(tmp_path / "relay.health")
    beat.beat(now=1000.0)
    assert beat.path.read_text(encoding="utf-8") == "1000.000\n"
    assert not (tmp_path / "relay.health.tmp").exists()
    beat.clear()
    assert not beat.path.exists()
    beat.clear()


def test_check_accepts_fresh_heartbeat(tmp_path):
    beat = Heartbeat(tmp_path / "relay.health")
    beat.beat(now=1000.0)
    healthy, message = check(beat.path, max_age_s=15.0, now=1010.0)
    assert healthy
    assert "10.0 s" in message


def test_check_rejects_stale_missing_and_unreadable_heartbeat(tmp_path):
    path = tmp_path / "relay.health"
    assert check(path, 15.0, now=1000.0)[0] is False
    Heartbeat(path).beat(now=1000.0)
    assert check(path, 15.0, now=1015.5)[0] is False
    path.write_text("not a number\n", encoding="utf-8")
    assert check(path, 15.0, now=1000.0)[0] is False


def test_health_entry_point_exit_codes(tmp_path, monkeypatch, capsys):
    path = tmp_path / "relay.health"
    monkeypatch.setenv("HEALTH_FILE", str(path))
    assert health.main() == 1
    Heartbeat(path).beat()
    assert health.main() == 0
    monkeypatch.setenv("HEALTH_MAX_AGE_S", "x")
    assert health.main() == 1
    output = capsys.readouterr().out
    assert "unhealthy: no heartbeat file" in output
    assert "healthy: heartbeat is" in output


def _suback(identifier):
    return ReasonCode(PacketTypes.SUBACK, identifier=identifier)


def test_ready_only_after_successful_subscription():
    subscribed = threading.Event()
    client = create_client(RuntimeSettings.from_env({}), {}, subscribed)
    client.on_subscribe(client, None, 1, [_suback(1), _suback(0)], None)
    assert subscribed.is_set()
    client.on_disconnect(client, None, None, _suback(0), None)
    assert not subscribed.is_set()
    client.on_subscribe(client, None, 2, [_suback(1), _suback(128)], None)
    assert not subscribed.is_set()


def test_health_settings_defaults_and_validation():
    settings = RuntimeSettings.from_env({})
    assert settings.heartbeat_interval_s == 5.0
    assert settings.health_file.name == "network_impairment.health"
    custom = RuntimeSettings.from_env({"HEALTH_FILE": "/tmp/x.health", "HEARTBEAT_INTERVAL_S": "2"})
    assert (custom.health_file.name, custom.heartbeat_interval_s) == ("x.health", 2.0)
    for value in ("0", "-1", "abc"):
        with pytest.raises(ValueError):
            RuntimeSettings.from_env({"HEARTBEAT_INTERVAL_S": value})
