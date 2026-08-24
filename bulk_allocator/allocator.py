"""Single-pass bulk allocator.

The clearing rule is *weighted max-min fairness* (progressive fill / water
filling) on top of hard constraints:

1. Reserve is removed from the pool.
2. Every claim gets its guaranteed `floor` first. If the floors do not fit in
   the pool they are shrunk proportionally (or the pass is rejected).
3. The rest of the pool is poured into the claims at a rate proportional to
   each claim's `weight` until either the pool runs dry or the claim hits its
   ceiling (`requested`, its own `cap`, or the policy's `max_share`).
4. Optional `granularity` rounds allocations to whole units, handing the
   remainder to the least-satisfied claims first.

Properties this buys us: no claimant is starved while another is over-served
at the same fill level, the outcome is deterministic (no ordering bias), and
whatever cannot be placed is reported instead of silently vanishing.
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence

from bulk_allocator.fairness import jain_index, satisfaction_ratios
from bulk_allocator.models import (
    Allocation,
    AllocationReport,
    Claim,
    FairnessPolicy,
    InfeasibleAllocation,
)

EPS = 1e-9
_BISECTION_STEPS = 200


def allocate(
    supply: float,
    claims: Sequence[Claim],
    policy: Optional[FairnessPolicy] = None,
) -> AllocationReport:
    """Clear `supply` units of a resource across `claims` in one pass."""
    if supply < 0:
        raise InfeasibleAllocation("supply must be >= 0")
    if not claims:
        raise InfeasibleAllocation("at least one claim is required")
    seen = set()
    for claim in claims:
        if claim.claimant in seen:
            raise InfeasibleAllocation(f"duplicate claimant: {claim.claimant}")
        seen.add(claim.claimant)

    policy = policy or FairnessPolicy()
    notes: List[str] = []

    pool = supply - policy.reserve
    if pool <= 0:
        pool = 0.0
        notes.append("reserve consumes the entire supply; nothing to allocate")
    elif policy.reserve > 0:
        notes.append(f"held back reserve of {policy.reserve:g}")

    ceilings = _ceilings(claims, pool, policy, notes)
    floors, floors_scaled = _floors(claims, ceilings, pool, policy, notes)

    grants = _weighted_fill(claims, floors, ceilings, pool)
    if policy.granularity:
        grants = _quantize(claims, grants, ceilings, pool, policy.granularity)
        notes.append(f"allocations rounded to multiples of {policy.granularity:g}")

    allocations = [
        Allocation(
            claimant=claim.claimant,
            granted=grants[claim.claimant],
            requested=claim.requested,
            floor_honoured=grants[claim.claimant] + EPS >= claim.guaranteed,
            binding_constraint=_binding_constraint(
                claim, grants[claim.claimant], ceilings[claim.claimant], floors_scaled
            ),
        )
        for claim in claims
    ]

    allocated = sum(a.granted for a in allocations)
    ratios = satisfaction_ratios(allocations)
    return AllocationReport(
        allocations=allocations,
        supply=supply,
        allocated=allocated,
        unallocated=max(0.0, supply - allocated),
        total_requested=sum(c.requested for c in claims),
        jain_index=jain_index(ratios),
        min_satisfaction=min(ratios) if ratios else 1.0,
        floors_scaled=floors_scaled,
        notes=notes,
    )


def _ceilings(
    claims: Iterable[Claim],
    pool: float,
    policy: FairnessPolicy,
    notes: List[str],
) -> Dict[str, float]:
    share_cap = pool * policy.max_share if policy.max_share is not None else None
    ceilings: Dict[str, float] = {}
    capped: List[str] = []
    for claim in claims:
        ceiling = claim.ceiling
        if share_cap is not None and ceiling > share_cap:
            ceiling = share_cap
            capped.append(claim.claimant)
        ceilings[claim.claimant] = ceiling
    if capped:
        notes.append(
            "max_share cap of {:g} units applied to: {}".format(
                share_cap or 0.0, ", ".join(sorted(capped))
            )
        )
    return ceilings


def _floors(
    claims: Sequence[Claim],
    ceilings: Dict[str, float],
    pool: float,
    policy: FairnessPolicy,
    notes: List[str],
) -> tuple[Dict[str, float], bool]:
    floors = {c.claimant: min(c.guaranteed, ceilings[c.claimant]) for c in claims}
    demanded = sum(floors.values())
    if demanded <= pool + EPS:
        return floors, False
    if not policy.scale_floors_if_infeasible:
        raise InfeasibleAllocation(
            f"guaranteed floors need {demanded:g} units but only {pool:g} are available"
        )
    factor = pool / demanded if demanded > 0 else 0.0
    notes.append(
        f"floors infeasible ({demanded:g} > {pool:g}); scaled by {factor:.4f}"
    )
    return {name: value * factor for name, value in floors.items()}, True


def _weighted_fill(
    claims: Sequence[Claim],
    floors: Dict[str, float],
    ceilings: Dict[str, float],
    pool: float,
) -> Dict[str, float]:
    """Weighted progressive fill, solved by bisection on the fill level.

    grant_i(level) = clamp(weight_i * level, floor_i, ceiling_i) is monotone
    non-decreasing in `level`, so bisection converges on the level whose total
    equals the pool.
    """
    baseline = sum(floors.values())
    capacity = sum(ceilings.values())
    if pool + EPS >= capacity:
        return dict(ceilings)
    if pool <= baseline + EPS:
        return dict(floors)

    def total_at(level: float) -> float:
        return sum(
            _clamp(c.weight * level, floors[c.claimant], ceilings[c.claimant])
            for c in claims
        )

    lo, hi = 0.0, max(ceilings[c.claimant] / c.weight for c in claims) + 1.0
    for _ in range(_BISECTION_STEPS):
        mid = (lo + hi) / 2
        if total_at(mid) < pool:
            lo = mid
        else:
            hi = mid
    level = (lo + hi) / 2
    return {
        c.claimant: _clamp(c.weight * level, floors[c.claimant], ceilings[c.claimant])
        for c in claims
    }


def _quantize(
    claims: Sequence[Claim],
    grants: Dict[str, float],
    ceilings: Dict[str, float],
    pool: float,
    unit: float,
) -> Dict[str, float]:
    """Round grants down to whole units, then hand the remainder out to the
    least-satisfied claimants (largest-remainder, satisfaction-ordered).
    """
    rounded = {
        name: math.floor(value / unit + EPS) * unit for name, value in grants.items()
    }
    spare_units = int(math.floor((pool - sum(rounded.values())) / unit + EPS))
    if spare_units <= 0:
        return rounded

    room = {
        c.claimant: math.floor(ceilings[c.claimant] / unit + EPS) * unit
        - rounded[c.claimant]
        for c in claims
    }
    requested = {c.claimant: c.requested for c in claims}
    for _ in range(spare_units):
        eligible = [c.claimant for c in claims if room[c.claimant] >= unit - EPS]
        if not eligible:
            break
        winner = min(
            eligible,
            key=lambda name: (
                rounded[name] / requested[name] if requested[name] > 0 else 1.0,
                name,
            ),
        )
        rounded[winner] += unit
        room[winner] -= unit
    return rounded


def _binding_constraint(
    claim: Claim, granted: float, ceiling: float, floors_scaled: bool
) -> str:
    if granted + EPS >= claim.requested:
        return "satisfied"
    if floors_scaled and granted + EPS < claim.guaranteed:
        return "floor_scaled"
    if granted + EPS >= ceiling:
        return "cap"
    return "supply"


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))
