"""Multi-turn commitment scheduling.

The problem this solves: a receiver needs far more of a resource than any
single turn's transfer capacity can move (e.g. a 794 TWh energy gap against a
220 TWh/turn interconnect). A single-turn transfer can never close such a
gap, so the only way out is a *forward-scheduled commitment* -- a contract
that books capacity on turn t, t+1, t+2, ... until the gap is closed.

:class:`CommitmentScheduler` turns requirements + capacity-limited supply
lines into that forward schedule, honours capacity already booked by earlier
plans, and can re-plan the remainder when a provider breaches mid-contract.

Algorithm (deterministic, greedy, O(turns x lines) per requirement):

1. Requirements are ordered by priority (desc), then deadline (asc, earliest
   first), then start turn, then id -- so scarce capacity goes to the most
   urgent gap.
2. For each requirement, walk turns forward from ``start_turn``. On each turn
   pull from the open supply lines, cheapest ``cost_per_unit`` first (ties
   broken by largest free capacity, then id), up to the line's free per-turn
   capacity, the line's remaining total reserve, and the receiver's
   ``per_turn_max`` intake limit.
3. Stop when the requirement is covered or the horizon/deadline is reached;
   any remainder is reported as a shortfall rather than silently dropped.

Greedy is optimal for the feasibility question here (can this amount land by
turn T?) because deliveries are perfectly divisible and earlier capacity is
never worth saving for a same-or-later deadline; it is not a cost-optimal LP
when lines have different prices *and* different availability windows, which
is a deliberate trade for zero dependencies and predictable behaviour.
"""
from __future__ import annotations

import math
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from commitment_scheduler.models import (
    EPS,
    Commitment,
    Delivery,
    Requirement,
    RequirementOutcome,
    Schedule,
    SupplyLine,
)


class CapacityBook:
    """Tracks per-turn capacity already promised, so plans never double-book.

    Reservations are keyed by supply line and turn, and tagged with the
    requirement they serve so they can be released selectively.
    """

    def __init__(self) -> None:
        self._reserved: Dict[Tuple[str, int, str], float] = {}

    def reserve(self, line_id: str, turn: int, requirement_id: str, amount: float) -> None:
        if amount <= 0:
            return
        key = (line_id, turn, requirement_id)
        self._reserved[key] = self._reserved.get(key, 0.0) + amount

    def reserved_on(self, line_id: str, turn: int) -> float:
        return sum(v for (lid, t, _), v in self._reserved.items() if lid == line_id and t == turn)

    def reserved_total(self, line_id: str) -> float:
        return sum(v for (lid, _, _), v in self._reserved.items() if lid == line_id)

    def release_requirement(self, requirement_id: str, from_turn: int = 0) -> float:
        """Free every reservation for a requirement from ``from_turn`` onward."""
        released = 0.0
        for key in list(self._reserved):
            _, turn, rid = key
            if rid == requirement_id and turn >= from_turn:
                released += self._reserved.pop(key)
        return released

    def release_line(self, line_id: str, from_turn: int = 0) -> float:
        """Free every reservation on a supply line from ``from_turn`` onward."""
        released = 0.0
        for key in list(self._reserved):
            lid, turn, _ = key
            if lid == line_id and turn >= from_turn:
                released += self._reserved.pop(key)
        return released

    def to_dict(self) -> Dict[str, float]:
        return {
            f"{lid}@{turn}#{rid}": round(v, 6)
            for (lid, turn, rid), v in sorted(self._reserved.items())
        }


class CommitmentScheduler:
    """Builds multi-turn commitments for capacity-constrained transfers."""

    def __init__(
        self,
        supply_lines: Sequence[SupplyLine],
        horizon: int,
        book: Optional[CapacityBook] = None,
    ) -> None:
        if horizon <= 0:
            raise ValueError("horizon must be > 0")
        ids = [line.id for line in supply_lines]
        duplicates = {i for i in ids if ids.count(i) > 1}
        if duplicates:
            raise ValueError(f"duplicate supply line ids: {sorted(duplicates)}")
        self.horizon = horizon
        self.lines: List[SupplyLine] = list(supply_lines)
        self.book = book or CapacityBook()

    # ------------------------------------------------------------------ plan

    def plan(self, requirements: Iterable[Requirement], *, commit: bool = False) -> Schedule:
        """Schedule ``requirements`` against remaining capacity.

        The book is only mutated when ``commit=True``, so callers can compare
        candidate plans before promising anything.
        """
        reqs = sorted(
            requirements,
            key=lambda r: (
                -r.priority,
                r.deadline_turn if r.deadline_turn is not None else math.inf,
                r.start_turn,
                r.id,
            ),
        )
        schedule = Schedule(horizon=self.horizon)
        # Capacity consumed by *this* plan, on top of what the book already holds.
        used_turn: Dict[Tuple[str, int], float] = {}
        used_total: Dict[str, float] = {}

        for req in reqs:
            commitments, scheduled, completion = self._plan_one(req, used_turn, used_total)
            schedule.commitments.extend(commitments)
            deadline_ok = (
                req.deadline_turn is None
                or (completion is not None and completion <= req.deadline_turn)
            )
            schedule.outcomes[req.id] = RequirementOutcome(
                requirement_id=req.id,
                requested=req.amount,
                scheduled=scheduled,
                completion_turn=completion,
                met_by_deadline=bool(deadline_ok and scheduled + EPS >= req.amount),
            )
            if scheduled + EPS < req.amount:
                schedule.notes.append(
                    f"{req.id}: shortfall {req.amount - scheduled:g} {req.resource} "
                    f"-- capacity exhausted within "
                    f"turn {req.start_turn}..{self._last_turn(req)}"
                )

        if commit:
            self.commit(schedule)
        return schedule

    def commit(self, schedule: Schedule) -> None:
        """Book every delivery in ``schedule`` so later plans respect it."""
        for c in schedule.commitments:
            for d in c.deliveries:
                self.book.reserve(c.supply_line_id, d.turn, c.requirement_id, d.amount)

    # -------------------------------------------------------------- re-plan

    def replan_after_breach(
        self,
        requirement: Requirement,
        *,
        current_turn: int,
        delivered: float,
        breached_line_ids: Sequence[str] = (),
    ) -> Schedule:
        """Re-schedule what is still owed after a provider fails to deliver.

        Releases the requirement's future bookings (and any breached line's
        future bookings, which are no longer real capacity), then plans the
        undelivered remainder from ``current_turn`` onward.
        """
        self.book.release_requirement(requirement.id, from_turn=current_turn)
        for line_id in breached_line_ids:
            self.book.release_line(line_id, from_turn=current_turn)
        self.lines = [line for line in self.lines if line.id not in set(breached_line_ids)]

        remaining = requirement.amount - delivered
        if remaining <= EPS:
            schedule = Schedule(horizon=self.horizon)
            schedule.outcomes[requirement.id] = RequirementOutcome(
                requirement_id=requirement.id,
                requested=requirement.amount,
                scheduled=requirement.amount,
                completion_turn=current_turn,
                met_by_deadline=True,
            )
            schedule.notes.append(f"{requirement.id}: already satisfied, nothing to re-plan")
            return schedule

        tail = Requirement(
            id=requirement.id,
            receiver=requirement.receiver,
            resource=requirement.resource,
            amount=remaining,
            start_turn=max(current_turn, requirement.start_turn),
            deadline_turn=requirement.deadline_turn,
            priority=requirement.priority,
            per_turn_max=requirement.per_turn_max,
            label=requirement.label,
        )
        return self.plan([tail], commit=True)

    # ------------------------------------------------------------- internals

    def _last_turn(self, req: Requirement) -> int:
        last = self.horizon - 1
        if req.deadline_turn is not None:
            last = min(last, req.deadline_turn)
        return last

    def _candidate_lines(self, req: Requirement, turn: int) -> List[SupplyLine]:
        return [
            line
            for line in self.lines
            if line.receiver == req.receiver
            and line.resource == req.resource
            and line.is_open(turn)
        ]

    def _free_per_turn(
        self, line: SupplyLine, turn: int, used_turn: Dict[Tuple[str, int], float]
    ) -> float:
        used = self.book.reserved_on(line.id, turn) + used_turn.get((line.id, turn), 0.0)
        return max(0.0, line.per_turn_capacity - used)

    def _free_total(self, line: SupplyLine, used_total: Dict[str, float]) -> float:
        if line.total_available is None:
            return math.inf
        used = self.book.reserved_total(line.id) + used_total.get(line.id, 0.0)
        return max(0.0, line.total_available - used)

    def _plan_one(
        self,
        req: Requirement,
        used_turn: Dict[Tuple[str, int], float],
        used_total: Dict[str, float],
    ) -> Tuple[List[Commitment], float, Optional[int]]:
        remaining = req.amount
        by_line: Dict[str, Commitment] = {}
        completion: Optional[int] = None

        for turn in range(req.start_turn, self._last_turn(req) + 1):
            if remaining <= EPS:
                break
            intake = req.per_turn_max if req.per_turn_max is not None else math.inf
            candidates = sorted(
                self._candidate_lines(req, turn),
                key=lambda line: (
                    line.cost_per_unit,
                    -self._free_per_turn(line, turn, used_turn),
                    line.id,
                ),
            )
            for line in candidates:
                if remaining <= EPS or intake <= EPS:
                    break
                amount = min(
                    remaining,
                    intake,
                    self._free_per_turn(line, turn, used_turn),
                    self._free_total(line, used_total),
                )
                if amount <= EPS:
                    continue
                commitment = by_line.get(line.id)
                if commitment is None:
                    commitment = Commitment(
                        requirement_id=req.id,
                        supply_line_id=line.id,
                        provider=line.provider,
                        receiver=line.receiver,
                        resource=line.resource,
                    )
                    by_line[line.id] = commitment
                commitment.deliveries.append(
                    Delivery(
                        turn=turn,
                        provider=line.provider,
                        receiver=line.receiver,
                        resource=line.resource,
                        amount=amount,
                    )
                )
                used_turn[(line.id, turn)] = used_turn.get((line.id, turn), 0.0) + amount
                used_total[line.id] = used_total.get(line.id, 0.0) + amount
                remaining -= amount
                intake -= amount
                completion = turn

        commitments = [by_line[k] for k in sorted(by_line)]
        return commitments, req.amount - remaining, completion


def close_gap(
    *,
    receiver: str,
    resource: str,
    amount: float,
    supply_lines: Sequence[SupplyLine],
    horizon: int,
    start_turn: int = 0,
    deadline_turn: Optional[int] = None,
    per_turn_max: Optional[float] = None,
    requirement_id: str = "gap",
) -> Schedule:
    """Convenience wrapper for the single-requirement case."""
    scheduler = CommitmentScheduler(supply_lines, horizon)
    requirement = Requirement(
        id=requirement_id,
        receiver=receiver,
        resource=resource,
        amount=amount,
        start_turn=start_turn,
        deadline_turn=deadline_turn,
        per_turn_max=per_turn_max,
    )
    return scheduler.plan([requirement], commit=True)
