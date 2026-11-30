import random
import statistics
from dataclasses import replace
from pathlib import Path

import pytest

from simulator.config import load_config
from simulator.model import TankModel
from simulator.sensor import SensorModel

SHARED_CONFIG = Path(__file__).resolve().parents[3] / "config" / "tank_params.yaml"


@pytest.fixture
def config():
    return load_config(SHARED_CONFIG)


@pytest.fixture
def quiet_config(config):
    flows = replace(config.flows, outflow_variation_std_m3s=0.0)
    sensor = replace(config.sensor, level_noise_std_m=0.0, outflow_noise_std_m3s=0.0)
    return replace(config, flows=flows, sensor=sensor)


def with_initial_level(config, level_m):
    return replace(config, tank=replace(config.tank, initial_level_m=level_m))


def test_level_falls_with_pump_off(quiet_config):
    model = TankModel(quiet_config)
    state = model.step()
    assert state.level_m == pytest.approx(1.0 - 0.004)
    assert state.pump_state == "OFF"
    assert state.pump_flow_m3s == 0.0


def test_level_rises_with_pump_on(quiet_config):
    model = TankModel(quiet_config)
    model.set_pump("ON")
    state = model.step()
    assert state.level_m == pytest.approx(1.0 + 0.006)
    assert state.pump_flow_m3s == pytest.approx(0.010)


def test_hundred_seconds_pump_off(quiet_config):
    model = TankModel(quiet_config)
    for _ in range(100):
        state = model.step()
    assert state.level_m == pytest.approx(0.6)


def test_level_never_negative_and_mass_balance_holds(quiet_config):
    model = TankModel(with_initial_level(quiet_config, 0.01))
    for _ in range(10):
        state = model.step()
        assert state.level_m >= 0.0
    assert state.level_m == pytest.approx(0.0)
    assert state.outflow_m3s == pytest.approx(state.inflow_m3s)
    assert state.dry_run is True


def test_level_capped_at_tank_height(quiet_config):
    model = TankModel(with_initial_level(quiet_config, 1.99))
    model.set_pump("ON")
    for _ in range(10):
        state = model.step()
    assert state.level_m == pytest.approx(quiet_config.tank.height_m)
    assert state.overflow is True


def test_overflow_and_dry_run_flags_follow_safety_limits(quiet_config):
    model = TankModel(with_initial_level(quiet_config, 1.797))
    model.set_pump("ON")
    assert model.step().overflow is True
    model = TankModel(with_initial_level(quiet_config, 0.203))
    assert model.step().dry_run is True
    model = TankModel(quiet_config)
    state = model.step()
    assert state.overflow is False
    assert state.dry_run is False


def test_invalid_pump_command_is_rejected(quiet_config):
    model = TankModel(quiet_config)
    with pytest.raises(ValueError):
        model.set_pump("HALF")
    model.set_pump("on")
    assert model.pump_state == "ON"


def test_pump_failure_delivers_reduced_flow(quiet_config):
    model = TankModel(quiet_config)
    model.set_pump("ON")
    model.set_pump_delivered_ratio(0.0)
    state = model.step()
    assert state.pump_state == "ON"
    assert state.pump_flow_m3s == 0.0
    assert state.level_m == pytest.approx(1.0 - 0.004)
    with pytest.raises(ValueError):
        model.set_pump_delivered_ratio(1.5)


def test_leak_ramps_up_and_stops(quiet_config):
    model = TankModel(quiet_config)
    model.start_leak(max_rate_m3s=0.002, ramp_s=30)
    for _ in range(15):
        state = model.step()
    assert state.leak_flow_m3s == pytest.approx(0.001)
    for _ in range(30):
        state = model.step()
    assert state.leak_flow_m3s == pytest.approx(0.002)
    model.stop_leak()
    assert model.step().leak_flow_m3s == 0.0


def test_same_seed_gives_same_trajectory(config):
    first = TankModel(config, random.Random(7))
    second = TankModel(config, random.Random(7))
    for _ in range(50):
        assert first.step() == second.step()


def test_outflow_variation_is_non_negative(config):
    model = TankModel(config)
    model.set_pump("ON")
    outflows = [model.step().outflow_m3s for _ in range(150)]
    assert min(outflows) >= 0.0
    assert statistics.mean(outflows) == pytest.approx(config.flows.outflow_nominal_m3s, abs=0.0002)


def test_sensor_noise_matches_configured_std(config):
    model = TankModel(config)
    sensor = SensorModel(config)
    state = model.state
    errors = [sensor.read(state).level_m - state.level_m for _ in range(4000)]
    assert statistics.mean(errors) == pytest.approx(0.0, abs=0.0005)
    assert statistics.stdev(errors) == pytest.approx(config.sensor.level_noise_std_m, rel=0.1)


def test_sensor_reading_stays_within_physical_range(config):
    noisy = replace(config, sensor=replace(config.sensor, level_noise_std_m=0.5))
    model = TankModel(with_initial_level(noisy, 0.0))
    sensor = SensorModel(noisy)
    for _ in range(200):
        reading = sensor.read(model.state)
        assert 0.0 <= reading.level_m <= noisy.tank.height_m


def test_stuck_sensor_freezes_level_reading(config):
    model = TankModel(config)
    sensor = SensorModel(config)
    model.set_pump("ON")
    sensor.read(model.step())
    sensor.set_stuck(True)
    frozen = sensor.read(model.step()).level_m
    for _ in range(20):
        assert sensor.read(model.step()).level_m == frozen
    sensor.set_stuck(False)
    assert sensor.read(model.step()).level_m != frozen
