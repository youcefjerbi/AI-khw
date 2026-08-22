import pytest

from civilization_os.settlement import (
    ContractState,
    Deficit,
    SettlementEngine,
    SettlementError,
    SupplyQuote,
)

QUOTES = [
    SupplyQuote("aqua_co", "water", quantity=100, price_per_unit=2.0),
    SupplyQuote("agri_co", "food", quantity=50, price_per_unit=3.0),
]
DEFICITS = [Deficit("water", 100, priority=2), Deficit("food", 50, priority=1)]


def test_full_delivery_converts_capital_into_inventory():
    engine = SettlementEngine(capital=350.0)
    contracts = engine.commit(engine.plan(DEFICITS, QUOTES))
    assert engine.capital == 0.0
    assert engine.escrow == 350.0

    for contract in contracts:
        engine.confirm_delivery(contract.contract_id, contract.quantity)

    assert engine.inventory == {"water": 100.0, "food": 50.0}
    assert engine.escrow == 0.0
    assert engine.capital == 0.0
    assert engine.paid_out == {"aqua_co": 200.0, "agri_co": 150.0}
    assert all(c.state is ContractState.SETTLED for c in contracts)


def test_short_delivery_refunds_the_shortfall():
    engine = SettlementEngine(capital=200.0)
    (contract,) = engine.commit(
        engine.plan([Deficit("water", 100)], [QUOTES[0]])
    )
    engine.confirm_delivery(contract.contract_id, 40.0)

    assert contract.state is ContractState.PARTIALLY_SETTLED
    assert engine.inventory == {"water": 40.0}
    assert engine.paid_out == {"aqua_co": 80.0}
    assert engine.capital == 120.0
    assert engine.escrow == 0.0


def test_cancel_returns_capital_and_closes_contract():
    engine = SettlementEngine(capital=200.0)
    (contract,) = engine.commit(engine.plan([Deficit("water", 50)], [QUOTES[0]]))
    engine.cancel(contract.contract_id)

    assert engine.capital == 200.0
    assert engine.escrow == 0.0
    with pytest.raises(SettlementError):
        engine.confirm_delivery(contract.contract_id, 10.0)


def test_overcommitment_and_overdelivery_rejected():
    engine = SettlementEngine(capital=10.0)
    plan = engine.plan([Deficit("water", 100)], [QUOTES[0]])
    engine.capital = 1.0
    with pytest.raises(SettlementError):
        engine.commit(plan)

    engine.capital = 10.0
    (contract,) = engine.commit(engine.plan([Deficit("water", 100)], [QUOTES[0]]))
    with pytest.raises(SettlementError):
        engine.confirm_delivery(contract.contract_id, contract.quantity + 1)
