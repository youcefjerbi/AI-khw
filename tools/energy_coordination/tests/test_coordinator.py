import json
from pathlib import Path

import pytest

from energy_coordination import Interconnector, Region, Scenario, coordinate
from energy_coordination.cli import main

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "asia_region_shortage.json"


def test_surplus_is_routed_to_the_deficit_region_net_of_losses():
    plan = coordinate(Scenario(
        label="two_region",
        regions=[
            Region("jp", supply_gwh=900, demand_gwh=1000),
            Region("kr", supply_gwh=1100, demand_gwh=1000),
        ],
        interconnectors=[Interconnector("kr", "jp", capacity_gwh=200, loss_fraction=0.10)],
    ))

    assert len(plan.transfers) == 1
    transfer = plan.transfers[0]
    assert (transfer.from_region, transfer.to_region) == ("kr", "jp")
    # 100 GWh of surplus at 10% loss can only cover 90 GWh of the 100 GWh gap.
    assert transfer.sent_gwh == pytest.approx(100.0, abs=1e-6)
    assert transfer.delivered_gwh == pytest.approx(90.0, abs=1e-6)
    assert plan.unmet_gwh["jp"] == pytest.approx(10.0, abs=1e-6)
    assert plan.coverage == pytest.approx(0.9, abs=1e-6)


def test_scarce_capacity_goes_to_the_more_critical_region_first():
    scenario = Scenario(
        label="triage",
        regions=[
            Region("hub", supply_gwh=1000, demand_gwh=900),  # 100 GWh exportable
            Region("critical", supply_gwh=100, demand_gwh=200, criticality=3.0),
            Region("normal", supply_gwh=100, demand_gwh=200, criticality=1.0),
        ],
        interconnectors=[
            Interconnector("hub", "critical", capacity_gwh=100, loss_fraction=0.0),
            Interconnector("hub", "normal", capacity_gwh=100, loss_fraction=0.0),
        ],
    )

    plan = coordinate(scenario)

    assert plan.unmet_gwh["critical"] == pytest.approx(0.0, abs=1e-6)
    assert plan.unmet_gwh["normal"] == pytest.approx(100.0, abs=1e-6)


def test_transfers_are_skipped_when_they_cost_more_than_the_unserved_load():
    scenario = Scenario(
        label="uneconomic",
        regions=[
            Region("rich", supply_gwh=1000, demand_gwh=500, export_cost_per_gwh=400.0),
            Region("short", supply_gwh=100, demand_gwh=200),
        ],
        interconnectors=[Interconnector("rich", "short", capacity_gwh=100, wheeling_cost_per_gwh=50.0)],
        unserved_cost_per_gwh=100.0,  # cheaper to shed load than to import
    )

    plan = coordinate(scenario)

    assert plan.transfers == []
    assert plan.unmet_gwh["short"] == pytest.approx(100.0, abs=1e-6)


def test_reserve_margin_and_corridor_capacity_are_respected():
    scenario = Scenario(
        label="limits",
        regions=[
            Region("a", supply_gwh=1000, demand_gwh=600, reserve_margin=0.2),  # 200 GWh exportable
            Region("b", supply_gwh=0, demand_gwh=500),
        ],
        interconnectors=[Interconnector("a", "b", capacity_gwh=150, loss_fraction=0.0)],
    )

    plan = coordinate(scenario)

    assert plan.total_delivered_gwh == pytest.approx(150.0, abs=1e-6)
    assert plan.corridor_utilization["a<->b"] == pytest.approx(1.0, abs=1e-6)
    assert plan.unmet_gwh["b"] == pytest.approx(350.0, abs=1e-6)


def test_surplus_is_wheeled_through_a_transit_region():
    scenario = Scenario(
        label="transit",
        regions=[
            Region("mn", supply_gwh=200, demand_gwh=100),  # surplus, no direct link to jp
            Region("cn", supply_gwh=500, demand_gwh=500),  # transit only
            Region("jp", supply_gwh=100, demand_gwh=200),
        ],
        interconnectors=[
            Interconnector("mn", "cn", capacity_gwh=200, loss_fraction=0.0),
            Interconnector("cn", "jp", capacity_gwh=200, loss_fraction=0.0),
        ],
    )

    plan = coordinate(scenario)

    assert [t.path for t in plan.transfers] == [("mn", "cn", "jp")]
    assert plan.transfers[0].delivered_gwh == pytest.approx(100.0, abs=1e-6)
    assert plan.unmet_gwh["jp"] == pytest.approx(0.0, abs=1e-6)
    assert plan.corridor_utilization["mn<->cn"] == pytest.approx(0.5, abs=1e-6)


def test_plan_conserves_energy_on_the_example_scenario():
    scenario = Scenario.from_dict(json.loads(EXAMPLE.read_text()))

    plan = coordinate(scenario)

    for region in scenario.regions:
        received = sum(t.delivered_gwh for t in plan.transfers if t.to_region == region.id)
        sent = sum(t.sent_gwh for t in plan.transfers if t.from_region == region.id)
        assert sent <= region.exportable_gwh + 1e-6
        assert received <= region.deficit_gwh + 1e-6
        expected_unmet = max(0.0, region.deficit_gwh - received)
        assert plan.unmet_gwh.get(region.id, 0.0) == pytest.approx(expected_unmet, abs=1e-6)
    assert 0.0 < plan.coverage <= 1.0


def test_invalid_scenarios_are_rejected():
    with pytest.raises(ValueError):
        Scenario(regions=[Region("a", supply_gwh=1, demand_gwh=1), Region("a", supply_gwh=1, demand_gwh=1)])
    with pytest.raises(ValueError):
        Scenario(
            regions=[Region("a", supply_gwh=1, demand_gwh=1)],
            interconnectors=[Interconnector("a", "ghost", capacity_gwh=1)],
        )
    with pytest.raises(ValueError):
        Region("a", supply_gwh=1, demand_gwh=1, reserve_margin=1.5)


def test_cli_emits_json_plan(capsys):
    assert main([str(EXAMPLE), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["scenario"] == "asia_region_energy_shortage_sev_0.75"
    assert payload["totals"]["delivered_gwh"] > 0
