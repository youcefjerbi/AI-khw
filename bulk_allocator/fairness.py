"""Fairness measurement helpers used to audit a clearing pass."""
from __future__ import annotations

from typing import Iterable, List, Sequence


def satisfaction_ratios(allocations: Iterable) -> List[float]:
    """granted / requested per claimant (1.0 when nothing was requested)."""
    return [a.satisfaction for a in allocations]


def jain_index(values: Sequence[float]) -> float:
    """Jain's fairness index over satisfaction ratios.

    1.0 means every claimant is equally satisfied; 1/n means one claimant took
    everything. Returns 1.0 for an all-zero vector (nobody got anything, which
    is equally unfair to everyone).
    """
    values = list(values)
    if not values:
        return 1.0
    total = sum(values)
    if total <= 0:
        return 1.0
    return (total * total) / (len(values) * sum(v * v for v in values))


def max_min_gap(values: Sequence[float]) -> float:
    """Spread between the best- and worst-served claimant."""
    values = list(values)
    if not values:
        return 0.0
    return max(values) - min(values)
