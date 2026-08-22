"""Allocation of a shared capital budget across physical-resource deficits."""

from __future__ import annotations

from typing import Dict, Iterable, List

from .models import Deficit, SettlementContract, SettlementPlan, SupplyQuote

_EPS = 1e-9


def plan_settlement(
    budget: float,
    deficits: Iterable[Deficit],
    quotes: Iterable[SupplyQuote],
    reserve: float = 0.0,
) -> SettlementPlan:
    """Turn capital into a set of delivery-conditional procurement contracts.

    Quotes are ranked by relieved value per unit of capital
    (``deficit.priority / quote.price_per_unit``) and filled greedily, which is
    the optimal order for divisible supply and a shared budget. Lot-based
    quotes are filled with whole lots, so the result is near-optimal there.

    ``reserve`` is capital withheld from procurement (e.g. kept liquid for the
    next crisis round).
    """
    if budget < 0:
        raise ValueError(f"budget must not be negative: {budget}")
    if reserve < 0:
        raise ValueError(f"reserve must not be negative: {reserve}")

    needs: Dict[str, float] = {}
    priority: Dict[str, float] = {}
    for deficit in deficits:
        needs[deficit.resource] = needs.get(deficit.resource, 0.0) + deficit.quantity
        priority[deficit.resource] = max(priority.get(deficit.resource, 0.0), deficit.priority)

    spendable = max(budget - reserve, 0.0)
    candidates: List[SupplyQuote] = [q for q in quotes if q.resource in needs]
    candidates.sort(key=lambda q: (-priority[q.resource] / q.price_per_unit, q.price_per_unit))

    contracts: List[SettlementContract] = []
    for quote in candidates:
        need = needs.get(quote.resource, 0.0)
        if need <= _EPS or spendable <= _EPS:
            continue
        quantity = quote.procurable(need, spendable)
        if quantity <= 0:
            continue
        contracts.append(
            SettlementContract(
                supplier=quote.supplier,
                resource=quote.resource,
                quantity=quantity,
                price_per_unit=quote.price_per_unit,
                quote_id=quote.quote_id,
            )
        )
        needs[quote.resource] = need - quantity
        spendable -= quantity * quote.price_per_unit

    unmet = {r: q for r, q in needs.items() if q > _EPS}
    return SettlementPlan(contracts=contracts, budget=budget, unmet=unmet)
