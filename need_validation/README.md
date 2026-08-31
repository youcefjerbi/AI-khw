# need_validation

Need-announcement validation and anti-inflation checks. Standard library only,
no framework coupling — copy the `need_validation/` directory into any repo.

## Why

Need announcements ("I need 2500 energy, urgency 0.99") drive aggregation and
contract matching. Unchecked, an agent can:

- assert extreme urgency with **no stock or consumption evidence**,
- ask for far more than its own numbers justify,
- **cycle** the same ask between two values (e.g. `1678.15 <-> 2500`) tick after
  tick while nothing about its situation changes.

Any of these poisons downstream demand aggregation. This module sizes each ask
against the announcer's own evidence, damps what it cannot justify, and rejects
what is malformed or already covered.

## Checks

| Flag | Meaning | Effect |
| --- | --- | --- |
| `malformed` | missing `agent_id`/`resource`, non-finite number | reject |
| `non_positive_quantity` | `quantity <= 0` | reject |
| `urgency_out_of_range` | urgency outside `[0, 1]` | clamp |
| `no_evidence` | no `stock` + `consumption_rate` | urgency capped at `unevidenced_urgency_cap` |
| `quantity_inflated` | ask above justified amount (or need already covered) | clamp, or reject if justified need is 0 |
| `urgency_inflated` | urgency above what remaining coverage implies | clamp |
| `oscillating` | repeated direction reversals with unchanged evidence | damp to the low median of the recent series |
| `duplicate` | identical ask re-announced inside `min_reannounce_ticks` | reject |

Sizing model, per announcement:

```
demand    = consumption_rate * horizon_ticks * (1 + buffer_ratio)
justified = max(0, demand - stock - inbound)
coverage  = (stock + inbound) / consumption_rate        # in ticks
implied_urgency = max(0, 1 - coverage / horizon_ticks)
```

`quantity` is clamped to `justified` once it exceeds
`justified * max_inflation_ratio`; `urgency` is clamped to
`implied_urgency + urgency_tolerance`.

## Usage

```python
from need_validation import NeedAnnouncement, NeedValidator, ValidatorConfig

validator = NeedValidator(ValidatorConfig(horizon_ticks=5.0))

result = validator.validate(NeedAnnouncement(
    agent_id="inst-eu", resource="energy",
    quantity=2500.0, urgency=0.99, tick=6803,
    stock=900.0, consumption_rate=200.0,
))

result.verdict        # Verdict.ADJUST
result.quantity       # 300.0  (justified = 1200 - 900)
result.urgency        # 0.25   (coverage 4.5 ticks -> implied 0.10 + 0.15)
result.flags          # [Flag.QUANTITY_INFLATED, Flag.URGENCY_INFLATED]
result.reasons        # human-readable explanations for an audit log
```

The validator is **stateful**: it keeps the last `history_window` announcements
per `(agent_id, resource)` so it can see duplicates and oscillation. Feed
announcements in tick order, one validator per simulation run.

Batch validation gives an aggregate that is safe to hand to a need-aggregation
step:

```python
report = validator.validate_many(announcements)
report.demand_by_resource()   # {"energy": 1200.0}
report.to_dict()              # verdicts, flag counts, per-ask reasons
```

Parsing straight off a message bus payload:

```python
NeedAnnouncement.from_dict({"sender": "inst-eu", "resource": "energy",
                            "quantity": "1678.15", "urgency": "0.99",
                            "tick": 6803})
```

### CLI

```bash
python -m need_validation needs.jsonl        # JSONL or a JSON array
cat needs.jsonl | python -m need_validation --horizon-ticks 8
```

Prints the report as JSON; exit code `1` if anything was rejected.

## Tuning

All thresholds live in `ValidatorConfig`: `horizon_ticks`, `buffer_ratio`,
`max_inflation_ratio`, `urgency_tolerance`, `unevidenced_urgency_cap`,
`min_reannounce_ticks`, `duplicate_rel_tol`, `history_window`,
`oscillation_min_flips`, `oscillation_min_swing`.

Rejections are deliberately narrow (malformed, non-positive, already covered,
duplicate). Everything else is adjusted and flagged, so a noisy agent is damped
rather than silenced.

## Tests

```bash
python -m pytest need_validation/tests -q
```
