# sim_liveness — simulation liveness / advance diagnostics

Detects the failure mode where **the clock advances but the world does not**:
e.g. tick moving from 60 to 811 with zero change in any welfare component or
deficit, because contracts are never actually settled.

Pure standard library, no dependencies, one package directory — copy
`sim_liveness/` into any repo.

## Concepts

A `Sample` is one observation per tick:

- `metrics` — state that should *move* (welfare scores, deficit ratios, stocks).
- `counters` — cumulative activity totals that should *grow* (contracts
  settled, messages delivered, crises resolved).

## Usage (online monitoring)

```python
from sim_liveness import LivenessMonitor

monitor = LivenessMonitor(window=10, activity_counters=("contracts_settled",))

while True:
    await sim.tick()
    monitor.record(
        tick=sim.world.tick,
        metrics={
            "welfare": sim.welfare.global_welfare,
            "water_deficit": sim.welfare.deficits["water"],
        },
        counters={"contracts_settled": len(sim.ledger.all())},
    )
    diagnosis = monitor.diagnose()
    if not diagnosis.is_live:
        log.error(diagnosis.report())
        break
```

Example output:

```
liveness: NOT ADVANCING (ticks 802..811, 10 samples)
  [CRITICAL] ACTIVITY_IDLE: 1 activity counter(s) did not grow over the window
      No work was completed while the sim ran: contracts_settled
  [CRITICAL] STATE_FROZEN: tick advanced 9 with zero change in all 2 metric(s)
      The clock runs but nothing mutates world state. Likely causes: agent actions are
      computed and then discarded, contracts never settle, or the tick handler swallows
      exceptions before applying effects.
```

## Usage (one-shot / recorded trace)

```python
from sim_liveness import diagnose_records

diagnosis = diagnose_records([
    {"tick": 1, "welfare": 40.0, "counters": {"contracts_settled": 0}},
    {"tick": 2, "welfare": 40.0, "counters": {"contracts_settled": 0}},
    {"tick": 3, "welfare": 40.0, "counters": {"contracts_settled": 0}},
], activity_counters=("contracts_settled",))

diagnosis.is_live          # False
diagnosis.codes            # ['ACTIVITY_IDLE', 'STATE_FROZEN']
diagnosis.to_dict()        # JSON-serialisable
```

CLI over a JSONL trace (one record per line):

```bash
python -m sim_liveness trace.jsonl --counter contracts_settled
cat trace.jsonl | python -m sim_liveness - --json
```

Exit code: `0` live, `1` not advancing, `2` bad input.

## Findings

| code | severity | meaning |
| --- | --- | --- |
| `CLOCK_STALLED` | CRITICAL | tick never changed — the tick loop itself is dead or blocked |
| `STATE_FROZEN` | CRITICAL | tick advanced but *every* metric is flat |
| `ACTIVITY_IDLE` | CRITICAL | an expected activity counter did not grow over the window |
| `INVALID_METRIC` | ERROR | NaN/inf in a metric, which silently freezes scoring |
| `TICK_REGRESSION` | ERROR | tick numbers went backwards (reset or out-of-order samples) |
| `COUNTER_REGRESSION` | ERROR | a cumulative counter shrank |
| `METRIC_FROZEN` | WARNING | some metrics flat while others move — one inert subsystem |
| `TICK_SKIP` | WARNING | gaps larger than `expected_tick_delta` |
| `COUNTER_MISSING` | WARNING | a requested activity counter was never reported |
| `NO_METRICS` | WARNING | nothing comparable recorded; liveness can't be judged |
| `INSUFFICIENT_DATA` | INFO | fewer than `min_samples` samples so far |

`Diagnosis.is_live` is `False` when any finding is `ERROR` or worse, so
`WARNING`-level noise does not trip alerts.

## Tuning

| arg | default | note |
| --- | --- | --- |
| `window` | `10` | samples kept; older ones are dropped (bounded memory) |
| `tolerance` | `1e-9` | absolute change below which a value counts as unchanged; raise it to ignore float jitter |
| `activity_counters` | `()` | counters that must grow inside the window |
| `expected_tick_delta` | `1` | nominal tick increment; larger jumps yield `TICK_SKIP` |
| `min_samples` | `3` | samples required before stagnation checks run |

`monitor.ticks_since_change("welfare")` returns how long a single metric has
been flat, useful for a dashboard "last changed N ticks ago" badge.

## Tests

```bash
pytest tests/test_sim_liveness.py
```
