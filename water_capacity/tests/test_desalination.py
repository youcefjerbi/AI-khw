import pytest

from water_capacity import (
    BRACKISH_RO_SKID,
    CONTAINERISED_EMERGENCY_UNIT,
    SWRO_TRAIN,
    cheapest_module,
    plan_allocation,
    size_desalination,
)
from water_capacity.demo import demo_demands, demo_existing_sources
from water_capacity.models import DESALINATION, WaterDemand


def test_modules_are_whole_trains_sized_on_firm_output():
    result = size_desalination(60_000.0, SWRO_TRAIN, availability=0.9)

    assert result.modules == 2  # 1 train firms only 45,000 m3/day
    assert result.installed_capacity_m3_per_day == pytest.approx(100_000.0)
    assert result.firm_capacity_m3_per_day == pytest.approx(90_000.0)
    assert result.overshoot_m3_per_day == pytest.approx(30_000.0)
    assert result.capex_usd == pytest.approx(2 * SWRO_TRAIN.capex_usd)
    assert result.energy_kwh_per_day == pytest.approx(90_000.0 * SWRO_TRAIN.energy_kwh_per_m3)


def test_lcow_is_opex_plus_amortised_capex():
    result = size_desalination(50_000.0, BRACKISH_RO_SKID, availability=1.0)
    amortised = BRACKISH_RO_SKID.capex_usd * result.modules / (
        result.firm_capacity_m3_per_day * BRACKISH_RO_SKID.lifetime_years * 365.0
    )

    assert result.lcow_usd_per_m3 == pytest.approx(BRACKISH_RO_SKID.opex_usd_per_m3 + amortised)
    assert result.lcow_usd_per_m3 > BRACKISH_RO_SKID.opex_usd_per_m3


def test_zero_target_builds_nothing():
    result = size_desalination(0.0)

    assert (result.modules, result.capex_usd, result.build_days) == (0, 0.0, 0)
    assert result.lcow_usd_per_m3 == 0.0


def test_emergency_unit_is_never_the_cheapest_choice_but_is_the_fastest():
    result = cheapest_module(20_000.0)

    assert result.module_name != CONTAINERISED_EMERGENCY_UNIT.name
    assert CONTAINERISED_EMERGENCY_UNIT.build_days < min(
        SWRO_TRAIN.build_days, BRACKISH_RO_SKID.build_days
    )


def test_sized_plant_feeds_the_planner_and_closes_the_gap():
    result = size_desalination(30_000.0, BRACKISH_RO_SKID)
    source = result.to_source("desal-1")
    demands = [WaterDemand("thirsty", 30_000.0)]

    assert source.kind == DESALINATION
    assert plan_allocation([source], demands, day=0).total_volume_m3_per_day == pytest.approx(0.0)
    plan = plan_allocation([source], demands, day=source.online_after_days)
    assert plan.served_fraction == pytest.approx(1.0)


def test_demo_scenario_gap_is_closed_by_the_sized_plant():
    demands = demo_demands()
    sources = demo_existing_sources()
    gap = sum(d.need_m3_per_day for d in demands) - sum(s.deliverable_m3_per_day(0) for s in sources)
    assert gap > 0

    sizing = size_desalination(gap)
    plan = plan_allocation(
        sources + [sizing.to_source("desal-new")], demands, day=sizing.build_days
    )
    assert plan.served_fraction == pytest.approx(1.0)


def test_invalid_sizing_inputs_are_rejected():
    with pytest.raises(ValueError):
        size_desalination(-1.0)
    with pytest.raises(ValueError):
        size_desalination(1000.0, availability=0.0)
