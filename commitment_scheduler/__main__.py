"""Demo: the US-federal energy gap that no single-turn transfer can close.

    python -m commitment_scheduler
"""
from __future__ import annotations

from commitment_scheduler.models import Requirement, SupplyLine
from commitment_scheduler.scheduler import CommitmentScheduler


def main() -> None:
    lines = [
        SupplyLine("canada-interconnect", "canada", "us-federal", "energy", 220.0,
                   cost_per_unit=1.0, label="hydropower interconnect"),
        SupplyLine("mexico-interconnect", "mexico", "us-federal", "energy", 90.0,
                   cost_per_unit=1.4, available_from=1, label="southern grid tie"),
    ]
    requirements = [
        Requirement("us-energy-gap", "us-federal", "energy", 794.0, deadline_turn=4,
                    priority=10, label="US-federal energy shortfall"),
    ]

    scheduler = CommitmentScheduler(lines, horizon=6)
    schedule = scheduler.plan(requirements, commit=True)
    print(schedule.summary())
    print("\nper-turn deliveries:")
    for turn, total in schedule.turn_totals().items():
        print(f"  turn {turn}: {total:g} TWh")

    print("\n-- canada breaches after turn 1 (drought), re-planning the remainder --")
    delivered = sum(
        d.amount for d in schedule.deliveries if d.turn <= 1
    )
    replanned = scheduler.replan_after_breach(
        requirements[0],
        current_turn=2,
        delivered=delivered,
        breached_line_ids=["canada-interconnect"],
    )
    print(replanned.summary())


if __name__ == "__main__":
    main()
