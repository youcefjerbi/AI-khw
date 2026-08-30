"""Idempotent aggregation of agent resource asks.

The problem this solves: agents re-broadcast a standing need every tick while it
remains unmet. A coordinator that sums every ask it hears turns one 46.39-unit
water ask into 92.78 on the next tick and 139.17 on the tick after, so its
"demand" is a compounding echo of its own inbox rather than fundable demand.

`NeedAggregator` keeps one standing ask per (agent, resource) key. A restatement
replaces the standing quantity instead of adding to it; a materially different
quantity is recorded as a revision; an ask that goes unheard for `ttl_ticks`
expires. The aggregate is therefore a function of current state, not of how many
times the coordinator happened to hear about it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Tuple

__all__ = [
    "Ask",
    "StandingAsk",
    "AskOutcome",
    "AggregateSnapshot",
    "NeedAggregator",
]


@dataclass(frozen=True)
class Ask:
    """A single need announcement as heard by the coordinator."""

    agent_id: str
    resource: str
    quantity: float
    tick: int
    ask_id: Optional[str] = None
    urgency: float = 0.5

    @property
    def key(self) -> Tuple[str, str]:
        return (self.agent_id, self.resource)


@dataclass
class StandingAsk:
    """The coordinator's current belief about one agent's need for one resource."""

    agent_id: str
    resource: str
    quantity: float
    urgency: float
    first_tick: int
    last_tick: int
    ask_id: Optional[str] = None
    restatements: int = 0
    revisions: int = 0

    def age(self, tick: int) -> int:
        return tick - self.last_tick

    def to_dict(self) -> Dict[str, object]:
        return {
            "agent_id": self.agent_id,
            "resource": self.resource,
            "quantity": self.quantity,
            "urgency": self.urgency,
            "first_tick": self.first_tick,
            "last_tick": self.last_tick,
            "restatements": self.restatements,
            "revisions": self.revisions,
        }


@dataclass
class AskOutcome:
    """What the aggregator did with one ingested ask.

    `classification` is one of "new", "restated", "revised".
    """

    ask: Ask
    classification: str
    delta: float

    @property
    def is_echo(self) -> bool:
        return self.classification == "restated"


@dataclass
class AggregateSnapshot:
    """Fundable demand at a tick, plus what was suppressed to get there."""

    tick: int
    totals: Dict[str, float] = field(default_factory=dict)
    per_agent: Dict[str, Dict[str, float]] = field(default_factory=dict)
    naive_totals: Dict[str, float] = field(default_factory=dict)
    suppressed: Dict[str, float] = field(default_factory=dict)
    expired: List[StandingAsk] = field(default_factory=list)
    outcomes: List[AskOutcome] = field(default_factory=list)

    def echo_ratio(self, resource: str) -> float:
        """naive_total / total for a resource; 1.0 means no echo inflation."""
        total = self.totals.get(resource, 0.0)
        if total == 0.0:
            return 1.0
        return self.naive_totals.get(resource, 0.0) / total

    def to_dict(self) -> Dict[str, object]:
        return {
            "tick": self.tick,
            "totals": self.totals,
            "per_agent": self.per_agent,
            "naive_totals": self.naive_totals,
            "suppressed": self.suppressed,
            "expired": [e.to_dict() for e in self.expired],
        }


class NeedAggregator:
    """Deduplicating need aggregator.

    Args:
        ttl_ticks: how many ticks a standing ask survives without being
            restated before it expires.
        tolerance: relative difference below which a new quantity counts as a
            restatement of the standing one rather than a revision.
    """

    def __init__(self, *, ttl_ticks: int = 3, tolerance: float = 0.02):
        if ttl_ticks < 0:
            raise ValueError("ttl_ticks must be non-negative")
        if tolerance < 0:
            raise ValueError("tolerance must be non-negative")
        self.ttl_ticks = ttl_ticks
        self.tolerance = tolerance
        self._standing: Dict[Tuple[str, str], StandingAsk] = {}
        self._history: List[AggregateSnapshot] = []
        # every ask heard inside the live window, kept only to report what a
        # sum-everything coordinator would have counted.
        self._heard: List[Ask] = []

    # ------------------------------------------------------------------ #
    # ingestion
    # ------------------------------------------------------------------ #
    def ingest_tick(self, tick: int, asks: Iterable[Ask]) -> AggregateSnapshot:
        """Fold one tick's worth of asks in and return the resulting aggregate."""
        materialized = list(asks)
        outcomes = [self._ingest_one(ask) for ask in materialized]
        self._heard.extend(materialized)
        self._heard = [a for a in self._heard if tick - a.tick <= self.ttl_ticks]
        expired = self._expire(tick)
        snapshot = self._snapshot(tick, outcomes, expired)
        self._history.append(snapshot)
        return snapshot

    def _ingest_one(self, ask: Ask) -> AskOutcome:
        if ask.quantity < 0:
            raise ValueError(f"negative quantity in ask from {ask.agent_id}")
        standing = self._standing.get(ask.key)
        if standing is None:
            self._standing[ask.key] = StandingAsk(
                agent_id=ask.agent_id,
                resource=ask.resource,
                quantity=ask.quantity,
                urgency=ask.urgency,
                first_tick=ask.tick,
                last_tick=ask.tick,
                ask_id=ask.ask_id,
            )
            return AskOutcome(ask, "new", ask.quantity)

        previous = standing.quantity
        if self._is_restatement(standing, ask):
            standing.restatements += 1
            classification = "restated"
        else:
            standing.revisions += 1
            classification = "revised"
        standing.quantity = ask.quantity
        standing.urgency = ask.urgency
        standing.last_tick = ask.tick
        if ask.ask_id is not None:
            standing.ask_id = ask.ask_id
        return AskOutcome(ask, classification, ask.quantity - previous)

    def _is_restatement(self, standing: StandingAsk, ask: Ask) -> bool:
        if ask.ask_id is not None and standing.ask_id is not None:
            return ask.ask_id == standing.ask_id
        scale = max(abs(standing.quantity), abs(ask.quantity))
        if scale == 0.0:
            return True
        return abs(standing.quantity - ask.quantity) / scale <= self.tolerance

    def _expire(self, tick: int) -> List[StandingAsk]:
        expired = [s for s in self._standing.values() if s.age(tick) > self.ttl_ticks]
        for standing in expired:
            del self._standing[(standing.agent_id, standing.resource)]
        return expired

    # ------------------------------------------------------------------ #
    # reporting
    # ------------------------------------------------------------------ #
    def _snapshot(
        self, tick: int, outcomes: List[AskOutcome], expired: List[StandingAsk]
    ) -> AggregateSnapshot:
        totals: Dict[str, float] = {}
        per_agent: Dict[str, Dict[str, float]] = {}
        for standing in self._standing.values():
            totals[standing.resource] = totals.get(standing.resource, 0.0) + standing.quantity
            per_agent.setdefault(standing.resource, {})[standing.agent_id] = standing.quantity

        # A coordinator that treats every broadcast in its live window as a
        # separate ask sees this instead:
        naive_totals: Dict[str, float] = {}
        for ask in self._heard:
            naive_totals[ask.resource] = naive_totals.get(ask.resource, 0.0) + ask.quantity
        suppressed = {
            resource: naive - totals.get(resource, 0.0)
            for resource, naive in naive_totals.items()
            if naive - totals.get(resource, 0.0) > 0.0
        }

        return AggregateSnapshot(
            tick=tick,
            totals=totals,
            per_agent=per_agent,
            naive_totals=naive_totals,
            suppressed=suppressed,
            expired=expired,
            outcomes=outcomes,
        )

    @property
    def standing_asks(self) -> List[StandingAsk]:
        return list(self._standing.values())

    @property
    def history(self) -> List[AggregateSnapshot]:
        return list(self._history)

    def series(self, resource: str) -> List[float]:
        """Deduplicated aggregate for `resource` across every ingested tick."""
        return [s.totals.get(resource, 0.0) for s in self._history]

    def naive_series(self, resource: str) -> List[float]:
        """What a sum-everything coordinator would have reported instead."""
        return [s.naive_totals.get(resource, 0.0) for s in self._history]
