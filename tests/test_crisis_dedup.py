"""Tests for the self-contained crisis_dedup package."""
from __future__ import annotations

import pytest

from crisis_dedup import CrisisLedger, DedupPolicy, Resolution
from crisis_dedup.models import target_similarity

TARGETS = ["country:de", "country:fr", "country:pl"]


def test_identical_reports_collapse_onto_one_crisis():
    """The reported bug: five identical energy_shortage reports at one tick."""
    ledger = CrisisLedger(tick=902)
    outcomes = [
        ledger.report("energy_shortage", list(reversed(TARGETS)), severity=0.7)
        for _ in range(5)
    ]

    assert outcomes[0].created is True
    assert all(o.is_duplicate for o in outcomes[1:])
    assert {o.crisis.id for o in outcomes} == {outcomes[0].crisis.id}
    assert len(ledger.active()) == 1
    assert ledger.active()[0].occurrences == 5
    assert ledger.stats()["duplicates_suppressed"] == 4


def test_duplicates_do_not_inflate_pressure():
    ledger = CrisisLedger(tick=902)
    ledger.report("energy_shortage", TARGETS, severity=0.8)
    single = ledger.pressure()

    for _ in range(4):
        ledger.report("energy_shortage", TARGETS, severity=0.8)

    assert ledger.pressure()["economic_damage"] == single["economic_damage"] == 20.0
    assert ledger.pressure()["economic_damage"] < 100.0


def test_distinct_crises_are_not_merged():
    ledger = CrisisLedger(tick=10)
    a = ledger.report("energy_shortage", TARGETS, severity=0.5)
    different_kind = ledger.report("drought", TARGETS, severity=0.5)
    different_targets = ledger.report("energy_shortage", ["country:br"], severity=0.5)

    assert different_kind.created and different_targets.created
    assert len({a.crisis.id, different_kind.crisis.id, different_targets.crisis.id}) == 3
    assert len(ledger.active()) == 3


def test_report_outside_window_opens_new_crisis():
    ledger = CrisisLedger(policy=DedupPolicy(window_ticks=5, decay_per_tick=0.0), tick=18)
    first = ledger.report("energy_shortage", TARGETS, severity=0.6)
    ledger.advance(10)
    later = ledger.report("energy_shortage", TARGETS, severity=0.6)

    assert later.created is True
    assert later.crisis.id != first.crisis.id


def test_merge_takes_max_severity_and_unions_targets():
    policy = DedupPolicy(escalation_step=0.05, target_similarity_threshold=0.5)
    ledger = CrisisLedger(policy=policy, tick=1)
    ledger.report("energy_shortage", ["a", "b", "c"], severity=0.4)
    merged = ledger.report("energy_shortage", ["a", "b", "d"], severity=0.7)

    assert merged.is_duplicate
    assert merged.severity_after == pytest.approx(0.75)
    assert merged.crisis.targets == ["a", "b", "c", "d"]


def test_decay_auto_resolves_as_mitigated():
    ledger = CrisisLedger(policy=DedupPolicy(decay_per_tick=0.2, severity_floor=0.1), tick=0)
    crisis = ledger.report("drought", ["x"], severity=0.5).crisis

    closed = ledger.advance(20)

    assert crisis in closed
    assert not crisis.active
    assert crisis.resolution is Resolution.MITIGATED
    assert ledger.active() == []
    assert ledger.pressure()["economic_damage"] == 0.0


def test_max_duration_expires_crisis():
    policy = DedupPolicy(decay_per_tick=0.0, max_duration_ticks=3)
    ledger = CrisisLedger(policy=policy, tick=18)
    crisis = ledger.report("energy_shortage", TARGETS, severity=0.9).crisis

    ledger.advance(3)

    assert crisis.resolution is Resolution.EXPIRED
    assert crisis.resolved_tick == 21


def test_explicit_resolution_closes_crisis_and_duplicates():
    ledger = CrisisLedger(tick=5)
    canonical = ledger.report("earthquake", TARGETS, severity=0.9, crisis_id="c-1").crisis
    ledger.report("earthquake", TARGETS, severity=0.4, crisis_id="c-2")

    ledger.resolve("c-1", note="aid delivered")

    assert canonical.resolution is Resolution.RESOLVED
    assert canonical.resolution_note == "aid delivered"
    assert canonical.merged_ids == ["c-2"]
    dup = ledger.get("c-2")
    assert dup is not None and dup.canonical_id == "c-1"
    assert dup.resolution is Resolution.DUPLICATE
    assert ledger.active() == []


def test_resolving_a_duplicate_id_resolves_the_canonical_crisis():
    ledger = CrisisLedger(tick=5)
    canonical = ledger.report("earthquake", TARGETS, severity=0.9, crisis_id="c-1").crisis
    ledger.report("earthquake", TARGETS, severity=0.9, crisis_id="c-2")

    assert ledger.resolve("c-2") is canonical
    assert canonical.resolution is Resolution.RESOLVED


def test_resolved_crisis_does_not_absorb_new_reports():
    ledger = CrisisLedger(tick=5)
    first = ledger.report("crop_failure", ["x"], severity=0.8)
    ledger.resolve(first.crisis.id)

    again = ledger.report("crop_failure", ["x"], severity=0.8)

    assert again.created is True
    assert again.crisis.id != first.crisis.id


def test_target_similarity_and_policy_validation():
    assert target_similarity([], []) == 1.0
    assert target_similarity(["a", "b"], ["b", "a"]) == 1.0
    assert target_similarity(["a", "b"], ["b", "c"]) == pytest.approx(1 / 3)
    assert target_similarity(["a"], ["b"]) == 0.0

    with pytest.raises(ValueError):
        DedupPolicy(target_similarity_threshold=0.0)
    with pytest.raises(ValueError):
        DedupPolicy(decay_per_tick=1.0)
    with pytest.raises(ValueError):
        DedupPolicy(max_duration_ticks=0)


def test_duplicate_crisis_id_is_rejected():
    ledger = CrisisLedger(tick=0)
    ledger.report("drought", ["x"], severity=0.5, crisis_id="dup")
    with pytest.raises(ValueError):
        ledger.report("heatwave", ["y"], severity=0.5, crisis_id="dup")
