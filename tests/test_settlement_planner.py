import pytest

from civilization_os.settlement import Deficit, SupplyQuote, plan_settlement


def test_budget_flows_to_highest_priority_per_capital():
    plan = plan_settlement(
        budget=100.0,
        deficits=[
            Deficit("water", quantity=50, priority=10),
            Deficit("semiconductors", quantity=50, priority=1),
        ],
        quotes=[
            SupplyQuote("aqua_co", "water", quantity=50, price_per_unit=2.0),
            SupplyQuote("fab_co", "semiconductors", quantity=50, price_per_unit=1.0),
        ],
    )
    assert plan.procured == {"water": 50.0}
    assert plan.capital_committed == 100.0
    assert plan.unmet == {"semiconductors": 50.0}


def test_cheapest_supplier_first_and_partial_fill_within_budget():
    plan = plan_settlement(
        budget=30.0,
        deficits=[Deficit("food", quantity=20)],
        quotes=[
            SupplyQuote("pricey", "food", quantity=20, price_per_unit=5.0),
            SupplyQuote("cheap", "food", quantity=10, price_per_unit=1.0),
        ],
    )
    assert [(c.supplier, c.quantity) for c in plan.contracts] == [
        ("cheap", 10.0),
        ("pricey", 4.0),
    ]
    assert plan.capital_unspent == 0.0
    assert plan.unmet == {"food": 6.0}


def test_lot_sizes_and_reserve_are_respected():
    plan = plan_settlement(
        budget=100.0,
        deficits=[Deficit("semiconductors", quantity=9)],
        quotes=[SupplyQuote("fab_co", "semiconductors", 9, price_per_unit=1.0, lot_size=4.0)],
        reserve=40.0,
    )
    assert plan.procured == {"semiconductors": 8.0}
    assert plan.capital_unspent == 92.0


def test_zero_budget_leaves_every_deficit_unmet():
    plan = plan_settlement(
        budget=0.0,
        deficits=[Deficit("water", quantity=5)],
        quotes=[SupplyQuote("aqua_co", "water", 5, price_per_unit=1.0)],
    )
    assert plan.contracts == []
    assert plan.unmet == {"water": 5.0}


def test_invalid_inputs_rejected():
    with pytest.raises(ValueError):
        Deficit("water", quantity=0)
    with pytest.raises(ValueError):
        SupplyQuote("aqua_co", "water", quantity=1, price_per_unit=0)
    with pytest.raises(ValueError):
        plan_settlement(budget=-1, deficits=[], quotes=[])
