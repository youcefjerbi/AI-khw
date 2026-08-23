import json

from sim_liveness import LivenessMonitor, Sample, Severity, diagnose_records
from sim_liveness.__main__ import main as cli_main


def make_monitor(**kwargs) -> LivenessMonitor:
    kwargs.setdefault("window", 6)
    kwargs.setdefault("activity_counters", ("contracts_settled",))
    return LivenessMonitor(**kwargs)


def test_healthy_run_is_live():
    monitor = make_monitor()
    for tick in range(1, 7):
        monitor.record(
            tick=tick,
            metrics={"welfare": 40.0 + tick, "water_deficit": 0.5 - 0.01 * tick},
            counters={"contracts_settled": tick * 2},
        )
    diagnosis = monitor.diagnose()
    assert diagnosis.is_live
    assert diagnosis.findings == []
    assert diagnosis.report().startswith("liveness: LIVE")


def test_advancing_tick_with_frozen_state_is_flagged():
    """The reported bug: tick moves but no welfare/deficit component changes."""
    monitor = make_monitor()
    for tick in range(806, 812):
        monitor.record(
            tick=tick,
            metrics={"welfare": 41.5, "water_deficit": 0.32},
            counters={"contracts_settled": 0},
        )
    diagnosis = monitor.diagnose()

    assert not diagnosis.is_live
    assert diagnosis.worst_severity is Severity.CRITICAL
    assert diagnosis.codes == ["ACTIVITY_IDLE", "STATE_FROZEN"]

    frozen = diagnosis.by_code("STATE_FROZEN")
    assert frozen is not None
    assert frozen.evidence["tick_span"] == 5
    assert frozen.evidence["metrics"] == ["water_deficit", "welfare"]
    assert diagnosis.by_code("ACTIVITY_IDLE").evidence["counters"] == ["contracts_settled"]
    assert monitor.ticks_since_change("welfare") == 5


def test_stalled_clock_is_reported_without_state_findings():
    monitor = make_monitor(activity_counters=())
    for _ in range(4):
        monitor.record(tick=60, metrics={"welfare": 41.5})
    diagnosis = monitor.diagnose()
    assert diagnosis.codes == ["CLOCK_STALLED"]
    assert diagnosis.by_code("CLOCK_STALLED").evidence == {"tick": 60, "samples": 4}


def test_partial_stagnation_is_a_warning_not_a_failure():
    monitor = make_monitor()
    for tick in range(1, 7):
        monitor.record(
            tick=tick,
            metrics={"welfare": 40.0 + tick, "water_deficit": 0.32},
            counters={"contracts_settled": tick},
        )
    diagnosis = monitor.diagnose()
    assert diagnosis.is_live  # warnings alone must not trip the alert
    assert diagnosis.codes == ["METRIC_FROZEN"]
    assert diagnosis.by_code("METRIC_FROZEN").evidence["metrics"] == ["water_deficit"]


def test_tick_skips_counter_regression_and_nan_metrics():
    monitor = make_monitor()
    monitor.record(tick=1, metrics={"welfare": 40.0}, counters={"contracts_settled": 5})
    monitor.record(tick=9, metrics={"welfare": 41.0}, counters={"contracts_settled": 7})
    monitor.record(tick=10, metrics={"welfare": float("nan")}, counters={"contracts_settled": 6})
    diagnosis = monitor.diagnose()
    assert set(diagnosis.codes) == {"INVALID_METRIC", "COUNTER_REGRESSION", "TICK_SKIP"}
    assert not diagnosis.is_live
    assert diagnosis.by_code("TICK_SKIP").evidence["gaps"] == [8]


def test_insufficient_data_is_informational_only():
    monitor = make_monitor()
    monitor.record(tick=1, metrics={"welfare": 40.0})
    diagnosis = monitor.diagnose()
    assert diagnosis.is_live
    assert diagnosis.codes == ["INSUFFICIENT_DATA"]
    assert monitor.ticks_since_change("welfare") is None


def test_window_only_keeps_recent_samples():
    monitor = LivenessMonitor(window=3)
    for tick in range(1, 4):
        monitor.record(tick=tick, metrics={"welfare": float(tick)})
    for tick in range(4, 7):
        monitor.record(tick=tick, metrics={"welfare": 9.0})
    assert monitor.total_recorded == 6
    assert [s.tick for s in monitor.samples] == [4, 5, 6]
    assert monitor.diagnose().codes == ["STATE_FROZEN"]


def test_flat_records_and_tolerance():
    records = [{"tick": t, "welfare": 40.0 + t * 1e-6} for t in range(1, 5)]
    assert diagnose_records(records).is_live
    assert diagnose_records(records, tolerance=1e-3).codes == ["STATE_FROZEN"]


def test_sample_from_record_splits_metrics_and_counters():
    sample = Sample.from_record(
        {"tick": 7, "welfare": 41.0, "counters": {"contracts_settled": 3}, "label": "x"}
    )
    assert sample == Sample(tick=7, metrics={"welfare": 41.0}, counters={"contracts_settled": 3})


def test_cli_exits_nonzero_on_frozen_trace(tmp_path, capsys):
    trace = tmp_path / "trace.jsonl"
    trace.write_text(
        "\n".join(
            json.dumps({"tick": t, "welfare": 41.5, "counters": {"contracts_settled": 0}})
            for t in range(1, 5)
        ),
        encoding="utf-8",
    )
    assert cli_main([str(trace), "--counter", "contracts_settled", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["is_live"] is False
    assert {f["code"] for f in payload["findings"]} == {"STATE_FROZEN", "ACTIVITY_IDLE"}
