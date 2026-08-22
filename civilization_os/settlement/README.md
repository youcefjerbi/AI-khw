# civilization_os.settlement

Capital-to-goods settlement: convertibility of financial resources into physical
resources.

An institution can hold a large capital budget and still fail to relieve a
water, food or semiconductor deficit, because an unconditional capital transfer
carries no obligation to deliver anything. This module makes settlement
first-class: it converts capital into **delivery-conditional procurement
contracts** against supplier quotes, escrows the capital, and books deliveries
into inventory.

Pure standard library, imports nothing from the rest of the repo — the package
directory can be dropped into any project as-is.

## Model

| Object | Meaning |
| --- | --- |
| `Deficit(resource, quantity, priority)` | a physical need; `priority` is the value of relieving one unit |
| `SupplyQuote(supplier, resource, quantity, price_per_unit, lot_size=0)` | a supplier's offer to deliver goods for capital |
| `SettlementContract` | capital escrowed against an explicit counter-resource obligation |
| `SettlementPlan` | budget-feasible contracts + what stays unmet |
| `SettlementEngine` | treasury + escrow + inventory ledger |

## Allocation rule

`plan_settlement` ranks quotes by relieved value per unit of capital
(`priority / price_per_unit`, cheaper supplier first on ties) and fills them
greedily until the need or the budget runs out. For divisible supply this
maximizes total relieved priority for the budget; lot-based quotes are filled in
whole lots, so those are near-optimal. `reserve` withholds capital from
procurement (e.g. keeping liquidity for the next crisis round).

## Usage

```python
from civilization_os.settlement import Deficit, SettlementEngine, SupplyQuote

engine = SettlementEngine(capital=350.0)

deficits = [Deficit("water", 100, priority=2), Deficit("food", 50, priority=1)]
quotes = [
    SupplyQuote("aqua_co", "water", quantity=100, price_per_unit=2.0),
    SupplyQuote("agri_co", "food", quantity=50, price_per_unit=3.0),
]

plan = engine.plan(deficits, quotes)
print(plan.summary())
# budget=350 committed=350 unspent=0
#   200 capital held in escrow for aqua_co, released on delivery of 100 water @ 2 capital/unit
#   150 capital held in escrow for agri_co, released on delivery of 50 food @ 3 capital/unit

for contract in engine.commit(plan):          # capital -> escrow
    engine.confirm_delivery(contract.contract_id, contract.quantity)   # escrow -> supplier

engine.inventory   # {'water': 100.0, 'food': 50.0}
engine.paid_out    # {'aqua_co': 200.0, 'agri_co': 150.0}
```

## Wiring it into an agent

An institutional agent holding pooled capital plans against the quotes implied by
its peers' surpluses, then proposes one contract per line of the plan. Offers
made to peers can be quoted verbatim from `contract.terms`, which always names
the resource, quantity and price — the form of offer that actually moves goods,
unlike an unconditional capital transfer:

```python
for c in engine.commit(plan):
    ledger.propose(
        provider=c.supplier,
        receiver=me.name,
        resource=c.resource,
        quantity=c.quantity,
        counter_resource="capital",
        counter_quantity=c.capital_committed,
        terms=c.terms,
    )
```

When the peer delivers, call `engine.confirm_delivery(c.contract_id, received)`
to release the escrowed capital; a breach leaves the capital free to re-plan.

## Settlement guarantees

- Capital is conserved: `capital + escrow + paid_out` never changes.
- Capital leaves escrow only against delivery; a short delivery pays pro-rata
  and refunds the shortfall to free capital, so it can be re-planned against
  other quotes.
- `cancel` returns the full escrow; a closed contract cannot be settled twice.
- A plan can never commit more than the free capital of the engine
  (`SettlementError` otherwise).

## Tests

```bash
python -m pytest -q tests/test_settlement_planner.py tests/test_settlement_engine.py
```
