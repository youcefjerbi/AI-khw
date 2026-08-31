"""Demo: `python -m contract_sizing`.

Replays the contract-2989 scenario (29.16 capital into a coordinator with 3.6
headroom, funded by a provider announcing a 975 deficit) and then a mixed batch
where scarce headroom is shared by priority.
"""

from __future__ import annotations

from .models import Coordinator, Proposal, Provider, SizingPolicy
from .sizer import ContractSizer


def _print_decisions(sizer: ContractSizer, proposals: list[Proposal]) -> None:
    report = sizer.settle_batch(proposals)
    for decision in report.decisions:
        print("  " + decision.explain())
    print("  " + report.summary())


def main() -> None:
    policy = SizingPolicy(min_viable_fraction=0.1, waste_tolerance=0.02)

    print("scenario 1 -- contract 2989 as proposed")
    sizer = ContractSizer(policy)
    sizer.register_coordinator(Coordinator("coord-relief", capacity=40.0, committed=36.4))
    sizer.register_provider(Provider("gov-deficit", balance=120.0, declared_deficit=975.0))
    _print_decisions(
        sizer, [Proposal("2989", "gov-deficit", "coord-relief", amount=29.16)]
    )

    print("\nscenario 2 -- same coordinator, a solvent provider")
    sizer = ContractSizer(policy)
    sizer.register_coordinator(Coordinator("coord-relief", capacity=40.0, committed=36.4))
    sizer.register_provider(Provider("gov-solvent", balance=500.0))
    _print_decisions(
        sizer, [Proposal("2990", "gov-solvent", "coord-relief", amount=29.16)]
    )

    print("\nscenario 3 -- batch sharing 12.0 of headroom by priority")
    sizer = ContractSizer(SizingPolicy(min_viable_fraction=0.2))
    sizer.register_coordinator(Coordinator("coord-energy", capacity=12.0))
    sizer.register_provider(Provider("gov-a", balance=100.0))
    sizer.register_provider(Provider("gov-b", balance=4.0))
    _print_decisions(
        sizer,
        [
            Proposal("3001", "gov-a", "coord-energy", amount=6.0, priority=0.5),
            Proposal("3002", "gov-b", "coord-energy", amount=8.0, priority=2.0),
            Proposal("3003", "gov-a", "coord-energy", amount=10.0, priority=1.0),
        ],
    )


if __name__ == "__main__":
    main()
