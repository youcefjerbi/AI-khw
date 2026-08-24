import pytest

from crisis_lifecycle import CrisisLifecycle, ResolutionCriteria
from civilization_os.config import Settings
from civilization_os.simulation import Simulation


def make_test_settings() -> Settings:
    return Settings(
        devin_api_key="",
        devin_base_url="https://api.devin.ai/v1",
        devin_target_repo=None,
        devin_backed_levels=frozenset(),
        devin_max_acu_limit=2,
        devin_max_concurrent_sessions=4,
        devin_poll_interval=0.01,
        devin_timeout_seconds=1.0,
        host="127.0.0.1",
        port=0,
        simulation_tick_interval=0.01,
    )


def test_deduplicates_equivalent_active_crises():
    lifecycle = CrisisLifecycle()
    lifecycle.register(3, "energy_shortage", ["grid-b", "grid-a"], 0.8, 7)

    assert lifecycle.find_duplicate(
        "ENERGY_SHORTAGE", ["grid-a", "grid-b"], 0.8, 7
    ) == 3
    assert lifecycle.find_duplicate(
        "energy_shortage", ["grid-a", "grid-b"], 0.8, 8
    ) is None

    lifecycle.mark_resolved(3)
    assert lifecycle.find_duplicate(
        "energy_shortage", ["grid-a", "grid-b"], 0.8, 7
    ) is None


def test_resolution_requires_sustained_recovery():
    lifecycle = CrisisLifecycle(
        ResolutionCriteria(
            recovery_threshold=0.8,
            consecutive_healthy_ticks=2,
            minimum_active_ticks=1,
        )
    )
    lifecycle.register("crisis-1", "drought", ["region"], 0.7, 4)

    assert not lifecycle.evaluate(
        "crisis-1", started_tick=4, current_tick=4, recovery_ratios=[0.9]
    ).should_resolve
    assert not lifecycle.evaluate(
        "crisis-1", started_tick=4, current_tick=5, recovery_ratios=[0.79]
    ).should_resolve
    assert not lifecycle.evaluate(
        "crisis-1", started_tick=4, current_tick=6, recovery_ratios=[0.81]
    ).should_resolve
    decision = lifecycle.evaluate(
        "crisis-1", started_tick=4, current_tick=7, recovery_ratios=[0.85]
    )
    assert decision.should_resolve
    assert decision.healthy_ticks == 2


@pytest.fixture
def sim():
    return Simulation(make_test_settings())


def test_simulation_applies_duplicate_crisis_impact_once(sim):
    resource = sim.world.agents["us-california"].resources["energy"]
    first = sim.inject_crisis(
        "energy_shortage", ["us-california"], severity=0.8
    )
    stock_after_first = resource.stock
    duplicate = sim.inject_crisis(
        "energy_shortage", ["us-california"], severity=0.8
    )

    assert duplicate.id == first.id
    assert resource.stock == stock_after_first
    assert first.duplicate_count == 2
    assert len(sim.world.active_crises()) == 1


def test_simulation_resolves_after_resource_recovery(sim):
    crisis = sim.inject_crisis("drought", ["us-california"], severity=0.8)
    water = sim.world.agents["us-california"].resources["water"]
    water.stock = water.baseline * 0.85

    sim.world.tick = 1
    assert sim.crisis_agent.resolve_recovered_crises() == []
    sim.world.tick = 2
    assert sim.crisis_agent.resolve_recovered_crises() == [crisis]
    assert crisis.resolved_tick == 2
    assert "80%" in crisis.resolution_reason
