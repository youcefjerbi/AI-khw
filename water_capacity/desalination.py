"""Desalination capacity sizing.

Answers the question an institution with *no* water asks first: "how much
plant do I have to build to cover X m3/day, what does it cost, how much energy
does it burn, and when does the first drop arrive?"

Modules are sized in discrete trains (you cannot buy 0.4 of an SWRO train),
so installed capacity overshoots the target -- that overshoot is reported
explicitly rather than hidden.

Default figures are order-of-magnitude public benchmarks for seawater reverse
osmosis (SWRO) and brackish-water RO; override them with plant-specific data.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Dict

from water_capacity.models import DESALINATION, WaterSource


@dataclass(frozen=True)
class PlantModule:
    """One buildable desalination train."""

    name: str
    capacity_m3_per_day: float
    capex_usd: float
    opex_usd_per_m3: float
    energy_kwh_per_m3: float
    build_days: int
    lifetime_years: float = 25.0

    def __post_init__(self) -> None:
        if self.capacity_m3_per_day <= 0:
            raise ValueError("capacity_m3_per_day must be > 0")
        for field_name in ("capex_usd", "opex_usd_per_m3", "energy_kwh_per_m3", "build_days"):
            if getattr(self, field_name) < 0:
                raise ValueError(f"{field_name} must be >= 0")
        if self.lifetime_years <= 0:
            raise ValueError("lifetime_years must be > 0")


SWRO_TRAIN = PlantModule(
    name="swro-train-50k",
    capacity_m3_per_day=50_000.0,
    capex_usd=75_000_000.0,
    opex_usd_per_m3=0.45,
    energy_kwh_per_m3=3.5,
    build_days=540,
)

BRACKISH_RO_SKID = PlantModule(
    name="brackish-ro-skid-5k",
    capacity_m3_per_day=5_000.0,
    capex_usd=4_000_000.0,
    opex_usd_per_m3=0.25,
    energy_kwh_per_m3=1.2,
    build_days=150,
)

CONTAINERISED_EMERGENCY_UNIT = PlantModule(
    name="containerised-swro-1k",
    capacity_m3_per_day=1_000.0,
    capex_usd=1_600_000.0,
    opex_usd_per_m3=1.10,
    energy_kwh_per_m3=4.5,
    build_days=21,
    lifetime_years=10.0,
)

CATALOGUE = {m.name: m for m in (SWRO_TRAIN, BRACKISH_RO_SKID, CONTAINERISED_EMERGENCY_UNIT)}


@dataclass(frozen=True)
class SizingResult:
    module_name: str
    modules: int
    target_m3_per_day: float
    installed_capacity_m3_per_day: float
    firm_capacity_m3_per_day: float
    availability: float
    capex_usd: float
    opex_usd_per_day: float
    energy_kwh_per_day: float
    lcow_usd_per_m3: float
    build_days: int

    @property
    def overshoot_m3_per_day(self) -> float:
        return max(0.0, self.firm_capacity_m3_per_day - self.target_m3_per_day)

    def to_source(self, source_id: str) -> WaterSource:
        """Expose the sized plant as a :class:`WaterSource` for the planner."""
        return WaterSource(
            id=source_id,
            kind=DESALINATION,
            capacity_m3_per_day=self.installed_capacity_m3_per_day,
            unit_cost_usd_per_m3=self.lcow_usd_per_m3,
            energy_kwh_per_m3=self.energy_kwh_per_day / self.firm_capacity_m3_per_day
            if self.firm_capacity_m3_per_day > 0
            else 0.0,
            availability=self.availability,
            online_after_days=self.build_days,
        )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "module_name": self.module_name,
            "modules": self.modules,
            "target_m3_per_day": round(self.target_m3_per_day, 6),
            "installed_capacity_m3_per_day": round(self.installed_capacity_m3_per_day, 6),
            "firm_capacity_m3_per_day": round(self.firm_capacity_m3_per_day, 6),
            "overshoot_m3_per_day": round(self.overshoot_m3_per_day, 6),
            "availability": self.availability,
            "capex_usd": round(self.capex_usd, 2),
            "opex_usd_per_day": round(self.opex_usd_per_day, 2),
            "energy_kwh_per_day": round(self.energy_kwh_per_day, 2),
            "lcow_usd_per_m3": round(self.lcow_usd_per_m3, 4),
            "build_days": self.build_days,
        }


def size_desalination(
    target_m3_per_day: float,
    module: PlantModule = SWRO_TRAIN,
    *,
    availability: float = 0.9,
) -> SizingResult:
    """Size a plant that firmly delivers ``target_m3_per_day``.

    ``availability`` derates nameplate capacity for maintenance and intake
    outages, so the module count is driven by *firm* output, not nameplate.
    The levelised cost of water (LCOW) is a simple undiscounted
    capex-per-lifetime-volume plus opex, which is enough to rank options.
    """
    if target_m3_per_day < 0:
        raise ValueError("target_m3_per_day must be >= 0")
    if not 0.0 < availability <= 1.0:
        raise ValueError("availability must be within (0, 1]")

    per_module_firm = module.capacity_m3_per_day * availability
    modules = math.ceil(target_m3_per_day / per_module_firm) if target_m3_per_day > 0 else 0
    installed = modules * module.capacity_m3_per_day
    firm = modules * per_module_firm
    capex = modules * module.capex_usd
    opex_per_day = firm * module.opex_usd_per_m3
    energy_per_day = firm * module.energy_kwh_per_m3

    if firm > 0:
        lifetime_volume = firm * module.lifetime_years * 365.0
        lcow = capex / lifetime_volume + module.opex_usd_per_m3
    else:
        lcow = 0.0

    return SizingResult(
        module_name=module.name,
        modules=modules,
        target_m3_per_day=target_m3_per_day,
        installed_capacity_m3_per_day=installed,
        firm_capacity_m3_per_day=firm,
        availability=availability,
        capex_usd=capex,
        opex_usd_per_day=opex_per_day,
        energy_kwh_per_day=energy_per_day,
        lcow_usd_per_m3=lcow,
        build_days=module.build_days if modules else 0,
    )


def cheapest_module(target_m3_per_day: float, *, availability: float = 0.9) -> SizingResult:
    """Pick the catalogue module with the lowest LCOW for ``target``.

    Ties break on shorter build time, then on smaller overshoot -- an
    institution holding no water values speed over marginal cost.
    """
    options = [
        size_desalination(target_m3_per_day, module, availability=availability)
        for module in CATALOGUE.values()
    ]
    return min(
        options,
        key=lambda r: (round(r.lcow_usd_per_m3, 4), r.build_days, r.overshoot_m3_per_day),
    )
