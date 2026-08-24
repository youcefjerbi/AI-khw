"""Bulk resource allocator with fairness constraints.

A dependency-free (stdlib-only) clearing engine that splits one pool of a
resource across many competing claimants in a single pass, instead of relying
on per-tick trickle transfers. Designed for Civilization OS energy crises but
deliberately self-contained: the whole package is `models`, `allocator`,
`fairness` and a tiny CLI, so it can be copied into any repo.
"""
from bulk_allocator.allocator import allocate
from bulk_allocator.fairness import jain_index, satisfaction_ratios
from bulk_allocator.models import (
    Allocation,
    AllocationReport,
    Claim,
    FairnessPolicy,
    InfeasibleAllocation,
)

__all__ = [
    "Allocation",
    "AllocationReport",
    "Claim",
    "FairnessPolicy",
    "InfeasibleAllocation",
    "allocate",
    "jain_index",
    "satisfaction_ratios",
]
