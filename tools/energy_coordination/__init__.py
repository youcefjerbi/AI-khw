"""Cross-border energy-shortage response coordination.

Given a snapshot of regional supply/demand and the transmission corridors
between regions, compute a cost-optimal, loss- and priority-aware schedule of
cross-border energy transfers, plus the residual shortfall that no amount of
sharing can cover.

Pure standard library -- drop the ``energy_coordination`` package into any
repo and import it.

    from energy_coordination import Region, Interconnector, Scenario, coordinate

    plan = coordinate(Scenario(
        regions=[
            Region("jp", supply_gwh=900, demand_gwh=1200, criticality=1.5),
            Region("kr", supply_gwh=1100, demand_gwh=1000),
        ],
        interconnectors=[Interconnector("kr", "jp", capacity_gwh=200, loss_fraction=0.03)],
    ))
    print(plan.summary())
"""
from .coordinator import coordinate
from .model import CoordinationPlan, Interconnector, Region, Scenario, Transfer

__all__ = [
    "coordinate",
    "CoordinationPlan",
    "Interconnector",
    "Region",
    "Scenario",
    "Transfer",
]
