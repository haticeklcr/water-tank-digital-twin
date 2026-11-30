# Experiment Scenarios

**Owner:** Role A · **Status:** v1 frozen on 2026-11-30 (D-016) · **Format version:** 0.1

Each scenario is a YAML file that the `fault_injection` service replays. Time `0` is the moment the scenario starts. The `seeds` select the random behaviour of the simulator (outflow variation and sensor noise), so each seed produces a different but reproducible run.

## Scenario set v1

| ID | File | Fault | Window | Magnitude | Duration | Rationale |
|---|---|---|---|---|---|---|
| S0 | `s0_baseline.yaml` | None | – | – | 1800 s | False alarm rate, steady-state error and lag; reference for all other scenarios |
| S1 | `s1_leak.yaml` | Leak (plant fault) | 300–600 s | Ramp to 2 L/s in 30 s | 900 s | +50 % net level decrease with the pump off: clearly measurable but not extreme; ramp models an incipient fault [A4] |
| S2 | `s2_stuck_sensor.yaml` | Stuck level sensor | 300–450 s | Frozen at last value | 900 s | True level changes 0.6–0.9 m during the fault; may cause a threshold violation through the control loop |
| S3 | `s3_pump_failure.yaml` | Pump failure (actuator fault) | 300–700 s | 0 % delivered flow | 1000 s | Overlaps a pump-on period for at least 200 s regardless of cycle phase [A4] |

Network impairment levels for Phase 4 are added as new scenario files with a non-zero `network` block; the fault scenarios above are not changed.

## Seeds: calibration versus evaluation

| Use | Seeds | Who uses them |
|---|---|---|
| Calibration | `seeds.calibration` (3 per scenario) | Role B may tune detection thresholds and windows on these runs only |
| Evaluation | `seeds.evaluation` (5 per scenario) | Final results in the report are computed on these runs only |

Seeds are unique across all scenarios. Keeping calibration and evaluation runs separate prevents the detector from being tuned on the same data that is used to report its performance [A2].

Other seeds (for example the default `42`) and the `samples/` and mock data may be used freely for development and debugging. Only the thresholds and windows that are finally reported must be tuned on the calibration seeds alone, and they are frozen before any evaluation run (D-016).

## File format

```yaml
schema_version: "0.1"          # format version
scenario_id: S1                # unique ID
name: leak                     # short name, snake_case
description: >                 # what happens and why
  ...
duration_s: 900                # total run time in seconds
seeds:
  calibration: [111, 112, 113]
  evaluation: [211, 212, 213, 214, 215]
network:                       # initial network/config values (CONTRACT 3.8)
  delay_ms: 0
  jitter_ms: 0
  loss_pct: 0.0
events:                        # published on faults/control (CONTRACT 3.6)
  - at_s: 300                  # seconds after scenario start, 0 < at_s < duration_s
    fault_id: s1-leak          # same ID for START and STOP
    type: LEAK                 # LEAK | STUCK_SENSOR | PUMP_FAILURE
    action: START              # START | STOP
    params:                    # optional overrides of config/tank_params.yaml faults section
      max_rate_m3s: 0.002
      ramp_s: 30
```

## Change rule

Scenario set v1 is frozen. Fault types, windows and magnitudes may only change with the approval of A, B and C, recorded in `DECISIONS.md`. New scenarios (for example Phase 4 network levels) may be added without changing existing ones.
