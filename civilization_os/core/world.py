"""World state: the shared registry of agents and crises. This module holds
no decision-making logic of its own -- it is pure state + read-only queries.
All mutation happens because some agent decided to act; World just remembers
what the state of the world currently is so agents can perceive it and the
dashboard can render it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from civilization_os.agents.base import BaseAgent


@dataclass
class ResourceStock:
    """A single resource (energy, water, food, capital, ...) held by an agent."""

    stock: float = 0.0       # current amount held
    capacity: float = 0.0    # max this agent can produce/export per tick
    baseline: float = 0.0    # "healthy" target level used to measure need/surplus
    unit: str = ""

    def deficit_ratio(self) -> float:
        """0 when at/above baseline, approaching 1 as stock -> 0."""
        if self.baseline <= 0:
            return 0.0
        return max(0.0, min(1.0, (self.baseline - self.stock) / self.baseline))

    def surplus_ratio(self) -> float:
        if self.baseline <= 0:
            return 0.0
        return max(0.0, (self.stock - self.baseline) / self.baseline)

    def to_dict(self) -> dict:
        return {
            "stock": round(self.stock, 2),
            "capacity": round(self.capacity, 2),
            "baseline": round(self.baseline, 2),
            "unit": self.unit,
            "deficit_ratio": round(self.deficit_ratio(), 3),
        }


@dataclass
class Crisis:
    id: int
    kind: str
    description: str
    targets: List[str]
    severity: float  # 0..1
    started_tick: int
    resolved_tick: Optional[int] = None
    resolution_reason: Optional[str] = None
    duplicate_count: int = 1
    resource_effects: Dict[str, Dict[str, float]] = field(default_factory=dict)

    @property
    def active(self) -> bool:
        return self.resolved_tick is None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "description": self.description,
            "targets": self.targets,
            "severity": self.severity,
            "started_tick": self.started_tick,
            "resolved_tick": self.resolved_tick,
            "resolution_reason": self.resolution_reason,
            "duplicate_count": self.duplicate_count,
            "active": self.active,
        }


class World:
    """Central (but passive) registry of every agent and crisis in the sim."""

    def __init__(self):
        self.tick: int = 0
        self.agents: Dict[str, "BaseAgent"] = {}
        self.crises: Dict[int, Crisis] = {}
        self._crisis_id_counter = 1
        self.mission: Optional[str] = None
        self.mission_started_tick: Optional[int] = None

    def register(self, agent: "BaseAgent") -> None:
        self.agents[agent.id] = agent

    def children_of(self, agent_id: str) -> List["BaseAgent"]:
        return [a for a in self.agents.values() if a.parent_id == agent_id]

    def parent_of(self, agent_id: str) -> Optional["BaseAgent"]:
        agent = self.agents.get(agent_id)
        if agent and agent.parent_id:
            return self.agents.get(agent.parent_id)
        return None

    def by_kind(self, kind: str) -> List["BaseAgent"]:
        return [a for a in self.agents.values() if a.kind == kind]

    def next_crisis_id(self) -> int:
        cid = self._crisis_id_counter
        self._crisis_id_counter += 1
        return cid

    def active_crises(self) -> List[Crisis]:
        return [c for c in self.crises.values() if c.active]

    def snapshot(self) -> dict:
        return {
            "tick": self.tick,
            "mission": self.mission,
            "agents": {aid: a.to_dict() for aid, a in self.agents.items()},
            "crises": [c.to_dict() for c in self.crises.values()],
        }
