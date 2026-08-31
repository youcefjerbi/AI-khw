# pipeline_diagnostics

Two stdlib-only diagnostics for any iterative pipeline (simulation tick loop,
agent scheduler, ETL job, retry queue):

1. **Aggregation audit** — does a reported aggregate actually equal the sum of
   the parts it claims to summarise? Catches double-counted components, dropped
   components, phantom aggregates and silent numeric drift.
2. **Liveness / de-duplication** — has the loop stopped making progress, and is
   it reprocessing the same work? Distinguishes a *fixed point* (state stopped
   changing) from a *cycle* (state oscillating between visited states), and
   suppresses duplicate work items.

Drop the `pipeline_diagnostics/` directory into any repo — no dependencies, no
configuration, no imports from the surrounding project.

## Aggregation audit

```python
from pipeline_diagnostics import AggregateReport, Contribution, audit_aggregation

result = audit_aggregation(
    [AggregateReport("energy_delivered", 25.0, component_count=3)],
    [
        Contribution("energy_delivered", "ca", 10.0),
        Contribution("energy_delivered", "ca", 10.0, source="retry"),
    ],
)

result.ok                              # False
[f.code for f in result.findings]      # DOUBLE_COUNTED, SUM_MISMATCH, COUNT_MISMATCH
result.reconciliations[0].delta         # 5.0  (reported - sum of parts)
```

`Contribution.key` is the component identity, so re-emitting the same key is
what "double counted" means. Findings carry `code`, `severity`
(`error`/`warning`), `metric`, `message` and structured `details`:

| code | meaning |
| --- | --- |
| `SUM_MISMATCH` | reported aggregate ≠ sum of contributions (beyond tolerance) |
| `DOUBLE_COUNTED` | a contribution key appears more than once |
| `COUNT_MISMATCH` | `component_count` ≠ number of distinct contributions |
| `MISSING_AGGREGATE` | contributions exist for a metric that was never reported |
| `UNSUPPORTED_AGGREGATE` | aggregate reported with no contributions to verify (warning) |
| `DUPLICATE_REPORT` | the same metric was reported twice |
| `NON_FINITE` | NaN/inf in a reported or contributed value |
| `NEGATIVE_VALUE` | negative contribution when `allow_negative=False` |

Tolerance is `max(abs_tolerance, rel_tolerance * max(|reported|, |expected|))`,
so accumulated float noise does not read as a bug.

## Liveness and de-duplication

```python
from pipeline_diagnostics import LivenessMonitor, diagnose_sequence

# streaming
monitor = LivenessMonitor(stall_threshold=2)
for tick, snapshot in enumerate(loop()):
    status = monitor.observe(snapshot, step=tick)
    if status.stalled:
        raise RuntimeError(status.message)   # "fixed point at step 7"

# or after the fact
report = diagnose_sequence([{"s": "a"}, {"s": "b"}, {"s": "a"}, {"s": "b"}])
report.verdict        # "cycle"
report.cycle_length   # 2
report.summary()      # "cycle of length 2 detected from step 3 (4 step(s) observed)"
```

States are hashed with `fingerprint()`, which canonicalises dict ordering,
rounds floats (`float_digits`) and understands objects exposing `to_dict()` or
`__dict__` — so cosmetic differences are not mistaken for progress. Pass
`state_fingerprint=` to `observe()` to supply your own digest.

```python
from pipeline_diagnostics import Deduplicator

dedup = Deduplicator(window=4096)                    # window=None for unbounded
fresh = list(dedup.filter(events, key=lambda e: e["id"]))
dedup.stats()             # {"total": 5, "unique": 3, "duplicates": 2, ...}
dedup.duplicate_counts()  # {"e1": 2, "e2": 2}
```

## CLI

```bash
python -m pipeline_diagnostics aggregate audit_input.json
python -m pipeline_diagnostics liveness states.json
echo '[{"a":1},{"a":1},{"a":1}]' | python -m pipeline_diagnostics liveness -
```

Both print a JSON report on stdout and a one-line summary on stderr. Exit code
`0` = healthy, `1` = problem found, `2` = bad input. `aggregate` input shape:

```json
{
  "aggregates":    [{"metric": "energy", "value": 30.0, "component_count": 3}],
  "contributions": [{"metric": "energy", "key": "ca", "value": 10.0, "source": "ledger"}]
}
```

`liveness` input is a JSON array of state snapshots (or `{"states": [...]}`).

## Tests

```bash
pytest tests/test_pipeline_diagnostics_aggregation.py tests/test_pipeline_diagnostics_liveness.py
```
