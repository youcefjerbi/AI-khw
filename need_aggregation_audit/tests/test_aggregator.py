"""Tests for the deduplicating need aggregator."""
from __future__ import annotations

import pytest

from need_aggregation_audit import Ask, NeedAggregator, audit_asks

WATER = 46.39
FOOD = 112.47


def rebroadcast(tick: int) -> list[Ask]:
    """The two standing asks the coordinator hears again every tick."""
    return [
        Ask("city-lagos", "water", WATER, tick),
        Ask("city-lagos", "food", FOOD, tick),
    ]


def test_restated_ask_does_not_inflate_aggregate():
    aggregator = NeedAggregator(ttl_ticks=3)
    for tick in range(1, 5):
        snapshot = aggregator.ingest_tick(tick, rebroadcast(tick))
        assert snapshot.totals["water"] == pytest.approx(WATER)
        assert snapshot.totals["food"] == pytest.approx(FOOD)

    assert aggregator.series("water") == pytest.approx([WATER] * 4)
    # the sum-everything view is what produced 46.39 -> 92.78 -> ...
    assert aggregator.naive_series("water") == pytest.approx(
        [WATER, 2 * WATER, 3 * WATER, 4 * WATER]
    )


def test_distinct_agents_still_add_up():
    aggregator = NeedAggregator()
    snapshot = aggregator.ingest_tick(
        1, [Ask("city-a", "water", 10.0, 1), Ask("city-b", "water", 5.0, 1)]
    )
    assert snapshot.totals["water"] == pytest.approx(15.0)
    assert snapshot.per_agent["water"] == {"city-a": 10.0, "city-b": 5.0}
    assert snapshot.echo_ratio("water") == pytest.approx(1.0)


def test_revised_quantity_replaces_standing_ask():
    aggregator = NeedAggregator(tolerance=0.02)
    aggregator.ingest_tick(1, [Ask("city-a", "water", 100.0, 1)])
    snapshot = aggregator.ingest_tick(2, [Ask("city-a", "water", 60.0, 2)])

    assert snapshot.totals["water"] == pytest.approx(60.0)
    assert [o.classification for o in snapshot.outcomes] == ["revised"]
    assert aggregator.standing_asks[0].revisions == 1


def test_within_tolerance_counts_as_restatement():
    aggregator = NeedAggregator(tolerance=0.05)
    aggregator.ingest_tick(1, [Ask("city-a", "water", 100.0, 1)])
    snapshot = aggregator.ingest_tick(2, [Ask("city-a", "water", 102.0, 2)])

    assert [o.classification for o in snapshot.outcomes] == ["restated"]
    assert snapshot.totals["water"] == pytest.approx(102.0)
    assert aggregator.standing_asks[0].restatements == 1


def test_ask_id_beats_quantity_heuristic():
    aggregator = NeedAggregator(tolerance=0.0)
    aggregator.ingest_tick(1, [Ask("city-a", "water", 100.0, 1, ask_id="ask-1")])
    snapshot = aggregator.ingest_tick(2, [Ask("city-a", "water", 250.0, 2, ask_id="ask-1")])

    assert [o.classification for o in snapshot.outcomes] == ["restated"]
    assert snapshot.totals["water"] == pytest.approx(250.0)


def test_silent_ask_expires_after_ttl():
    aggregator = NeedAggregator(ttl_ticks=2)
    aggregator.ingest_tick(1, [Ask("city-a", "water", 30.0, 1)])
    assert aggregator.ingest_tick(3, []).totals["water"] == pytest.approx(30.0)
    snapshot = aggregator.ingest_tick(4, [])

    assert snapshot.totals == {}
    assert [s.agent_id for s in snapshot.expired] == ["city-a"]
    assert aggregator.standing_asks == []


def test_negative_quantity_rejected():
    aggregator = NeedAggregator()
    with pytest.raises(ValueError):
        aggregator.ingest_tick(1, [Ask("city-a", "water", -1.0, 1)])


def test_audit_asks_reports_inflation_and_findings():
    asks = [ask for tick in range(1, 4) for ask in rebroadcast(tick)]
    report = audit_asks(asks, ttl_ticks=3)

    assert report.fundable["water"] == pytest.approx([WATER] * 3)
    assert report.inflation("water") == pytest.approx(3.0)
    assert not report.clean
    assert "water" in report.echo_findings
    assert "fundable" in report.render()
