"""A worked example built from a real Civilization OS water shortfall snapshot.

The simulation reports unserved need in abstract resource units; this module
converts them to m3/day with a single calibration constant so the planner can
work in physical units. Nothing else in the package depends on these numbers --
they exist so ``python -m water_capacity`` runs out of the box.
"""
from __future__ import annotations

from typing import Dict, List, Mapping, Optional

from water_capacity.models import AQUIFER, IMPORT, RECYCLING, WaterDemand, WaterSource

#: m3/day represented by one abstract simulation resource unit.
SIM_UNIT_M3_PER_DAY = 10_000.0

#: Unserved water need per region, in simulation resource units.
UNSERVED_WATER_UNITS: Dict[str, float] = {
    "eu-italy": 4.87,
    "us-florida": 5.40,
    "asia-india": 10.20,
    "americas-mexico": 9.82,
    "americas-brazil": 16.10,
}

#: Relative urgency weights (population at risk / health criticality).
SEVERITIES: Dict[str, float] = {
    "eu-italy": 1.0,
    "us-florida": 1.2,
    "asia-india": 2.0,
    "americas-mexico": 1.5,
    "americas-brazil": 1.3,
}


def demands_from_units(
    units: Mapping[str, float],
    *,
    unit_m3_per_day: float = SIM_UNIT_M3_PER_DAY,
    severities: Optional[Mapping[str, float]] = None,
) -> List[WaterDemand]:
    """Convert abstract per-region need units into :class:`WaterDemand` rows."""
    severities = severities or {}
    return [
        WaterDemand(
            region=region,
            need_m3_per_day=value * unit_m3_per_day,
            severity=severities.get(region, 1.0),
        )
        for region, value in sorted(units.items())
    ]


def demo_demands() -> List[WaterDemand]:
    return demands_from_units(UNSERVED_WATER_UNITS, severities=SEVERITIES)


def demo_existing_sources() -> List[WaterSource]:
    """Non-desalination supply the institution can lean on before building."""
    return [
        WaterSource(
            id="recycled-municipal",
            kind=RECYCLING,
            capacity_m3_per_day=180_000.0,
            unit_cost_usd_per_m3=0.30,
            energy_kwh_per_m3=0.8,
            availability=0.95,
        ),
        WaterSource(
            id="shared-aquifer",
            kind=AQUIFER,
            capacity_m3_per_day=400_000.0,
            unit_cost_usd_per_m3=0.12,
            energy_kwh_per_m3=0.4,
            sustainable_yield_m3_per_day=150_000.0,
        ),
        WaterSource(
            id="tanker-imports",
            kind=IMPORT,
            capacity_m3_per_day=60_000.0,
            unit_cost_usd_per_m3=2.40,
            energy_kwh_per_m3=1.6,
            availability=0.8,
        ),
    ]
