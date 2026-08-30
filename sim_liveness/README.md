# sim_liveness

Liveness diagnostic and crisis de-duplication for tick-based simulations.
Pure standard library, no dependencies, drop the `sim_liveness/` directory into
any repo.

## Why

Two failure modes are silent — nothing crashes, nothing warns, the numbers stay
plausible:

1. **Stalled ticks.** The loop keeps advancing while the state is bit-identical:
   welfare `43.44`, human impact `26.75`, inequality `63.23` and every agent
   need repeating unchanged from tick 2177 through 6787.
2. **Duplicate crises.** The same event injected several times — five copies of
   the tick-902 `energy_shortage` — each carrying the same damage and duration,
   so the aggregate saturates at `100.0` and stays pinned there.

`sim_liveness` turns both into explicit, testable signals.

## Usage

```python
from sim_liveness import diagnose_run

report = diagnose_run(tick_states)          # ordered list of per-tick snapshots (nested dicts ok)

report.is_healthy                           # False
report.problems()                           # ['state identical for 4611 consecutive ticks (2177..6787)', ...]
report.liveness.verdict                     # 'frozen' | 'degraded' | 'live' | 'unknown'
report.liveness.longest_stall.length        # 4611
report.liveness.frozen_metrics              # numeric paths that never moved: ['inequality', 'welfare', ...]
report.crises.unique                        # one canonical crisis per identity
report.crises.pinned_fields                 # ['damage', 'duration']
report.to_dict()                            # JSON-serializable
print(report.summary())                     # human-readable
```

Crises are read from a `crises` list on each tick snapshot unless you pass them
explicitly: `diagnose_run(tick_states, crises)`. A still-active crisis re-listed
on every tick is collapsed on its `id` first, so only genuinely repeated
injections are reported as duplicates.

The two halves are independently usable:

```python
from sim_liveness import analyze_liveness, deduplicate_crises

liveness = analyze_liveness(tick_states, min_span_ticks=3, ignore_paths=("tick", "timestamp"))
dedup = deduplicate_crises(crises, identity_keys=("kind", "started_tick", "targets"))
world.crises = {c["id"]: c for c in dedup.unique}   # apply the de-duplication
```

### Knobs

| Argument | Meaning |
| --- | --- |
| `min_span_ticks` | Consecutive identical ticks before a stall is reported (default `3`). |
| `ignore_paths` | Dotted state paths excluded from tick comparison (default `tick`, `timestamp`, `wall_clock`, `elapsed`). Pass `("tick", "crises")` to compare metrics only. |
| `tick_key` | Snapshot field holding the tick number (default `tick`); falls back to the list index. |
| `identity_keys` | Crisis fields forming its identity (default `kind`, `started_tick`, `targets`). Values are compared case- and order-insensitively, so `["eu", "asia"]` and `["asia", "eu"]` collide. |
| `saturation_fields` | Fields checked for being pinned across a duplicate group (default `damage`, `duration`, `severity`). |
| `choose_canonical` | Callback picking which copy of a duplicate group to keep (default: first seen). |

### CLI / CI gate

```bash
python -m sim_liveness run.json            # human summary
python -m sim_liveness run.json --json     # machine-readable
python -m sim_liveness - --min-span 5      # read the log from stdin
```

Input is either a JSON list of tick snapshots or an object with a
`ticks`/`tick_states`/`history`/`snapshots` list plus an optional top-level
`crises` list. Exit code is `1` when the run is unhealthy, so it works directly
as a post-run or CI gate:

```bash
# dump snapshots from your own runner, then gate on the diagnostic
python dump_run.py > run.json && python -m sim_liveness run.json --ignore crises
```

Snapshots of the shape produced by `World.snapshot()` (`tick`, `agents`,
`crises`, ...) work as-is: the crisis records carry `kind`/`started_tick`/
`targets`, which are exactly the default identity keys.

## Tests

```bash
python -m pytest tests/test_sim_liveness.py
```
