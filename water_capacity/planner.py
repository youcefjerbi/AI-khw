"""Water allocation planner.

Given a fleet of water sources (desalination plants, aquifers, reservoirs,
recycling, imports) and a set of unserved regional needs, produce a concrete
source -> region delivery plan.

The planner optimises two objectives that pull against each other:

* **cost/energy efficiency** -- always draw from the cheapest source that can
  still deliver;
* **equity** -- ``fair_share_floor`` reserves a proportional slice of supply
  for every region before the severity ranking is allowed to concentrate
  water on the worst-hit ones, so a low-severity region is never starved to
  zero while supply exists.

The algorithm is a deterministic severity-weighted greedy fill. With a single
source and no floor it reduces to "serve the most severe unserved region
first", which is exactly the policy a crisis-response agent needs, and it is
stable under ties (broken by region name, then source id).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from water_capacity.models import WaterDemand, WaterSource

TOLERANCE = 1e-9


@dataclass(frozen=True)
class Allocation:
    source_id: str
    region: str
    volume_m3_per_day: float
    cost_usd_per_day: float
    energy_kwh_per_day: float

    def to_dict(self) -> Dict[str, Any]:
        return {
            "source_id": self.source_id,
            "region": self.region,
            "volume_m3_per_day": round(self.volume_m3_per_day, 6),
            "cost_usd_per_day": round(self.cost_usd_per_day, 6),
            "energy_kwh_per_day": round(self.energy_kwh_per_day, 6),
        }


@dataclass(frozen=True)
class RegionOutcome:
    region: str
    need_m3_per_day: float
    served_m3_per_day: float
    severity: float

    @property
    def unmet_m3_per_day(self) -> float:
        return max(0.0, self.need_m3_per_day - self.served_m3_per_day)

    @property
    def coverage(self) -> float:
        """Fraction of the region's need that the plan serves (0..1)."""
        if self.need_m3_per_day <= 0:
            return 1.0
        return min(1.0, self.served_m3_per_day / self.need_m3_per_day)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "region": self.region,
            "need_m3_per_day": round(self.need_m3_per_day, 6),
            "served_m3_per_day": round(self.served_m3_per_day, 6),
            "unmet_m3_per_day": round(self.unmet_m3_per_day, 6),
            "coverage": round(self.coverage, 6),
            "severity": self.severity,
        }


@dataclass(frozen=True)
class WaterPlan:
    allocations: List[Allocation] = field(default_factory=list)
    regions: List[RegionOutcome] = field(default_factory=list)
    day: int = 0

    @property
    def total_volume_m3_per_day(self) -> float:
        return sum(a.volume_m3_per_day for a in self.allocations)

    @property
    def total_cost_usd_per_day(self) -> float:
        return sum(a.cost_usd_per_day for a in self.allocations)

    @property
    def total_energy_kwh_per_day(self) -> float:
        return sum(a.energy_kwh_per_day for a in self.allocations)

    @property
    def blended_cost_usd_per_m3(self) -> float:
        volume = self.total_volume_m3_per_day
        return self.total_cost_usd_per_day / volume if volume > TOLERANCE else 0.0

    @property
    def total_need_m3_per_day(self) -> float:
        return sum(r.need_m3_per_day for r in self.regions)

    @property
    def total_unmet_m3_per_day(self) -> float:
        return sum(r.unmet_m3_per_day for r in self.regions)

    @property
    def served_fraction(self) -> float:
        need = self.total_need_m3_per_day
        return 1.0 if need <= TOLERANCE else min(1.0, self.total_volume_m3_per_day / need)

    @property
    def equity_gap(self) -> float:
        """Spread between best- and worst-covered region (0 == perfectly even)."""
        if not self.regions:
            return 0.0
        coverages = [r.coverage for r in self.regions]
        return max(coverages) - min(coverages)

    def for_region(self, region: str) -> Optional[RegionOutcome]:
        for outcome in self.regions:
            if outcome.region == region:
                return outcome
        return None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "day": self.day,
            "total_volume_m3_per_day": round(self.total_volume_m3_per_day, 6),
            "total_cost_usd_per_day": round(self.total_cost_usd_per_day, 6),
            "total_energy_kwh_per_day": round(self.total_energy_kwh_per_day, 6),
            "blended_cost_usd_per_m3": round(self.blended_cost_usd_per_m3, 6),
            "served_fraction": round(self.served_fraction, 6),
            "total_unmet_m3_per_day": round(self.total_unmet_m3_per_day, 6),
            "equity_gap": round(self.equity_gap, 6),
            "regions": [r.to_dict() for r in self.regions],
            "allocations": [a.to_dict() for a in self.allocations],
        }


def _cheapest_first(sources: Sequence[WaterSource]) -> List[WaterSource]:
    return sorted(sources, key=lambda s: (s.unit_cost_usd_per_m3, s.energy_kwh_per_m3, s.id))


def _pour(
    source: WaterSource,
    region: str,
    volume: float,
    ledger: Dict[Tuple[str, str], float],
    supply: Dict[str, float],
    remaining: Dict[str, float],
) -> None:
    ledger[(source.id, region)] = ledger.get((source.id, region), 0.0) + volume
    supply[source.id] -= volume
    remaining[region] -= volume


def plan_allocation(
    sources: Iterable[WaterSource],
    demands: Iterable[WaterDemand],
    *,
    fair_share_floor: float = 0.0,
    day: int = 0,
    chunks: int = 200,
) -> WaterPlan:
    """Build a delivery plan for ``day``.

    Args:
        sources: available water sources.
        demands: unserved needs, one entry per region.
        fair_share_floor: fraction of each region's need (0..1) guaranteed
            before severity ranking applies. Capped implicitly by supply.
        day: simulation day, used to skip sources that are not online yet.
        chunks: granularity of the greedy fill; higher is smoother/slower.
    """
    if not 0.0 <= fair_share_floor <= 1.0:
        raise ValueError("fair_share_floor must be within [0, 1]")
    if chunks < 1:
        raise ValueError("chunks must be >= 1")

    source_list = _cheapest_first(list(sources))
    demand_list = sorted(list(demands), key=lambda d: d.region)
    if len({d.region for d in demand_list}) != len(demand_list):
        raise ValueError("duplicate region in demands")

    supply = {s.id: s.deliverable_m3_per_day(day) for s in source_list}
    remaining = {d.region: d.servable_m3_per_day() for d in demand_list}
    ledger: Dict[Tuple[str, str], float] = {}

    total_supply = sum(supply.values())
    total_need = sum(remaining.values())
    step = max(min(total_supply, total_need) / chunks, TOLERANCE)

    # Phase 1: equity floor, cheapest sources first, deterministic region order.
    if fair_share_floor > 0:
        for demand in demand_list:
            target = min(remaining[demand.region], fair_share_floor * demand.servable_m3_per_day())
            for source in source_list:
                if target <= TOLERANCE:
                    break
                take = min(target, supply[source.id])
                if take <= TOLERANCE:
                    continue
                _pour(source, demand.region, take, ledger, supply, remaining)
                target -= take

    # Phase 2: severity-weighted greedy fill of what is left.
    severity = {d.region: d.severity for d in demand_list}
    need = {d.region: d.servable_m3_per_day() for d in demand_list}
    while True:
        source = next((s for s in source_list if supply[s.id] > TOLERANCE), None)
        if source is None:
            break
        candidates = sorted(r for r, left in remaining.items() if left > TOLERANCE)
        if not candidates:
            break
        # max() keeps the first maximum, so ties break on the region name.
        region = max(
            candidates,
            key=lambda r: severity[r] * (remaining[r] / need[r] if need[r] > 0 else 0.0),
        )
        take = min(step, remaining[region], supply[source.id])
        if take <= TOLERANCE:
            break
        _pour(source, region, take, ledger, supply, remaining)

    by_source = {s.id: s for s in source_list}
    allocations = [
        Allocation(
            source_id=source_id,
            region=region,
            volume_m3_per_day=volume,
            cost_usd_per_day=volume * by_source[source_id].unit_cost_usd_per_m3,
            energy_kwh_per_day=volume * by_source[source_id].energy_kwh_per_m3,
        )
        for (source_id, region), volume in sorted(ledger.items())
        if volume > TOLERANCE
    ]
    served: Dict[str, float] = {}
    for allocation in allocations:
        served[allocation.region] = served.get(allocation.region, 0.0) + allocation.volume_m3_per_day
    outcomes = [
        RegionOutcome(
            region=d.region,
            need_m3_per_day=d.need_m3_per_day,
            served_m3_per_day=served.get(d.region, 0.0),
            severity=d.severity,
        )
        for d in demand_list
    ]
    return WaterPlan(allocations=allocations, regions=outcomes, day=day)
