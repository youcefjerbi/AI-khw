"""Data model for multi-turn commitment scheduling.

Everything here is a plain dataclass with no dependency on any host
application, so the package can be dropped into any repo.

Vocabulary
----------
Requirement   A gap that must be closed: "US-federal needs 794 TWh of energy".
SupplyLine    A provider's ability to ship a resource to a receiver, capped
              per turn (transfer capacity) and optionally in total (reserves).
Delivery      One unit of movement: provider -> receiver, resource, amount,
              on a specific turn.
Commitment    A forward-scheduled contract: the ordered deliveries one
              supply line owes one requirement, spanning several turns.
Schedule      The full plan (commitments + per-requirement outcome).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

EPS = 1e-9


@dataclass(frozen=True)
class Requirement:
    """A demand that may be larger than any single turn's capacity."""

    id: str
    receiver: str
    resource: str
    amount: float
    start_turn: int = 0
    deadline_turn: Optional[int] = None  # inclusive; None = no deadline
    priority: int = 0  # higher is served first when capacity is scarce
    per_turn_max: Optional[float] = None  # receiver-side intake limit
    label: str = ""

    def __post_init__(self) -> None:
        if self.amount <= 0:
            raise ValueError(f"requirement {self.id}: amount must be > 0")
        if self.deadline_turn is not None and self.deadline_turn < self.start_turn:
            raise ValueError(f"requirement {self.id}: deadline before start_turn")
        if self.per_turn_max is not None and self.per_turn_max <= 0:
            raise ValueError(f"requirement {self.id}: per_turn_max must be > 0")


@dataclass(frozen=True)
class SupplyLine:
    """A provider -> receiver channel with a hard per-turn transfer capacity."""

    id: str
    provider: str
    receiver: str
    resource: str
    per_turn_capacity: float
    total_available: Optional[float] = None  # cumulative cap over the horizon
    available_from: int = 0
    available_until: Optional[int] = None  # inclusive
    cost_per_unit: float = 0.0  # cheaper lines are used first
    label: str = ""

    def __post_init__(self) -> None:
        if self.per_turn_capacity <= 0:
            raise ValueError(f"supply line {self.id}: per_turn_capacity must be > 0")
        if self.total_available is not None and self.total_available < 0:
            raise ValueError(f"supply line {self.id}: total_available must be >= 0")

    def is_open(self, turn: int) -> bool:
        if turn < self.available_from:
            return False
        return self.available_until is None or turn <= self.available_until


@dataclass(frozen=True)
class Delivery:
    turn: int
    provider: str
    receiver: str
    resource: str
    amount: float

    def to_dict(self) -> Dict:
        return {
            "turn": self.turn,
            "provider": self.provider,
            "receiver": self.receiver,
            "resource": self.resource,
            "amount": round(self.amount, 6),
        }


@dataclass
class Commitment:
    """One supply line's forward schedule for one requirement."""

    requirement_id: str
    supply_line_id: str
    provider: str
    receiver: str
    resource: str
    deliveries: List[Delivery] = field(default_factory=list)

    @property
    def total_amount(self) -> float:
        return sum(d.amount for d in self.deliveries)

    @property
    def first_turn(self) -> int:
        return min(d.turn for d in self.deliveries)

    @property
    def last_turn(self) -> int:
        return max(d.turn for d in self.deliveries)

    @property
    def duration_turns(self) -> int:
        return self.last_turn - self.first_turn + 1

    def amount_on(self, turn: int) -> float:
        return sum(d.amount for d in self.deliveries if d.turn == turn)

    def to_dict(self) -> Dict:
        return {
            "requirement_id": self.requirement_id,
            "supply_line_id": self.supply_line_id,
            "provider": self.provider,
            "receiver": self.receiver,
            "resource": self.resource,
            "total_amount": round(self.total_amount, 6),
            "start_turn": self.first_turn,
            "end_turn": self.last_turn,
            "duration_turns": self.duration_turns,
            "deliveries": [d.to_dict() for d in self.deliveries],
        }


@dataclass
class RequirementOutcome:
    requirement_id: str
    requested: float
    scheduled: float
    completion_turn: Optional[int]  # turn on which the last unit lands
    met_by_deadline: bool

    @property
    def shortfall(self) -> float:
        return max(0.0, self.requested - self.scheduled)

    @property
    def fully_met(self) -> bool:
        return self.shortfall <= EPS

    def to_dict(self) -> Dict:
        return {
            "requirement_id": self.requirement_id,
            "requested": round(self.requested, 6),
            "scheduled": round(self.scheduled, 6),
            "shortfall": round(self.shortfall, 6),
            "completion_turn": self.completion_turn,
            "fully_met": self.fully_met,
            "met_by_deadline": self.met_by_deadline,
        }


@dataclass
class Schedule:
    """The plan produced by :class:`~commitment_scheduler.scheduler.CommitmentScheduler`."""

    horizon: int
    commitments: List[Commitment] = field(default_factory=list)
    outcomes: Dict[str, RequirementOutcome] = field(default_factory=dict)
    notes: List[str] = field(default_factory=list)

    @property
    def feasible(self) -> bool:
        """True when every requirement is fully covered within its deadline."""
        return all(o.fully_met and o.met_by_deadline for o in self.outcomes.values())

    @property
    def deliveries(self) -> List[Delivery]:
        out = [d for c in self.commitments for d in c.deliveries]
        out.sort(key=lambda d: (d.turn, d.provider, d.receiver))
        return out

    def deliveries_on(self, turn: int) -> List[Delivery]:
        return [d for d in self.deliveries if d.turn == turn]

    def commitments_for(self, requirement_id: str) -> List[Commitment]:
        return [c for c in self.commitments if c.requirement_id == requirement_id]

    def turn_totals(self, requirement_id: Optional[str] = None) -> Dict[int, float]:
        """Amount landing per turn, optionally for a single requirement."""
        totals: Dict[int, float] = {}
        for c in self.commitments:
            if requirement_id is not None and c.requirement_id != requirement_id:
                continue
            for d in c.deliveries:
                totals[d.turn] = totals.get(d.turn, 0.0) + d.amount
        return dict(sorted(totals.items()))

    def to_dict(self) -> Dict:
        return {
            "horizon": self.horizon,
            "feasible": self.feasible,
            "commitments": [c.to_dict() for c in self.commitments],
            "outcomes": {rid: o.to_dict() for rid, o in self.outcomes.items()},
            "notes": list(self.notes),
        }

    def summary(self) -> str:
        lines = [f"Schedule over {self.horizon} turns -- "
                 f"{'FEASIBLE' if self.feasible else 'INFEASIBLE'}"]
        for rid, o in self.outcomes.items():
            when = "never" if o.completion_turn is None else f"turn {o.completion_turn}"
            lines.append(
                f"  {rid}: {o.scheduled:g}/{o.requested:g} scheduled, "
                f"closes {when}, shortfall {o.shortfall:g}"
            )
        for c in sorted(self.commitments, key=lambda c: (c.requirement_id, c.first_turn)):
            lines.append(
                f"    {c.provider} -> {c.receiver} {c.resource}: {c.total_amount:g} "
                f"over turns {c.first_turn}-{c.last_turn} "
                f"({c.total_amount / c.duration_turns:g}/turn)"
            )
        lines.extend(f"  note: {n}" for n in self.notes)
        return "\n".join(lines)
