"""Simulation liveness diagnostic plus crisis de-duplication.

Self-contained, dependency-free helpers for spotting two silent failure modes
in tick-based simulations:

1. **Stalled ticks** -- the loop keeps advancing but the state is bit-identical
   tick after tick, so metrics look plausible while nothing is happening.
2. **Duplicate crises** -- the same event injected several times, which pins
   aggregate damage/duration at their caps.

>>> from sim_liveness import diagnose_run
>>> report = diagnose_run(tick_states)
>>> report.is_healthy
False
"""
from .dedup import (
    DEFAULT_IDENTITY_KEYS,
    DEFAULT_SATURATION_FIELDS,
    DedupReport,
    DuplicateGroup,
    crisis_key,
    deduplicate_crises,
)
from .diagnostic import RunDiagnostic, diagnose_run
from .flatten import flatten
from .liveness import (
    DEFAULT_IGNORED_PATHS,
    LivenessReport,
    StallSpan,
    analyze_liveness,
    state_digest,
)

__all__ = [
    "DEFAULT_IDENTITY_KEYS",
    "DEFAULT_IGNORED_PATHS",
    "DEFAULT_SATURATION_FIELDS",
    "DedupReport",
    "DuplicateGroup",
    "LivenessReport",
    "RunDiagnostic",
    "StallSpan",
    "analyze_liveness",
    "crisis_key",
    "deduplicate_crises",
    "diagnose_run",
    "flatten",
    "state_digest",
]

__version__ = "0.1.0"
