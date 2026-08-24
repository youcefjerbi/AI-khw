"""Dependency-free crisis deduplication and resolution tracking."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Hashable, Iterable, Optional, Sequence

CrisisIdentity = tuple[str, tuple[str, ...], float, int]


def crisis_identity(
    kind: str,
    targets: Sequence[str],
    severity: float,
    started_tick: int,
) -> CrisisIdentity:
    """Return a stable identity for semantically identical crisis records."""
    normalized_targets = tuple(sorted({target.strip() for target in targets}))
    normalized_severity = round(max(0.0, min(1.0, float(severity))), 9)
    return kind.strip().lower(), normalized_targets, normalized_severity, int(started_tick)


@dataclass(frozen=True)
class ResolutionCriteria:
    recovery_threshold: float = 0.8
    consecutive_healthy_ticks: int = 2
    minimum_active_ticks: int = 1

    def __post_init__(self) -> None:
        if not 0.0 <= self.recovery_threshold <= 1.0:
            raise ValueError("recovery_threshold must be between 0 and 1")
        if self.consecutive_healthy_ticks < 1:
            raise ValueError("consecutive_healthy_ticks must be at least 1")
        if self.minimum_active_ticks < 0:
            raise ValueError("minimum_active_ticks cannot be negative")


@dataclass(frozen=True)
class ResolutionDecision:
    should_resolve: bool
    healthy_ticks: int
    reason: Optional[str] = None


class CrisisLifecycle:
    """Tracks active identities and sustained recovery without domain imports."""

    def __init__(self, criteria: Optional[ResolutionCriteria] = None):
        self.criteria = criteria or ResolutionCriteria()
        self._active_by_identity: dict[CrisisIdentity, Hashable] = {}
        self._identity_by_id: dict[Hashable, CrisisIdentity] = {}
        self._healthy_ticks: dict[Hashable, int] = {}

    def find_duplicate(
        self,
        kind: str,
        targets: Sequence[str],
        severity: float,
        started_tick: int,
    ) -> Optional[Hashable]:
        identity = crisis_identity(kind, targets, severity, started_tick)
        return self._active_by_identity.get(identity)

    def register(
        self,
        crisis_id: Hashable,
        kind: str,
        targets: Sequence[str],
        severity: float,
        started_tick: int,
    ) -> None:
        identity = crisis_identity(kind, targets, severity, started_tick)
        if identity in self._active_by_identity:
            raise ValueError("an active crisis already has this identity")
        if crisis_id in self._identity_by_id:
            raise ValueError(f"crisis id {crisis_id!r} is already active")
        self._active_by_identity[identity] = crisis_id
        self._identity_by_id[crisis_id] = identity
        self._healthy_ticks[crisis_id] = 0

    def evaluate(
        self,
        crisis_id: Hashable,
        *,
        started_tick: int,
        current_tick: int,
        recovery_ratios: Iterable[float],
    ) -> ResolutionDecision:
        if crisis_id not in self._identity_by_id:
            raise KeyError(f"crisis id {crisis_id!r} is not active")

        ratios = tuple(float(ratio) for ratio in recovery_ratios)
        active_ticks = max(0, current_tick - started_tick)
        is_healthy = (
            bool(ratios)
            and active_ticks >= self.criteria.minimum_active_ticks
            and all(ratio >= self.criteria.recovery_threshold for ratio in ratios)
        )
        healthy_ticks = self._healthy_ticks[crisis_id] + 1 if is_healthy else 0
        self._healthy_ticks[crisis_id] = healthy_ticks
        should_resolve = healthy_ticks >= self.criteria.consecutive_healthy_ticks
        reason = None
        if should_resolve:
            reason = (
                f"all affected resources stayed at or above "
                f"{self.criteria.recovery_threshold:.0%} of baseline for "
                f"{healthy_ticks} ticks"
            )
        return ResolutionDecision(should_resolve, healthy_ticks, reason)

    def mark_resolved(self, crisis_id: Hashable) -> None:
        identity = self._identity_by_id.pop(crisis_id, None)
        if identity is not None:
            self._active_by_identity.pop(identity, None)
        self._healthy_ticks.pop(crisis_id, None)
