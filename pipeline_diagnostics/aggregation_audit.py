"""Aggregation audit: does the whole equal the sum of its parts?

Pipelines that roll per-item contributions up into aggregate metrics fail
quietly: a component is dropped, an item is counted twice, or a rounding bug
lets the aggregate drift. This module takes the aggregates a system *reports*
plus the contributions it *claims* to have summed, and reports every way the
two disagree.
"""
from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence


@dataclass(frozen=True)
class Contribution:
    """One component value that feeds an aggregate.

    ``key`` identifies the component (agent id, shard, row id, ...) and is what
    double-counting is detected on, so it must be unique per metric.
    """

    metric: str
    key: str
    value: float
    source: str = ""


@dataclass(frozen=True)
class AggregateReport:
    """An aggregate value as reported by the system under audit."""

    metric: str
    value: float
    component_count: Optional[int] = None


class Severity:
    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    metric: str
    message: str
    details: Dict[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity,
            "metric": self.metric,
            "message": self.message,
            "details": dict(self.details),
        }


@dataclass(frozen=True)
class Reconciliation:
    """Per-metric arithmetic behind the findings."""

    metric: str
    reported: Optional[float]
    expected: Optional[float]
    delta: Optional[float]
    contribution_count: int
    distinct_keys: int

    def to_dict(self) -> dict:
        return {
            "metric": self.metric,
            "reported": self.reported,
            "expected": self.expected,
            "delta": self.delta,
            "contribution_count": self.contribution_count,
            "distinct_keys": self.distinct_keys,
        }


@dataclass(frozen=True)
class AuditResult:
    findings: List[Finding]
    reconciliations: List[Reconciliation]

    @property
    def ok(self) -> bool:
        """True when no ``error``-severity finding was raised."""
        return not self.errors

    @property
    def errors(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == Severity.ERROR]

    @property
    def warnings(self) -> List[Finding]:
        return [f for f in self.findings if f.severity == Severity.WARNING]

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "findings": [f.to_dict() for f in self.findings],
            "reconciliations": [r.to_dict() for r in self.reconciliations],
        }

    def summary(self) -> str:
        if self.ok and not self.warnings:
            return f"aggregation audit passed ({len(self.reconciliations)} metric(s))"
        return (
            f"aggregation audit: {len(self.errors)} error(s), "
            f"{len(self.warnings)} warning(s) across "
            f"{len(self.reconciliations)} metric(s)"
        )


def _is_finite(value: float) -> bool:
    return isinstance(value, (int, float)) and math.isfinite(float(value))


def _within_tolerance(reported: float, expected: float, abs_tol: float, rel_tol: float) -> bool:
    delta = abs(reported - expected)
    return delta <= max(abs_tol, rel_tol * max(abs(reported), abs(expected)))


def audit_aggregation(
    reports: Iterable[AggregateReport],
    contributions: Iterable[Contribution],
    *,
    abs_tolerance: float = 1e-6,
    rel_tolerance: float = 1e-9,
    allow_negative: bool = True,
) -> AuditResult:
    """Reconcile every reported aggregate against its contributions.

    Raised finding codes:

    ``SUM_MISMATCH``        reported aggregate differs from the sum of parts.
    ``DOUBLE_COUNTED``      a contribution key appears more than once.
    ``COUNT_MISMATCH``      ``component_count`` disagrees with the parts seen.
    ``NON_FINITE``          NaN/inf in a reported or contributed value.
    ``NEGATIVE_VALUE``      negative contribution while ``allow_negative`` is off.
    ``MISSING_AGGREGATE``   contributions exist for a metric never reported.
    ``UNSUPPORTED_AGGREGATE`` aggregate reported with zero contributions.
    ``DUPLICATE_REPORT``    the same metric was reported more than once.
    """
    report_list: Sequence[AggregateReport] = list(reports)
    contribution_list: Sequence[Contribution] = list(contributions)

    findings: List[Finding] = []
    by_metric: Dict[str, List[Contribution]] = defaultdict(list)
    for contribution in contribution_list:
        by_metric[contribution.metric].append(contribution)

    reported_by_metric: Dict[str, AggregateReport] = {}
    for report in report_list:
        if report.metric in reported_by_metric:
            findings.append(
                Finding(
                    "DUPLICATE_REPORT",
                    Severity.ERROR,
                    report.metric,
                    f"metric {report.metric!r} reported more than once "
                    f"({reported_by_metric[report.metric].value} then {report.value})",
                    {"values": [reported_by_metric[report.metric].value, report.value]},
                )
            )
        reported_by_metric[report.metric] = report

    reconciliations: List[Reconciliation] = []

    for metric in sorted(set(reported_by_metric) | set(by_metric)):
        items = by_metric.get(metric, [])
        report = reported_by_metric.get(metric)

        seen_keys: Dict[str, float] = {}
        expected = 0.0
        expected_valid = True
        for item in items:
            if not _is_finite(item.value):
                expected_valid = False
                findings.append(
                    Finding(
                        "NON_FINITE",
                        Severity.ERROR,
                        metric,
                        f"contribution {item.key!r} has non-finite value {item.value!r}",
                        {"key": item.key, "source": item.source},
                    )
                )
                continue
            if not allow_negative and item.value < 0:
                findings.append(
                    Finding(
                        "NEGATIVE_VALUE",
                        Severity.ERROR,
                        metric,
                        f"contribution {item.key!r} is negative ({item.value})",
                        {"key": item.key, "value": item.value, "source": item.source},
                    )
                )
            if item.key in seen_keys:
                findings.append(
                    Finding(
                        "DOUBLE_COUNTED",
                        Severity.ERROR,
                        metric,
                        f"contribution key {item.key!r} counted more than once",
                        {
                            "key": item.key,
                            "values": [seen_keys[item.key], item.value],
                            "source": item.source,
                        },
                    )
                )
            else:
                seen_keys[item.key] = item.value
            expected += float(item.value)

        expected_out = round(expected, 12) if expected_valid else None

        if report is None:
            findings.append(
                Finding(
                    "MISSING_AGGREGATE",
                    Severity.ERROR,
                    metric,
                    f"{len(items)} contribution(s) for metric {metric!r} but no aggregate reported",
                    {"expected": expected_out},
                )
            )
            reconciliations.append(
                Reconciliation(metric, None, expected_out, None, len(items), len(seen_keys))
            )
            continue

        if not items:
            findings.append(
                Finding(
                    "UNSUPPORTED_AGGREGATE",
                    Severity.WARNING,
                    metric,
                    f"aggregate {metric!r} reported as {report.value} with no contributions to verify",
                    {"reported": report.value},
                )
            )
            reconciliations.append(
                Reconciliation(metric, report.value, None, None, 0, 0)
            )
            continue

        if not _is_finite(report.value):
            findings.append(
                Finding(
                    "NON_FINITE",
                    Severity.ERROR,
                    metric,
                    f"reported aggregate for {metric!r} is non-finite ({report.value!r})",
                    {"reported": report.value},
                )
            )
            reconciliations.append(
                Reconciliation(metric, None, expected_out, None, len(items), len(seen_keys))
            )
            continue

        delta: Optional[float] = None
        if expected_valid:
            delta = round(float(report.value) - expected, 12)
            if not _within_tolerance(float(report.value), expected, abs_tolerance, rel_tolerance):
                findings.append(
                    Finding(
                        "SUM_MISMATCH",
                        Severity.ERROR,
                        metric,
                        f"reported {report.value} but contributions sum to {expected_out} "
                        f"(delta {delta})",
                        {"reported": report.value, "expected": expected_out, "delta": delta},
                    )
                )

        if report.component_count is not None and report.component_count != len(seen_keys):
            findings.append(
                Finding(
                    "COUNT_MISMATCH",
                    Severity.ERROR,
                    metric,
                    f"aggregate claims {report.component_count} component(s) but "
                    f"{len(seen_keys)} distinct contribution(s) were supplied",
                    {"claimed": report.component_count, "distinct_keys": len(seen_keys)},
                )
            )

        reconciliations.append(
            Reconciliation(
                metric,
                float(report.value),
                expected_out,
                delta,
                len(items),
                len(seen_keys),
            )
        )

    return AuditResult(findings=findings, reconciliations=reconciliations)
