"""Capacity-aware contract sizing with a waste pre-check.

Self-contained, dependency-free module: reject or clamp resource contracts at
settlement time when the receiving coordinator lacks headroom or the funding
provider is running a deficit.

    from contract_sizing import (
        ContractSizer, Coordinator, Proposal, Provider, SizingPolicy,
    )

    sizer = ContractSizer(SizingPolicy(min_viable_fraction=0.25))
    sizer.register_coordinator(Coordinator("coord-eu", capacity=40.0, committed=36.4))
    sizer.register_provider(Provider("gov-x", balance=120.0, declared_deficit=975.0))
    decision = sizer.settle(Proposal("2989", "gov-x", "coord-eu", amount=29.16))
    decision.verdict  # Verdict.REJECT
"""

from .models import (
    Coordinator,
    Proposal,
    Provider,
    SizingDecision,
    SizingPolicy,
    Verdict,
)
from .sizer import ContractSizer, SettlementReport, UnknownActorError

__all__ = [
    "ContractSizer",
    "Coordinator",
    "Proposal",
    "Provider",
    "SettlementReport",
    "SizingDecision",
    "SizingPolicy",
    "UnknownActorError",
    "Verdict",
]
