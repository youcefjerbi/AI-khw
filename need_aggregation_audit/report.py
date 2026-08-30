"""End-to-end audit: replay a log of asks, compare fundable vs echoed demand."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Sequence

from need_aggregation_audit.aggregator import (
    AggregateSnapshot,
    Ask,
    NeedAggregator,
)
from need_aggregation_audit.echo import EchoFinding, audit_series

__all__ = ["AuditReport", "audit_asks", "asks_from_records"]


@dataclass
class AuditReport:
    ticks: List[int] = field(default_factory=list)
    fundable: Dict[str, List[float]] = field(default_factory=dict)
    naive: Dict[str, List[float]] = field(default_factory=dict)
    echo_findings: Dict[str, List[EchoFinding]] = field(default_factory=dict)
    snapshots: List[AggregateSnapshot] = field(default_factory=list)

    @property
    def clean(self) -> bool:
        return not self.echo_findings

    def inflation(self, resource: str) -> float:
        """Peak naive/fundable ratio for a resource across the audited ticks."""
        pairs = zip(self.naive.get(resource, []), self.fundable.get(resource, []))
        ratios = [naive / fundable for naive, fundable in pairs if fundable > 0.0]
        return max(ratios) if ratios else 1.0

    def to_dict(self) -> Dict[str, object]:
        return {
            "ticks": self.ticks,
            "fundable": self.fundable,
            "naive": self.naive,
            "inflation": {r: self.inflation(r) for r in self.fundable},
            "echo_findings": {
                resource: [f.to_dict() for f in findings]
                for resource, findings in self.echo_findings.items()
            },
        }

    def render(self) -> str:
        lines = [f"need-aggregation audit over {len(self.ticks)} tick(s)"]
        for resource in sorted(self.fundable):
            fundable = self.fundable[resource]
            naive = self.naive.get(resource, [])
            lines.append(
                f"  {resource}: fundable {_fmt(fundable)} | "
                f"as-echoed {_fmt(naive)} | peak inflation {self.inflation(resource):.2f}x"
            )
        if self.clean:
            lines.append("  no echo artefacts detected in the echoed series")
        else:
            for resource in sorted(self.echo_findings):
                for finding in self.echo_findings[resource]:
                    lines.append(
                        f"  [{resource}] tick {self.ticks[finding.index]} "
                        f"{finding.kind}: {finding.detail}"
                    )
        return "\n".join(lines)


def _fmt(series: Sequence[float]) -> str:
    return "[" + ", ".join(f"{v:.2f}" for v in series) + "]"


def asks_from_records(records: Iterable[Dict[str, object]]) -> List[Ask]:
    """Build `Ask`s from plain dicts (e.g. JSON message-bus payloads)."""
    asks: List[Ask] = []
    for record in records:
        asks.append(
            Ask(
                agent_id=str(record["agent_id"]),
                resource=str(record["resource"]),
                quantity=float(record["quantity"]),  # type: ignore[arg-type]
                tick=int(record["tick"]),  # type: ignore[arg-type]
                ask_id=None if record.get("ask_id") is None else str(record["ask_id"]),
                urgency=float(record.get("urgency", 0.5)),  # type: ignore[arg-type]
            )
        )
    return asks


def audit_asks(
    asks: Iterable[Ask], *, ttl_ticks: int = 3, tolerance: float = 0.02
) -> AuditReport:
    """Replay `asks` tick by tick and report fundable demand next to the echo."""
    by_tick: Dict[int, List[Ask]] = {}
    for ask in asks:
        by_tick.setdefault(ask.tick, []).append(ask)

    aggregator = NeedAggregator(ttl_ticks=ttl_ticks, tolerance=tolerance)
    report = AuditReport()
    for tick in sorted(by_tick):
        report.snapshots.append(aggregator.ingest_tick(tick, by_tick[tick]))
        report.ticks.append(tick)

    resources = sorted({ask.resource for asks_ in by_tick.values() for ask in asks_})
    report.fundable = {r: aggregator.series(r) for r in resources}
    report.naive = {r: aggregator.naive_series(r) for r in resources}
    report.echo_findings = audit_series(report.naive)
    return report
