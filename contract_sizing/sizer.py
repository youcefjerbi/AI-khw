"""Capacity-aware contract sizing with a waste pre-check.

The sizer sits at settlement time, between agents proposing contracts and the
ledger applying them. Every proposal is checked against

1. the coordinator's remaining absorption headroom (capital sent beyond
   headroom cannot be used and is *waste*), and
2. the provider's fundable capital (a provider announcing a deficit cannot
   fund anything, regardless of what it promised while negotiating),

and is then accepted, clamped to the largest feasible size, or rejected --
instead of being settled and renegotiated by hand on the next tick.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .models import (
    Coordinator,
    Proposal,
    Provider,
    SizingDecision,
    SizingPolicy,
    Verdict,
)


class UnknownActorError(KeyError):
    """Raised when a proposal references an actor that was never registered."""


@dataclass
class SettlementReport:
    """Aggregate outcome of settling a batch of proposals."""

    decisions: list[SizingDecision] = field(default_factory=list)

    @property
    def requested_total(self) -> float:
        return sum(d.requested_amount for d in self.decisions)

    @property
    def settled_total(self) -> float:
        return sum(d.approved_amount for d in self.decisions)

    @property
    def waste_avoided(self) -> float:
        """Capital that would have been wasted had proposals settled as-is."""
        return sum(
            max(0.0, d.requested_amount - d.approved_amount - d.projected_waste)
            for d in self.decisions
        )

    def by_verdict(self, verdict: Verdict) -> list[SizingDecision]:
        return [d for d in self.decisions if d.verdict is verdict]

    def summary(self) -> str:
        counts = {v: len(self.by_verdict(v)) for v in Verdict}
        return (
            f"{len(self.decisions)} proposals: "
            + ", ".join(f"{n} {v.value}" for v, n in counts.items())
            + f" | requested {self.requested_total:.2f}, "
            f"settled {self.settled_total:.2f}, "
            f"waste avoided {self.waste_avoided:.2f}"
        )


class ContractSizer:
    """Pre-checks and sizes resource contracts against live capacity state."""

    def __init__(self, policy: SizingPolicy | None = None) -> None:
        self.policy = policy or SizingPolicy()
        self.coordinators: dict[str, Coordinator] = {}
        self.providers: dict[str, Provider] = {}

    # -- registration ---------------------------------------------------
    def register_coordinator(self, coordinator: Coordinator) -> Coordinator:
        self.coordinators[coordinator.actor_id] = coordinator
        return coordinator

    def register_provider(self, provider: Provider) -> Provider:
        self.providers[provider.actor_id] = provider
        return provider

    def _lookup(self, proposal: Proposal) -> tuple[Provider, Coordinator]:
        try:
            provider = self.providers[proposal.provider_id]
        except KeyError as exc:
            raise UnknownActorError(
                f"unknown provider {proposal.provider_id!r}"
            ) from exc
        try:
            coordinator = self.coordinators[proposal.coordinator_id]
        except KeyError as exc:
            raise UnknownActorError(
                f"unknown coordinator {proposal.coordinator_id!r}"
            ) from exc
        return provider, coordinator

    # -- evaluation -----------------------------------------------------
    def evaluate(self, proposal: Proposal) -> SizingDecision:
        """Size a single proposal without mutating any ledger state."""
        provider, coordinator = self._lookup(proposal)
        policy = self.policy
        headroom = coordinator.headroom
        fundable = provider.fundable
        reasons: list[str] = []

        feasible = min(proposal.amount, headroom, fundable)
        overflow = proposal.amount - feasible
        if headroom < proposal.amount - policy.epsilon:
            reasons.append(
                f"coordinator headroom {headroom:.2f} < requested "
                f"{proposal.amount:.2f}"
            )
        if fundable < proposal.amount - policy.epsilon:
            reasons.append(
                f"provider fundable {fundable:.2f} < requested "
                f"{proposal.amount:.2f}"
                + (
                    f" (declared deficit {provider.declared_deficit:.2f})"
                    if provider.declared_deficit > 0
                    else ""
                )
            )

        if overflow <= policy.epsilon:
            return SizingDecision(
                contract_id=proposal.contract_id,
                verdict=Verdict.ACCEPT,
                requested_amount=proposal.amount,
                approved_amount=proposal.amount,
                projected_waste=0.0,
                coordinator_headroom=headroom,
                provider_fundable=fundable,
                reasons=reasons,
            )

        # Waste tolerance only forgives capacity overflow: unfundable capital is
        # never settled, because the provider simply does not have it.
        tolerated = policy.waste_tolerance * proposal.amount
        capacity_overflow = max(0.0, proposal.amount - headroom)
        funding_shortfall = max(0.0, proposal.amount - fundable)
        if funding_shortfall <= policy.epsilon and capacity_overflow <= tolerated:
            reasons.append(
                f"projected waste {capacity_overflow:.2f} within tolerance "
                f"{tolerated:.2f}"
            )
            return SizingDecision(
                contract_id=proposal.contract_id,
                verdict=Verdict.ACCEPT,
                requested_amount=proposal.amount,
                approved_amount=proposal.amount,
                projected_waste=capacity_overflow,
                coordinator_headroom=headroom,
                provider_fundable=fundable,
                reasons=reasons,
            )

        floor = max(policy.min_viable_amount, policy.min_viable_fraction * proposal.amount)
        if not policy.allow_clamp:
            reasons.append("clamping disabled by policy")
            verdict = Verdict.REJECT
        elif feasible <= policy.epsilon:
            reasons.append("no feasible size above zero")
            verdict = Verdict.REJECT
        elif feasible < floor - policy.epsilon:
            reasons.append(
                f"feasible size {feasible:.2f} below viability floor {floor:.2f}"
            )
            verdict = Verdict.REJECT
        else:
            reasons.append(f"clamped to {feasible:.2f}")
            verdict = Verdict.CLAMP

        return SizingDecision(
            contract_id=proposal.contract_id,
            verdict=verdict,
            requested_amount=proposal.amount,
            approved_amount=0.0 if verdict is Verdict.REJECT else feasible,
            projected_waste=0.0,
            coordinator_headroom=headroom,
            provider_fundable=fundable,
            reasons=reasons,
        )

    # -- settlement -----------------------------------------------------
    def settle(self, proposal: Proposal) -> SizingDecision:
        """Size a proposal and apply the approved amount to the ledger."""
        decision = self.evaluate(proposal)
        if decision.approved_amount > 0:
            provider, coordinator = self._lookup(proposal)
            settled = decision.approved_amount
            provider.balance -= settled
            absorbed = min(settled, coordinator.headroom)
            coordinator.committed += absorbed
        return decision

    def settle_batch(self, proposals: list[Proposal]) -> SettlementReport:
        """Settle proposals highest-priority-first, sharing scarce capacity.

        Ordering matters: without it, whichever proposal happens to be
        evaluated first consumes the headroom. Ties keep the input order, so a
        batch with uniform priorities settles deterministically.
        """
        ordered = sorted(
            enumerate(proposals), key=lambda pair: (-pair[1].priority, pair[0])
        )
        report = SettlementReport()
        for _, proposal in ordered:
            report.decisions.append(self.settle(proposal))
        return report
