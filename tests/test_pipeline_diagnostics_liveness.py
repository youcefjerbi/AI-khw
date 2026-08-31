from pipeline_diagnostics import (
    Deduplicator,
    LivenessMonitor,
    Verdict,
    diagnose_sequence,
    fingerprint,
)


def test_progressing_sequence_is_live():
    report = diagnose_sequence([{"tick": i, "welfare": 50 + i} for i in range(5)])
    assert report.live
    assert report.distinct_states == 5
    assert report.first_stall_step is None


def test_fixed_point_is_detected_at_first_repeat():
    states = [{"welfare": 10}, {"welfare": 20}, {"welfare": 20}, {"welfare": 20}]
    report = diagnose_sequence(states)
    assert report.verdict == Verdict.STALLED
    assert report.first_stall_step == 3
    assert "fixed point" in report.summary()


def test_cycle_is_distinguished_from_fixed_point():
    states = [{"s": "a"}, {"s": "b"}, {"s": "a"}, {"s": "b"}]
    report = diagnose_sequence(states)
    assert report.verdict == Verdict.CYCLE
    assert (report.first_stall_step, report.cycle_length) == (3, 2)


def test_fingerprint_ignores_key_order_and_float_noise():
    assert fingerprint({"a": 1, "b": 2}) == fingerprint({"b": 2, "a": 1})
    assert fingerprint({"x": 1.0}) == fingerprint({"x": 1.0 + 1e-12})
    assert fingerprint({"x": 1.0}) != fingerprint({"x": 1.5})


def test_monitor_tolerates_custom_stall_threshold_and_explicit_steps():
    monitor = LivenessMonitor(stall_threshold=3)
    verdicts = [monitor.observe({"v": 1}, step=100 + i).verdict for i in range(3)]
    assert verdicts == [Verdict.PROGRESSING, Verdict.PROGRESSING, Verdict.STALLED]
    assert monitor.distinct_states == 1


def test_deduplicator_suppresses_repeats_and_reports_stats():
    dedup = Deduplicator(window=8)
    events = ["e1", "e2", "e1", "e3", "e2"]
    assert list(dedup.filter(events)) == ["e1", "e2", "e3"]
    assert dedup.stats()["duplicates"] == 2
    assert dedup.duplicate_counts() == {"e1": 2, "e2": 2}
    assert dedup.seen("e1") and not dedup.seen("e9")


def test_deduplicator_window_evicts_oldest_keys():
    dedup = Deduplicator(window=2)
    for key in ["a", "b", "c"]:
        dedup.add(key)
    assert dedup.add("a") is True  # "a" fell out of the window
    assert dedup.stats()["tracked_keys"] == 2


def test_deduplicator_filter_with_key_function():
    dedup = Deduplicator()
    items = [{"id": 1, "n": "x"}, {"id": 1, "n": "x-retry"}, {"id": 2, "n": "y"}]
    kept = list(dedup.filter(items, key=lambda item: item["id"]))
    assert [item["n"] for item in kept] == ["x", "y"]
