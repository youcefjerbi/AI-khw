# crisis_dedup — crisis de-duplication and resolution

A small, dependency-free Python package (stdlib only, Python 3.9+) that gives a
crisis-response simulation two things it needs and usually lacks:

1. **De-duplication** — several agents (or a retrying crisis generator) reporting
   the same event collapse onto one canonical crisis instead of opening N
   identical records.
2. **Resolution** — crises actually leave the active set: severity decays each
   tick, and crises are closed as `mitigated`, `resolved`, `expired` or
   `duplicate`.

Motivation: in Civilization OS, five identical `energy_shortage` crises spawned
at tick 902 against the same targets, on top of two open since tick 18. Because
severity- and duration-based penalties sum over *every* active crisis,
`economic_damage` pinned at 100.0 and the duration penalty capped out — the score
stopped carrying information, and nothing ever removed a crisis. Both symptoms
have the same root cause: there was no single place that decided whether a report
was new and when a crisis was over.

## Usage

```python
from crisis_dedup import CrisisLedger, DedupPolicy, Resolution

ledger = CrisisLedger(policy=DedupPolicy(window_ticks=50), tick=902)

first = ledger.report("energy_shortage", ["DE", "FR", "PL"], severity=0.8)
dupe = ledger.report("energy_shortage", ["FR", "DE", "PL"], severity=0.6)

first.created            # True  -> new crisis opened
dupe.created             # False -> merged
dupe.crisis.id           # same id as first.crisis.id
dupe.crisis.occurrences  # 2
len(ledger.active())     # 1
```

Score off canonical crises so duplicates cannot inflate the penalty:

```python
ledger.pressure()
# {'tick': 902, 'active_crises': 1, 'economic_damage': 20.0,
#  'duration_penalty': 0.0, 'duplicates_suppressed': 1}
```

Drain the active set:

```python
ledger.advance(10)                       # decay; auto-closes mitigated/expired
ledger.resolve(first.crisis.id)          # explicit resolution by an agent
ledger.stats()["by_resolution"]          # {'resolved': 1, ...}
```

## Matching rule

A report merges into an open crisis when **all** hold:

- same `kind`;
- target-set Jaccard overlap ≥ `target_similarity_threshold` (order- and
  duplicate-insensitive; two empty target sets count as identical);
- the crisis was last seen within `window_ticks` ticks.

Among candidates, the highest overlap wins, ties broken by most recently seen.
Merging takes `max(existing, incoming)` severity (plus optional
`escalation_step`), unions the target sets, refreshes `last_seen_tick` and bumps
`occurrences` — duplicates never add a second severity contribution.

## `DedupPolicy`

| field | default | meaning |
| --- | --- | --- |
| `window_ticks` | `50` | max ticks since `last_seen_tick` for a merge |
| `target_similarity_threshold` | `0.6` | min target-set overlap to merge (`1.0` = exact match only) |
| `escalation_step` | `0.0` | severity added per duplicate report |
| `decay_per_tick` | `0.02` | fraction of severity shed per tick |
| `severity_floor` | `0.05` | decay to/below this ⇒ closed as `mitigated` |
| `max_duration_ticks` | `None` | hard age cap ⇒ closed as `expired` |

## Integrating with an existing simulation

`crisis_dedup.models.Crisis` is structurally compatible with a typical crisis
record (`id`, `kind`, `description`, `targets`, `severity`, `started_tick`,
`resolved_tick`), so a call site that creates crises directly can route through
the ledger instead:

```python
outcome = ledger.report(kind, targets, severity, description=desc, tick=world.tick)
if outcome.created:
    broadcast_crisis_alert(outcome.crisis)   # only alert on genuinely new crises
```

Pass `crisis_id=` to keep your own ids; duplicates are then retained as closed
audit records pointing at `canonical_id`.

## Files & tests

- `models.py` — `Crisis`, `Resolution`, `target_similarity`
- `ledger.py` — `CrisisLedger`, `DedupPolicy`, `MergeOutcome`
- tests: `tests/test_crisis_dedup.py` (run `pytest tests/test_crisis_dedup.py`);
  move that file next to the package when dropping it into another repo.
