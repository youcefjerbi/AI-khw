"""Liveness / advance diagnostics for tick-based simulations.

Detects the three failure signatures seen in a stuck tick loop:

* **Stalls** -- the world state is byte-identical across a long run of ticks
  (e.g. identical from tick 60 to ~889): the loop is "advancing" the tick
  counter without any state actually changing, or not advancing at all.
* **Tick jumps** -- the tick counter skips forward (e.g. 889 -> 2165) or
  moves backwards, indicating the counter was mutated outside the loop or
  multiple loops raced on it.
* **Duplicate events** -- N copies of the same event spawned at a single
  tick (e.g. five identical crises at tick 902), indicating a re-entrant or
  double-fired tick.

Everything operates on plain records so any simulation can feed it either a
log file (see ``python -m sim_diagnostics``) or live snapshots via
:class:`LivenessMonitor`.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


def hash_state(snapshot: Any) -> str:
    """Deterministic SHA-256 of any JSON-serializable state snapshot."""
    payload = json.dumps(snapshot, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TickRecord:
    """One observation of the simulation: the tick counter and a hash of the
    world state at that tick (use :func:`hash_state` on your snapshot)."""

    tick: int
    state_hash: str
    wall_time: Optional[float] = None


@dataclass
class Stall:
    start_tick: int
    end_tick: int
    state_hash: str

    @property
    def length(self) -> int:
        return self.end_tick - self.start_tick + 1

    def to_dict(self) -> Dict[str, Any]:
        return {
            "start_tick": self.start_tick,
            "end_tick": self.end_tick,
            "length": self.length,
            "state_hash": self.state_hash,
        }


@dataclass
class TickJump:
    from_tick: int
    to_tick: int

    @property
    def gap(self) -> int:
        return self.to_tick - self.from_tick

    def to_dict(self) -> Dict[str, Any]:
        return {"from_tick": self.from_tick, "to_tick": self.to_tick, "gap": self.gap}


@dataclass
class DuplicateEventGroup:
    tick: int
    key: Tuple
    count: int
    events: List[Dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "tick": self.tick,
            "key": list(self.key),
            "count": self.count,
            "events": self.events,
        }


def detect_stalls(records: Sequence[TickRecord], min_length: int = 3) -> List[Stall]:
    """Find runs of >= ``min_length`` consecutive records whose state hash is
    identical. A long run means the world stopped evolving even though the
    loop kept observing it."""
    stalls: List[Stall] = []
    if not records:
        return stalls
    run_start = 0
    for i in range(1, len(records) + 1):
        if i == len(records) or records[i].state_hash != records[run_start].state_hash:
            run_length = i - run_start
            if run_length >= min_length:
                stalls.append(
                    Stall(
                        start_tick=records[run_start].tick,
                        end_tick=records[i - 1].tick,
                        state_hash=records[run_start].state_hash,
                    )
                )
            run_start = i
    return stalls


def detect_tick_jumps(records: Sequence[TickRecord], max_gap: int = 1) -> List[TickJump]:
    """Find places where the tick counter advanced by more than ``max_gap``
    between consecutive observations, or went backwards."""
    jumps: List[TickJump] = []
    for prev, cur in zip(records, records[1:]):
        gap = cur.tick - prev.tick
        if gap > max_gap or gap < 0:
            jumps.append(TickJump(from_tick=prev.tick, to_tick=cur.tick))
    return jumps


def detect_duplicate_events(
    events: Iterable[Dict[str, Any]],
    key_fields: Sequence[str] = ("kind", "targets"),
    tick_field: str = "tick",
    min_count: int = 2,
) -> List[DuplicateEventGroup]:
    """Group events by (tick, key_fields) and report any group with
    >= ``min_count`` members -- e.g. five identical crises spawned at tick
    902 means the spawner fired five times inside one tick."""

    def freeze(value: Any) -> Any:
        if isinstance(value, list):
            return tuple(freeze(v) for v in value)
        if isinstance(value, dict):
            return tuple(sorted((k, freeze(v)) for k, v in value.items()))
        return value

    groups: Dict[Tuple, List[Dict[str, Any]]] = {}
    for ev in events:
        key = (ev.get(tick_field),) + tuple(freeze(ev.get(f)) for f in key_fields)
        groups.setdefault(key, []).append(ev)

    duplicates = [
        DuplicateEventGroup(tick=key[0], key=key[1:], count=len(evs), events=evs)
        for key, evs in groups.items()
        if len(evs) >= min_count
    ]
    duplicates.sort(key=lambda g: (g.tick if g.tick is not None else -1, -g.count))
    return duplicates


@dataclass
class LivenessReport:
    stalls: List[Stall] = field(default_factory=list)
    jumps: List[TickJump] = field(default_factory=list)
    duplicates: List[DuplicateEventGroup] = field(default_factory=list)

    @property
    def healthy(self) -> bool:
        return not (self.stalls or self.jumps or self.duplicates)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "healthy": self.healthy,
            "stalls": [s.to_dict() for s in self.stalls],
            "tick_jumps": [j.to_dict() for j in self.jumps],
            "duplicate_events": [d.to_dict() for d in self.duplicates],
        }

    def summary(self) -> str:
        if self.healthy:
            return "liveness OK: no stalls, tick jumps or duplicate events"
        parts = []
        for s in self.stalls:
            parts.append(f"stall: state identical from tick {s.start_tick} to {s.end_tick} ({s.length} ticks)")
        for j in self.jumps:
            parts.append(f"tick jump: {j.from_tick} -> {j.to_tick} (gap {j.gap})")
        for d in self.duplicates:
            parts.append(f"duplicates: {d.count} identical events at tick {d.tick} (key={d.key})")
        return "; ".join(parts)


def analyze_liveness(
    records: Sequence[TickRecord],
    events: Optional[Iterable[Dict[str, Any]]] = None,
    *,
    min_stall_length: int = 3,
    max_tick_gap: int = 1,
    duplicate_key_fields: Sequence[str] = ("kind", "targets"),
    duplicate_min_count: int = 2,
) -> LivenessReport:
    return LivenessReport(
        stalls=detect_stalls(records, min_length=min_stall_length),
        jumps=detect_tick_jumps(records, max_gap=max_tick_gap),
        duplicates=(
            detect_duplicate_events(
                events, key_fields=duplicate_key_fields, min_count=duplicate_min_count
            )
            if events is not None
            else []
        ),
    )


class LivenessMonitor:
    """Incremental, in-process variant: call :meth:`observe` once per tick
    with the current tick counter and world snapshot; it returns the list of
    *new* findings triggered by that observation (empty when healthy).

    Example::

        monitor = LivenessMonitor(min_stall_length=10)
        ...
        for finding in monitor.observe(world.tick, world.snapshot()):
            logger.warning("liveness: %s", finding)
    """

    def __init__(self, min_stall_length: int = 10, max_tick_gap: int = 1):
        self.min_stall_length = min_stall_length
        self.max_tick_gap = max_tick_gap
        self._last: Optional[TickRecord] = None
        self._run_start: Optional[TickRecord] = None
        self._run_length = 0
        self._stall_reported = False
        self.records: List[TickRecord] = []

    def observe(self, tick: int, snapshot: Any) -> List[str]:
        record = TickRecord(tick=tick, state_hash=hash_state(snapshot))
        findings: List[str] = []
        if self._last is not None:
            gap = record.tick - self._last.tick
            if gap > self.max_tick_gap or gap < 0:
                findings.append(
                    f"tick jump: {self._last.tick} -> {record.tick} (gap {gap})"
                )
        if self._run_start is not None and record.state_hash == self._run_start.state_hash:
            self._run_length += 1
            if self._run_length >= self.min_stall_length and not self._stall_reported:
                findings.append(
                    f"stall: state identical since tick {self._run_start.tick} "
                    f"({self._run_length} observations)"
                )
                self._stall_reported = True
        else:
            self._run_start = record
            self._run_length = 1
            self._stall_reported = False
        self._last = record
        self.records.append(record)
        return findings
