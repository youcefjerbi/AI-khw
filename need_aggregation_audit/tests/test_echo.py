"""Tests for echo detection on an aggregate demand series."""
from __future__ import annotations

from need_aggregation_audit import audit_series, detect_echo


def test_doubling_flip_flop_is_flagged():
    findings = detect_echo([46.39, 92.78, 46.39, 92.78])
    kinds = {f.kind for f in findings}

    assert "multiple" in kinds and "oscillation" in kinds
    assert all(f.multiplier == 2.0 for f in findings)


def test_organic_growth_is_not_flagged():
    assert detect_echo([46.39, 51.02, 58.71, 55.30]) == []


def test_zero_start_and_flat_series_are_ignored():
    assert detect_echo([0.0, 12.0, 12.0]) == []
    assert detect_echo([12.0, 12.0, 12.0]) == []


def test_exact_tripling_reports_multiplier():
    findings = detect_echo([10.0, 30.0])

    assert [f.kind for f in findings] == ["multiple"]
    assert findings[0].multiplier == 3.0
    assert findings[0].index == 1


def test_audit_series_keeps_only_dirty_resources():
    results = audit_series(
        {"water": [46.39, 92.78], "food": [112.47, 118.02, 121.9]}
    )

    assert set(results) == {"water"}
