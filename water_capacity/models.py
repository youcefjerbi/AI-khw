"""Data model for water supply and demand.

Stdlib only: this package is intentionally free of dependencies so it can be
dropped into any repository (including a simulation agent, a FastAPI service
or a batch job) without pulling in a solver stack.

Units are explicit everywhere: volumes are cubic metres per day (m3/day),
money is USD, energy is kWh.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

DESALINATION = "desalination"
AQUIFER = "aquifer"
RESERVOIR = "reservoir"
RECYCLING = "recycling"
IMPORT = "import"

SOURCE_KINDS = (DESALINATION, AQUIFER, RESERVOIR, RECYCLING, IMPORT)


@dataclass(frozen=True)
class WaterSource:
    """A physical or contractual way of putting water into the network.

    ``sustainable_yield_m3_per_day`` caps extraction below nameplate capacity
    for renewable-but-depletable sources (aquifers, rivers); ``availability``
    models plant uptime / seasonality as a fraction of nameplate capacity.
    """

    id: str
    kind: str
    capacity_m3_per_day: float
    unit_cost_usd_per_m3: float
    energy_kwh_per_m3: float = 0.0
    sustainable_yield_m3_per_day: Optional[float] = None
    availability: float = 1.0
    online_after_days: int = 0

    def __post_init__(self) -> None:
        if not self.id:
            raise ValueError("source id must be non-empty")
        if self.kind not in SOURCE_KINDS:
            raise ValueError(f"unknown source kind {self.kind!r}; expected one of {SOURCE_KINDS}")
        if self.capacity_m3_per_day < 0:
            raise ValueError("capacity_m3_per_day must be >= 0")
        if self.unit_cost_usd_per_m3 < 0:
            raise ValueError("unit_cost_usd_per_m3 must be >= 0")
        if self.energy_kwh_per_m3 < 0:
            raise ValueError("energy_kwh_per_m3 must be >= 0")
        if not 0.0 <= self.availability <= 1.0:
            raise ValueError("availability must be within [0, 1]")
        if self.sustainable_yield_m3_per_day is not None and self.sustainable_yield_m3_per_day < 0:
            raise ValueError("sustainable_yield_m3_per_day must be >= 0")
        if self.online_after_days < 0:
            raise ValueError("online_after_days must be >= 0")

    def deliverable_m3_per_day(self, day: int = 0) -> float:
        """Volume this source can actually deliver on ``day``."""
        if day < self.online_after_days:
            return 0.0
        volume = self.capacity_m3_per_day * self.availability
        if self.sustainable_yield_m3_per_day is not None:
            volume = min(volume, self.sustainable_yield_m3_per_day)
        return volume

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "WaterSource":
        return cls(**payload)


@dataclass(frozen=True)
class WaterDemand:
    """Unserved water need of one consumer (region, city, institution).

    ``severity`` is a caller-supplied weight (population at risk, health
    criticality, crisis multiplier). It only affects *ordering* of service, not
    the total volume served.
    """

    region: str
    need_m3_per_day: float
    severity: float = 1.0
    max_delivery_m3_per_day: Optional[float] = None

    def __post_init__(self) -> None:
        if not self.region:
            raise ValueError("region must be non-empty")
        if self.need_m3_per_day < 0:
            raise ValueError("need_m3_per_day must be >= 0")
        if self.severity <= 0:
            raise ValueError("severity must be > 0")
        if self.max_delivery_m3_per_day is not None and self.max_delivery_m3_per_day < 0:
            raise ValueError("max_delivery_m3_per_day must be >= 0")

    def servable_m3_per_day(self) -> float:
        """Need after applying the logistics / pipeline ceiling."""
        if self.max_delivery_m3_per_day is None:
            return self.need_m3_per_day
        return min(self.need_m3_per_day, self.max_delivery_m3_per_day)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "WaterDemand":
        return cls(**payload)
