"""Data model for a bulk clearing pass: what is being asked for, under which
fairness rules, and what the engine decided.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


class InfeasibleAllocation(ValueError):
    """Raised when the requested allocation cannot be built at all (bad input,
    or guaranteed floors that cannot be honoured under a strict policy).
    """


@dataclass(frozen=True)
class Claim:
    """One claimant's demand for the pooled resource.

    weight: relative entitlement used by the weighted max-min fill. A claimant
        with weight 2.0 is filled twice as fast as one with weight 1.0.
    floor: quantity guaranteed before any surplus is shared (life support,
        hospitals, crisis threshold). Clamped to `requested`.
    cap: hard ceiling on what this claimant may receive, e.g. grid intake
        limits. Clamped to `requested`.
    """

    claimant: str
    requested: float
    weight: float = 1.0
    floor: float = 0.0
    cap: Optional[float] = None
    note: str = ""

    def __post_init__(self) -> None:
        if not self.claimant:
            raise InfeasibleAllocation("claim is missing a claimant id")
        if self.requested < 0:
            raise InfeasibleAllocation(f"{self.claimant}: requested must be >= 0")
        if self.weight <= 0:
            raise InfeasibleAllocation(f"{self.claimant}: weight must be > 0")
        if self.floor < 0:
            raise InfeasibleAllocation(f"{self.claimant}: floor must be >= 0")
        if self.cap is not None and self.cap < 0:
            raise InfeasibleAllocation(f"{self.claimant}: cap must be >= 0")

    @property
    def ceiling(self) -> float:
        """Most this claimant can usefully absorb."""
        if self.cap is None:
            return self.requested
        return min(self.requested, self.cap)

    @property
    def guaranteed(self) -> float:
        """Floor after clamping to what the claimant can actually take."""
        return min(self.floor, self.ceiling)


@dataclass(frozen=True)
class FairnessPolicy:
    """Knobs on the clearing pass.

    max_share: no claimant may take more than this fraction of the pool
        (anti-monopoly constraint), applied on top of per-claim caps.
    scale_floors_if_infeasible: when guaranteed floors exceed supply, shrink
        them proportionally instead of raising InfeasibleAllocation.
    granularity: if set, allocations are multiples of this unit (integer
        energy units, container loads, ...). Remainders are handed out by
        largest-remainder to whoever is furthest from satisfaction.
    reserve: quantity held back from the pool (strategic reserve).
    """

    max_share: Optional[float] = None
    scale_floors_if_infeasible: bool = True
    granularity: Optional[float] = None
    reserve: float = 0.0

    def __post_init__(self) -> None:
        if self.max_share is not None and not 0 < self.max_share <= 1:
            raise InfeasibleAllocation("max_share must be in (0, 1]")
        if self.granularity is not None and self.granularity <= 0:
            raise InfeasibleAllocation("granularity must be > 0")
        if self.reserve < 0:
            raise InfeasibleAllocation("reserve must be >= 0")


@dataclass(frozen=True)
class Allocation:
    """What a single claimant got out of the clearing pass."""

    claimant: str
    granted: float
    requested: float
    floor_honoured: bool
    binding_constraint: str  # "satisfied" | "cap" | "supply" | "floor_scaled"

    @property
    def unmet(self) -> float:
        return max(0.0, self.requested - self.granted)

    @property
    def satisfaction(self) -> float:
        if self.requested <= 0:
            return 1.0
        return self.granted / self.requested


@dataclass
class AllocationReport:
    """Result of one clearing pass, plus the fairness evidence for it."""

    allocations: List[Allocation]
    supply: float
    allocated: float
    unallocated: float
    total_requested: float
    jain_index: float
    min_satisfaction: float
    floors_scaled: bool
    notes: List[str] = field(default_factory=list)

    @property
    def total_unmet(self) -> float:
        return sum(a.unmet for a in self.allocations)

    def by_claimant(self) -> Dict[str, float]:
        return {a.claimant: a.granted for a in self.allocations}

    def to_dict(self) -> Dict:
        return {
            "supply": self.supply,
            "allocated": self.allocated,
            "unallocated": self.unallocated,
            "total_requested": self.total_requested,
            "total_unmet": self.total_unmet,
            "jain_index": self.jain_index,
            "min_satisfaction": self.min_satisfaction,
            "floors_scaled": self.floors_scaled,
            "notes": list(self.notes),
            "allocations": [
                {
                    "claimant": a.claimant,
                    "granted": a.granted,
                    "requested": a.requested,
                    "unmet": a.unmet,
                    "satisfaction": a.satisfaction,
                    "floor_honoured": a.floor_honoured,
                    "binding_constraint": a.binding_constraint,
                }
                for a in self.allocations
            ],
        }
