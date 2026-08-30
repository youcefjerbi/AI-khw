"""Liveness diagnostic: detect ticks whose state never actually changes.

A simulation is *live* when its observable state keeps moving. When welfare,
human impact, inequality and every agent need come back bit-identical tick
after tick, the loop is still spinning but the world is frozen -- the metrics
look plausible, so nothing crashes and nothing warns. This module turns that
silent failure into an explicit, testable signal.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from .flatten import drop_paths, flatten

DEFAULT_IGNORED_PATHS: Tuple[str, ...] = ("tick", "timestamp", "wall_clock", "elapsed")


def state_digest(state: Mapping[str, Any], ignore: Iterable[str] = ()) -> str:
    """Stable digest of a tick state, ignoring bookkeeping paths."""
    flat = drop_paths(flatten(state), ignore)
    payload = json.dumps(sorted(flat.items()), default=str, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


@dataclass(frozen=True)
class StallSpan:
    """A maximal run of consecutive ticks with an identical state digest."""

    start_tick: int
    end_tick: int
    length: int
    digest: str

    def to_dict(self) -> dict:
        return {
            "start_tick": self.start_tick,
            "end_tick": self.end_tick,
            "length": self.length,
            "digest": self.digest,
        }


@dataclass
class LivenessReport:
    tick_count: int
    distinct_states: int
    stall_spans: List[StallSpan] = field(default_factory=list)
    frozen_metrics: List[str] = field(default_factory=list)
    moving_metrics: List[str] = field(default_factory=list)
    min_span_ticks: int = 3

    @property
    def longest_stall(self) -> Optional[StallSpan]:
        return max(self.stall_spans, key=lambda s: s.length, default=None)

    @property
    def stalled_tick_count(self) -> int:
        return sum(span.length for span in self.stall_spans)

    @property
    def liveness_ratio(self) -> float:
        """Fraction of observed ticks that changed the state at all."""
        if self.tick_count <= 1:
            return 1.0
        return (self.distinct_states - 1) / (self.tick_count - 1)

    @property
    def verdict(self) -> str:
        if self.tick_count <= 1:
            return "unknown"
        if self.distinct_states == 1:
            return "frozen"
        if self.stall_spans:
            return "degraded"
        return "live"

    @property
    def is_healthy(self) -> bool:
        return self.verdict in ("live", "unknown")

    def to_dict(self) -> dict:
        longest = self.longest_stall
        return {
            "verdict": self.verdict,
            "tick_count": self.tick_count,
            "distinct_states": self.distinct_states,
            "liveness_ratio": round(self.liveness_ratio, 4),
            "stalled_tick_count": self.stalled_tick_count,
            "longest_stall": longest.to_dict() if longest else None,
            "stall_spans": [span.to_dict() for span in self.stall_spans],
            "frozen_metrics": self.frozen_metrics,
            "moving_metrics": self.moving_metrics,
            "min_span_ticks": self.min_span_ticks,
        }

    def summary(self) -> str:
        lines = [
            f"liveness: {self.verdict} "
            f"({self.distinct_states} distinct states over {self.tick_count} ticks, "
            f"ratio {self.liveness_ratio:.3f})"
        ]
        for span in self.stall_spans:
            lines.append(
                f"  stalled ticks {span.start_tick}..{span.end_tick} "
                f"({span.length} ticks identical, digest {span.digest})"
            )
        if self.frozen_metrics:
            shown = ", ".join(self.frozen_metrics[:8])
            more = "" if len(self.frozen_metrics) <= 8 else f" (+{len(self.frozen_metrics) - 8} more)"
            lines.append(f"  never changed: {shown}{more}")
        return "\n".join(lines)


def _tick_number(index: int, state: Mapping[str, Any], tick_key: str) -> int:
    value = state.get(tick_key)
    if isinstance(value, bool) or not isinstance(value, int):
        return index
    return value


def analyze_liveness(
    tick_states: Sequence[Mapping[str, Any]],
    *,
    min_span_ticks: int = 3,
    ignore_paths: Iterable[str] = DEFAULT_IGNORED_PATHS,
    tick_key: str = "tick",
) -> LivenessReport:
    """Diagnose whether a sequence of tick snapshots actually progresses.

    ``tick_states`` is an ordered sequence of per-tick snapshots (nested dicts
    are fine). A *stall span* is a run of at least ``min_span_ticks``
    consecutive ticks whose states are identical once ``ignore_paths`` are
    removed.
    """
    if min_span_ticks < 2:
        raise ValueError("min_span_ticks must be >= 2")

    states = list(tick_states)
    ignore = tuple(ignore_paths)
    ticks = [_tick_number(i, s, tick_key) for i, s in enumerate(states)]
    digests = [state_digest(s, ignore) for s in states]

    spans: List[StallSpan] = []
    run_start = 0
    for index in range(1, len(digests) + 1):
        if index < len(digests) and digests[index] == digests[run_start]:
            continue
        run_length = index - run_start
        if run_length >= min_span_ticks:
            spans.append(
                StallSpan(
                    start_tick=ticks[run_start],
                    end_tick=ticks[index - 1],
                    length=run_length,
                    digest=digests[run_start],
                )
            )
        run_start = index

    frozen, moving = _partition_metrics(states, ignore)

    return LivenessReport(
        tick_count=len(states),
        distinct_states=len(set(digests)),
        stall_spans=spans,
        frozen_metrics=frozen,
        moving_metrics=moving,
        min_span_ticks=min_span_ticks,
    )


def _is_metric(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _partition_metrics(
    states: Sequence[Mapping[str, Any]], ignore: Tuple[str, ...]
) -> Tuple[List[str], List[str]]:
    """Split metric paths into those that never changed and those that did.

    Only numeric paths are reported as frozen -- constant labels (ids, names,
    descriptions) are expected to never change and would drown the signal.
    """
    if len(states) < 2:
        return ([], [])
    seen: Dict[str, Any] = {}
    changed: set = set()
    missing_sentinel = object()
    for state in states:
        flat = drop_paths(flatten(state), ignore)
        for path in set(flat) | set(seen):
            value = flat.get(path, missing_sentinel)
            if path not in seen:
                seen[path] = value
            elif seen[path] != value:
                changed.add(path)
    frozen = sorted(
        path for path, value in seen.items() if path not in changed and _is_metric(value)
    )
    return (frozen, sorted(changed))
