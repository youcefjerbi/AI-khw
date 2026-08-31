"""Liveness and de-duplication for iterative loops.

An iterative system (simulation tick loop, retry queue, agent scheduler) can
stop making progress in two indistinguishable-from-outside ways: it reaches a
**fixed point** (the state stops changing) or it enters a **cycle** (the state
keeps changing but only between states it has already visited). Both look like
"still running" from the outside. ``LivenessMonitor`` labels which one is
happening and at which step it started, and ``Deduplicator`` suppresses
repeated work items so a re-emitted event is not processed twice.
"""
from __future__ import annotations

import hashlib
import json
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Hashable, Iterable, Iterator, List, Optional

DEFAULT_FLOAT_DIGITS = 9


class Verdict:
    PROGRESSING = "progressing"
    STALLED = "stalled"
    CYCLE = "cycle"


def _canonical(value: Any, float_digits: int) -> Any:
    if isinstance(value, bool) or value is None or isinstance(value, (int, str)):
        return value
    if isinstance(value, float):
        return round(value, float_digits)
    if isinstance(value, dict):
        return {str(k): _canonical(v, float_digits) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonical(v, float_digits) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted(json.dumps(_canonical(v, float_digits), sort_keys=True) for v in value)
    to_dict = getattr(value, "to_dict", None)
    if callable(to_dict):
        return _canonical(to_dict(), float_digits)
    if hasattr(value, "__dict__"):
        return _canonical(vars(value), float_digits)
    return repr(value)


def fingerprint(state: Any, *, float_digits: int = DEFAULT_FLOAT_DIGITS) -> str:
    """Stable content hash of an arbitrary (JSON-ish) state.

    Dict ordering is normalised and floats are rounded to ``float_digits`` so
    that cosmetic differences do not read as progress.
    """
    payload = json.dumps(_canonical(state, float_digits), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class LivenessStatus:
    """Verdict for a single observed step."""

    step: int
    fingerprint: str
    verdict: str
    repeat_count: int          # consecutive identical states, 1 == just changed
    cycle_length: Optional[int]  # distance back to the previous identical state
    message: str

    @property
    def progressing(self) -> bool:
        return self.verdict == Verdict.PROGRESSING

    @property
    def stalled(self) -> bool:
        return self.verdict == Verdict.STALLED

    def to_dict(self) -> dict:
        return {
            "step": self.step,
            "fingerprint": self.fingerprint,
            "verdict": self.verdict,
            "repeat_count": self.repeat_count,
            "cycle_length": self.cycle_length,
            "message": self.message,
        }


@dataclass
class LivenessReport:
    """Aggregate verdict over a whole observed sequence."""

    steps: int
    verdict: str
    first_stall_step: Optional[int] = None
    cycle_length: Optional[int] = None
    distinct_states: int = 0
    statuses: List[LivenessStatus] = field(default_factory=list)

    @property
    def live(self) -> bool:
        return self.verdict == Verdict.PROGRESSING

    def to_dict(self) -> dict:
        return {
            "steps": self.steps,
            "verdict": self.verdict,
            "live": self.live,
            "first_stall_step": self.first_stall_step,
            "cycle_length": self.cycle_length,
            "distinct_states": self.distinct_states,
            "statuses": [s.to_dict() for s in self.statuses],
        }

    def summary(self) -> str:
        if self.live:
            return f"live: {self.steps} step(s), {self.distinct_states} distinct state(s)"
        if self.verdict == Verdict.CYCLE:
            return (
                f"cycle of length {self.cycle_length} detected from step "
                f"{self.first_stall_step} ({self.steps} step(s) observed)"
            )
        return (
            f"fixed point from step {self.first_stall_step} "
            f"({self.steps} step(s) observed, {self.distinct_states} distinct state(s))"
        )


class LivenessMonitor:
    """Feed it state snapshots; it tells you when progress stopped.

    ``stall_threshold`` is how many consecutive identical states count as a
    fixed point (2 means "the state repeated once"). ``cycle_lookback`` bounds
    how far back non-consecutive repeats are recognised as a cycle, which also
    bounds memory use.
    """

    def __init__(
        self,
        *,
        stall_threshold: int = 2,
        cycle_lookback: int = 64,
        float_digits: int = DEFAULT_FLOAT_DIGITS,
    ):
        if stall_threshold < 2:
            raise ValueError("stall_threshold must be >= 2")
        if cycle_lookback < 1:
            raise ValueError("cycle_lookback must be >= 1")
        self.stall_threshold = stall_threshold
        self.cycle_lookback = cycle_lookback
        self.float_digits = float_digits
        self._steps = 0
        self._repeat_count = 0
        self._last: Optional[str] = None
        self._recent: "OrderedDict[str, int]" = OrderedDict()
        self._distinct: set[str] = set()

    @property
    def steps(self) -> int:
        return self._steps

    @property
    def distinct_states(self) -> int:
        return len(self._distinct)

    def observe(
        self,
        state: Any,
        *,
        step: Optional[int] = None,
        state_fingerprint: Optional[str] = None,
    ) -> LivenessStatus:
        """Observe one snapshot. Pass ``state_fingerprint`` to supply your own
        digest (and then ``state`` is ignored)."""
        digest = state_fingerprint or fingerprint(state, float_digits=self.float_digits)
        self._steps += 1
        current_step = self._steps if step is None else step

        if digest == self._last:
            self._repeat_count += 1
        else:
            self._repeat_count = 1

        cycle_length: Optional[int] = None
        previous_step = self._recent.get(digest)
        if previous_step is not None and digest != self._last:
            cycle_length = current_step - previous_step

        if self._repeat_count >= self.stall_threshold:
            verdict = Verdict.STALLED
            message = (
                f"state unchanged for {self._repeat_count} consecutive step(s) "
                f"-- fixed point at step {current_step}"
            )
        elif cycle_length is not None:
            verdict = Verdict.CYCLE
            message = (
                f"state at step {current_step} was already seen at step "
                f"{previous_step} -- cycle of length {cycle_length}"
            )
        else:
            verdict = Verdict.PROGRESSING
            message = f"new state at step {current_step}"

        self._last = digest
        self._distinct.add(digest)
        self._recent[digest] = current_step
        self._recent.move_to_end(digest)
        while len(self._recent) > self.cycle_lookback:
            self._recent.popitem(last=False)

        return LivenessStatus(
            step=current_step,
            fingerprint=digest,
            verdict=verdict,
            repeat_count=self._repeat_count,
            cycle_length=cycle_length,
            message=message,
        )


def diagnose_sequence(
    states: Iterable[Any],
    *,
    stall_threshold: int = 2,
    cycle_lookback: int = 64,
    float_digits: int = DEFAULT_FLOAT_DIGITS,
) -> LivenessReport:
    """Run a whole sequence of snapshots through a :class:`LivenessMonitor`."""
    monitor = LivenessMonitor(
        stall_threshold=stall_threshold,
        cycle_lookback=cycle_lookback,
        float_digits=float_digits,
    )
    statuses = [monitor.observe(state) for state in states]

    verdict = Verdict.PROGRESSING
    first_stall_step: Optional[int] = None
    cycle_length: Optional[int] = None
    for status in statuses:
        if status.verdict == Verdict.STALLED:
            verdict = Verdict.STALLED
            if first_stall_step is None:
                first_stall_step = status.step
            cycle_length = 1
            break
        if status.verdict == Verdict.CYCLE and verdict == Verdict.PROGRESSING:
            verdict = Verdict.CYCLE
            first_stall_step = status.step
            cycle_length = status.cycle_length

    return LivenessReport(
        steps=len(statuses),
        verdict=verdict,
        first_stall_step=first_stall_step,
        cycle_length=cycle_length,
        distinct_states=monitor.distinct_states,
        statuses=statuses,
    )


class Deduplicator:
    """Sliding-window duplicate suppressor for work items / events.

    ``window`` caps how many recent keys are remembered (``None`` for
    unbounded). Keys evicted from the window can be accepted again, which is
    the usual trade-off for long-running streams.
    """

    def __init__(self, *, window: Optional[int] = 4096):
        if window is not None and window < 1:
            raise ValueError("window must be >= 1 or None")
        self.window = window
        self._seen: "OrderedDict[Hashable, int]" = OrderedDict()
        self.total = 0
        self.duplicates = 0

    @property
    def unique(self) -> int:
        return self.total - self.duplicates

    def seen(self, key: Hashable) -> bool:
        """Whether ``key`` is currently in the window (does not record it)."""
        return key in self._seen

    def add(self, key: Hashable) -> bool:
        """Record ``key``; return True if it is new, False if it is a duplicate."""
        self.total += 1
        if key in self._seen:
            self.duplicates += 1
            self._seen[key] += 1
            self._seen.move_to_end(key)
            return False
        self._seen[key] = 1
        if self.window is not None and len(self._seen) > self.window:
            self._seen.popitem(last=False)
        return True

    def filter(
        self,
        items: Iterable[Any],
        key: Optional[Callable[[Any], Hashable]] = None,
    ) -> Iterator[Any]:
        """Yield only the items whose key has not been seen yet."""
        for item in items:
            if self.add(item if key is None else key(item)):
                yield item

    def duplicate_counts(self) -> Dict[Hashable, int]:
        """Keys seen more than once, mapped to how many times they were seen."""
        return {k: v for k, v in self._seen.items() if v > 1}

    def stats(self) -> dict:
        return {
            "total": self.total,
            "unique": self.unique,
            "duplicates": self.duplicates,
            "window": self.window,
            "tracked_keys": len(self._seen),
        }
