# sim_diagnostics

Liveness/advance diagnostics and contract settlement repair for tick-based
simulations. Self-contained and stdlib-only: copy the `sim_diagnostics/`
directory into any repo.

Built after an incident where the world was byte-identical from tick 60 to
~889, then jumped to tick 2165, with five duplicate crises spawned at tick
902 — all symptoms of a broken tick/settlement loop. This module detects
exactly those signatures and proposes ledger repairs.

## What it detects

**Liveness** (`sim_diagnostics.liveness`)
- **Stalls**: runs of ticks whose state hash is identical (world stopped evolving).
- **Tick jumps**: tick counter skips forward past `max_gap` or goes backwards.
- **Duplicate events**: N identical events (same key fields) at a single tick.

**Settlement** (`sim_diagnostics.settlement`) — audits plain contract dicts:
- `overfulfilled` (double-settled ticks), `expired_active` (missing status
  transition), `stale_proposed`, `duplicate_contract` (re-entrant tick opened
  the same deal twice), `invalid_terms`.
- Each finding comes with a `Repair` patch; `apply_repairs()` applies them
  non-destructively (input dicts are never mutated).

## Usage

Offline, over logs:

```python
from sim_diagnostics import TickRecord, analyze_liveness, hash_state

records = [TickRecord(tick=t, state_hash=hash_state(snapshot)) for t, snapshot in log]
report = analyze_liveness(records, events=crisis_events)
print(report.summary())   # e.g. "stall: state identical from tick 60 to 889 (830 ticks); ..."
```

Live, inside the tick loop:

```python
from sim_diagnostics import LivenessMonitor

monitor = LivenessMonitor(min_stall_length=10)
# at the end of each tick:
for finding in monitor.observe(world.tick, world.snapshot()):
    logger.warning("liveness: %s", finding)
```

Settlement audit + repair:

```python
from sim_diagnostics import audit_contracts, apply_repairs

report = audit_contracts([c.to_dict() for c in ledger.all()], current_tick=world.tick)
repaired = apply_repairs(contracts, report.repairs)
```

CLI (exits non-zero when anomalies are found — usable as a CI/health check):

```bash
python -m sim_diagnostics --ticks ticks.jsonl --events events.jsonl \
    --contracts contracts.json --current-tick 950 --apply-repairs repaired.json
```

`ticks.jsonl` is one JSON object per line with `tick` and either `state_hash`
or a raw `snapshot`; `events.jsonl` is one event per line; `contracts.json`
is a JSON array of contract dicts.

## Tests

```bash
pytest tests/test_sim_diagnostics.py
```
