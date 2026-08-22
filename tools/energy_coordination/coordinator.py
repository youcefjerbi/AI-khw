"""The optimizer: turn an energy-shortage snapshot into a transfer schedule.

Algorithm -- successive best-value paths
---------------------------------------
Transmission losses make this a *generalized* (lossy) flow problem: a GWh that
enters a corridor is not the GWh that leaves it, so a textbook min-cost flow,
which conserves flow on every edge, cannot represent it. Instead we augment one
route at a time:

1. From every region with exportable surplus, run a Dijkstra search over the
   corridor graph using the **cost to deliver one GWh** as the distance label::

       cost_to(u) = (cost_to(v) + wheeling(v->u)) / (1 - loss(v->u))

   The label is non-decreasing along a path (costs and losses are
   non-negative), so Dijkstra is valid, and multi-hop *transit* routes fall out
   for free (e.g. Mongolia -> China -> Japan).
2. Pick the deficit region with the highest net value
   ``unserved_cost * criticality - cost_to(region)``. If no region has positive
   net value, stop: the remaining load is cheaper to shed than to serve, which
   is exactly the triage decision a coordinator has to make explicitly.
3. Push as much as the tightest constraint on that route allows (exportable
   surplus, corridor headroom net of losses, remaining deficit), decrement the
   residual capacities and repeat.

Each augmentation is optimal for the region it serves given the current
residual network; the overall schedule is a greedy (not provably globally
optimal) solution, which in exchange keeps the module dependency-free,
deterministic and fast enough to run inside a simulation tick.
"""
from __future__ import annotations

import heapq
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

from .model import CoordinationPlan, Interconnector, Scenario, Transfer

TOLERANCE = 1e-9
MAX_AUGMENTATIONS = 10_000


@dataclass(frozen=True)
class _Route:
    """A candidate delivery route: the regions it passes through, the corridors
    it uses, and what one delivered GWh costs along it."""

    path: Tuple[str, ...]
    corridors: Tuple[int, ...]
    cost_per_gwh: float

    @property
    def origin(self) -> str:
        return self.path[0]

    @property
    def destination(self) -> str:
        return self.path[-1]


def coordinate(
    scenario: Scenario,
    *,
    tolerance: float = TOLERANCE,
    max_augmentations: int = MAX_AUGMENTATIONS,
) -> CoordinationPlan:
    """Compute a loss-, capacity- and priority-aware transfer schedule."""
    initial_deficit = {r.id: r.deficit_gwh for r in scenario.regions if r.deficit_gwh > tolerance}
    remaining_deficit = dict(initial_deficit)
    remaining_export = {r.id: r.exportable_gwh for r in scenario.regions}
    headroom = {i: link.capacity_gwh for i, link in enumerate(scenario.interconnectors)}
    used = {i: 0.0 for i in headroom}

    adjacency = _build_adjacency(scenario)
    # (origin, destination, path) -> [sent, delivered, cost]
    schedule: Dict[Tuple[str, str, Tuple[str, ...]], List[float]] = {}

    for _ in range(max_augmentations):
        route = _best_route(scenario, adjacency, remaining_export, remaining_deficit, headroom, tolerance)
        if route is None:
            break
        factors = _hop_factors(scenario, route)
        delivered = _push(route, factors, remaining_export, remaining_deficit, headroom, used, tolerance)
        if delivered <= tolerance:
            break
        entry = schedule.setdefault((route.origin, route.destination, route.path), [0.0, 0.0, 0.0])
        entry[0] += delivered * factors[0]
        entry[1] += delivered
        entry[2] += delivered * route.cost_per_gwh

    transfers = [
        Transfer(from_region=origin, to_region=dest, sent_gwh=sent, delivered_gwh=delivered, cost=cost, path=path)
        for (origin, dest, path), (sent, delivered, cost) in sorted(schedule.items())
        if delivered > tolerance
    ]
    utilization = {
        _corridor_key(link): (used[i] / link.capacity_gwh if link.capacity_gwh else 0.0)
        for i, link in enumerate(scenario.interconnectors)
    }
    return CoordinationPlan(
        scenario_label=scenario.label,
        transfers=transfers,
        unmet_gwh={rid: max(0.0, gwh) for rid, gwh in remaining_deficit.items()},
        initial_deficit_gwh=initial_deficit,
        corridor_utilization=utilization,
        transfer_cost=sum(t.cost for t in transfers),
    )


def _build_adjacency(scenario: Scenario) -> Dict[str, List[Tuple[str, int]]]:
    """region -> list of (neighbour, interconnector index) usable in that direction."""
    adjacency: Dict[str, List[Tuple[str, int]]] = {r.id: [] for r in scenario.regions}
    for index, link in enumerate(scenario.interconnectors):
        for frm, to in link.directions():
            adjacency[frm].append((to, index))
    return adjacency


def _best_route(
    scenario: Scenario,
    adjacency: Dict[str, List[Tuple[str, int]]],
    remaining_export: Dict[str, float],
    remaining_deficit: Dict[str, float],
    headroom: Dict[int, float],
    tolerance: float,
) -> Optional[_Route]:
    """Dijkstra from all exporters at once; return the most valuable route."""
    best_cost: Dict[str, float] = {}
    previous: Dict[str, Tuple[str, int]] = {}
    queue: List[Tuple[float, str]] = []
    for region in scenario.regions:
        if remaining_export.get(region.id, 0.0) > tolerance:
            best_cost[region.id] = region.export_cost_per_gwh
            heapq.heappush(queue, (region.export_cost_per_gwh, region.id))

    settled: set[str] = set()
    while queue:
        cost, node = heapq.heappop(queue)
        if node in settled or cost > best_cost.get(node, float("inf")) + tolerance:
            continue
        settled.add(node)
        for neighbour, index in adjacency[node]:
            if headroom[index] <= tolerance:
                continue
            link = scenario.interconnectors[index]
            candidate = (cost + link.wheeling_cost_per_gwh) / (1.0 - link.loss_fraction)
            if candidate < best_cost.get(neighbour, float("inf")) - tolerance:
                best_cost[neighbour] = candidate
                previous[neighbour] = (node, index)
                heapq.heappush(queue, (candidate, neighbour))

    best: Optional[_Route] = None
    best_net = tolerance
    for region_id, deficit in remaining_deficit.items():
        if deficit <= tolerance or region_id not in best_cost:
            continue
        if region_id not in previous:
            continue  # a region can't serve itself
        value = scenario.unserved_cost_per_gwh * scenario.region(region_id).criticality
        net = value - best_cost[region_id]
        if net > best_net:
            best_net = net
            best = _route_to(region_id, previous, best_cost[region_id])
    return best


def _route_to(destination: str, previous: Dict[str, Tuple[str, int]], cost_per_gwh: float) -> _Route:
    path = [destination]
    corridors: List[int] = []
    node = destination
    while node in previous:
        node, index = previous[node]
        path.append(node)
        corridors.append(index)
    return _Route(tuple(reversed(path)), tuple(reversed(corridors)), cost_per_gwh)


def _hop_factors(scenario: Scenario, route: _Route) -> List[float]:
    """Per-hop multiplier: GWh flowing on that hop per GWh delivered at the end.

    ``factors[0]`` is therefore what the origin must export per delivered GWh.
    """
    factors: List[float] = []
    factor = 1.0
    for index in reversed(route.corridors):
        factor /= 1.0 - scenario.interconnectors[index].loss_fraction
        factors.append(factor)
    factors.reverse()
    return factors


def _push(
    route: _Route,
    factors: List[float],
    remaining_export: Dict[str, float],
    remaining_deficit: Dict[str, float],
    headroom: Dict[int, float],
    used: Dict[int, float],
    tolerance: float,
) -> float:
    """Send as much as ``route`` allows; returns GWh delivered at its end."""
    delivered = min(
        remaining_deficit[route.destination],
        remaining_export[route.origin] / factors[0],
    )
    for index, hop_factor in zip(route.corridors, factors):
        delivered = min(delivered, headroom[index] / hop_factor)
    if delivered <= tolerance:
        return 0.0

    remaining_deficit[route.destination] -= delivered
    remaining_export[route.origin] -= delivered * factors[0]
    for index, hop_factor in zip(route.corridors, factors):
        headroom[index] -= delivered * hop_factor
        used[index] += delivered * hop_factor
    return delivered


def _corridor_key(link: Interconnector) -> str:
    return f"{link.a}<->{link.b}" if link.bidirectional else f"{link.a}->{link.b}"


__all__ = ["coordinate"]
