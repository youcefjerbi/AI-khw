# `contract_sizing` — capacity-aware contract sizing with waste pre-check

Self-contained, dependency-free Python module (stdlib only, 3.10+) that sits at
**settlement time** between agents proposing resource contracts and the ledger
applying them. Every proposal is checked against the receiving coordinator's
absorption headroom and the funding provider's actual solvency, then
**accepted, clamped to the largest feasible size, or rejected**.

## Why

Contract 2989 proposed `29.16` capital into a coordinator with `3.6` of
headroom, funded by a provider that was itself announcing a `975` capital
deficit. Settling that contract as proposed books capital that cannot be funded
into capacity that cannot absorb it, and the mismatch then has to be
renegotiated by hand on every following tick. The sizer turns that into a
single deterministic decision at settlement:

```
$ python -m contract_sizing
scenario 1 -- contract 2989 as proposed
  contract 2989: reject 29.16 -> 0.00 (headroom 3.60, fundable 0.00; coordinator
  headroom 3.60 < requested 29.16, provider fundable 0.00 < requested 29.16
  (declared deficit 975.00), no feasible size above zero)
```

With a solvent provider the same proposal is clamped to the `3.6` that the
coordinator can actually absorb, rather than rejected.

## Usage

```python
from contract_sizing import (
    ContractSizer, Coordinator, Proposal, Provider, SizingPolicy, Verdict,
)

sizer = ContractSizer(SizingPolicy(min_viable_fraction=0.1, waste_tolerance=0.02))
sizer.register_coordinator(Coordinator("coord-relief", capacity=40.0, committed=36.4))
sizer.register_provider(Provider("gov-x", balance=120.0, declared_deficit=975.0))

decision = sizer.evaluate(Proposal("2989", "gov-x", "coord-relief", amount=29.16))
decision.verdict          # Verdict.REJECT
decision.approved_amount  # 0.0
decision.explain()        # human-readable audit line

# settle() applies the approved amount to the ledger (provider balance,
# coordinator committed); evaluate() never mutates state.
sizer.settle(Proposal("2990", "gov-x", "coord-relief", amount=2.0))
```

Batch settlement shares scarce headroom highest-priority-first, so a tick's
proposals can never collectively oversubscribe a coordinator:

```python
report = sizer.settle_batch([proposal_a, proposal_b, proposal_c])
report.summary()        # counts per verdict + requested/settled/waste-avoided totals
report.by_verdict(Verdict.CLAMP)
```

## Model

| Type | Meaning |
| --- | --- |
| `Coordinator` | `capacity`, already-`committed`, optional `reserve_fraction`; exposes `headroom` |
| `Provider` | `balance` plus a `declared_deficit` an agent announced; exposes `fundable = max(0, balance - declared_deficit)` |
| `Proposal` | `contract_id`, provider/coordinator ids, `amount`, `resource`, `priority` |
| `SizingPolicy` | `allow_clamp`, `min_viable_amount`, `min_viable_fraction`, `waste_tolerance`, `epsilon` |
| `SizingDecision` | verdict, requested vs. approved amount, `projected_waste`, the headroom/fundable it saw, and `reasons` |

Decision rule for one proposal, with `feasible = min(amount, headroom, fundable)`:

1. `feasible == amount` → **accept**.
2. Otherwise, if the gap is pure capacity overflow (provider can fund it all)
   and `amount - headroom <= waste_tolerance * amount` → **accept**, reporting
   `projected_waste`. A funding shortfall is *never* forgiven this way: the
   provider does not have the capital.
3. Otherwise clamp to `feasible` → **clamp**, unless `allow_clamp` is off, or
   `feasible` is zero, or `feasible` is under the viability floor
   (`max(min_viable_amount, min_viable_fraction * amount)`) → **reject**.

`waste_tolerance` exists so tiny float overflows don't force a renegotiation;
`min_viable_fraction` expresses the opposite preference — a contract clamped to
a token fraction of its intent is better rejected and renegotiated once than
settled.

## Tests

```
pytest contract_sizing/tests
```
