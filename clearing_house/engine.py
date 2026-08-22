"""Deficit-matching clearing house with waste-aware offer sizing.

Problem this solves
-------------------
When an agent broadcasts an offer of everything it has to everyone who might
want it, most of that offered volume is never absorbed by a counterparty. The
unabsorbed part shows up as resource waste (offers held in escrow, shipped and
returned, or double-committed and then breached). Sizing every transfer to the
*announced* gap removes that failure mode.

This module is the shared implementation of that sizing rule: agents announce
deficits (:class:`Need`) and surpluses (:class:`Surplus`), and the clearing
house returns :class:`Transfer` objects whose quantities never exceed either
the receiver's remaining gap or the provider's remaining exportable stock.

Only the standard library is used, so the package can be dropped into any repo.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

EPS = 1e-9

#: Allocation policies used when demand for a resource exceeds supply.
POLICIES = ("priority", "proportional")


@dataclass(frozen=True)
class Need:
    """An announced deficit: ``agent`` is short ``deficit`` units of ``resource``.

    ``priority`` (>= 0) breaks ties when supply is scarce -- a starving agent
    with priority 2.0 is served before a merely uncomfortable one at 1.0.
    ``min_useful`` lets an agent refuse dust deliveries that cost more to ship
    than they are worth.
    """

    agent: str
    resource: str
    deficit: float
    priority: float = 1.0
    min_useful: float = 0.0

    def __post_init__(self) -> None:
        _require_non_negative(deficit=self.deficit, priority=self.priority,
                              min_useful=self.min_useful)


@dataclass(frozen=True)
class Surplus:
    """An announced surplus: ``agent`` can export up to ``available`` units.

    ``reserve`` is held back unconditionally (strategic stock), so the
    exportable amount is ``max(0, available - reserve)``. ``cost`` is an
    arbitrary per-unit transport/political cost; cheaper providers are drawn
    down first.
    """

    agent: str
    resource: str
    available: float
    reserve: float = 0.0
    cost: float = 0.0

    def __post_init__(self) -> None:
        _require_non_negative(available=self.available, reserve=self.reserve,
                              cost=self.cost)

    @property
    def exportable(self) -> float:
        return max(0.0, self.available - self.reserve)


@dataclass(frozen=True)
class Transfer:
    """A cleared, gap-sized movement of ``quantity`` units ``provider -> receiver``."""

    provider: str
    receiver: str
    resource: str
    quantity: float

    def to_dict(self) -> Dict[str, object]:
        return {
            "provider": self.provider,
            "receiver": self.receiver,
            "resource": self.resource,
            "quantity": round(self.quantity, 6),
        }


@dataclass
class ClearingReport:
    """Result of one clearing round, plus the waste accounting that motivated it."""

    transfers: List[Transfer] = field(default_factory=list)
    unmet: Dict[Tuple[str, str], float] = field(default_factory=dict)
    unused: Dict[Tuple[str, str], float] = field(default_factory=dict)
    broadcast_offer_volume: float = 0.0

    @property
    def cleared_volume(self) -> float:
        return sum(t.quantity for t in self.transfers)

    @property
    def waste_avoided(self) -> float:
        """Offered-but-unabsorbable volume that broadcasting would have created.

        The broadcast baseline is what agents do without a clearing house: every
        provider offers each announced need as much as it could plausibly ship,
        i.e. ``min(provider.exportable, need.deficit)`` per (provider, need)
        pair. Only ``cleared_volume`` of that is ever absorbed; the rest is the
        waste this engine removes.
        """
        return max(0.0, self.broadcast_offer_volume - self.cleared_volume)

    @property
    def waste_ratio(self) -> float:
        """``waste_avoided`` as a fraction of the broadcast baseline (0..1)."""
        if self.broadcast_offer_volume <= EPS:
            return 0.0
        return self.waste_avoided / self.broadcast_offer_volume

    def fill_rate(self, requested: float) -> float:
        """Share of ``requested`` demand that was actually cleared (0..1)."""
        if requested <= EPS:
            return 1.0
        return min(1.0, self.cleared_volume / requested)

    def transfers_for(self, agent: str) -> List[Transfer]:
        return [t for t in self.transfers
                if agent in (t.provider, t.receiver)]

    def to_dict(self) -> Dict[str, object]:
        return {
            "transfers": [t.to_dict() for t in self.transfers],
            "unmet": {f"{a}:{r}": round(q, 6) for (a, r), q in self.unmet.items()},
            "unused": {f"{a}:{r}": round(q, 6) for (a, r), q in self.unused.items()},
            "cleared_volume": round(self.cleared_volume, 6),
            "broadcast_offer_volume": round(self.broadcast_offer_volume, 6),
            "waste_avoided": round(self.waste_avoided, 6),
            "waste_ratio": round(self.waste_ratio, 6),
        }


def size_offer(deficit: float, exportable: float, *, already_committed: float = 0.0,
               min_transfer: float = 0.0) -> float:
    """Size a single offer to the announced gap instead of to what you hold.

    Returns the largest quantity that is simultaneously (a) still needed after
    ``already_committed`` other deliveries and (b) actually exportable, or
    ``0.0`` if that quantity is below ``min_transfer``.
    """
    _require_non_negative(deficit=deficit, exportable=exportable,
                          already_committed=already_committed,
                          min_transfer=min_transfer)
    remaining_gap = max(0.0, deficit - already_committed)
    qty = min(remaining_gap, exportable)
    if qty <= EPS or qty + EPS < min_transfer:
        return 0.0
    return qty


class ClearingHouse:
    """Clears announced deficits against announced surpluses, per resource.

    ``policy``:
        * ``"priority"`` -- fill needs in descending priority order (largest
          deficit first on ties); good for triage.
        * ``"proportional"`` -- when supply is short, split it in proportion to
          ``deficit * priority`` so everybody gets partially covered.

    ``min_transfer`` suppresses dust transfers whose overhead exceeds their
    value; the suppressed volume stays with the provider as unused surplus
    rather than being shipped.
    """

    def __init__(self, *, policy: str = "priority", min_transfer: float = 0.0,
                 allow_self_transfer: bool = False) -> None:
        if policy not in POLICIES:
            raise ValueError(f"unknown policy {policy!r}, expected one of {POLICIES}")
        _require_non_negative(min_transfer=min_transfer)
        self.policy = policy
        self.min_transfer = min_transfer
        self.allow_self_transfer = allow_self_transfer

    def clear(self, needs: Iterable[Need], surpluses: Iterable[Surplus]) -> ClearingReport:
        needs = [n for n in needs if n.deficit > EPS]
        surpluses = [s for s in surpluses if s.exportable > EPS]
        report = ClearingReport()

        resources = sorted({n.resource for n in needs} | {s.resource for s in surpluses})
        for resource in resources:
            res_needs = [n for n in needs if n.resource == resource]
            res_surpluses = [s for s in surpluses if s.resource == resource]
            report.broadcast_offer_volume += _broadcast_baseline(
                res_needs, res_surpluses, self.allow_self_transfer)
            self._clear_resource(resource, res_needs, res_surpluses, report)

        return report

    # -- internals ---------------------------------------------------------

    def _clear_resource(self, resource: str, needs: Sequence[Need],
                        surpluses: Sequence[Surplus], report: ClearingReport) -> None:
        pools: Dict[str, float] = {}
        for s in surpluses:
            pools[s.agent] = pools.get(s.agent, 0.0) + s.exportable
        cost_of = {s.agent: s.cost for s in surpluses}
        # Cheapest, then largest pool first: fewer, bigger shipments.
        provider_order = sorted(pools, key=lambda a: (cost_of.get(a, 0.0), -pools[a], a))

        targets = self._targets(needs, sum(pools.values()))

        for need, target in targets:
            committed = 0.0
            matched: List[Transfer] = []
            for provider in provider_order:
                if committed + EPS >= target:
                    break
                if provider == need.agent and not self.allow_self_transfer:
                    continue
                qty = size_offer(
                    target,
                    pools[provider],
                    already_committed=committed,
                    min_transfer=self.min_transfer,
                )
                if qty <= 0.0:
                    continue
                pools[provider] -= qty
                committed += qty
                matched.append(Transfer(provider, need.agent, resource, qty))

            if committed + EPS < need.min_useful:
                # Below the receiver's usefulness floor: shipping this would be
                # pure waste, so return every unit to its provider's pool.
                for t in matched:
                    pools[t.provider] += t.quantity
                matched = []
                committed = 0.0
            report.transfers.extend(matched)

            if need.deficit - committed > EPS:
                key = (need.agent, resource)
                report.unmet[key] = report.unmet.get(key, 0.0) + (need.deficit - committed)

        for provider, left in pools.items():
            if left > EPS:
                report.unused[(provider, resource)] = left

    def _targets(self, needs: Sequence[Need], supply: float) -> List[Tuple[Need, float]]:
        """Per-need quantity to actually try to source, given total ``supply``."""
        total_deficit = sum(n.deficit for n in needs)
        if self.policy == "proportional" and total_deficit > supply + EPS:
            weights = {id(n): n.deficit * max(0.0, n.priority) for n in needs}
            total_weight = sum(weights.values())
            if total_weight <= EPS:  # everyone at priority 0: fall back to equal split
                share = supply / len(needs)
                return [(n, min(n.deficit, share)) for n in needs]
            return [(n, min(n.deficit, supply * weights[id(n)] / total_weight))
                    for n in _by_priority(needs)]
        return [(n, n.deficit) for n in _by_priority(needs)]


def _by_priority(needs: Sequence[Need]) -> List[Need]:
    return sorted(needs, key=lambda n: (-n.priority, -n.deficit, n.agent))


def _broadcast_baseline(needs: Sequence[Need], surpluses: Sequence[Surplus],
                        allow_self_transfer: bool) -> float:
    """Volume that would be offered if every provider broadcast to every need."""
    total = 0.0
    for s in surpluses:
        for n in needs:
            if s.agent == n.agent and not allow_self_transfer:
                continue
            total += min(s.exportable, n.deficit)
    return total


def _require_non_negative(**values: float) -> None:
    for name, value in values.items():
        if value is None or value < 0:
            raise ValueError(f"{name} must be >= 0, got {value!r}")


def clear_from_stocks(stocks: Dict[str, Dict[str, Dict[str, float]]], *,
                      policy: str = "priority",
                      min_transfer: float = 0.0,
                      priorities: Optional[Dict[str, float]] = None) -> ClearingReport:
    """Convenience adapter: derive needs/surpluses from ``stock`` vs ``baseline``.

    ``stocks`` maps ``agent -> resource -> {"stock": x, "baseline": y}``
    (extra keys such as ``"reserve"`` and ``"cost"`` are forwarded). Any agent
    below baseline announces the gap as a deficit; anyone above announces the
    excess as a surplus.
    """
    priorities = priorities or {}
    needs: List[Need] = []
    surpluses: List[Surplus] = []
    for agent, resources in stocks.items():
        for resource, values in resources.items():
            stock = float(values.get("stock", 0.0))
            baseline = float(values.get("baseline", 0.0))
            gap = baseline - stock
            if gap > EPS:
                needs.append(Need(agent, resource, gap,
                                  priority=float(priorities.get(agent, 1.0)),
                                  min_useful=float(values.get("min_useful", 0.0))))
            elif -gap > EPS:
                surpluses.append(Surplus(agent, resource, -gap,
                                         reserve=float(values.get("reserve", 0.0)),
                                         cost=float(values.get("cost", 0.0))))
    return ClearingHouse(policy=policy, min_transfer=min_transfer).clear(needs, surpluses)
