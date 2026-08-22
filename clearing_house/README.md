# clearing_house — deficit matching with waste-aware offer sizing

Stdlib-only Python package (no dependencies) that clears **announced deficits**
against **announced surpluses** and sizes every transfer to the *actual gap*.

## Why

Broadcast offers are waste. If an agent offers everything it holds to everyone
who might want it, only a fraction is ever absorbed; the rest is held in escrow,
shipped and returned, or double-committed and then breached. In the Civilization
OS simulation, tracked waste rose with offer breadth (≈8.9 → 16.2 when
broadcasting, back to ≈5.4 when offers were sized exactly to announced needs).

This package makes gap-exact sizing a shared primitive instead of something each
agent hand-tunes: quantities never exceed the receiver's remaining deficit or
the provider's remaining exportable stock, and no provider is double-committed.

## Use

```python
from clearing_house import ClearingHouse, Need, Surplus

needs = [
    Need("caribbean_states", "water", deficit=40, priority=2.0),
    Need("sahel_union", "water", deficit=30),
]
surpluses = [
    Surplus("canada", "water", available=100, reserve=20, cost=0.2),
    Surplus("norway", "water", available=15),
]

report = ClearingHouse(policy="priority", min_transfer=1.0).clear(needs, surpluses)

for t in report.transfers:
    print(t.provider, "->", t.receiver, t.quantity, t.resource)
# norway -> caribbean_states 15.0 water   (cheapest source drawn first)
# canada -> caribbean_states 25.0 water   (tops up the remaining gap only)
# canada -> sahel_union 30.0 water

report.cleared_volume          # 70.0 -- exactly the announced gap
report.unmet                   # {} -- everyone covered
report.unused                  # {('canada','water'): 25.0}
report.waste_avoided           # 30.0 offered volume no counterparty would absorb
report.waste_ratio             # 0.3
```

Already keeping stocks against a baseline? Skip building the inputs by hand:

```python
from clearing_house.engine import clear_from_stocks

report = clear_from_stocks({
    "canada": {"water": {"stock": 120, "baseline": 100}},
    "sahel_union": {"water": {"stock": 70, "baseline": 100}},
})
```

## Semantics

| Field | Meaning |
| --- | --- |
| `Need.deficit` | units short; a transfer never exceeds what is still missing |
| `Need.priority` | ordering weight when supply is scarce (higher served first) |
| `Need.min_useful` | receiver rejects a partial fill below this; units stay home |
| `Surplus.available` / `reserve` | exportable is `available - reserve` |
| `Surplus.cost` | per-unit transport/political cost; cheapest drawn first |
| `min_transfer` | suppresses dust shipments whose overhead beats their value |

Policies when demand exceeds supply:

* `"priority"` (default) — fill in descending priority order; triage behaviour.
* `"proportional"` — split the shortfall in proportion to `deficit * priority`
  so every agent gets partially covered.

`ClearingReport.waste_avoided` compares the cleared volume against the broadcast
baseline (`sum over (provider, need) pairs of min(exportable, deficit)`), i.e.
the volume that would have been offered had every provider offered every needer
what it could ship. `report.to_dict()` is JSON-ready for dashboards/logs.

## Tests

```
pytest tests/test_clearing_house.py
```
