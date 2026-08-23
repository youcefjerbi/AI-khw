"""Simulation liveness / advance diagnostics.

A dependency-free helper that answers one question: *is this simulation
actually progressing, or is the clock advancing over a frozen world?*

Drop the ``sim_liveness`` package into any repo and feed it one sample per
tick::

    from sim_liveness import LivenessMonitor

    monitor = LivenessMonitor(window=10, activity_counters=("contracts_settled",))
    for tick in run():
        monitor.record(
            tick=tick.number,
            metrics={"welfare": tick.welfare, "water_deficit": tick.water_deficit},
            counters={"contracts_settled": tick.settled_total},
        )
    diagnosis = monitor.diagnose()
    if not diagnosis.is_live:
        print(diagnosis.report())
"""
from sim_liveness.monitor import (
    Diagnosis,
    Finding,
    LivenessMonitor,
    Sample,
    Severity,
    diagnose_records,
    diagnose_series,
)

__all__ = [
    "Diagnosis",
    "Finding",
    "LivenessMonitor",
    "Sample",
    "Severity",
    "diagnose_records",
    "diagnose_series",
]
