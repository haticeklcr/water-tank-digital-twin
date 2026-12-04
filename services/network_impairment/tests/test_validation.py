import json
import random

import pytest

from impairment.network import ImpairmentModel, NetworkSettings, make_rng
from validation.evaluate import evaluate_phase, evaluate_switch, loss_check
from validation.measure import TOPIC_CONFIG, TOPIC_DELIVERED, TOPIC_RAW, Recorder, parse_args

N1 = NetworkSettings(200, 50, 5.0)
N2 = NetworkSettings(500, 150, 10.0)
BASE_MS = 1.0


def simulate(settings, count=600, seed=7, base_ms=BASE_MS):
    model = ImpairmentModel(settings, make_rng(seed))
    raw, delivered, order = {}, {}, []
    for seq in range(count):
        arrival = 1000.0 + seq
        raw[seq] = arrival
        release = model.schedule(arrival)
        if release is not None:
            delivered[seq] = release + base_ms / 1000.0
            order.append(seq)
    return raw, delivered, order


def names(result):
    return {check.name: check.passed for check in result.checks}


@pytest.mark.parametrize("settings", [N1, N2])
def test_relay_model_passes_its_own_acceptance_criteria(settings):
    raw, delivered, order = simulate(settings)
    result = evaluate_phase("n", settings, raw, delivered, order, BASE_MS)
    assert result.passed, result.checks
    assert set(names(result)) == {"order", "loss", "mean delay", "delay range"}


def test_baseline_requires_zero_loss_and_small_delay():
    raw, delivered, order = simulate(NetworkSettings(), count=100)
    assert evaluate_phase("baseline", NetworkSettings(), raw, delivered, order, 0.0).passed
    del delivered[5]
    order.remove(5)
    result = evaluate_phase("baseline", NetworkSettings(), raw, delivered, order, 0.0)
    assert names(result)["loss"] is False


def test_slow_pass_through_fails():
    raw = {seq: float(seq) for seq in range(100)}
    delivered = {seq: seq + 0.05 for seq in raw}
    result = evaluate_phase("baseline", NetworkSettings(), raw, delivered, list(raw), 0.0)
    assert names(result)["pass-through delay"] is False


def test_loss_tolerance_is_three_binomial_standard_deviations():
    assert loss_check(600, 570, 5.0).passed
    assert loss_check(600, 554, 5.0).passed
    assert not loss_check(600, 552, 5.0).passed
    assert "± 2.67" in loss_check(600, 570, 5.0).detail


def test_reordering_is_detected():
    raw, delivered, order = simulate(N1, count=50)
    order[10], order[11] = order[11], order[10]
    assert names(evaluate_phase("n1", N1, raw, delivered, order, BASE_MS))["order"] is False


def test_wrong_mean_and_out_of_range_samples_are_detected():
    raw, delivered, order = simulate(N1)
    shifted = {seq: t + 0.015 for seq, t in delivered.items()}
    assert names(evaluate_phase("n1", N1, raw, shifted, order, BASE_MS))["mean delay"] is False
    spiked = dict(delivered)
    spiked[order[3]] = raw[order[3]] + 0.300
    assert names(evaluate_phase("n1", N1, raw, spiked, order, BASE_MS))["delay range"] is False


def test_switch_takes_effect_for_the_next_message():
    rng = random.Random(1)
    raw = {seq: 100.0 + seq for seq in range(20)}
    delivered = {}
    for seq, arrival in raw.items():
        delay = 0.001 if arrival < 110.0 else rng.uniform(0.35, 0.65)
        delivered[seq] = arrival + delay
    checks = evaluate_switch(raw, delivered, 109.5, N2, BASE_MS)
    assert all(check.passed for check in checks), checks
    late = dict(delivered)
    late[10] = raw[10] + 0.002
    assert not all(check.passed for check in evaluate_switch(raw, late, 109.5, N2, BASE_MS))


def test_recorder_counts_raw_only_inside_window_and_tracks_config():
    recorder = Recorder()

    def message(seq):
        return json.dumps({"seq": seq}).encode()

    recorder.on_message(TOPIC_RAW, message(1))
    recorder.set_counting(True)
    recorder.on_message(TOPIC_RAW, message(2))
    recorder.on_message(TOPIC_DELIVERED, message(2))
    recorder.on_message(TOPIC_DELIVERED, message(2))
    recorder.on_message(TOPIC_RAW, b"not json")
    recorder.set_counting(False)
    recorder.on_message(TOPIC_RAW, message(3))
    recorder.on_message(TOPIC_CONFIG, json.dumps({"delay_ms": 200, "jitter_ms": 50, "loss_pct": 5.0}).encode())
    raw, delivered, order = recorder.snapshot()
    assert list(raw) == [2]
    assert list(delivered) == [2]
    assert order == [2]
    assert recorder.config_since(0.0)[1] == N1


def test_parse_args_rejects_unknown_phase():
    assert parse_args([]).phases == ["baseline", "n1", "n2", "switch"]
    assert parse_args(["--phases", "n1, switch"]).phases == ["n1", "switch"]
    with pytest.raises(SystemExit):
        parse_args(["--phases", "n3"])
