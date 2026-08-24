"""Crisis de-duplication and resolution mechanism.

Self-contained, dependency-free module: drop the `crisis_dedup/` package into
any repo and use `CrisisLedger` as the single place crises are opened,
merged and closed.
"""
from crisis_dedup.ledger import CrisisLedger, DedupPolicy, MergeOutcome
from crisis_dedup.models import Crisis, Resolution

__all__ = [
    "Crisis",
    "CrisisLedger",
    "DedupPolicy",
    "MergeOutcome",
    "Resolution",
]
