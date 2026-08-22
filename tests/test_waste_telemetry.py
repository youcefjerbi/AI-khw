import pytest

from civilization_os.core.contracts import ContractLedger
from civilization_os.core.world import ResourceStock
from civilization_os.telemetry import WasteTelemetry

from tests.conftest import make_world


def test_overshoot_is_delivered_minus_stated_deficit():
    t = WasteTelemetry()
    r = t.record_shipment(
        tick=1, sender="a", receiver="b", resource="water",
        delivered=12.0, stated_deficit=8.0,
    )
    assert r.overshoot == 4.0


def test_overshoot_floors_at_zero_when_under_delivering():
    t = WasteTelemetry()
    r = t.record_shipment(
        tick=1, sender="a", receiver="b", resource="water",
        delivered=5.0, stated_deficit=8.0,
    )
    assert r.overshoot == 0.0
    assert t.overshoot_by_sender() == {}


def test_negative_inputs_rejected():
    t = WasteTelemetry()
    with pytest.raises(ValueError):
        t.record_shipment(tick=0, sender="a", receiver="b", resource="water",
                          delivered=-1.0, stated_deficit=0.0)
    with pytest.raises(ValueError):
        t.record_shipment(tick=0, sender="a", receiver="b", resource="water",
                          delivered=1.0, stated_deficit=-0.5)


def test_attribution_aggregates_per_sender():
    t = WasteTelemetry()
    t.record_shipment(tick=0, sender="a", receiver="b", resource="water",
                      delivered=10.0, stated_deficit=4.0)   # a: +6
    t.record_shipment(tick=1, sender="a", receiver="c", resource="food",
                      delivered=3.0, stated_deficit=3.0)    # a: +0
    t.record_shipment(tick=1, sender="d", receiver="b", resource="water",
                      delivered=9.0, stated_deficit=1.0)    # d: +8
    assert t.overshoot_by_sender() == {"a": 6.0, "d": 8.0}
    assert t.top_offenders(n=1) == [("d", 8.0)]
    assert t.overshoot_by_sender(since_tick=1) == {"d": 8.0}


def test_tick_report_contains_per_shipment_records():
    t = WasteTelemetry()
    t.record_shipment(tick=2, sender="a", receiver="b", resource="water",
                      delivered=10.0, stated_deficit=4.0, shipment_id=7, unit="km3")
    t.record_shipment(tick=3, sender="a", receiver="b", resource="water",
                      delivered=10.0, stated_deficit=0.0)
    report = t.tick_report(2)
    assert report["total_delivered"] == 10.0
    assert report["total_overshoot"] == 6.0
    assert report["shipments"] == [{
        "tick": 2, "shipment_id": 7, "sender": "a", "receiver": "b",
        "resource": "water", "delivered": 10.0, "stated_deficit": 4.0,
        "overshoot": 6.0, "unit": "km3",
    }]
    assert report["overshoot_by_sender"] == {"a": 6.0}


def test_max_records_bounds_history():
    t = WasteTelemetry(max_records=2)
    for tick in range(3):
        t.record_shipment(tick=tick, sender="a", receiver="b", resource="water",
                          delivered=1.0, stated_deficit=0.0)
    assert [r.tick for r in t.records()] == [1, 2]


def test_apply_tick_flows_records_shipment_and_annotates_event():
    world = make_world(
        a={"water": ResourceStock(stock=100, baseline=100, unit="km3")},
        b={"water": ResourceStock(stock=45, baseline=50, unit="km3")},
    )
    ledger = ContractLedger()
    telemetry = WasteTelemetry()
    # delivers 20/tick against a stated deficit of only 5 -> overshoot 15
    c = ledger.propose("a", "b", "water", quantity=20, duration_ticks=1, created_tick=0)
    ledger.accept(c.id, tick=0)

    events = ledger.apply_tick_flows(world, tick=0, telemetry=telemetry)

    assert events[0]["event"] == "flow"
    assert events[0]["stated_deficit"] == 5.0
    assert events[0]["overshoot"] == 15.0
    assert telemetry.overshoot_by_sender() == {"a": 15.0}
    record = telemetry.records()[0]
    assert record.shipment_id == c.id
    assert record.delivered == 20.0
    assert record.unit == "km3"


def test_apply_tick_flows_without_telemetry_keeps_plain_events():
    world = make_world(
        a={"water": ResourceStock(stock=100, baseline=100)},
        b={"water": ResourceStock(stock=45, baseline=50)},
    )
    ledger = ContractLedger()
    c = ledger.propose("a", "b", "water", quantity=20, duration_ticks=1, created_tick=0)
    ledger.accept(c.id, tick=0)

    events = ledger.apply_tick_flows(world, tick=0)

    assert events[0]["event"] == "flow"
    assert "overshoot" not in events[0]
