# Crisis lifecycle

This dependency-free module prevents one real incident from becoming several
active crises and supplies deterministic recovery criteria.

## Behavior

- Active crises are duplicates when `kind`, normalized `targets`, `severity`,
  and `started_tick` match. Target order does not matter.
- Duplicate registration returns the existing crisis, so impact and penalties
  are applied once. The Civilization OS adapter increments `duplicate_count`
  for observability.
- A crisis resolves when every affected resource remains at or above 80% of
  its healthy baseline for two consecutive ticks, after at least one active
  tick. Crises without measurable affected resources remain manual-only.
- Resolving a crisis removes its identity, so an equivalent future incident
  can be registered normally.

## Use elsewhere

Copy this directory into any Python project:

```python
from crisis_lifecycle import CrisisLifecycle

lifecycle = CrisisLifecycle()
existing_id = lifecycle.find_duplicate(
    "energy_shortage", ["grid-a", "grid-b"], 0.8, started_tick=12
)
if existing_id is None:
    lifecycle.register(42, "energy_shortage", ["grid-a", "grid-b"], 0.8, 12)

decision = lifecycle.evaluate(
    42,
    started_tick=12,
    current_tick=15,
    recovery_ratios=[0.91, 0.84],
)
if decision.should_resolve:
    lifecycle.mark_resolved(42)
```

Override `ResolutionCriteria` when a simulation needs different thresholds,
stability windows, or minimum durations.
