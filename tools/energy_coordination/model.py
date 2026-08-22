"""Domain model for cross-border energy-shortage coordination.

Everything is expressed in GWh over the response window (one simulation tick,
one day, one week -- the module is unit-agnostic as long as you are
consistent) and in an abstract monetary unit per GWh.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Tuple


@dataclass(frozen=True)
class Region:
    """A grid area (country, state, balancing authority) in the scenario."""

    id: str
    supply_gwh: float
    demand_gwh: float
    name: str = ""
    reserve_margin: float = 0.0
    """Fraction of own supply the region refuses to export (self-insurance)."""
    criticality: float = 1.0
    """Priority weight for unserved load (hospitals, water pumping, heating)."""
    export_cost_per_gwh: float = 0.0
    """Price the region charges for exported energy."""

    def __post_init__(self) -> None:
        if self.supply_gwh < 0 or self.demand_gwh < 0:
            raise ValueError(f"region {self.id}: supply/demand must be non-negative")
        if not 0.0 <= self.reserve_margin < 1.0:
            raise ValueError(f"region {self.id}: reserve_margin must be in [0, 1)")
        if self.criticality <= 0:
            raise ValueError(f"region {self.id}: criticality must be positive")

    @property
    def label(self) -> str:
        return self.name or self.id

    @property
    def balance_gwh(self) -> float:
        return self.supply_gwh - self.demand_gwh

    @property
    def deficit_gwh(self) -> float:
        return max(0.0, -self.balance_gwh)

    @property
    def exportable_gwh(self) -> float:
        """Surplus left after covering own demand and holding back reserves."""
        return max(0.0, self.balance_gwh - self.reserve_margin * self.supply_gwh)


@dataclass(frozen=True)
class Interconnector:
    """A transmission corridor between two regions.

    ``capacity_gwh`` is the *shared* headroom of the corridor: energy flowing
    one way consumes capacity available to the other way.
    """

    a: str
    b: str
    capacity_gwh: float
    loss_fraction: float = 0.02
    wheeling_cost_per_gwh: float = 0.0
    bidirectional: bool = True

    def __post_init__(self) -> None:
        if self.a == self.b:
            raise ValueError("interconnector endpoints must differ")
        if self.capacity_gwh < 0:
            raise ValueError(f"interconnector {self.a}-{self.b}: capacity must be non-negative")
        if not 0.0 <= self.loss_fraction < 1.0:
            raise ValueError(f"interconnector {self.a}-{self.b}: loss_fraction must be in [0, 1)")

    def directions(self) -> List[tuple[str, str]]:
        return [(self.a, self.b), (self.b, self.a)] if self.bidirectional else [(self.a, self.b)]


@dataclass
class Scenario:
    """A crisis snapshot: who has what, what wires connect them, and how badly
    unserved load hurts."""

    regions: List[Region]
    interconnectors: List[Interconnector] = field(default_factory=list)
    unserved_cost_per_gwh: float = 1000.0
    """Value of lost load. Transfers are only made when cheaper than this."""
    label: str = "energy_shortage"

    def __post_init__(self) -> None:
        ids = [r.id for r in self.regions]
        duplicates = {i for i in ids if ids.count(i) > 1}
        if duplicates:
            raise ValueError(f"duplicate region ids: {sorted(duplicates)}")
        known = set(ids)
        for link in self.interconnectors:
            unknown = {link.a, link.b} - known
            if unknown:
                raise ValueError(f"interconnector references unknown region(s): {sorted(unknown)}")
        if self.unserved_cost_per_gwh <= 0:
            raise ValueError("unserved_cost_per_gwh must be positive")

    def region(self, region_id: str) -> Region:
        for r in self.regions:
            if r.id == region_id:
                return r
        raise KeyError(region_id)

    @property
    def total_deficit_gwh(self) -> float:
        return sum(r.deficit_gwh for r in self.regions)

    @property
    def total_exportable_gwh(self) -> float:
        return sum(r.exportable_gwh for r in self.regions)

    @classmethod
    def from_dict(cls, payload: Dict[str, Any]) -> "Scenario":
        return cls(
            regions=[Region(**r) for r in payload["regions"]],
            interconnectors=[Interconnector(**c) for c in payload.get("interconnectors", [])],
            unserved_cost_per_gwh=float(payload.get("unserved_cost_per_gwh", 1000.0)),
            label=payload.get("label", "energy_shortage"),
        )


@dataclass(frozen=True)
class Transfer:
    """One scheduled cross-border flow, possibly wheeled through transit
    regions (``path`` lists every region it crosses, origin first)."""

    from_region: str
    to_region: str
    sent_gwh: float
    delivered_gwh: float
    cost: float
    path: Tuple[str, ...] = ()

    @property
    def loss_gwh(self) -> float:
        return self.sent_gwh - self.delivered_gwh

    @property
    def route(self) -> str:
        return " -> ".join(self.path or (self.from_region, self.to_region))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "from_region": self.from_region,
            "to_region": self.to_region,
            "path": list(self.path or (self.from_region, self.to_region)),
            "sent_gwh": round(self.sent_gwh, 6),
            "delivered_gwh": round(self.delivered_gwh, 6),
            "loss_gwh": round(self.loss_gwh, 6),
            "cost": round(self.cost, 6),
        }


@dataclass
class CoordinationPlan:
    """The output of :func:`coordinate` -- an executable transfer schedule plus
    the residual risk the transfers could not remove."""

    scenario_label: str
    transfers: List[Transfer]
    unmet_gwh: Dict[str, float]
    initial_deficit_gwh: Dict[str, float]
    corridor_utilization: Dict[str, float]
    transfer_cost: float

    @property
    def total_delivered_gwh(self) -> float:
        return sum(t.delivered_gwh for t in self.transfers)

    @property
    def total_loss_gwh(self) -> float:
        return sum(t.loss_gwh for t in self.transfers)

    @property
    def total_unmet_gwh(self) -> float:
        return sum(self.unmet_gwh.values())

    @property
    def initial_shortfall_gwh(self) -> float:
        return sum(self.initial_deficit_gwh.values())

    @property
    def coverage(self) -> float:
        """Fraction of the initial shortfall covered by the plan (0..1)."""
        shortfall = self.initial_shortfall_gwh
        if shortfall <= 0:
            return 1.0
        return 1.0 - self.total_unmet_gwh / shortfall

    def transfers_for(self, region_id: str) -> List[Transfer]:
        return [t for t in self.transfers if region_id in (t.from_region, t.to_region)]

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scenario": self.scenario_label,
            "transfers": [t.to_dict() for t in self.transfers],
            "unmet_gwh": {k: round(v, 6) for k, v in self.unmet_gwh.items()},
            "initial_deficit_gwh": {k: round(v, 6) for k, v in self.initial_deficit_gwh.items()},
            "corridor_utilization": {k: round(v, 6) for k, v in self.corridor_utilization.items()},
            "totals": {
                "delivered_gwh": round(self.total_delivered_gwh, 6),
                "loss_gwh": round(self.total_loss_gwh, 6),
                "unmet_gwh": round(self.total_unmet_gwh, 6),
                "initial_shortfall_gwh": round(self.initial_shortfall_gwh, 6),
                "coverage": round(self.coverage, 6),
                "transfer_cost": round(self.transfer_cost, 6),
            },
        }

    def summary(self) -> str:
        lines = [
            f"Coordination plan for '{self.scenario_label}'",
            f"  shortfall {self.initial_shortfall_gwh:,.1f} GWh -> unmet {self.total_unmet_gwh:,.1f} GWh "
            f"({self.coverage * 100:.1f}% covered)",
            f"  delivered {self.total_delivered_gwh:,.1f} GWh over {len(self.transfers)} transfer(s), "
            f"losses {self.total_loss_gwh:,.1f} GWh, cost {self.transfer_cost:,.0f}",
        ]
        for t in sorted(self.transfers, key=lambda x: -x.delivered_gwh):
            lines.append(
                f"    {t.route}: send {t.sent_gwh:,.1f} GWh, "
                f"deliver {t.delivered_gwh:,.1f} GWh (cost {t.cost:,.0f})"
            )
        still_short = {k: v for k, v in self.unmet_gwh.items() if v > 1e-6}
        if still_short:
            lines.append("  still short:")
            for region_id, gwh in sorted(still_short.items(), key=lambda kv: -kv[1]):
                lines.append(f"    {region_id}: {gwh:,.1f} GWh")
        return "\n".join(lines)


__all__ = [
    "Region",
    "Interconnector",
    "Scenario",
    "Transfer",
    "CoordinationPlan",
]
