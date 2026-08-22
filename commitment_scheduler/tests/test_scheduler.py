import pytest

from commitment_scheduler import (
    CommitmentScheduler,
    Requirement,
    SupplyLine,
    close_gap,
)


def energy_line(line_id="ca-us", provider="canada", capacity=220.0, **kwargs):
    return SupplyLine(line_id, provider, "us-federal", "energy", capacity, **kwargs)


def gap(amount=794.0, **kwargs):
    return Requirement("us-energy-gap", "us-federal", "energy", amount, **kwargs)


def test_gap_larger_than_per_turn_capacity_spreads_over_turns():
    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=794.0,
        supply_lines=[energy_line()],
        horizon=8,
    )

    assert schedule.feasible
    outcome = schedule.outcomes["gap"]
    assert outcome.scheduled == pytest.approx(794.0)
    # 794 / 220 -> full 220 on turns 0-2, remainder 134 on turn 3.
    assert schedule.turn_totals() == {0: 220.0, 1: 220.0, 2: 220.0, 3: pytest.approx(134.0)}
    assert outcome.completion_turn == 3
    commitment = schedule.commitments_for("gap")[0]
    assert commitment.duration_turns == 4


def test_no_single_turn_delivery_exceeds_capacity():
    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=1000.0,
        supply_lines=[energy_line(capacity=220.0), energy_line("mx-us", "mexico", 90.0)],
        horizon=10,
    )

    for turn, total in schedule.turn_totals().items():
        assert total <= 310.0 + 1e-9, f"turn {turn} over combined capacity"
    assert schedule.feasible


def test_horizon_too_short_reports_shortfall_instead_of_overbooking():
    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=794.0,
        supply_lines=[energy_line()],
        horizon=2,
    )

    outcome = schedule.outcomes["gap"]
    assert not schedule.feasible
    assert outcome.scheduled == pytest.approx(440.0)
    assert outcome.shortfall == pytest.approx(354.0)
    assert schedule.notes and "shortfall" in schedule.notes[0]


def test_deadline_violation_marks_plan_infeasible():
    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=794.0,
        supply_lines=[energy_line()],
        horizon=8,
        deadline_turn=2,
    )

    assert not schedule.outcomes["gap"].met_by_deadline
    assert not schedule.feasible


def test_cheapest_line_is_used_first_then_overflow():
    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=300.0,
        supply_lines=[
            energy_line("cheap", "canada", 220.0, cost_per_unit=1.0),
            energy_line("pricey", "mexico", 200.0, cost_per_unit=5.0),
        ],
        horizon=4,
    )

    by_line = {c.supply_line_id: c for c in schedule.commitments}
    assert by_line["cheap"].amount_on(0) == pytest.approx(220.0)
    assert by_line["pricey"].amount_on(0) == pytest.approx(80.0)


def test_priority_wins_when_capacity_is_scarce():
    scheduler = CommitmentScheduler([energy_line(capacity=100.0)], horizon=2)
    schedule = scheduler.plan([
        Requirement("low", "us-federal", "energy", 100.0, priority=1),
        Requirement("high", "us-federal", "energy", 150.0, priority=9),
    ])

    assert schedule.outcomes["high"].fully_met
    assert schedule.outcomes["low"].scheduled == pytest.approx(50.0)


def test_committed_capacity_is_not_double_booked():
    scheduler = CommitmentScheduler([energy_line(capacity=220.0)], horizon=4)
    scheduler.plan([gap(amount=220.0, start_turn=0)], commit=True)

    second = scheduler.plan([
        Requirement("other", "us-federal", "energy", 220.0, start_turn=0, deadline_turn=0)
    ])
    assert second.outcomes["other"].scheduled == pytest.approx(0.0)

    third = scheduler.plan([
        Requirement("later", "us-federal", "energy", 220.0, start_turn=1)
    ])
    assert third.outcomes["later"].fully_met


def test_availability_window_and_total_reserve_are_respected():
    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=500.0,
        supply_lines=[
            energy_line("late", "norway", 300.0, available_from=2, available_until=3),
            energy_line("small-reserve", "iceland", 300.0, total_available=100.0),
        ],
        horizon=5,
    )

    by_line = {c.supply_line_id: c for c in schedule.commitments}
    assert by_line["small-reserve"].total_amount == pytest.approx(100.0)
    assert all(2 <= d.turn <= 3 for d in by_line["late"].deliveries)
    assert schedule.outcomes["gap"].scheduled == pytest.approx(500.0)


def test_receiver_intake_limit_caps_each_turn():
    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=300.0,
        supply_lines=[energy_line(capacity=220.0), energy_line("mx-us", "mexico", 220.0)],
        horizon=6,
        per_turn_max=100.0,
    )

    assert all(total <= 100.0 + 1e-9 for total in schedule.turn_totals().values())
    assert schedule.outcomes["gap"].completion_turn == 2


def test_replan_after_breach_reschedules_only_the_remainder():
    scheduler = CommitmentScheduler(
        [energy_line("ca-us", "canada", 220.0, cost_per_unit=1.0),
         energy_line("mx-us", "mexico", 150.0, cost_per_unit=2.0)],
        horizon=10,
    )
    requirement = gap()
    scheduler.plan([requirement], commit=True)

    replanned = scheduler.replan_after_breach(
        requirement,
        current_turn=2,
        delivered=440.0,
        breached_line_ids=["ca-us"],
    )

    outcome = replanned.outcomes["us-energy-gap"]
    assert outcome.requested == pytest.approx(354.0)
    assert outcome.fully_met
    assert all(d.provider == "mexico" for d in replanned.deliveries)
    assert min(d.turn for d in replanned.deliveries) == 2


def test_replan_after_full_delivery_is_a_noop():
    scheduler = CommitmentScheduler([energy_line()], horizon=8)
    requirement = gap(amount=200.0)
    scheduler.plan([requirement], commit=True)

    replanned = scheduler.replan_after_breach(requirement, current_turn=3, delivered=200.0)
    assert replanned.commitments == []
    assert replanned.outcomes["us-energy-gap"].fully_met


def test_unmatched_resource_yields_no_deliveries():
    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=100.0,
        supply_lines=[SupplyLine("water", "canada", "us-federal", "water", 500.0)],
        horizon=3,
    )
    assert schedule.outcomes["gap"].scheduled == pytest.approx(0.0)
    assert schedule.outcomes["gap"].completion_turn is None


def test_schedule_serialization_round_trips_key_fields():
    schedule = close_gap(
        receiver="us-federal",
        resource="energy",
        amount=440.0,
        supply_lines=[energy_line()],
        horizon=3,
    )
    data = schedule.to_dict()

    assert data["feasible"] is True
    assert data["commitments"][0]["duration_turns"] == 2
    assert len(data["commitments"][0]["deliveries"]) == 2
    assert data["outcomes"]["gap"]["shortfall"] == 0.0


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"amount": 0.0}, "amount must be > 0"),
        ({"deadline_turn": -1}, "deadline before start_turn"),
        ({"per_turn_max": 0.0}, "per_turn_max must be > 0"),
    ],
)
def test_invalid_requirements_are_rejected(kwargs, message):
    with pytest.raises(ValueError, match=message):
        gap(**kwargs)


def test_invalid_scheduler_inputs_are_rejected():
    with pytest.raises(ValueError, match="horizon must be > 0"):
        CommitmentScheduler([energy_line()], horizon=0)
    with pytest.raises(ValueError, match="duplicate supply line ids"):
        CommitmentScheduler([energy_line("dup"), energy_line("dup", "mexico")], horizon=3)
    with pytest.raises(ValueError, match="per_turn_capacity must be > 0"):
        energy_line(capacity=0.0)
