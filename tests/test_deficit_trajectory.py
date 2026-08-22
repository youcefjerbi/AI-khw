import pytest

from civilization_os.deficit_trajectory import DeficitDashboard, NeedReading


def test_flags_second_consecutive_growth_and_resets_streak():
    dashboard = DeficitDashboard()
    dashboard.add_tick(1, {"alpha": {"water": 10}})
    dashboard.add_tick(2, {"alpha": {"water": 12}})
    third_tick = dashboard.add_tick(
        3,
        {"alpha": {"water": NeedReading(deficit=15, urgency=85)}},
    )

    assert third_tick[0].delta == 3
    assert third_tick[0].growth_streak == 2
    assert third_tick[0].growing_for_two_ticks is True
    assert third_tick[0].urgency_level == "critical"
    assert dashboard.flagged_needs() == third_tick

    fourth_tick = dashboard.add_tick(4, {"alpha": {"water": 14}})
    assert fourth_tick[0].delta == -1
    assert fourth_tick[0].growth_streak == 0
    assert fourth_tick[0].growing_for_two_ticks is False


def test_missing_previous_tick_breaks_consecutive_growth():
    dashboard = DeficitDashboard()
    dashboard.add_tick(1, {"alpha": {"food": 4, "water": 6}})
    dashboard.add_tick(2, {"alpha": {"food": 5}})
    third_tick = dashboard.add_tick(3, {"alpha": {"food": 7, "water": 9}})

    food, water = third_tick
    assert food.growth_streak == 2
    assert food.growing_for_two_ticks is True
    assert water.delta is None
    assert water.growth_streak == 0
    assert water.growing_for_two_ticks is False


def test_renders_escaped_multi_agent_history():
    dashboard = DeficitDashboard.from_ticks(
        [
            {
                "tick": 10,
                "needs": {
                    "builder<script>": {
                        "energy": {"deficit": 51, "urgency": 72}
                    },
                    "medic": {"supplies": 18},
                },
            }
        ]
    )

    html = dashboard.render_html("Crisis <dashboard>")

    assert "Crisis &lt;dashboard&gt;" in html
    assert "builder&lt;script&gt;" in html
    assert "72.00 (high)" in html
    assert "builder<script>" not in html


def test_rejects_non_increasing_ticks_without_mutating_history():
    dashboard = DeficitDashboard()
    dashboard.add_tick(2, {"alpha": {"food": 4}})

    with pytest.raises(ValueError, match="strictly increasing"):
        dashboard.add_tick(2, {"alpha": {"food": 8}})

    assert len(dashboard.history("alpha", "food")) == 1
