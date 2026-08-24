"""Tests for the standalone bulk allocator."""
from __future__ import annotations

import json

import pytest

from bulk_allocator import Claim, FairnessPolicy, InfeasibleAllocation, allocate
from bulk_allocator.cli import DEMO_REQUEST, main


def test_scarce_supply_is_shared_by_weighted_max_min_not_first_come():
    claims = [
        Claim("pacifica", requested=1600, floor=300),
        Claim("eurasia", requested=1200, floor=300),
        Claim("sahel_union", requested=900, weight=1.5, floor=300),
        Claim("atlantic_ngo", requested=600, weight=0.5, floor=150),
    ]
    report = allocate(3000, claims, FairnessPolicy(max_share=0.45))

    assert report.allocated == pytest.approx(3000)
    assert report.unallocated == pytest.approx(0.0)
    assert all(a.floor_honoured for a in report.allocations)
    granted = report.by_claimant()
    # no claim exceeds its request or the 45% anti-monopoly share
    for claim in claims:
        assert granted[claim.claimant] <= claim.requested + 1e-9
        assert granted[claim.claimant] <= 0.45 * 3000 + 1e-9
    # heavier weight is filled faster, lighter weight slower
    assert granted["sahel_union"] > granted["atlantic_ngo"]
    # order of the claims must not change the outcome
    assert allocate(3000, list(reversed(claims)), FairnessPolicy(max_share=0.45)
                    ).by_claimant() == granted
    assert report.jain_index > 0.9


def test_ample_supply_satisfies_everyone_and_reports_leftover():
    report = allocate(
        1000,
        [Claim("a", requested=200), Claim("b", requested=300)],
        FairnessPolicy(reserve=100),
    )
    assert report.by_claimant() == {"a": 200, "b": 300}
    assert report.total_unmet == 0
    assert report.unallocated == pytest.approx(500)
    assert report.min_satisfaction == pytest.approx(1.0)
    assert all(a.binding_constraint == "satisfied" for a in report.allocations)


def test_infeasible_floors_scale_proportionally_or_raise():
    claims = [Claim("a", requested=500, floor=400), Claim("b", requested=500, floor=400)]

    scaled = allocate(400, claims)
    assert scaled.floors_scaled is True
    assert scaled.by_claimant() == {"a": pytest.approx(200), "b": pytest.approx(200)}
    assert all(a.binding_constraint == "floor_scaled" for a in scaled.allocations)

    with pytest.raises(InfeasibleAllocation):
        allocate(400, claims, FairnessPolicy(scale_floors_if_infeasible=False))


def test_granularity_keeps_whole_units_within_supply():
    report = allocate(
        100,
        [Claim("a", requested=70), Claim("b", requested=70), Claim("c", requested=70)],
        FairnessPolicy(granularity=1),
    )
    granted = report.by_claimant()
    assert sum(granted.values()) == pytest.approx(100)
    assert all(float(v).is_integer() for v in granted.values())
    assert max(granted.values()) - min(granted.values()) <= 1


def test_caps_push_surplus_to_other_claimants():
    report = allocate(
        900,
        [Claim("capped", requested=800, cap=200), Claim("open", requested=800)],
        None,
    )
    granted = report.by_claimant()
    assert granted["capped"] == pytest.approx(200)
    assert granted["open"] == pytest.approx(700)
    constraints = {a.claimant: a.binding_constraint for a in report.allocations}
    assert constraints == {"capped": "cap", "open": "supply"}


@pytest.mark.parametrize(
    "supply, claims",
    [
        (-1, [Claim("a", requested=1)]),
        (10, []),
        (10, [Claim("a", requested=1), Claim("a", requested=2)]),
    ],
)
def test_bad_requests_are_rejected(supply, claims):
    with pytest.raises(InfeasibleAllocation):
        allocate(supply, claims)


def test_cli_demo_emits_a_balanced_json_report(capsys):
    assert main(["--demo"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["allocated"] == pytest.approx(DEMO_REQUEST["supply"])
    assert payload["unallocated"] == pytest.approx(0.0)  # whole pool cleared
    assert payload["jain_index"] > 0.9
    assert len(payload["allocations"]) == len(DEMO_REQUEST["claims"])
    assert all(a["floor_honoured"] for a in payload["allocations"])
