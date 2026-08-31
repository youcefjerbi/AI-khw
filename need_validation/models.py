"""Data model for need announcements and validation results."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class Flag(str, Enum):
    """Reasons a need announcement was adjusted or rejected."""

    MALFORMED = "malformed"
    NON_POSITIVE_QUANTITY = "non_positive_quantity"
    URGENCY_OUT_OF_RANGE = "urgency_out_of_range"
    NO_EVIDENCE = "no_evidence"
    QUANTITY_INFLATED = "quantity_inflated"
    URGENCY_INFLATED = "urgency_inflated"
    OSCILLATING = "oscillating"
    DUPLICATE = "duplicate"


class Verdict(str, Enum):
    ACCEPT = "accept"
    ADJUST = "adjust"
    REJECT = "reject"


@dataclass
class NeedAnnouncement:
    """A single "I need X of resource R" broadcast.

    `stock`, `consumption_rate` and `inbound` are the evidence: without them a
    claim cannot be sized or trusted, only rate-limited.
    """

    agent_id: str
    resource: str
    quantity: float
    urgency: float = 0.5
    tick: int = 0
    stock: Optional[float] = None
    consumption_rate: Optional[float] = None
    inbound: float = 0.0
    note: str = ""

    @property
    def has_evidence(self) -> bool:
        return self.stock is not None and self.consumption_rate is not None

    @property
    def coverage_ticks(self) -> Optional[float]:
        """How many ticks current stock lasts at the declared burn rate."""
        if not self.has_evidence:
            return None
        rate = float(self.consumption_rate or 0.0)
        if rate <= 0.0:
            return math.inf
        return (float(self.stock or 0.0) + self.inbound) / rate

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "NeedAnnouncement":
        def num(key: str, default: Optional[float]) -> Optional[float]:
            raw = data.get(key, default)
            if raw is None:
                return None
            try:
                return float(raw)
            except (TypeError, ValueError):
                return math.nan

        return cls(
            agent_id=str(data.get("agent_id", data.get("sender", ""))),
            resource=str(data.get("resource", "")),
            quantity=num("quantity", math.nan) or 0.0,
            urgency=num("urgency", 0.5) or 0.0,
            tick=int(data.get("tick", 0) or 0),
            stock=num("stock", None),
            consumption_rate=num("consumption_rate", None),
            inbound=num("inbound", 0.0) or 0.0,
            note=str(data.get("note", "")),
        )


@dataclass
class ValidationResult:
    """Outcome of validating one announcement."""

    verdict: Verdict
    announcement: NeedAnnouncement
    quantity: float = 0.0
    urgency: float = 0.0
    justified_quantity: Optional[float] = None
    inflation_ratio: Optional[float] = None
    flags: List[Flag] = field(default_factory=list)
    reasons: List[str] = field(default_factory=list)

    @property
    def accepted(self) -> bool:
        return self.verdict is not Verdict.REJECT

    def to_dict(self) -> Dict[str, Any]:
        return {
            "verdict": self.verdict.value,
            "agent_id": self.announcement.agent_id,
            "resource": self.announcement.resource,
            "tick": self.announcement.tick,
            "requested_quantity": self.announcement.quantity,
            "quantity": self.quantity,
            "requested_urgency": self.announcement.urgency,
            "urgency": self.urgency,
            "justified_quantity": self.justified_quantity,
            "inflation_ratio": self.inflation_ratio,
            "flags": [f.value for f in self.flags],
            "reasons": list(self.reasons),
        }
