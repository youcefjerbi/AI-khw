"""Coordinator need-aggregation audit.

Turns a stream of re-broadcast agent asks into fundable demand (one standing ask
per agent+resource) and flags echo artefacts -- exact-multiple jumps and X/2X
flip-flops -- in an aggregate series.
"""
from need_aggregation_audit.aggregator import (
    AggregateSnapshot,
    Ask,
    AskOutcome,
    NeedAggregator,
    StandingAsk,
)
from need_aggregation_audit.echo import EchoFinding, audit_series, detect_echo
from need_aggregation_audit.report import AuditReport, asks_from_records, audit_asks

__all__ = [
    "AggregateSnapshot",
    "Ask",
    "AskOutcome",
    "AuditReport",
    "EchoFinding",
    "NeedAggregator",
    "StandingAsk",
    "asks_from_records",
    "audit_asks",
    "audit_series",
    "detect_echo",
]
