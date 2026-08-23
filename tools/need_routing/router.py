"""Deterministic need-matched routing of resource contract proposals."""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from .model import ContractProposal, Decision, NeedDeclaration, RoutingDecision


class NeedRouter:
    """Match proposals to fresh, announced deficits.

    The router keeps only the latest announcement for each
    ``(agent_id, resource)`` pair.  A need is fresh while its age is no more
    than ``need_ttl_ticks``.  Routing does not settle inventory; use
    :meth:`fulfil` or :meth:`record_delivery` when a delivery is completed.
    """

    def __init__(
        self,
        *,
        need_ttl_ticks: int = 5,
        min_deficit: float = 0.0,
        urgency_horizon: float = 10.0,
        repeat_threshold: int = 3,
    ) -> None:
        if need_ttl_ticks < 0:
            raise ValueError("need_ttl_ticks must be non-negative")
        if min_deficit < 0:
            raise ValueError("min_deficit must be non-negative")
        if urgency_horizon <= 0:
            raise ValueError("urgency_horizon must be positive")
        if repeat_threshold < 0:
            raise ValueError("repeat_threshold must be non-negative")
        self.need_ttl_ticks = need_ttl_ticks
        self.min_deficit = min_deficit
        self.urgency_horizon = urgency_horizon
        self.repeat_threshold = repeat_threshold
        self._needs: Dict[Tuple[str, str], NeedDeclaration] = {}
        self._remaining: Dict[Tuple[str, str], float] = {}
        self._repeat_counts: Dict[Tuple[str, str, str], int] = {}

    def announce(self, need: NeedDeclaration) -> None:
        """Record the latest announcement for an agent and resource."""
        key = (need.agent_id, need.resource)
        current = self._needs.get(key)
        if current is not None and need.tick < current.tick:
            return
        self._needs[key] = need
        self._remaining[key] = need.deficit

    def announce_many(self, needs: Iterable[NeedDeclaration]) -> None:
        """Record several announcements, retaining the newest per key."""
        for need in needs:
            self.announce(need)

    def _effective_tick(self, resource: str, tick: Optional[int]) -> int:
        if tick is not None:
            return tick
        ticks = [need.tick for need in self._needs.values() if need.resource == resource]
        return max(ticks, default=0)

    def _fresh_needs(
        self,
        resource: str,
        tick: Optional[int],
        remaining: Optional[Dict[Tuple[str, str], float]] = None,
    ) -> List[Tuple[NeedDeclaration, float, float]]:
        current_tick = self._effective_tick(resource, tick)
        balances = self._remaining if remaining is None else remaining
        matches = []
        for key, need in self._needs.items():
            if need.resource != resource:
                continue
            age = current_tick - need.tick
            if age > self.need_ttl_ticks:
                continue
            deficit = balances.get(key, 0.0)
            if deficit <= self.min_deficit:
                continue
            score = NeedDeclaration(
                agent_id=need.agent_id,
                resource=need.resource,
                deficit=deficit,
                tick=need.tick,
                criticality=need.criticality,
                ticks_to_exhaustion=need.ticks_to_exhaustion,
            ).urgency(self.urgency_horizon)
            matches.append((need, deficit, score))
        matches.sort(key=lambda item: (-item[2], item[0].tick, item[0].agent_id))
        return matches

    @staticmethod
    def _ranking(matches: List[Tuple[NeedDeclaration, float, float]]) -> List[Tuple[str, float]]:
        return [(need.agent_id, urgency) for need, _, urgency in matches]

    def _route_with_remaining(
        self,
        proposal: ContractProposal,
        tick: Optional[int],
        remaining: Dict[Tuple[str, str], float],
    ) -> RoutingDecision:
        matches = self._fresh_needs(proposal.resource, tick, remaining)
        ranking = self._ranking(matches)
        receiver_key = (proposal.receiver, proposal.resource)
        receiver_match = next(
            (match for match in matches if match[0].agent_id == proposal.receiver),
            None,
        )
        if receiver_match is not None:
            need, deficit, _ = receiver_match
            decision = Decision.ACCEPT
            suggested_receiver = proposal.receiver
            matched_need = need
            suggested_quantity = min(proposal.quantity, deficit)
            reason = f"{proposal.receiver} has a fresh announced {proposal.resource} deficit"
            if suggested_quantity < proposal.quantity:
                reason += f"; quantity clipped to remaining deficit {deficit:g}"
        else:
            reroute_match = next(
                (match for match in matches if match[0].agent_id != proposal.provider),
                None,
            )
            if reroute_match is None:
                decision = Decision.REJECT
                suggested_receiver = None
                matched_need = None
                suggested_quantity = 0.0
                reason = (
                    f"proposal is unmatched: nobody has a fresh announced "
                    f"{proposal.resource} deficit"
                )
            else:
                need, deficit, _ = reroute_match
                decision = Decision.REROUTE
                suggested_receiver = need.agent_id
                matched_need = need
                suggested_quantity = min(proposal.quantity, deficit)
                reason = (
                    f"{proposal.receiver} has no fresh announced {proposal.resource} "
                    f"deficit; rerouted to highest-urgency receiver {need.agent_id}"
                )
                if suggested_quantity < proposal.quantity:
                    reason += f"; quantity clipped to remaining deficit {deficit:g}"

        key = (proposal.provider, proposal.receiver, proposal.resource)
        if decision != Decision.ACCEPT:
            self._repeat_counts[key] = self._repeat_counts.get(key, 0) + 1
        repeat_count = self._repeat_counts.get(key, 0)
        if decision != Decision.ACCEPT and repeat_count > self.repeat_threshold:
            reason += (
                f"; repeated non-accepted routing detected "
                f"({repeat_count} times)"
            )
        return RoutingDecision(
            decision=decision,
            proposal=proposal,
            suggested_receiver=suggested_receiver,
            suggested_quantity=suggested_quantity,
            matched_need=matched_need,
            reason=reason,
            urgency_ranking=ranking,
            repeat_count=repeat_count,
        )

    def route(
        self, proposal: ContractProposal, tick: Optional[int] = None
    ) -> RoutingDecision:
        """Return a verdict without changing remaining announced deficits."""
        route_tick = proposal.tick if tick is None else tick
        return self._route_with_remaining(proposal, route_tick, self._remaining)

    def route_batch(
        self,
        proposals: Iterable[ContractProposal],
        tick: Optional[int] = None,
    ) -> List[RoutingDecision]:
        """Route proposals against a batch-local remaining-deficit snapshot."""
        remaining = dict(self._remaining)
        decisions = []
        for proposal in proposals:
            route_tick = proposal.tick if tick is None else tick
            decision = self._route_with_remaining(proposal, route_tick, remaining)
            decisions.append(decision)
            if decision.suggested_receiver is not None:
                key = (decision.suggested_receiver, proposal.resource)
                remaining[key] = max(
                    0.0, remaining.get(key, 0.0) - decision.suggested_quantity
                )
        return decisions

    def fulfil(self, receiver: str, resource: str, quantity: float) -> float:
        """Record delivery and return the receiver's remaining deficit."""
        if quantity < 0:
            raise ValueError("quantity must be non-negative")
        key = (receiver, resource)
        if key not in self._needs:
            raise KeyError(key)
        self._remaining[key] = max(0.0, self._remaining[key] - quantity)
        return self._remaining[key]

    def record_delivery(self, receiver: str, resource: str, quantity: float) -> float:
        """Alias for :meth:`fulfil`."""
        return self.fulfil(receiver, resource, quantity)

    def remaining_deficits(
        self, resource: Optional[str] = None, tick: Optional[int] = None
    ) -> Dict[str, float]:
        """Return fresh remaining deficits, optionally filtered by resource."""
        result = {}
        resources = {resource} if resource is not None else None
        for key, need in self._needs.items():
            if resources is not None and need.resource not in resources:
                continue
            age = self._effective_tick(need.resource, tick) - need.tick
            if age > self.need_ttl_ticks:
                continue
            if self._remaining.get(key, 0.0) <= self.min_deficit:
                continue
            result[need.agent_id] = self._remaining[key]
        return result

    def remaining_deficit(
        self, agent_id: str, resource: str, tick: Optional[int] = None
    ) -> float:
        """Return one fresh remaining deficit, or zero when it is unavailable."""
        return self.remaining_deficits(resource, tick).get(agent_id, 0.0)

    def ranking(
        self, resource: str, tick: Optional[int] = None
    ) -> List[Tuple[str, float]]:
        """Return fresh receivers ordered by descending urgency."""
        return self._ranking(self._fresh_needs(resource, tick))
