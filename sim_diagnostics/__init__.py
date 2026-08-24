"""Simulation liveness/advance diagnostics and contract settlement repair.

Self-contained, stdlib-only. Works on plain dicts / simple records so it can
be dropped into any tick-based simulation repo.
"""
from sim_diagnostics.liveness import (
    DuplicateEventGroup,
    LivenessMonitor,
    LivenessReport,
    Stall,
    TickJump,
    TickRecord,
    analyze_liveness,
    detect_duplicate_events,
    detect_stalls,
    detect_tick_jumps,
    hash_state,
)
from sim_diagnostics.settlement import (
    Finding,
    Repair,
    SettlementReport,
    apply_repairs,
    audit_contracts,
)

__all__ = [
    "TickRecord",
    "Stall",
    "TickJump",
    "DuplicateEventGroup",
    "LivenessReport",
    "LivenessMonitor",
    "hash_state",
    "detect_stalls",
    "detect_tick_jumps",
    "detect_duplicate_events",
    "analyze_liveness",
    "Finding",
    "Repair",
    "SettlementReport",
    "audit_contracts",
    "apply_repairs",
]
