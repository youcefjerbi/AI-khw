import math

from need_validation import (
    Flag,
    NeedAnnouncement,
    NeedValidator,
    ValidatorConfig,
    Verdict,
)


def ann(**kw):
    base = dict(agent_id="inst-eu", resource="energy", quantity=100.0, tick=0)
    base.update(kw)
    return NeedAnnouncement(**base)


def test_evidenced_reasonable_ask_is_accepted_unchanged():
    # burn 200/tick, 5-tick horizon + 20% buffer = 1200 demand, stock 200 -> 1000
    result = NeedValidator().validate(
        ann(quantity=1000.0, urgency=0.8, stock=200.0, consumption_rate=200.0)
    )
    assert result.verdict is Verdict.ACCEPT
    assert result.flags == []
    assert result.quantity == 1000.0
    assert result.urgency == 0.8


def test_quantity_and_urgency_clamped_to_evidence():
    result = NeedValidator().validate(
        ann(quantity=2500.0, urgency=0.99, stock=900.0, consumption_rate=200.0)
    )
    assert result.verdict is Verdict.ADJUST
    assert Flag.QUANTITY_INFLATED in result.flags
    assert Flag.URGENCY_INFLATED in result.flags
    assert math.isclose(result.justified_quantity, 1200.0 - 900.0)
    assert math.isclose(result.quantity, 300.0)
    # stock covers 4.5 of 5 horizon ticks -> implied urgency 0.1, +0.15 tolerance
    assert math.isclose(result.urgency, 0.25)


def test_unevidenced_high_urgency_is_capped():
    result = NeedValidator().validate(ann(quantity=1678.15, urgency=0.99))
    assert result.verdict is Verdict.ADJUST
    assert Flag.NO_EVIDENCE in result.flags
    assert Flag.URGENCY_INFLATED in result.flags
    assert result.urgency == ValidatorConfig().unevidenced_urgency_cap
    assert result.quantity == 1678.15  # unsized, not silently zeroed


def test_covered_need_is_rejected():
    result = NeedValidator().validate(
        ann(quantity=500.0, urgency=0.9, stock=5000.0, consumption_rate=100.0)
    )
    assert result.verdict is Verdict.REJECT
    assert Flag.QUANTITY_INFLATED in result.flags
    assert result.quantity == 0.0


def test_oscillating_unevidenced_ask_is_flagged_and_damped():
    validator = NeedValidator()
    quantities = [1678.15, 2500.0, 1678.15, 2500.0, 1678.15]
    results = [
        validator.validate(ann(quantity=q, urgency=0.99, tick=t * 3))
        for t, q in enumerate(quantities)
    ]
    assert all(Flag.OSCILLATING not in r.flags for r in results[:2])
    assert Flag.OSCILLATING in results[-1].flags
    assert results[-1].quantity <= 1678.15
    assert results[-1].urgency < ValidatorConfig().unevidenced_urgency_cap


def test_moving_evidence_is_not_treated_as_oscillation():
    validator = NeedValidator()
    rows = [(1000.0, 800.0, 200.0), (1400.0, 500.0, 250.0), (900.0, 900.0, 180.0)]
    for tick, (qty, stock, rate) in enumerate(rows):
        result = validator.validate(
            ann(quantity=qty, urgency=0.5, tick=tick * 3, stock=stock,
                consumption_rate=rate)
        )
        assert Flag.OSCILLATING not in result.flags


def test_immediate_reannouncement_is_rejected_as_duplicate():
    validator = NeedValidator()
    first = validator.validate(ann(quantity=800.0, urgency=0.6, tick=10))
    repeat = validator.validate(ann(quantity=800.0, urgency=0.6, tick=11))
    assert first.verdict is Verdict.ADJUST  # unevidenced urgency cap
    assert repeat.verdict is Verdict.REJECT
    assert Flag.DUPLICATE in repeat.flags
    # a materially different ask in the same window still gets through
    revised = validator.validate(ann(quantity=200.0, urgency=0.6, tick=11))
    assert revised.verdict is not Verdict.REJECT


def test_malformed_announcements_are_rejected():
    validator = NeedValidator()
    assert validator.validate(ann(quantity=0.0)).verdict is Verdict.REJECT
    assert validator.validate(ann(quantity=float("nan"))).verdict is Verdict.REJECT
    assert validator.validate(ann(resource="")).verdict is Verdict.REJECT
    negative = validator.validate(ann(quantity=-5.0))
    assert Flag.NON_POSITIVE_QUANTITY in negative.flags


def test_report_aggregates_validated_demand_only():
    validator = NeedValidator()
    report = validator.validate_many([
        ann(quantity=1000.0, urgency=0.8, stock=200.0, consumption_rate=200.0),
        ann(agent_id="inst-af", quantity=9999.0, urgency=0.99, stock=100.0,
            consumption_rate=50.0),
        ann(agent_id="inst-as", resource="water", quantity=0.0, urgency=0.4),
    ])
    assert len(report.accepted) == 2
    assert len(report.rejected) == 1
    demand = report.demand_by_resource()
    assert math.isclose(demand["energy"], 1000.0 + 200.0)
    assert "water" not in demand
    assert report.to_dict()["flag_counts"][Flag.QUANTITY_INFLATED.value] == 1


def test_from_dict_parses_bus_payloads():
    parsed = NeedAnnouncement.from_dict({
        "sender": "inst-eu", "resource": "energy", "quantity": "1678.15",
        "urgency": "0.99", "tick": 6803,
    })
    assert parsed.agent_id == "inst-eu"
    assert parsed.quantity == 1678.15
    assert parsed.has_evidence is False
