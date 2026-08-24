"""Data model for crises tracked by the ledger.

Deliberately plain dataclasses with no imports outside the stdlib so this
package can be dropped into any codebase. `Crisis` is structurally
compatible with the simulation's own crisis record (`id`, `kind`,
`description`, `targets`, `severity`, `started_tick`, `resolved_tick`) and
adds the fields de-duplication needs: `merged_ids`, `occurrences` and a
`Resolution`.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, Sequence


class Resolution(str, Enum):
    """Why a crisis left the active set."""

    DUPLICATE = "duplicate"          # merged into an existing crisis
    MITIGATED = "mitigated"          # severity decayed below the floor
    RESOLVED = "resolved"            # explicitly resolved by an agent
    EXPIRED = "expired"              # outlived max_duration_ticks


@dataclass
class Crisis:
    id: str
    kind: str
    targets: List[str]
    severity: float
    started_tick: int
    description: str = ""
    resolved_tick: Optional[int] = None
    resolution: Optional[Resolution] = None
    resolution_note: str = ""
    canonical_id: Optional[str] = None
    merged_ids: List[str] = field(default_factory=list)
    occurrences: int = 1
    last_seen_tick: Optional[int] = None
    metadata: Dict[str, object] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.severity = _clamp(self.severity)
        self.targets = _normalize_targets(self.targets)
        if self.last_seen_tick is None:
            self.last_seen_tick = self.started_tick

    @property
    def active(self) -> bool:
        return self.resolved_tick is None

    def age(self, tick: int) -> int:
        return max(0, tick - self.started_tick)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "kind": self.kind,
            "targets": list(self.targets),
            "severity": round(self.severity, 4),
            "description": self.description,
            "started_tick": self.started_tick,
            "last_seen_tick": self.last_seen_tick,
            "resolved_tick": self.resolved_tick,
            "resolution": self.resolution.value if self.resolution else None,
            "resolution_note": self.resolution_note,
            "canonical_id": self.canonical_id,
            "merged_ids": list(self.merged_ids),
            "occurrences": self.occurrences,
            "active": self.active,
        }


def _clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, float(value)))


def _normalize_targets(targets: Sequence[str]) -> List[str]:
    """Order-insensitive, duplicate-free target list, so two reports of the
    same crisis against the same targets compare equal regardless of the
    order the reporting agents listed them in.
    """
    return sorted({str(t) for t in targets})


def target_similarity(a: Sequence[str], b: Sequence[str]) -> float:
    """Jaccard overlap of two target sets (1.0 == identical, 0.0 == disjoint).

    Two empty target sets count as identical: a global crisis reported twice
    with no explicit targets is still the same crisis.
    """
    set_a, set_b = set(a), set(b)
    if not set_a and not set_b:
        return 1.0
    union = set_a | set_b
    if not union:
        return 1.0
    return len(set_a & set_b) / len(union)
