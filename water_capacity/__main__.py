"""CLI: size desalination capacity and print a water allocation plan.

    python -m water_capacity                       # demo scenario, text report
    python -m water_capacity --json                # machine-readable output
    python -m water_capacity --scenario my.json    # your own sources/demands
    python -m water_capacity --coverage 0.6 --fair-share-floor 0.5

Scenario file format:

    {"sources": [{"id": "...", "kind": "aquifer", "capacity_m3_per_day": 1000,
                  "unit_cost_usd_per_m3": 0.2}],
     "demands": [{"region": "...", "need_m3_per_day": 500, "severity": 1.5}]}
"""
from __future__ import annotations

import argparse
import json
from typing import List, Tuple

from water_capacity.demo import demo_demands, demo_existing_sources
from water_capacity.desalination import CATALOGUE, SWRO_TRAIN, size_desalination
from water_capacity.models import WaterDemand, WaterSource
from water_capacity.planner import plan_allocation


def _load_scenario(path: str) -> Tuple[List[WaterSource], List[WaterDemand]]:
    with open(path, "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    sources = [WaterSource.from_dict(s) for s in payload.get("sources", [])]
    demands = [WaterDemand.from_dict(d) for d in payload.get("demands", [])]
    if not demands:
        raise ValueError(f"{path} contains no demands")
    return sources, demands


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Plan water sourcing / desalination capacity.")
    parser.add_argument("--scenario", help="JSON file with sources and demands")
    parser.add_argument(
        "--module",
        default=SWRO_TRAIN.name,
        choices=sorted(CATALOGUE),
        help="desalination module to build",
    )
    parser.add_argument(
        "--coverage",
        type=float,
        default=1.0,
        help="fraction of the residual gap to cover with new desalination (default 1.0)",
    )
    parser.add_argument("--availability", type=float, default=0.9, help="plant uptime fraction")
    parser.add_argument(
        "--fair-share-floor",
        type=float,
        default=0.4,
        help="fraction of each region's need guaranteed before severity ranking",
    )
    parser.add_argument("--json", action="store_true", help="emit JSON instead of a text report")
    args = parser.parse_args(argv)

    if args.scenario:
        sources, demands = _load_scenario(args.scenario)
    else:
        sources, demands = demo_existing_sources(), demo_demands()

    total_need = sum(d.servable_m3_per_day() for d in demands)
    existing = sum(s.deliverable_m3_per_day(0) for s in sources)
    gap = max(0.0, total_need - existing)
    sizing = size_desalination(
        gap * max(0.0, args.coverage), CATALOGUE[args.module], availability=args.availability
    )

    day = sizing.build_days
    with_desal = list(sources)
    if sizing.modules:
        with_desal.append(sizing.to_source("desal-new"))

    before = plan_allocation(sources, demands, fair_share_floor=args.fair_share_floor, day=day)
    after = plan_allocation(with_desal, demands, fair_share_floor=args.fair_share_floor, day=day)

    if args.json:
        print(
            json.dumps(
                {
                    "total_need_m3_per_day": round(total_need, 3),
                    "existing_supply_m3_per_day": round(existing, 3),
                    "gap_m3_per_day": round(gap, 3),
                    "sizing": sizing.to_dict(),
                    "plan_without_new_desal": before.to_dict(),
                    "plan_with_new_desal": after.to_dict(),
                },
                indent=2,
            )
        )
        return 0

    print("Water capacity plan")
    print("===================")
    print(f"unserved need      : {total_need:,.0f} m3/day across {len(demands)} regions")
    print(f"existing supply    : {existing:,.0f} m3/day")
    print(f"residual gap       : {gap:,.0f} m3/day")
    print()
    print(f"build              : {sizing.modules} x {sizing.module_name}")
    print(f"firm new capacity  : {sizing.firm_capacity_m3_per_day:,.0f} m3/day "
          f"(overshoot {sizing.overshoot_m3_per_day:,.0f})")
    print(f"capex / opex       : ${sizing.capex_usd:,.0f} / ${sizing.opex_usd_per_day:,.0f} per day")
    print(f"energy             : {sizing.energy_kwh_per_day:,.0f} kWh/day")
    print(f"LCOW               : ${sizing.lcow_usd_per_m3:.3f}/m3, online in {sizing.build_days} days")
    print()
    print(f"coverage before    : {before.served_fraction:6.1%}  (equity gap {before.equity_gap:.2f})")
    print(f"coverage after     : {after.served_fraction:6.1%}  (equity gap {after.equity_gap:.2f})")
    print(f"blended cost after : ${after.blended_cost_usd_per_m3:.3f}/m3, "
          f"${after.total_cost_usd_per_day:,.0f}/day")
    print()
    print(f"{'region':<18}{'need':>14}{'served':>14}{'coverage':>11}")
    for outcome in after.regions:
        print(
            f"{outcome.region:<18}{outcome.need_m3_per_day:>14,.0f}"
            f"{outcome.served_m3_per_day:>14,.0f}{outcome.coverage:>11.1%}"
        )
    print()
    print(f"{'source':<20}{'region':<18}{'m3/day':>14}")
    for allocation in after.allocations:
        print(f"{allocation.source_id:<20}{allocation.region:<18}{allocation.volume_m3_per_day:>14,.0f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
