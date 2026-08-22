import pytest

from clearing_house import ClearingHouse, Need, Surplus, size_offer
from clearing_house.engine import clear_from_stocks


def test_transfers_are_sized_to_the_announced_gap_not_to_stock():
    report = ClearingHouse().clear(
        [Need("sahel", "water", 30)],
        [Surplus("canada", "water", 100)],
    )
    assert [t.to_dict()["quantity"] for t in report.transfers] == [30.0]
    assert report.cleared_volume == pytest.approx(30.0)
    assert report.unmet == {}
    assert report.unused == {("canada", "water"): pytest.approx(70.0)}
    # broadcast baseline would have offered min(100, 30) from canada => no waste here
    assert report.waste_avoided == pytest.approx(0.0)


def test_broadcast_waste_is_quantified_when_many_providers_could_offer():
    needs = [Need("sahel", "water", 40)]
    surpluses = [Surplus("canada", "water", 100), Surplus("norway", "water", 50)]
    report = ClearingHouse().clear(needs, surpluses)

    assert report.cleared_volume == pytest.approx(40.0)
    # both providers would have broadcast 40 each; only 40 total is absorbable
    assert report.broadcast_offer_volume == pytest.approx(80.0)
    assert report.waste_avoided == pytest.approx(40.0)
    assert report.waste_ratio == pytest.approx(0.5)


def test_no_provider_is_double_committed_across_needs():
    report = ClearingHouse().clear(
        [Need("a", "food", 60), Need("b", "food", 60)],
        [Surplus("c", "food", 100)],
    )
    shipped = sum(t.quantity for t in report.transfers if t.provider == "c")
    assert shipped == pytest.approx(100.0)
    assert report.unmet == {("b", "food"): pytest.approx(20.0)}
    assert report.unused == {}


def test_priority_policy_serves_high_priority_need_first():
    report = ClearingHouse(policy="priority").clear(
        [Need("low", "energy", 50), Need("high", "energy", 50, priority=3.0)],
        [Surplus("grid", "energy", 50)],
    )
    assert [(t.receiver, t.quantity) for t in report.transfers] == [("high", 50.0)]
    assert report.unmet == {("low", "energy"): pytest.approx(50.0)}


def test_proportional_policy_splits_scarce_supply_by_deficit_and_priority():
    report = ClearingHouse(policy="proportional").clear(
        [Need("a", "energy", 60), Need("b", "energy", 40)],
        [Surplus("grid", "energy", 50)],
    )
    got = {t.receiver: t.quantity for t in report.transfers}
    assert got["a"] == pytest.approx(30.0)
    assert got["b"] == pytest.approx(20.0)
    assert report.cleared_volume == pytest.approx(50.0)


def test_reserve_and_cost_shape_which_surplus_is_drawn():
    report = ClearingHouse().clear(
        [Need("a", "capital", 30)],
        [
            Surplus("expensive", "capital", 100, cost=5.0),
            Surplus("cheap", "capital", 40, reserve=25, cost=0.1),
        ],
    )
    drawn = {t.provider: t.quantity for t in report.transfers}
    assert drawn == {"cheap": pytest.approx(15.0), "expensive": pytest.approx(15.0)}


def test_min_transfer_suppresses_dust_and_min_useful_vetoes_partial_fill():
    dust = ClearingHouse(min_transfer=5.0).clear(
        [Need("a", "water", 30)],
        [Surplus("big", "water", 28), Surplus("tiny", "water", 1)],
    )
    assert {t.provider for t in dust.transfers} == {"big"}
    assert dust.unused == {("tiny", "water"): pytest.approx(1.0)}

    veto = ClearingHouse().clear(
        [Need("a", "vaccine", 100, min_useful=50)],
        [Surplus("lab", "vaccine", 20)],
    )
    assert veto.transfers == []
    assert veto.unmet == {("a", "vaccine"): pytest.approx(100.0)}
    assert veto.unused == {("lab", "vaccine"): pytest.approx(20.0)}


def test_agent_does_not_ship_to_itself_and_other_resources_are_independent():
    report = ClearingHouse().clear(
        [Need("a", "water", 10), Need("a", "food", 5)],
        [Surplus("a", "water", 50), Surplus("b", "water", 4), Surplus("b", "food", 5)],
    )
    assert all(t.provider != t.receiver for t in report.transfers)
    assert report.unmet == {("a", "water"): pytest.approx(6.0)}
    assert {(t.provider, t.resource, t.quantity) for t in report.transfers} == {
        ("b", "water", 4.0),
        ("b", "food", 5.0),
    }


def test_size_offer_respects_gap_commitments_and_floor():
    assert size_offer(30, 100) == pytest.approx(30.0)
    assert size_offer(30, 10) == pytest.approx(10.0)
    assert size_offer(30, 100, already_committed=25) == pytest.approx(5.0)
    assert size_offer(30, 100, already_committed=30) == 0.0
    assert size_offer(30, 100, already_committed=28, min_transfer=5) == 0.0
    with pytest.raises(ValueError):
        size_offer(-1, 10)


def test_clear_from_stocks_derives_needs_and_surpluses_from_baselines():
    report = clear_from_stocks({
        "canada": {"water": {"stock": 120, "baseline": 100}},
        "sahel": {"water": {"stock": 70, "baseline": 100}},
    })
    assert [t.to_dict() for t in report.transfers] == [
        {"provider": "canada", "receiver": "sahel", "resource": "water", "quantity": 20.0}
    ]
    assert report.unmet == {("sahel", "water"): pytest.approx(10.0)}
    assert report.to_dict()["cleared_volume"] == pytest.approx(20.0)


def test_invalid_inputs_are_rejected():
    with pytest.raises(ValueError):
        ClearingHouse(policy="lottery")
    with pytest.raises(ValueError):
        Need("a", "water", -5)
    with pytest.raises(ValueError):
        Surplus("a", "water", 10, reserve=-1)
