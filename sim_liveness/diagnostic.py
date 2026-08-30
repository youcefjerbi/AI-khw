"""Combined diagnostic over a simulation run: liveness + crisis de-duplication."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable, List, Mapping, Optional, Sequence

from .dedup import (
    DEFAULT_IDENTITY_KEYS,
    DEFAULT_SATURATION_FIELDS,
    DedupReport,
    deduplicate_crises,
)
from .liveness import DEFAULT_IGNORED_PATHS, LivenessReport, analyze_liveness


def _collect_crises(
    tick_states: Sequence[Mapping[str, Any]], id_key: str = "id"
) -> List[Mapping[str, Any]]:
    """Gather crises listed on each tick snapshot, keeping one record per id.

    An active crisis is re-listed on every tick it is alive for; those repeats
    are not duplicate injections, so they are collapsed on ``id`` before the
    identity-based de-duplication runs. Records without an id are kept as-is.
    """
    collected: List[Mapping[str, Any]] = []
    seen_ids = set()
    for state in tick_states:
        for crisis in state.get("crises") or []:
            crisis_id = crisis.get(id_key)
            if crisis_id is None:
                collected.append(crisis)
                continue
            if crisis_id in seen_ids:
                continue
            seen_ids.add(crisis_id)
            collected.append(crisis)
    return collected


@dataclass
class RunDiagnostic:
    liveness: LivenessReport
    crises: DedupReport

    @property
    def is_healthy(self) -> bool:
        return self.liveness.is_healthy and self.crises.is_healthy

    def problems(self) -> List[str]:
        """Human-readable list of everything wrong with the run."""
        issues: List[str] = []
        longest = self.liveness.longest_stall
        if self.liveness.verdict == "frozen":
            issues.append(
                f"state never changed across {self.liveness.tick_count} ticks"
            )
        elif longest is not None:
            issues.append(
                f"state identical for {longest.length} consecutive ticks "
                f"({longest.start_tick}..{longest.end_tick})"
            )
        if self.crises.groups:
            issues.append(
                f"{self.crises.removed_count} duplicate crises across "
                f"{len(self.crises.groups)} identity group(s)"
            )
        for name in self.crises.pinned_fields:
            issues.append(f"crisis field {name!r} pinned across duplicate copies")
        return issues

    def to_dict(self) -> dict:
        return {
            "healthy": self.is_healthy,
            "problems": self.problems(),
            "liveness": self.liveness.to_dict(),
            "crises": self.crises.to_dict(),
        }

    def summary(self) -> str:
        parts = [self.liveness.summary(), self.crises.summary()]
        problems = self.problems()
        parts.append(
            "status: healthy"
            if not problems
            else "status: unhealthy\n" + "\n".join(f"  - {p}" for p in problems)
        )
        return "\n".join(parts)


def diagnose_run(
    tick_states: Sequence[Mapping[str, Any]],
    crises: Optional[Sequence[Mapping[str, Any]]] = None,
    *,
    min_span_ticks: int = 3,
    ignore_paths: Iterable[str] = DEFAULT_IGNORED_PATHS,
    tick_key: str = "tick",
    identity_keys: Iterable[str] = DEFAULT_IDENTITY_KEYS,
    saturation_fields: Iterable[str] = DEFAULT_SATURATION_FIELDS,
) -> RunDiagnostic:
    """Diagnose a run given its per-tick snapshots and (optionally) its crises.

    When ``crises`` is omitted, crises are collected from a ``crises`` list on
    each tick snapshot, which is how most simulation logs are shaped.
    """
    if crises is None:
        crises = _collect_crises(tick_states)
    return RunDiagnostic(
        liveness=analyze_liveness(
            tick_states,
            min_span_ticks=min_span_ticks,
            ignore_paths=ignore_paths,
            tick_key=tick_key,
        ),
        crises=deduplicate_crises(
            crises,
            identity_keys=identity_keys,
            saturation_fields=saturation_fields,
        ),
    )
