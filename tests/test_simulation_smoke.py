import pytest

from civilization_os.config import Settings
from civilization_os.simulation import Simulation


def make_test_settings(**overrides) -> Settings:
    base = dict(
        devin_api_key="", devin_base_url="https://api.devin.ai/v1", devin_target_repo=None,
        devin_backed_levels=frozenset(), devin_max_acu_limit=2, devin_max_concurrent_sessions=4,
        devin_poll_interval=0.01, devin_timeout_seconds=1.0, host="127.0.0.1", port=0,
        simulation_tick_interval=0.01,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def sim():
    return Simulation(make_test_settings())


async def test_world_is_seeded_with_expected_hierarchy(sim):
    expected_ids = {"global-coordinator", "inst-eu", "us-federal", "us-california",
                     "asia-japan", "americas-brazil", "devin-builder", "crisis-engine"}
    assert expected_ids.issubset(sim.world.agents.keys())
    assert sim.world.agents["us-california"].parent_id == "us-federal"
    assert sim.world.agents["us-federal"].parent_id == "global-coordinator"


async def test_runs_in_mock_mode_without_a_devin_key(sim):
    assert sim.client.is_mock is True
    for agent in sim.world.agents.values():
        if getattr(agent, "brain", None) is not None:
            assert agent.brain.kind == "heuristic"


async def test_tick_advances_world_and_scores_welfare(sim):
    welfare = await sim.tick()
    assert sim.world.tick == 1
    assert 0.0 <= welfare.global_welfare <= 100.0


async def test_tick_records_resource_deficit_trajectories(sim):
    assert sim.deficit_dashboard.to_dict()["ticks"] == [0]

    await sim.tick()
    report = sim.deficit_dashboard.to_dict()

    assert report["ticks"] == [0, 1]
    assert any(
        row["agent"] == "us-california" and row["resource"] == "water"
        for row in report["rows"]
    )


async def test_inject_crisis_reduces_targeted_resource(sim):
    before = sim.world.agents["us-california"].resources["water"].stock
    sim.inject_crisis("drought", ["us-california"], severity=0.8)
    after = sim.world.agents["us-california"].resources["water"].stock
    assert after < before


async def test_contracts_form_after_a_few_ticks(sim):
    for _ in range(3):
        await sim.tick()
    assert len(sim.ledger.all()) > 0


async def test_set_mission_updates_world_state(sim):
    mission = sim.set_mission("zero_hunger")
    assert sim.world.mission == mission["description"]
    assert sim.world.mission_started_tick == sim.world.tick


async def test_set_unknown_mission_raises():
    sim = Simulation(make_test_settings())
    with pytest.raises(ValueError):
        sim.set_mission("not_a_real_mission")


async def test_severe_crisis_eventually_triggers_devin_builder(sim):
    sim.inject_crisis("earthquake", ["eu-italy"], severity=0.95)
    for _ in range(2):
        await sim.tick()
    assert len(sim.builder_agent.active_builds) >= 1
    record = next(iter(sim.builder_agent.active_builds.values()))
    assert record["mode"] == "mock"
    assert record["status"] == "finished"


async def test_snapshot_contains_expected_top_level_keys(sim):
    snap = sim.snapshot()
    assert set(["tick", "agents", "crises", "welfare", "contracts", "running", "devin_live", "missions"]).issubset(snap.keys())
    assert snap["devin_live"] is False


async def test_random_crisis_targets_only_geopolitical_agents(sim):
    crisis = sim.inject_random_crisis(num_targets=5)
    for target in crisis.targets:
        assert sim.world.agents[target].kind in ("country", "state", "region", "institution")
