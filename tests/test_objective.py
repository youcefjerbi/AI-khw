from civilization_os.core.objective import score_world
from civilization_os.core.world import Crisis, ResourceStock
from tests.conftest import make_world


def test_score_world_with_no_agents_is_perfect():
    from civilization_os.core.world import World
    score = score_world(World())
    assert score.global_welfare == 100.0


def test_score_world_at_baseline_is_near_perfect():
    world = make_world(
        a={"water": ResourceStock(stock=100, baseline=100)},
        b={"water": ResourceStock(stock=50, baseline=50)},
    )
    score = score_world(world)
    assert score.human_impact == 0.0
    assert score.global_welfare == 100.0


def test_score_world_penalizes_deficit():
    world = make_world(
        a={"water": ResourceStock(stock=20, baseline=100)},  # 80% deficit
    )
    score = score_world(world)
    assert score.human_impact > 0
    assert score.global_welfare < 100.0


def test_score_world_detects_surplus_as_waste():
    world = make_world(
        a={"energy": ResourceStock(stock=200, baseline=100)},  # 100% surplus
    )
    score = score_world(world)
    assert score.resource_waste > 0


def test_score_world_inequality_rises_with_uneven_deficits():
    even = make_world(
        a={"water": ResourceStock(stock=50, baseline=100)},
        b={"water": ResourceStock(stock=50, baseline=100)},
    )
    uneven = make_world(
        a={"water": ResourceStock(stock=100, baseline=100)},
        b={"water": ResourceStock(stock=0, baseline=100)},
    )
    assert score_world(uneven).inequality > score_world(even).inequality


def test_score_world_active_crisis_adds_economic_damage_and_duration_penalty():
    world = make_world(a={"water": ResourceStock(stock=100, baseline=100)})
    world.tick = 5
    world.crises[1] = Crisis(
        id=1, kind="drought", description="drought", targets=["a"], severity=0.8, started_tick=0,
    )
    score = score_world(world)
    assert score.economic_damage > 0
    assert score.crisis_duration_penalty > 0
    assert "1 active crisis" in score.note


def test_score_world_resolved_crisis_does_not_count():
    world = make_world(a={"water": ResourceStock(stock=100, baseline=100)})
    world.crises[1] = Crisis(
        id=1, kind="drought", description="drought", targets=["a"], severity=0.8,
        started_tick=0, resolved_tick=2,
    )
    score = score_world(world)
    assert score.economic_damage == 0.0
    assert "0 active crisis" in score.note
