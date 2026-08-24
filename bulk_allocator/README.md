# bulk_allocator

Single-pass bulk resource allocator with fairness constraints. Stdlib only, no
dependencies — copy the `bulk_allocator/` directory into any repo.

## Why

Civilization OS agents could only move energy through per-tick trickle
contracts, so ~3906 units of unmet demand across four agents kept seven energy
crises alive indefinitely: every tick moved a sliver, and whoever negotiated
first got served first. This module does the opposite — one clearing pass sized
to the crisis threshold, splitting the whole pool at once under explicit
fairness rules, with an auditable report of who was throttled by what.

## Allocation rule

Weighted max-min fairness (progressive fill) under hard constraints:

1. `policy.reserve` is withheld from the pool.
2. Each claim's guaranteed `floor` is paid first. If floors exceed the pool
   they are scaled proportionally (or rejected with
   `scale_floors_if_infeasible=False`).
3. The remaining pool is poured in at a rate proportional to each claim's
   `weight` until the pool empties or a claim reaches its ceiling —
   `min(requested, cap, policy.max_share * pool)`.
4. With `policy.granularity` set, grants are rounded down to whole units and
   the remainder goes to the least-satisfied claimants first.

The result is order-independent (no first-negotiator advantage), never exceeds
supply, and reports anything it could not place.

## Usage

```python
from bulk_allocator import Claim, FairnessPolicy, allocate

report = allocate(
    supply=3906,
    claims=[
        Claim("pacifica", requested=1600, floor=300),
        Claim("eurasia", requested=1200, floor=300),
        Claim("sahel_union", requested=900, weight=1.5, floor=300),
        Claim("atlantic_ngo", requested=600, weight=0.5, floor=150),
    ],
    policy=FairnessPolicy(max_share=0.45, granularity=1),
)

report.by_claimant()   # {'pacifica': 1206, 'eurasia': 1200, 'sahel_union': 900, ...}
report.jain_index      # fairness of the satisfaction vector (1.0 == equal)
report.total_unmet     # demand left on the table
report.to_dict()       # JSON-ready audit record
```

Each `Allocation` carries `granted`, `unmet`, `satisfaction`, `floor_honoured`
and `binding_constraint` (`satisfied` / `cap` / `supply` / `floor_scaled`), so a
caller can explain a partial fill instead of just reporting a number.

## CLI

```bash
python -m bulk_allocator --demo             # built-in four-agent crisis
python -m bulk_allocator request.json       # or pipe JSON on stdin
```

```json
{
  "supply": 4000,
  "policy": {"max_share": 0.5, "granularity": 1},
  "claims": [{"claimant": "eu_bloc", "requested": 1500, "floor": 400}]
}
```

## Tests

```bash
pytest tests/test_bulk_allocator.py
```
