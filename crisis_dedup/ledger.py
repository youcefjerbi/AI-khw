"""CrisisLedger: de-duplicates incoming crisis reports and closes crises out.

Problem this solves: when several agents (or a retrying crisis generator)
report the *same* event, the crisis set fills with identical records. Every
duplicate then contributes again to severity-based and duration-based
penalties, so the score saturates and carries no information -- and nothing
ever removes a crisis from the active set.

The ledger is the single entry point for both halves of that:

  * `report(...)` -- collapses a new report onto an existing crisis when it
    has the same kind and a sufficiently overlapping target set within a
    time window, escalating/refreshing the canonical record instead of
    creating a second one.
  * `advance(tick)` / `resolve(...)` -- decays severity over time and closes
    crises that are mitigated, explicitly resolved or expired, so the active
    set drains.

`pressure(...)` then reports severity and duration penalties computed over
canonical crises only, which is the number a scoring function should use.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence

from crisis_dedup.models import Crisis, Resolution, _clamp, _normalize_targets, target_similarity


@dataclass(frozen=True)
class DedupPolicy:
    """Knobs controlling when two reports are "the same crisis"."""

    window_ticks: int = 50
    """A report only merges into a crisis last seen within this many ticks."""

    target_similarity_threshold: float = 0.6
    """Minimum Jaccard overlap of target sets required to merge (1.0 = exact)."""

    escalation_step: float = 0.0
    """Extra severity added to the canonical crisis per duplicate report."""

    decay_per_tick: float = 0.02
    """Fraction of severity shed each tick a crisis stays open."""

    severity_floor: float = 0.05
    """Crises decaying to/below this severity are auto-resolved as mitigated."""

    max_duration_ticks: Optional[int] = None
    """Optional hard cap: crises older than this are resolved as expired."""

    def __post_init__(self) -> None:
        if self.window_ticks < 0:
            raise ValueError("window_ticks must be >= 0")
        if not 0.0 < self.target_similarity_threshold <= 1.0:
            raise ValueError("target_similarity_threshold must be in (0, 1]")
        if not 0.0 <= self.decay_per_tick < 1.0:
            raise ValueError("decay_per_tick must be in [0, 1)")
        if self.max_duration_ticks is not None and self.max_duration_ticks <= 0:
            raise ValueError("max_duration_ticks must be positive when set")


@dataclass
class MergeOutcome:
    """Result of `CrisisLedger.report`."""

    crisis: Crisis
    """The canonical crisis the report landed on (new or pre-existing)."""

    created: bool
    """True if a new crisis was opened, False if the report was a duplicate."""

    duplicate_of: Optional[str] = None
    """Canonical id when `created` is False."""

    severity_before: float = 0.0
    severity_after: float = 0.0

    @property
    def is_duplicate(self) -> bool:
        return not self.created


@dataclass
class CrisisLedger:
    policy: DedupPolicy = field(default_factory=DedupPolicy)
    tick: int = 0

    def __post_init__(self) -> None:
        self._crises: Dict[str, Crisis] = {}
        self._id_counter: int = 0
        self._duplicates_suppressed: int = 0

    # ------------------------------------------------------------------ reads
    def get(self, crisis_id: str) -> Optional[Crisis]:
        return self._crises.get(crisis_id)

    def all_crises(self) -> List[Crisis]:
        return list(self._crises.values())

    def active(self) -> List[Crisis]:
        """Canonical, still-open crises -- what a score should look at."""
        return [c for c in self._crises.values() if c.active and c.canonical_id is None]

    def resolved(self) -> List[Crisis]:
        return [c for c in self._crises.values() if not c.active]

    def duplicates_of(self, crisis_id: str) -> List[Crisis]:
        return [c for c in self._crises.values() if c.canonical_id == crisis_id]

    # ----------------------------------------------------------------- writes
    def report(
        self,
        kind: str,
        targets: Sequence[str],
        severity: float,
        *,
        description: str = "",
        crisis_id: Optional[str] = None,
        tick: Optional[int] = None,
        metadata: Optional[dict] = None,
    ) -> MergeOutcome:
        """Record a crisis report, merging it into an existing crisis when it
        is a duplicate. Always returns the canonical crisis.
        """
        at_tick = self.tick if tick is None else int(tick)
        targets = _normalize_targets(targets)
        severity = _clamp(severity)

        existing = self._find_canonical(kind, targets, at_tick)
        if existing is not None:
            return self._merge(existing, targets, severity, at_tick, crisis_id, metadata)

        crisis = Crisis(
            id=crisis_id or self._next_id(),
            kind=kind,
            targets=targets,
            severity=severity,
            started_tick=at_tick,
            last_seen_tick=at_tick,
            description=description,
            metadata=dict(metadata or {}),
        )
        if crisis.id in self._crises:
            raise ValueError(f"crisis id {crisis.id!r} already exists")
        self._crises[crisis.id] = crisis
        return MergeOutcome(
            crisis=crisis,
            created=True,
            severity_before=0.0,
            severity_after=crisis.severity,
        )

    def report_many(self, reports: Iterable[dict]) -> List[MergeOutcome]:
        """Convenience for replaying a batch (e.g. one tick's worth) of reports."""
        return [self.report(**report) for report in reports]

    def resolve(
        self,
        crisis_id: str,
        *,
        resolution: Resolution = Resolution.RESOLVED,
        note: str = "",
        tick: Optional[int] = None,
    ) -> Optional[Crisis]:
        """Close a crisis (and any duplicates merged into it)."""
        crisis = self._crises.get(crisis_id)
        if crisis is None:
            return None
        canonical = self._canonical_of(crisis)
        at_tick = self.tick if tick is None else int(tick)
        if canonical.active:
            self._close(canonical, resolution, note, at_tick)
        for dup in self.duplicates_of(canonical.id):
            if dup.active:
                self._close(dup, Resolution.DUPLICATE, f"merged into {canonical.id}", at_tick)
        return canonical

    def advance(self, ticks: int = 1) -> List[Crisis]:
        """Move time forward, decaying open crises and closing the ones that
        are mitigated or expired. Returns the crises closed by this call.
        """
        if ticks < 0:
            raise ValueError("ticks must be >= 0")
        closed: List[Crisis] = []
        for _ in range(ticks):
            self.tick += 1
            for crisis in self.active():
                if self.policy.decay_per_tick:
                    crisis.severity = _clamp(crisis.severity * (1.0 - self.policy.decay_per_tick))
                if crisis.severity <= self.policy.severity_floor:
                    self._close(
                        crisis, Resolution.MITIGATED,
                        f"severity decayed to {crisis.severity:.3f}", self.tick,
                    )
                    closed.append(crisis)
                elif (
                    self.policy.max_duration_ticks is not None
                    and crisis.age(self.tick) >= self.policy.max_duration_ticks
                ):
                    self._close(
                        crisis, Resolution.EXPIRED,
                        f"open for {crisis.age(self.tick)} ticks", self.tick,
                    )
                    closed.append(crisis)
        return closed

    # ---------------------------------------------------------------- metrics
    def pressure(self, *, severity_scale: float = 25.0, duration_scale: float = 1.5) -> dict:
        """Severity/duration pressure computed over canonical crises only.

        Same shape as the penalties a welfare score charges, but duplicates
        can no longer inflate them -- five identical reports contribute once.
        """
        active = self.active()
        return {
            "tick": self.tick,
            "active_crises": len(active),
            "economic_damage": round(min(100.0, sum(c.severity for c in active) * severity_scale), 2),
            "duration_penalty": round(
                min(100.0, sum(c.age(self.tick) for c in active) * duration_scale), 2
            ),
            "duplicates_suppressed": self._duplicates_suppressed,
        }

    def stats(self) -> dict:
        resolved = self.resolved()
        by_resolution: Dict[str, int] = {}
        for crisis in resolved:
            key = crisis.resolution.value if crisis.resolution else "unknown"
            by_resolution[key] = by_resolution.get(key, 0) + 1
        return {
            "tick": self.tick,
            "total_reports": len(self._crises) + self._duplicates_suppressed,
            "distinct_crises": len([c for c in self._crises.values() if c.canonical_id is None]),
            "active_crises": len(self.active()),
            "resolved_crises": len(resolved),
            "duplicates_suppressed": self._duplicates_suppressed,
            "by_resolution": by_resolution,
        }

    def to_dict(self) -> dict:
        return {
            "tick": self.tick,
            "crises": [c.to_dict() for c in self._crises.values()],
            "stats": self.stats(),
        }

    # ------------------------------------------------------------- internals
    def _next_id(self) -> str:
        self._id_counter += 1
        return f"crisis-{self._id_counter}"

    def _canonical_of(self, crisis: Crisis) -> Crisis:
        seen = set()
        while crisis.canonical_id is not None and crisis.canonical_id not in seen:
            seen.add(crisis.id)
            parent = self._crises.get(crisis.canonical_id)
            if parent is None:
                break
            crisis = parent
        return crisis

    def _find_canonical(self, kind: str, targets: Sequence[str], tick: int) -> Optional[Crisis]:
        """Best (highest target overlap, then most recent) open crisis of the
        same kind that this report should collapse into.
        """
        best: Optional[Crisis] = None
        best_key = (0.0, -1)
        for crisis in self.active():
            if crisis.kind != kind:
                continue
            if tick - (crisis.last_seen_tick or crisis.started_tick) > self.policy.window_ticks:
                continue
            similarity = target_similarity(crisis.targets, targets)
            if similarity < self.policy.target_similarity_threshold:
                continue
            key = (similarity, crisis.last_seen_tick or crisis.started_tick)
            if key > best_key:
                best, best_key = crisis, key
        return best

    def _merge(
        self,
        canonical: Crisis,
        targets: Sequence[str],
        severity: float,
        tick: int,
        duplicate_id: Optional[str],
        metadata: Optional[dict],
    ) -> MergeOutcome:
        before = canonical.severity
        canonical.severity = _clamp(
            max(canonical.severity, severity) + self.policy.escalation_step
        )
        canonical.targets = _normalize_targets(list(canonical.targets) + list(targets))
        canonical.last_seen_tick = tick
        canonical.occurrences += 1
        self._duplicates_suppressed += 1

        if duplicate_id is not None and duplicate_id not in self._crises:
            # Keep an audit trail when the caller has its own crisis id.
            duplicate = Crisis(
                id=duplicate_id,
                kind=canonical.kind,
                targets=list(targets),
                severity=severity,
                started_tick=tick,
                last_seen_tick=tick,
                description=canonical.description,
                canonical_id=canonical.id,
                metadata=dict(metadata or {}),
            )
            self._close(duplicate, Resolution.DUPLICATE, f"merged into {canonical.id}", tick)
            self._crises[duplicate.id] = duplicate
        if duplicate_id is not None:
            if duplicate_id not in canonical.merged_ids:
                canonical.merged_ids.append(duplicate_id)
        if metadata:
            canonical.metadata.update(metadata)

        return MergeOutcome(
            crisis=canonical,
            created=False,
            duplicate_of=canonical.id,
            severity_before=before,
            severity_after=canonical.severity,
        )

    @staticmethod
    def _close(crisis: Crisis, resolution: Resolution, note: str, tick: int) -> None:
        crisis.resolved_tick = tick
        crisis.resolution = resolution
        crisis.resolution_note = note
