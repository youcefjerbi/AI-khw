"""pipeline_diagnostics -- two dependency-free diagnostics for iterative pipelines.

* ``aggregation_audit``: reconcile reported aggregate metrics against the
  component contributions that are supposed to add up to them (catches
  double-counting, dropped components and silent drift).
* ``liveness``: detect fixed points, cycles and duplicate work in a stream of
  state snapshots.

Both halves are stdlib-only and importable independently, so this package can
be copied into any repository as-is.
"""
from pipeline_diagnostics.aggregation_audit import (
    AggregateReport,
    AuditResult,
    Contribution,
    Finding,
    Reconciliation,
    audit_aggregation,
)
from pipeline_diagnostics.liveness import (
    Deduplicator,
    LivenessMonitor,
    LivenessReport,
    LivenessStatus,
    Verdict,
    diagnose_sequence,
    fingerprint,
)

__all__ = [
    "AggregateReport",
    "AuditResult",
    "Contribution",
    "Finding",
    "Reconciliation",
    "audit_aggregation",
    "Deduplicator",
    "LivenessMonitor",
    "LivenessReport",
    "LivenessStatus",
    "Verdict",
    "diagnose_sequence",
    "fingerprint",
]

__version__ = "0.1.0"
