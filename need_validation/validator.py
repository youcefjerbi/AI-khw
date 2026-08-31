"""Need-announcement validation and anti-inflation checks.

Drop-in, dependency-free. A `NeedValidator` keeps a short rolling history per
(agent, resource) so it can catch the three ways a need claim goes bad:

1. *unsized* -- urgency asserted with no stock / consumption evidence;
2. *inflated* -- quantity or urgency far above what the evidence justifies;
3. *oscillating* -- the same ask cycling between two values tick after tick
   while the underlying evidence never changes.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import median_low
from typing import Any, Dict, Iterable, List, Optional, Tuple

from .models import Flag, NeedAnnouncement, ValidationResult, Verdict


@dataclass
class ValidatorConfig:
    horizon_ticks: float = 5.0
    """How far ahead a need may be pre-funded, in ticks."""

    buffer_ratio: float = 0.2
    """Extra safety stock allowed on top of horizon demand."""

    max_inflation_ratio: float = 1.25
    """Tolerated quantity overshoot over the justified amount before clamping."""

    urgency_tolerance: float = 0.15
    """Tolerated urgency overshoot over the coverage-implied urgency."""

    unevidenced_urgency_cap: float = 0.5
    """Urgency ceiling for announcements that carry no evidence."""

    min_reannounce_ticks: int = 2
    """Minimum ticks between materially identical re-announcements."""

    duplicate_rel_tol: float = 0.02
    """Relative quantity difference below which two asks count as identical."""

    history_window: int = 6
    """Number of past announcements kept per (agent, resource)."""

    oscillation_min_flips: int = 2
    """Direction reversals within the window that constitute oscillation."""

    oscillation_min_swing: float = 0.15
    """Minimum relative swing for a reversal to count."""

    def __post_init__(self) -> None:
        if self.horizon_ticks <= 0:
            raise ValueError("horizon_ticks must be > 0")
        if self.max_inflation_ratio < 1.0:
            raise ValueError("max_inflation_ratio must be >= 1.0")
        if self.history_window < 2:
            raise ValueError("history_window must be >= 2")


@dataclass
class _Record:
    tick: int
    requested: float
    granted: float
    evidence: Optional[Tuple[float, float, float]]


@dataclass
class ValidationReport:
    """Aggregate view over a batch of validated announcements."""

    results: List[ValidationResult] = field(default_factory=list)

    @property
    def accepted(self) -> List[ValidationResult]:
        return [r for r in self.results if r.accepted]

    @property
    def rejected(self) -> List[ValidationResult]:
        return [r for r in self.results if not r.accepted]

    def demand_by_resource(self) -> Dict[str, float]:
        """Validated demand per resource -- safe to feed into aggregation."""
        totals: Dict[str, float] = {}
        for r in self.accepted:
            if r.quantity > 0:
                totals[r.announcement.resource] = (
                    totals.get(r.announcement.resource, 0.0) + r.quantity
                )
        return totals

    def to_dict(self) -> Dict[str, Any]:
        flag_counts: Dict[str, int] = {}
        for r in self.results:
            for f in r.flags:
                flag_counts[f.value] = flag_counts.get(f.value, 0) + 1
        return {
            "total": len(self.results),
            "accepted": len(self.accepted),
            "rejected": len(self.rejected),
            "flag_counts": flag_counts,
            "demand_by_resource": self.demand_by_resource(),
            "results": [r.to_dict() for r in self.results],
        }


class NeedValidator:
    """Validates need announcements and damps inflated / cycling asks."""

    def __init__(self, config: Optional[ValidatorConfig] = None) -> None:
        self.config = config or ValidatorConfig()
        self._history: Dict[Tuple[str, str], List[_Record]] = {}

    # ------------------------------------------------------------------ public

    def validate(self, announcement: NeedAnnouncement) -> ValidationResult:
        cfg = self.config
        ann = announcement
        result = ValidationResult(
            verdict=Verdict.ACCEPT,
            announcement=ann,
            quantity=ann.quantity,
            urgency=ann.urgency,
        )

        if self._reject_malformed(result):
            return self._finish(result, record=False)

        result.urgency = min(max(ann.urgency, 0.0), 1.0)
        if result.urgency != ann.urgency:
            self._flag(result, Flag.URGENCY_OUT_OF_RANGE,
                       f"urgency {ann.urgency} clamped to {result.urgency}")

        history = self._history.get(self._key(ann), [])

        if self._reject_duplicate(result, history):
            return self._finish(result, record=False)

        if ann.has_evidence:
            self._check_quantity(result)
            self._check_urgency(result)
        else:
            self._flag(result, Flag.NO_EVIDENCE,
                       "no stock/consumption evidence supplied")
            if result.urgency > cfg.unevidenced_urgency_cap:
                self._flag(result, Flag.URGENCY_INFLATED,
                           f"urgency capped at {cfg.unevidenced_urgency_cap} "
                           "without evidence")
                result.urgency = cfg.unevidenced_urgency_cap

        self._check_oscillation(result, history)
        return self._finish(result, record=True)

    def validate_many(
        self, announcements: Iterable[NeedAnnouncement]
    ) -> ValidationReport:
        """Validate in announcement order (history builds up as we go)."""
        return ValidationReport([self.validate(a) for a in announcements])

    def reset(self, agent_id: Optional[str] = None) -> None:
        if agent_id is None:
            self._history.clear()
            return
        for key in [k for k in self._history if k[0] == agent_id]:
            del self._history[key]

    # ----------------------------------------------------------------- checks

    def _reject_malformed(self, result: ValidationResult) -> bool:
        ann = result.announcement
        if not ann.agent_id or not ann.resource:
            self._flag(result, Flag.MALFORMED, "agent_id and resource required")
        for name, value in (
            ("quantity", ann.quantity),
            ("urgency", ann.urgency),
            ("stock", ann.stock),
            ("consumption_rate", ann.consumption_rate),
            ("inbound", ann.inbound),
        ):
            if value is not None and not math.isfinite(value):
                self._flag(result, Flag.MALFORMED, f"{name} is not a finite number")
        if math.isfinite(ann.quantity) and ann.quantity <= 0:
            self._flag(result, Flag.NON_POSITIVE_QUANTITY,
                       f"quantity {ann.quantity} must be > 0")
        if any(f in (Flag.MALFORMED, Flag.NON_POSITIVE_QUANTITY) for f in result.flags):
            result.verdict = Verdict.REJECT
            result.quantity = 0.0
            result.urgency = 0.0
            return True
        return False

    def _reject_duplicate(
        self, result: ValidationResult, history: List[_Record]
    ) -> bool:
        cfg = self.config
        ann = result.announcement
        if not history:
            return False
        last = history[-1]
        if ann.tick - last.tick >= cfg.min_reannounce_ticks:
            return False
        same_qty = _rel_diff(ann.quantity, last.requested) <= cfg.duplicate_rel_tol
        same_evidence = last.evidence == self._evidence(ann)
        if same_qty and same_evidence:
            self._flag(result, Flag.DUPLICATE,
                       f"identical ask re-announced {ann.tick - last.tick} tick(s) "
                       f"after tick {last.tick}")
            result.verdict = Verdict.REJECT
            result.quantity = 0.0
            return True
        return False

    def _check_quantity(self, result: ValidationResult) -> None:
        cfg = self.config
        ann = result.announcement
        demand = (ann.consumption_rate or 0.0) * cfg.horizon_ticks * (1 + cfg.buffer_ratio)
        justified = max(0.0, demand - (ann.stock or 0.0) - ann.inbound)
        result.justified_quantity = justified
        result.inflation_ratio = (
            ann.quantity / justified if justified > 0 else math.inf
        )

        if justified <= 0:
            self._flag(result, Flag.QUANTITY_INFLATED,
                       "stock plus inbound already covers the horizon; "
                       "no unmet need")
            result.verdict = Verdict.REJECT
            result.quantity = 0.0
            result.urgency = 0.0
            return

        if ann.quantity > justified * cfg.max_inflation_ratio:
            self._flag(result, Flag.QUANTITY_INFLATED,
                       f"quantity {ann.quantity:.2f} exceeds justified "
                       f"{justified:.2f} by more than "
                       f"{(cfg.max_inflation_ratio - 1) * 100:.0f}%")
            result.quantity = justified

    def _check_urgency(self, result: ValidationResult) -> None:
        cfg = self.config
        coverage = result.announcement.coverage_ticks
        if coverage is None:
            return
        implied = 0.0 if coverage == math.inf else max(
            0.0, 1.0 - coverage / cfg.horizon_ticks
        )
        ceiling = min(1.0, implied + cfg.urgency_tolerance)
        if result.urgency > ceiling:
            self._flag(result, Flag.URGENCY_INFLATED,
                       f"urgency {result.urgency:.2f} above evidence-implied "
                       f"{implied:.2f} (stock covers {coverage:.2f} ticks)")
            result.urgency = ceiling

    def _check_oscillation(
        self, result: ValidationResult, history: List[_Record]
    ) -> None:
        cfg = self.config
        ann = result.announcement
        series = [r.requested for r in history] + [ann.quantity]
        if len(series) < 3:
            return
        evidence = {r.evidence for r in history} | {self._evidence(ann)}
        if len(evidence) > 1:
            return  # the ask moves because the situation moves -- fine

        flips = _direction_flips(series, cfg.oscillation_min_swing)
        if flips < cfg.oscillation_min_flips:
            return

        damped = median_low(series)
        self._flag(result, Flag.OSCILLATING,
                   f"ask cycled {flips} time(s) over {len(series)} announcements "
                   f"with unchanged evidence; damped to {damped:.2f}")
        result.quantity = min(result.quantity, damped)
        if not ann.has_evidence:
            result.urgency = min(result.urgency, cfg.unevidenced_urgency_cap / 2)

    # ---------------------------------------------------------------- helpers

    @staticmethod
    def _key(ann: NeedAnnouncement) -> Tuple[str, str]:
        return (ann.agent_id, ann.resource)

    @staticmethod
    def _evidence(
        ann: NeedAnnouncement,
    ) -> Optional[Tuple[float, float, float]]:
        if not ann.has_evidence:
            return None
        return (
            round(float(ann.stock or 0.0), 6),
            round(float(ann.consumption_rate or 0.0), 6),
            round(float(ann.inbound), 6),
        )

    @staticmethod
    def _flag(result: ValidationResult, flag: Flag, reason: str) -> None:
        if flag not in result.flags:
            result.flags.append(flag)
        result.reasons.append(reason)

    def _finish(self, result: ValidationResult, record: bool) -> ValidationResult:
        if result.verdict is not Verdict.REJECT and result.flags:
            changed = (
                result.quantity != result.announcement.quantity
                or result.urgency != result.announcement.urgency
            )
            result.verdict = Verdict.ADJUST if changed else Verdict.ACCEPT
        if record:
            key = self._key(result.announcement)
            history = self._history.setdefault(key, [])
            history.append(
                _Record(
                    tick=result.announcement.tick,
                    requested=result.announcement.quantity,
                    granted=result.quantity,
                    evidence=self._evidence(result.announcement),
                )
            )
            del history[: max(0, len(history) - self.config.history_window)]
        return result


def _rel_diff(a: float, b: float) -> float:
    scale = max(abs(a), abs(b))
    if scale == 0:
        return 0.0
    return abs(a - b) / scale


def _direction_flips(series: List[float], min_swing: float) -> int:
    """Count significant up/down reversals in a quantity series."""
    directions: List[int] = []
    for prev, cur in zip(series, series[1:]):
        if _rel_diff(prev, cur) < min_swing:
            continue
        directions.append(1 if cur > prev else -1)
    return sum(1 for a, b in zip(directions, directions[1:]) if a != b)
