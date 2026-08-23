"""Water sourcing & desalination capacity planning -- dependency-free toolkit.

Typical use:

    from water_capacity import size_desalination, plan_allocation, WaterDemand

    plant = size_desalination(400_000)              # m3/day of firm supply
    plan = plan_allocation([plant.to_source("desal-1")], demands,
                           fair_share_floor=0.4, day=plant.build_days)
"""
from water_capacity.desalination import (
    BRACKISH_RO_SKID,
    CATALOGUE,
    CONTAINERISED_EMERGENCY_UNIT,
    SWRO_TRAIN,
    PlantModule,
    SizingResult,
    cheapest_module,
    size_desalination,
)
from water_capacity.models import (
    AQUIFER,
    DESALINATION,
    IMPORT,
    RECYCLING,
    RESERVOIR,
    SOURCE_KINDS,
    WaterDemand,
    WaterSource,
)
from water_capacity.planner import Allocation, RegionOutcome, WaterPlan, plan_allocation

__all__ = [
    "AQUIFER",
    "Allocation",
    "BRACKISH_RO_SKID",
    "CATALOGUE",
    "CONTAINERISED_EMERGENCY_UNIT",
    "DESALINATION",
    "IMPORT",
    "PlantModule",
    "RECYCLING",
    "RESERVOIR",
    "RegionOutcome",
    "SOURCE_KINDS",
    "SWRO_TRAIN",
    "SizingResult",
    "WaterDemand",
    "WaterPlan",
    "WaterSource",
    "cheapest_module",
    "plan_allocation",
    "size_desalination",
]
