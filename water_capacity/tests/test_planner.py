import pytest

from water_capacity import (
    DESALINATION,
    RECYCLING,
    WaterDemand,
    WaterSource,
    plan_allocation,
)


def src(id_, capacity, cost, **kwargs):
    return WaterSource(
        id=id_, kind=DESALINATION, capacity_m3_per_day=capacity, unit_cost_usd_per_m3=cost, **kwargs
    )


def test_full_supply_serves_everyone_and_conserves_volume():
    demands = [WaterDemand("a", 300.0), WaterDemand("b", 700.0, severity=3.0)]
    plan = plan_allocation([src("desal", 1000.0, 0.5)], demands)

    assert plan.served_fraction == pytest.approx(1.0)
    assert plan.total_volume_m3_per_day == pytest.approx(1000.0)
    assert plan.total_unmet_m3_per_day == pytest.approx(0.0)
    assert plan.total_cost_usd_per_day == pytest.approx(500.0)
    assert plan.equity_gap == pytest.approx(0.0, abs=1e-6)


def test_scarcity_favours_the_most_severe_region():
    demands = [WaterDemand("calm", 500.0, severity=1.0), WaterDemand("crisis", 500.0, severity=4.0)]
    plan = plan_allocation([src("desal", 400.0, 1.0)], demands)

    crisis = plan.for_region("crisis")
    calm = plan.for_region("calm")
    assert crisis is not None and calm is not None
    assert crisis.served_m3_per_day > calm.served_m3_per_day
    assert crisis.served_m3_per_day + calm.served_m3_per_day == pytest.approx(400.0)


def test_fair_share_floor_protects_the_low_severity_region():
    demands = [WaterDemand("calm", 500.0, severity=1.0), WaterDemand("crisis", 500.0, severity=9.0)]
    sources = [src("desal", 400.0, 1.0)]

    unprotected = plan_allocation(sources, demands)
    protected = plan_allocation(sources, demands, fair_share_floor=0.4)

    assert protected.for_region("calm").served_m3_per_day >= 200.0
    assert protected.for_region("calm").served_m3_per_day > unprotected.for_region("calm").served_m3_per_day
    assert protected.total_volume_m3_per_day == pytest.approx(unprotected.total_volume_m3_per_day)
    assert protected.equity_gap < unprotected.equity_gap


def test_cheapest_source_is_drained_first():
    cheap = WaterSource(
        id="recycled", kind=RECYCLING, capacity_m3_per_day=100.0, unit_cost_usd_per_m3=0.2
    )
    dear = src("desal", 500.0, 2.0)
    plan = plan_allocation([dear, cheap], [WaterDemand("a", 300.0)])

    volumes = {a.source_id: a.volume_m3_per_day for a in plan.allocations}
    assert volumes["recycled"] == pytest.approx(100.0)
    assert volumes["desal"] == pytest.approx(200.0)


def test_derating_and_lead_time_limit_deliverable_volume():
    plant = src("desal", 1000.0, 0.5, availability=0.6, online_after_days=30)
    demands = [WaterDemand("a", 1000.0)]

    assert plan_allocation([plant], demands, day=0).total_volume_m3_per_day == pytest.approx(0.0)
    assert plan_allocation([plant], demands, day=30).total_volume_m3_per_day == pytest.approx(600.0)


def test_sustainable_yield_caps_aquifer_draw_and_delivery_ceiling_applies():
    aquifer = WaterSource(
        id="aquifer",
        kind="aquifer",
        capacity_m3_per_day=900.0,
        unit_cost_usd_per_m3=0.1,
        sustainable_yield_m3_per_day=200.0,
    )
    plan = plan_allocation([aquifer], [WaterDemand("a", 800.0, max_delivery_m3_per_day=150.0)])

    assert plan.total_volume_m3_per_day == pytest.approx(150.0)
    assert plan.for_region("a").unmet_m3_per_day == pytest.approx(650.0)


def test_invalid_inputs_are_rejected():
    with pytest.raises(ValueError):
        plan_allocation([], [WaterDemand("a", 1.0)], fair_share_floor=1.5)
    with pytest.raises(ValueError):
        plan_allocation([], [WaterDemand("a", 1.0), WaterDemand("a", 2.0)])
    with pytest.raises(ValueError):
        WaterSource(id="x", kind="magic", capacity_m3_per_day=1.0, unit_cost_usd_per_m3=1.0)
    with pytest.raises(ValueError):
        WaterDemand("a", -1.0)


def test_plan_is_json_serialisable_and_deterministic():
    demands = [WaterDemand("a", 300.0, severity=2.0), WaterDemand("b", 400.0)]
    sources = [src("desal", 500.0, 0.7)]

    first = plan_allocation(sources, demands, fair_share_floor=0.3).to_dict()
    second = plan_allocation(sources, demands, fair_share_floor=0.3).to_dict()
    assert first == second
    assert set(first) >= {"regions", "allocations", "served_fraction", "equity_gap"}
