# commitment_scheduler

Forward-scheduled, multi-turn commitments for resource contracts under
per-turn transfer capacity limits. Pure Python 3.8+, **zero dependencies**,
drop the `commitment_scheduler/` folder into any repo.

## Why

A single-turn transfer can only ever move `per_turn_capacity` units. When the
gap is bigger than that — e.g. US-federal is short **794 TWh** of energy but
the interconnect moves at most **220 TWh/turn** — no single transfer can close
it, and the crisis-duration penalty compounds every tick while agents keep
re-proposing transfers that cannot succeed.

This module turns such a gap into a *commitment*: capacity booked on turn
`t, t+1, t+2, …` until the gap is closed, with an explicit completion turn,
deadline check, and shortfall report.

## Concepts

| Type | Meaning |
| --- | --- |
| `Requirement` | the gap to close: receiver, resource, amount, `start_turn`, optional `deadline_turn`, `priority`, optional receiver-side `per_turn_max` intake limit |
| `SupplyLine` | a provider→receiver channel: `per_turn_capacity`, optional `total_available` reserve, optional `available_from`/`available_until` window, `cost_per_unit` |
| `Commitment` | one supply line's ordered `Delivery` list for one requirement (start turn, end turn, per-turn amount) |
| `Schedule` | all commitments + per-requirement `RequirementOutcome` (scheduled, shortfall, completion turn, deadline met) and `feasible` |
| `CapacityBook` | per-turn capacity already promised, so successive plans never double-book; supports selective release |

## Usage

```python
from commitment_scheduler import SupplyLine, close_gap

schedule = close_gap(
    receiver="us-federal",
    resource="energy",
    amount=794.0,                       # TWh short
    supply_lines=[SupplyLine("ca-us", "canada", "us-federal", "energy", 220.0)],
    horizon=8,
    deadline_turn=5,
)

schedule.feasible                        # True
schedule.outcomes["gap"].completion_turn # 3
schedule.turn_totals()                   # {0: 220.0, 1: 220.0, 2: 220.0, 3: 134.0}
print(schedule.summary())
```

Multiple requirements, several lines, and forward booking:

```python
from commitment_scheduler import CommitmentScheduler, Requirement, SupplyLine

scheduler = CommitmentScheduler(
    [
        SupplyLine("ca-us", "canada", "us-federal", "energy", 220.0, cost_per_unit=1.0),
        SupplyLine("mx-us", "mexico", "us-federal", "energy", 90.0, cost_per_unit=1.4,
                   available_from=1),
    ],
    horizon=6,
)

schedule = scheduler.plan(
    [
        Requirement("us-energy-gap", "us-federal", "energy", 794.0,
                    deadline_turn=4, priority=10),
    ],
    commit=True,   # book the capacity; omit to evaluate a candidate plan
)
```

When a provider breaches mid-contract, re-plan only the remainder (breached
lines are dropped and their future bookings freed):

```python
tail = scheduler.replan_after_breach(
    requirement, current_turn=2, delivered=440.0, breached_line_ids=["ca-us"],
)
```

Run the built-in scenario:

```bash
python -m commitment_scheduler
```

## Scheduling rules

1. Requirements are served in order of `priority` (desc), then earliest
   `deadline_turn`, then `start_turn`, then `id`.
2. Turns are filled forward from `start_turn`; on each turn the cheapest open
   line is used first (ties: most free capacity, then `id`), bounded by the
   line's free per-turn capacity, its remaining total reserve, and the
   receiver's `per_turn_max`.
3. Anything that does not fit before the horizon/deadline is reported as
   `shortfall` with a note — never silently dropped, and capacity is never
   over-committed.

Greedy earliest-first filling answers the feasibility question exactly
(deliveries are divisible, and holding back earlier capacity never helps a
same-or-later deadline). It is not a cost-optimal LP when prices and
availability windows interact; that trade buys zero dependencies and
deterministic, explainable plans.

## Tests

```bash
python -m pytest commitment_scheduler/tests -q
```

## Wiring into a host simulation

`Schedule.to_dict()` / `Commitment.to_dict()` emit JSON-ready dicts. In this
repo, a commitment maps onto a `Contract` in `civilization_os.core.contracts`:
`quantity = commitment.total_amount`, `duration_ticks =
commitment.duration_turns`, so `ContractLedger.apply_tick_flows` moves
`total_amount / duration_turns` per tick — exactly the per-turn amount the
scheduler booked. Deciding *whether* to offer a commitment stays with the
agents; this module only computes what is physically schedulable.
