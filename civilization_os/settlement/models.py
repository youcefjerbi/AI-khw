"""Core value objects for capital-to-goods settlement."""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List

_EPS = 1e-9
_ids = itertools.count(1)


def _next_id(prefix: str) -> str:
    return f"{prefix}-{next(_ids):04d}"


@dataclass(frozen=True)
class Deficit:
    """An unmet physical need.

    ``priority`` is the value of relieving one unit of the resource. It is the
    only knob that decides how a shared capital budget is split across
    competing resources: capital flows first to the resource with the highest
    relieved-value per unit of capital spent.
    """

    resource: str
    quantity: float
    priority: float = 1.0

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError(f"deficit quantity must be positive: {self.quantity}")
        if self.priority <= 0:
            raise ValueError(f"deficit priority must be positive: {self.priority}")


@dataclass(frozen=True)
class SupplyQuote:
    """A supplier's offer to deliver a physical resource for capital.

    ``lot_size`` of 0 means the resource is divisible; otherwise procured
    quantities are whole multiples of the lot size.
    """

    supplier: str
    resource: str
    quantity: float
    price_per_unit: float
    lot_size: float = 0.0
    quote_id: str = field(default_factory=lambda: _next_id("quote"))

    def __post_init__(self) -> None:
        if self.quantity <= 0:
            raise ValueError(f"quote quantity must be positive: {self.quantity}")
        if self.price_per_unit <= 0:
            raise ValueError(f"price_per_unit must be positive: {self.price_per_unit}")
        if self.lot_size < 0:
            raise ValueError(f"lot_size must not be negative: {self.lot_size}")

    def procurable(self, need: float, capital: float) -> float:
        """Largest deliverable quantity given a need and a capital ceiling."""
        quantity = min(self.quantity, need, capital / self.price_per_unit)
        if self.lot_size:
            quantity = math.floor(quantity / self.lot_size + _EPS) * self.lot_size
        return quantity if quantity > _EPS else 0.0


class ContractState(str, Enum):
    ESCROWED = "escrowed"
    SETTLED = "settled"
    PARTIALLY_SETTLED = "partially_settled"
    CANCELLED = "cancelled"


@dataclass
class SettlementContract:
    """Capital committed against an explicit counter-resource obligation.

    Capital is only released against delivery, which is what makes an offer
    actionable: the counterparty sees the exact resource, quantity and price
    it is being paid for instead of an unconditional capital transfer.
    """

    supplier: str
    resource: str
    quantity: float
    price_per_unit: float
    quote_id: str = ""
    contract_id: str = field(default_factory=lambda: _next_id("contract"))
    state: ContractState = ContractState.ESCROWED
    delivered_quantity: float = 0.0
    capital_released: float = 0.0

    @property
    def capital_committed(self) -> float:
        return self.quantity * self.price_per_unit

    @property
    def terms(self) -> str:
        return (
            f"{self.capital_committed:g} capital held in escrow for {self.supplier}, "
            f"released on delivery of {self.quantity:g} {self.resource} "
            f"@ {self.price_per_unit:g} capital/unit"
        )


@dataclass
class SettlementPlan:
    """A budget-feasible set of contracts plus what it fails to cover."""

    contracts: List[SettlementContract] = field(default_factory=list)
    budget: float = 0.0
    unmet: Dict[str, float] = field(default_factory=dict)

    @property
    def capital_committed(self) -> float:
        return sum(c.capital_committed for c in self.contracts)

    @property
    def capital_unspent(self) -> float:
        return self.budget - self.capital_committed

    @property
    def procured(self) -> Dict[str, float]:
        totals: Dict[str, float] = {}
        for contract in self.contracts:
            totals[contract.resource] = totals.get(contract.resource, 0.0) + contract.quantity
        return totals

    def summary(self) -> str:
        lines = [
            f"budget={self.budget:g} committed={self.capital_committed:g} "
            f"unspent={self.capital_unspent:g}"
        ]
        lines += [f"  {c.terms}" for c in self.contracts]
        for resource, quantity in sorted(self.unmet.items()):
            lines.append(f"  UNMET {resource}: {quantity:g}")
        return "\n".join(lines)
