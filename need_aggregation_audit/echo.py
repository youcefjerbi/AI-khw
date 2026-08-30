"""Detection of echo artefacts in an aggregate demand series.

An aggregate that flips between X and 2X (46.39 -> 92.78 -> 46.39) or climbs by
exact multiples of its own first value is arithmetic, not economics: the
coordinator is counting the same standing ask more than once. These checks run
on a plain series of numbers, so they work on historical logs as well as on a
live `NeedAggregator`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence

__all__ = ["EchoFinding", "detect_echo", "audit_series"]


@dataclass(frozen=True)
class EchoFinding:
    """One suspicious transition or pattern in a demand series."""

    kind: str  # "multiple" | "oscillation"
    index: int
    values: Sequence[float]
    multiplier: float
    detail: str

    def to_dict(self) -> Dict[str, object]:
        return {
            "kind": self.kind,
            "index": self.index,
            "values": list(self.values),
            "multiplier": self.multiplier,
            "detail": self.detail,
        }


def _integer_multiplier(previous: float, current: float, tolerance: float) -> float:
    """Return the integer multiplier (>= 2) relating the two values, else 0.0."""
    if previous <= 0.0 or current <= 0.0:
        return 0.0
    ratio = current / previous
    nearest = round(ratio)
    if nearest < 2:
        return 0.0
    if abs(ratio - nearest) <= tolerance:
        return float(nearest)
    return 0.0


def detect_echo(
    series: Sequence[float], *, tolerance: float = 0.01, min_value: float = 1e-9
) -> List[EchoFinding]:
    """Flag transitions where demand jumps by an exact integer multiple, and
    windows where it flip-flops between a value and a multiple of that value.

    Args:
        series: aggregate demand for one resource, in tick order.
        tolerance: how far a ratio may sit from a whole number and still count.
        min_value: values at or below this are treated as "no demand" and
            skipped, so 0 -> 12 is not reported as an infinite multiplier.
    """
    findings: List[EchoFinding] = []
    for index in range(1, len(series)):
        previous, current = series[index - 1], series[index]
        if previous <= min_value or current <= min_value:
            continue
        multiplier = _integer_multiplier(previous, current, tolerance)
        if multiplier:
            findings.append(
                EchoFinding(
                    kind="multiple",
                    index=index,
                    values=(previous, current),
                    multiplier=multiplier,
                    detail=(
                        f"demand went {previous:.2f} -> {current:.2f}, exactly "
                        f"{multiplier:g}x, with no partial change in between"
                    ),
                )
            )

    for index in range(2, len(series)):
        first, second, third = series[index - 2], series[index - 1], series[index]
        if min(first, second, third) <= min_value:
            continue
        if abs(third - first) / max(first, third) > tolerance:
            continue
        multiplier = _integer_multiplier(first, second, tolerance)
        if multiplier:
            findings.append(
                EchoFinding(
                    kind="oscillation",
                    index=index,
                    values=(first, second, third),
                    multiplier=multiplier,
                    detail=(
                        f"demand flipped {first:.2f} -> {second:.2f} -> {third:.2f}: "
                        f"a {multiplier:g}x echo that then collapsed back"
                    ),
                )
            )
    return findings


def audit_series(
    series_by_resource: Dict[str, Sequence[float]], *, tolerance: float = 0.01
) -> Dict[str, List[EchoFinding]]:
    """Run `detect_echo` per resource, keeping only resources with findings."""
    results = {
        resource: detect_echo(series, tolerance=tolerance)
        for resource, series in series_by_resource.items()
    }
    return {resource: findings for resource, findings in results.items() if findings}
