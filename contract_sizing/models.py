"""Data model for capacity-aware contract sizing."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum


class Verdict(str, Enum):
    """Outcome of a sizing pre-check."""

    ACCEPT = "accept"
    CLAMP = "clamp"
    REJECT = "reject"


@dataclass
class Coordinator:
    """A party that receives capital/resource and has finite absorption capacity.

    ``committed`` is the amount already promised to this coordinator for the
    current settlement window. ``reserve_fraction`` keeps part of the capacity
    free so a coordinator never runs at exactly 100% of its stated ceiling.
    """

    actor_id: str
    capacity: float
    committed: float = 0.0
    reserve_fraction: float = 0.0

    def __post_init__(self) -> None:
        if self.capacity < 0:
            raise ValueError("capacity must be non-negative")
        if not 0.0 <= self.reserve_fraction < 1.0:
            raise ValueError("reserve_fraction must be in [0, 1)")

    @property
    def usable_capacity(self) -> float:
        return self.capacity * (1.0 - self.reserve_fraction)

    @property
    def headroom(self) -> float:
        return max(0.0, self.usable_capacity - self.committed)


@dataclass
class Provider:
    """A party that funds contracts.

    ``balance`` is the uncommitted capital it holds; a negative balance means
    the provider is announcing a deficit and cannot fund anything.
    ``declared_deficit`` lets an agent announce a shortfall separately from its
    balance (agents in the simulation broadcast deficits before they show up in
    the ledger).
    """

    actor_id: str
    balance: float = 0.0
    declared_deficit: float = 0.0

    def __post_init__(self) -> None:
        if self.declared_deficit < 0:
            raise ValueError("declared_deficit must be non-negative")

    @property
    def fundable(self) -> float:
        """Capital the provider can actually commit right now."""
        return max(0.0, self.balance - self.declared_deficit)


@dataclass
class Proposal:
    """A proposed transfer, as emitted by a negotiating agent."""

    contract_id: str
    provider_id: str
    coordinator_id: str
    amount: float
    resource: str = "capital"
    priority: float = 1.0

    def __post_init__(self) -> None:
        if self.amount < 0:
            raise ValueError("amount must be non-negative")


@dataclass
class SizingPolicy:
    """Knobs controlling how aggressively proposals are clamped or rejected.

    * ``allow_clamp`` -- if False, an infeasible proposal is rejected outright.
    * ``min_viable_amount`` -- absolute floor; a clamp below it becomes a reject.
    * ``min_viable_fraction`` -- a clamp keeping less than this share of the
      requested amount becomes a reject (renegotiating is cheaper than
      settling a token contract).
    * ``waste_tolerance`` -- projected waste, as a fraction of the requested
      amount, that is accepted without clamping (absorbs float noise).
    * ``epsilon`` -- numeric tolerance for capacity comparisons.
    """

    allow_clamp: bool = True
    min_viable_amount: float = 0.0
    min_viable_fraction: float = 0.0
    waste_tolerance: float = 0.0
    epsilon: float = 1e-9

    def __post_init__(self) -> None:
        if self.min_viable_amount < 0:
            raise ValueError("min_viable_amount must be non-negative")
        if not 0.0 <= self.min_viable_fraction <= 1.0:
            raise ValueError("min_viable_fraction must be in [0, 1]")
        if not 0.0 <= self.waste_tolerance <= 1.0:
            raise ValueError("waste_tolerance must be in [0, 1]")


@dataclass
class SizingDecision:
    """Result of pre-checking one proposal."""

    contract_id: str
    verdict: Verdict
    requested_amount: float
    approved_amount: float
    projected_waste: float
    coordinator_headroom: float
    provider_fundable: float
    reasons: list[str] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return self.verdict is not Verdict.REJECT

    def explain(self) -> str:
        detail = ", ".join(self.reasons) if self.reasons else "within capacity"
        return (
            f"contract {self.contract_id}: {self.verdict.value} "
            f"{self.requested_amount:.2f} -> {self.approved_amount:.2f} "
            f"(headroom {self.coordinator_headroom:.2f}, "
            f"fundable {self.provider_fundable:.2f}; {detail})"
        )
