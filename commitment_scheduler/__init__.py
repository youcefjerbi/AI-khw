"""Multi-turn commitment scheduling for capacity-constrained resource contracts.

Self-contained, dependency-free. Typical use::

    from commitment_scheduler import SupplyLine, close_gap

    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=794,          # TWh needed
        supply_lines=[SupplyLine("ca-us", "canada", "us-federal", "energy", 220)],
        horizon=8,
    )
    schedule.feasible          # True
    schedule.outcomes["gap"].completion_turn  # 3
"""
from commitment_scheduler.models import (
    Commitment,
    Delivery,
    Requirement,
    RequirementOutcome,
    Schedule,
    SupplyLine,
)
from commitment_scheduler.scheduler import CapacityBook, CommitmentScheduler, close_gap

__all__ = [
    "CapacityBook",
    "Commitment",
    "CommitmentScheduler",
    "Delivery",
    "Requirement",
    "RequirementOutcome",
    "Schedule",
    "SupplyLine",
    "close_gap",
]
