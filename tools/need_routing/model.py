"""Domain models for need-matched contract routing.

Urgency is deterministic and uses the following formula, where ``horizon`` is
the router's configurable exhaustion horizon (10 by default):

``criticality * deficit * (1 + max(0, horizon - ticks_to_exhaustion) / horizon)``

An unknown exhaustion horizon (``ticks_to_exhaustion=None``) uses a multiplier
of 1.0.  Equal urgency is ordered by oldest announcement tick and then agent
id, so routing decisions are stable across runs.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, List, Optional, Tuple


@dataclass
class NeedDeclaration:
    """An agent's announced deficit for one resource."""

    agent_id: str
    resource: str
    deficit: float
    tick: int = 0
    criticality: float = 1.0
    ticks_to_exhaustion: Optional[float] = None

    def __post_init__(self) -> None:
        if not self.agent_id:
            raise ValueError("agent_id must not be empty")
        if not self.resource:
            raise ValueError("resource must not be empty")
        if self.deficit < 0:
            raise ValueError("deficit must be non-negative")
        if self.tick < 0:
            raise ValueError("tick must be non-negative")
        if self.criticality <= 0:
            raise ValueError("criticality must be positive")
        if self.ticks_to_exhaustion is not None and self.ticks_to_exhaustion < 0:
            raise ValueError("ticks_to_exhaustion must be non-negative")

    def urgency(self, horizon: float = 10.0) -> float:
        """Return the deterministic urgency score for this declaration."""
        if horizon <= 0:
            raise ValueError("horizon must be positive")
        multiplier = 1.0
        if self.ticks_to_exhaustion is not None:
            multiplier += max(0.0, horizon - self.ticks_to_exhaustion) / horizon
        return self.criticality * self.deficit * multiplier

    def to_dict(self) -> Dict[str, Any]:
        return {
            "agent_id": self.agent_id,
            "resource": self.resource,
            "deficit": self.deficit,
            "tick": self.tick,
            "criticality": self.criticality,
            "ticks_to_exhaustion": self.ticks_to_exhaustion,
        }


@dataclass
class ContractProposal:
    """A provider's proposal to deliver a resource to a receiver."""

    provider: str
    receiver: str
    resource: str
    quantity: float
    tick: int = 0

    def __post_init__(self) -> None:
        if not self.provider:
            raise ValueError("provider must not be empty")
        if not self.receiver:
            raise ValueError("receiver must not be empty")
        if not self.resource:
            raise ValueError("resource must not be empty")
        if self.quantity < 0:
            raise ValueError("quantity must be non-negative")
        if self.tick < 0:
            raise ValueError("tick must be non-negative")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "provider": self.provider,
            "receiver": self.receiver,
            "resource": self.resource,
            "quantity": self.quantity,
            "tick": self.tick,
        }


class Decision(str, Enum):
    """The action a coordinator should take for a proposal."""

    ACCEPT = "accept"
    REROUTE = "reroute"
    REJECT = "reject"


@dataclass
class RoutingDecision:
    """A proposal verdict and the evidence used to reach it."""

    decision: Decision
    proposal: ContractProposal
    suggested_receiver: Optional[str]
    suggested_quantity: float
    matched_need: Optional[NeedDeclaration]
    reason: str
    urgency_ranking: List[Tuple[str, float]]
    repeat_count: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "decision": self.decision.value,
            "proposal": self.proposal.to_dict(),
            "suggested_receiver": self.suggested_receiver,
            "suggested_quantity": self.suggested_quantity,
            "matched_need": self.matched_need.to_dict() if self.matched_need else None,
            "reason": self.reason,
            "urgency_ranking": [
                [agent_id, urgency] for agent_id, urgency in self.urgency_ranking
            ],
            "repeat_count": self.repeat_count,
        }
