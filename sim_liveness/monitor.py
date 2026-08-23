"""Core diagnostics: turn a series of per-tick samples into liveness findings.

The module is deliberately free of any simulation-specific knowledge. A sample
is a tick number plus two flat mappings:

* ``metrics``  -- continuously varying state (welfare scores, deficit ratios,
  stock levels). These are expected to *move* while the sim is alive.
* ``counters`` -- monotonically non-decreasing activity totals (contracts
  settled, messages delivered, crises resolved). These are expected to *grow*.

Everything is evaluated over a sliding window so a long run can be monitored
online with bounded memory.
"""
from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Deque, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

DEFAULT_WINDOW = 10
DEFAULT_TOLERANCE = 1e-9


class Severity(IntEnum):
    """Ordered severity. ``>= ERROR`` means the run is not considered live."""

    INFO = 10
    WARNING = 20
    ERROR = 30
    CRITICAL = 40

    @property
    def label(self) -> str:
        return self.name


@dataclass(frozen=True)
class Sample:
    """One observation of the simulation, taken once per tick."""

    tick: int
    metrics: Mapping[str, float] = field(default_factory=dict)
    counters: Mapping[str, float] = field(default_factory=dict)

    @classmethod
    def from_record(cls, record: Mapping[str, object]) -> "Sample":
        """Build a sample from a plain dict (e.g. a JSON line).

        Accepts ``{"tick": 3, "metrics": {...}, "counters": {...}}``. Any other
        numeric top-level keys are treated as metrics, so a flat
        ``{"tick": 3, "welfare": 41.2}`` record also works.
        """
        if "tick" not in record:
            raise ValueError("record is missing required key 'tick'")
        tick = int(record["tick"])  # type: ignore[arg-type]
        metrics: Dict[str, float] = {}
        counters: Dict[str, float] = {}
        for key, value in record.items():
            if key == "tick":
                continue
            if key == "metrics" and isinstance(value, Mapping):
                metrics.update({str(k): float(v) for k, v in value.items()})
            elif key == "counters" and isinstance(value, Mapping):
                counters.update({str(k): float(v) for k, v in value.items()})
            elif isinstance(value, (int, float)) and not isinstance(value, bool):
                metrics[str(key)] = float(value)
        return cls(tick=tick, metrics=metrics, counters=counters)


@dataclass(frozen=True)
class Finding:
    """A single diagnostic result."""

    code: str
    severity: Severity
    summary: str
    detail: str = ""
    evidence: Mapping[str, object] = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "severity": self.severity.label,
            "summary": self.summary,
            "detail": self.detail,
            "evidence": dict(self.evidence),
        }


@dataclass(frozen=True)
class Diagnosis:
    """The verdict for the currently observed window."""

    findings: Sequence[Finding]
    first_tick: Optional[int]
    last_tick: Optional[int]
    samples_considered: int

    @property
    def is_live(self) -> bool:
        return not any(f.severity >= Severity.ERROR for f in self.findings)

    @property
    def worst_severity(self) -> Optional[Severity]:
        return max((f.severity for f in self.findings), default=None)

    def by_code(self, code: str) -> Optional[Finding]:
        for finding in self.findings:
            if finding.code == code:
                return finding
        return None

    @property
    def codes(self) -> List[str]:
        return [f.code for f in self.findings]

    def to_dict(self) -> dict:
        return {
            "is_live": self.is_live,
            "worst_severity": self.worst_severity.label if self.worst_severity else None,
            "tick_range": [self.first_tick, self.last_tick],
            "samples_considered": self.samples_considered,
            "findings": [f.to_dict() for f in self.findings],
        }

    def report(self) -> str:
        """Human-readable multi-line summary, safe to print to a log."""
        header = (
            f"liveness: {'LIVE' if self.is_live else 'NOT ADVANCING'} "
            f"(ticks {self.first_tick}..{self.last_tick}, "
            f"{self.samples_considered} samples)"
        )
        if not self.findings:
            return header + "\n  no findings"
        lines = [header]
        for finding in self.findings:
            lines.append(f"  [{finding.severity.label}] {finding.code}: {finding.summary}")
            if finding.detail:
                lines.append(f"      {finding.detail}")
        return "\n".join(lines)


class LivenessMonitor:
    """Sliding-window liveness detector for a ticking simulation.

    Args:
        window: number of most recent samples to reason over.
        tolerance: absolute change below which a metric counts as unchanged.
        activity_counters: counters that MUST grow inside the window. Counters
            seen in samples but not listed here are still checked for
            regressions, just not for idleness.
        expected_tick_delta: nominal tick increment; larger jumps are reported.
        min_samples: samples required before stagnation checks run.
    """

    def __init__(
        self,
        window: int = DEFAULT_WINDOW,
        tolerance: float = DEFAULT_TOLERANCE,
        activity_counters: Iterable[str] = (),
        expected_tick_delta: int = 1,
        min_samples: int = 3,
    ) -> None:
        if window < 2:
            raise ValueError("window must be >= 2")
        if tolerance < 0:
            raise ValueError("tolerance must be >= 0")
        if expected_tick_delta < 1:
            raise ValueError("expected_tick_delta must be >= 1")
        self.window = window
        self.tolerance = tolerance
        self.activity_counters: Tuple[str, ...] = tuple(activity_counters)
        self.expected_tick_delta = expected_tick_delta
        self.min_samples = max(2, min_samples)
        self._samples: Deque[Sample] = deque(maxlen=window)
        self._total_recorded = 0

    # ------------------------------------------------------------------ input

    def record(
        self,
        tick: int,
        metrics: Optional[Mapping[str, float]] = None,
        counters: Optional[Mapping[str, float]] = None,
    ) -> Sample:
        """Append one observation and return the stored sample."""
        sample = Sample(
            tick=int(tick),
            metrics=dict(metrics or {}),
            counters=dict(counters or {}),
        )
        self._samples.append(sample)
        self._total_recorded += 1
        return sample

    def record_sample(self, sample: Sample) -> Sample:
        self._samples.append(sample)
        self._total_recorded += 1
        return sample

    @property
    def samples(self) -> List[Sample]:
        return list(self._samples)

    @property
    def total_recorded(self) -> int:
        return self._total_recorded

    def reset(self) -> None:
        self._samples.clear()
        self._total_recorded = 0

    # ----------------------------------------------------------------- queries

    def ticks_since_change(self, metric: str) -> Optional[int]:
        """How many ticks the metric has held its latest value (window-bounded).

        Returns ``None`` when the metric is absent or only seen once.
        """
        series = [(s.tick, s.metrics[metric]) for s in self._samples if metric in s.metrics]
        if len(series) < 2:
            return None
        latest_tick, latest_value = series[-1]
        oldest_unchanged_tick = latest_tick
        for tick, value in reversed(series[:-1]):
            if abs(value - latest_value) > self.tolerance:
                break
            oldest_unchanged_tick = tick
        return latest_tick - oldest_unchanged_tick

    # --------------------------------------------------------------- diagnosis

    def diagnose(self) -> Diagnosis:
        samples = list(self._samples)
        findings: List[Finding] = []
        first_tick = samples[0].tick if samples else None
        last_tick = samples[-1].tick if samples else None

        if len(samples) < self.min_samples:
            findings.append(
                Finding(
                    code="INSUFFICIENT_DATA",
                    severity=Severity.INFO,
                    summary=f"only {len(samples)} sample(s) recorded, need {self.min_samples}",
                    detail="Record more ticks before trusting the liveness verdict.",
                    evidence={"samples": len(samples), "min_samples": self.min_samples},
                )
            )
            return Diagnosis(findings, first_tick, last_tick, len(samples))

        findings.extend(self._check_invalid_metrics(samples))
        clock_findings, clock_advanced = self._check_clock(samples)
        findings.extend(clock_findings)
        if clock_advanced:
            findings.extend(self._check_metric_stagnation(samples))
        findings.extend(self._check_counters(samples, clock_advanced))
        findings.sort(key=lambda f: (-f.severity, f.code))
        return Diagnosis(findings, first_tick, last_tick, len(samples))

    # ------------------------------------------------------------------ checks

    def _check_invalid_metrics(self, samples: Sequence[Sample]) -> List[Finding]:
        bad = sorted(
            {
                name
                for sample in samples
                for name, value in sample.metrics.items()
                if not math.isfinite(value)
            }
        )
        if not bad:
            return []
        return [
            Finding(
                code="INVALID_METRIC",
                severity=Severity.ERROR,
                summary=f"{len(bad)} metric(s) contain NaN/inf values",
                detail="Non-finite metrics break scoring and can silently freeze updates: "
                + ", ".join(bad),
                evidence={"metrics": bad},
            )
        ]

    def _check_clock(self, samples: Sequence[Sample]) -> Tuple[List[Finding], bool]:
        ticks = [s.tick for s in samples]
        deltas = [b - a for a, b in zip(ticks, ticks[1:])]
        findings: List[Finding] = []

        if any(d < 0 for d in deltas):
            findings.append(
                Finding(
                    code="TICK_REGRESSION",
                    severity=Severity.ERROR,
                    summary="tick numbers decreased inside the window",
                    detail="The clock went backwards; samples are out of order or the "
                    "world was reset mid-run.",
                    evidence={"ticks": ticks},
                )
            )
        if all(d == 0 for d in deltas):
            findings.append(
                Finding(
                    code="CLOCK_STALLED",
                    severity=Severity.CRITICAL,
                    summary=f"tick stuck at {ticks[-1]} across {len(samples)} samples",
                    detail="The tick loop is not running: check that the scheduler task "
                    "is alive and not blocked on an await or an exception.",
                    evidence={"tick": ticks[-1], "samples": len(samples)},
                )
            )
            return findings, False

        skips = [d for d in deltas if d > self.expected_tick_delta]
        if skips:
            findings.append(
                Finding(
                    code="TICK_SKIP",
                    severity=Severity.WARNING,
                    summary=f"{len(skips)} tick gap(s) larger than {self.expected_tick_delta}",
                    detail="Ticks were skipped or samples were dropped; largest gap "
                    f"was {max(skips)}.",
                    evidence={"gaps": skips, "expected_tick_delta": self.expected_tick_delta},
                )
            )
        return findings, True

    def _metric_spans(self, samples: Sequence[Sample]) -> Dict[str, float]:
        spans: Dict[str, float] = {}
        for name in {n for s in samples for n in s.metrics}:
            values = [s.metrics[name] for s in samples if name in s.metrics]
            finite = [v for v in values if math.isfinite(v)]
            if len(finite) < 2:
                continue
            spans[name] = max(finite) - min(finite)
        return spans

    def _check_metric_stagnation(self, samples: Sequence[Sample]) -> List[Finding]:
        spans = self._metric_spans(samples)
        if not spans:
            return [
                Finding(
                    code="NO_METRICS",
                    severity=Severity.WARNING,
                    summary="no comparable metrics were recorded",
                    detail="Liveness cannot be judged from tick numbers alone; record at "
                    "least one welfare or deficit metric per tick.",
                )
            ]
        frozen = sorted(name for name, span in spans.items() if span <= self.tolerance)
        tick_span = samples[-1].tick - samples[0].tick
        if len(frozen) == len(spans):
            return [
                Finding(
                    code="STATE_FROZEN",
                    severity=Severity.CRITICAL,
                    summary=(
                        f"tick advanced {tick_span} with zero change in all "
                        f"{len(spans)} metric(s)"
                    ),
                    detail="The clock runs but nothing mutates world state. Likely causes: "
                    "agent actions are computed and then discarded, contracts never "
                    "settle, or the tick handler swallows exceptions before applying "
                    "effects.",
                    evidence={"metrics": frozen, "tick_span": tick_span},
                )
            ]
        if frozen:
            return [
                Finding(
                    code="METRIC_FROZEN",
                    severity=Severity.WARNING,
                    summary=f"{len(frozen)}/{len(spans)} metric(s) never changed",
                    detail="These metrics are flat while others move, which usually means "
                    "one subsystem is inert: " + ", ".join(frozen),
                    evidence={"metrics": frozen, "tick_span": tick_span},
                )
            ]
        return []

    def _check_counters(
        self, samples: Sequence[Sample], clock_advanced: bool
    ) -> List[Finding]:
        findings: List[Finding] = []
        seen = {n for s in samples for n in s.counters}

        regressed = sorted(
            name
            for name in seen
            if _is_decreasing([s.counters[name] for s in samples if name in s.counters])
        )
        if regressed:
            findings.append(
                Finding(
                    code="COUNTER_REGRESSION",
                    severity=Severity.ERROR,
                    summary=f"{len(regressed)} activity counter(s) decreased",
                    detail="Cumulative counters must never shrink; a reset or double "
                    "bookkeeping is likely: " + ", ".join(regressed),
                    evidence={"counters": regressed},
                )
            )

        missing = sorted(name for name in self.activity_counters if name not in seen)
        if missing:
            findings.append(
                Finding(
                    code="COUNTER_MISSING",
                    severity=Severity.WARNING,
                    summary=f"{len(missing)} expected counter(s) never reported",
                    detail="Requested activity counters absent from all samples: "
                    + ", ".join(missing),
                    evidence={"counters": missing},
                )
            )

        idle = []
        for name in self.activity_counters:
            values = [s.counters[name] for s in samples if name in s.counters]
            if len(values) >= 2 and abs(values[-1] - values[0]) <= self.tolerance:
                idle.append(name)
        if idle:
            findings.append(
                Finding(
                    code="ACTIVITY_IDLE",
                    severity=Severity.CRITICAL if clock_advanced else Severity.WARNING,
                    summary=f"{len(idle)} activity counter(s) did not grow over the window",
                    detail="No work was completed while the sim ran: "
                    + ", ".join(sorted(idle)),
                    evidence={
                        "counters": sorted(idle),
                        "tick_span": samples[-1].tick - samples[0].tick,
                    },
                )
            )
        return findings


def _is_decreasing(values: Sequence[float]) -> bool:
    return any(b < a for a, b in zip(values, values[1:]))


def diagnose_series(samples: Iterable[Sample], **kwargs) -> Diagnosis:
    """One-shot diagnosis of an existing series of samples.

    The monitor window defaults to the length of the series so nothing is
    dropped; pass ``window=`` explicitly to look at the tail only.
    """
    samples = list(samples)
    kwargs.setdefault("window", max(2, len(samples)))
    monitor = LivenessMonitor(**kwargs)
    for sample in samples:
        monitor.record_sample(sample)
    return monitor.diagnose()


def diagnose_records(records: Iterable[Mapping[str, object]], **kwargs) -> Diagnosis:
    """Same as :func:`diagnose_series` but for plain dicts / JSON lines."""
    return diagnose_series((Sample.from_record(r) for r in records), **kwargs)
