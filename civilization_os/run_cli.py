"""Headless runner: exercises the full agent simulation (perceive/decide/act,
contracts, crises, objective scoring) from the command line -- no server, no
browser, no Devin key required (runs in mock mode automatically). Useful for
quickly validating the whole stack after a change.

Usage:
    python -m civilization_os.run_cli --ticks 5
    python -m civilization_os.run_cli --ticks 8 --crisis drought
    python -m civilization_os.run_cli --ticks 5 --mission zero_hunger
"""
from __future__ import annotations

import argparse
import asyncio

from civilization_os.config import settings
from civilization_os.simulation import MISSIONS, Simulation


async def main() -> None:
    parser = argparse.ArgumentParser(description="Run Civilization OS headless.")
    parser.add_argument("--ticks", type=int, default=5, help="number of ticks to simulate")
    parser.add_argument("--crisis", type=str, default=None, help="crisis kind to inject at tick 0 (e.g. drought, heatwave)")
    parser.add_argument("--random-crisis", action="store_true", help="inject one random crisis at tick 0")
    parser.add_argument("--mission", type=str, default=None, choices=list(MISSIONS), help="mission to set at tick 0")
    args = parser.parse_args()

    sim = Simulation(settings)
    mode = "LIVE (real Devin API calls will be made)" if settings.devin_live else "MOCK (no Devin key configured)"
    print(f"Civilization OS -- {len(sim.world.agents)} agents loaded. Devin mode: {mode}")
    print(f"Devin-backed tiers: {sorted(settings.devin_backed_levels) if settings.devin_live else 'n/a (mock mode)'}\n")

    if args.mission:
        mission = sim.set_mission(args.mission)
        print(f"Mission set: {mission['title']} -- {mission['description']}\n")

    if args.crisis:
        crisis = sim.inject_crisis(args.crisis, targets=_default_targets(sim), severity=0.75)
        print(f"Injected crisis #{crisis.id}: {crisis.description} (severity {crisis.severity}) -> {crisis.targets}\n")
    elif args.random_crisis:
        crisis = sim.inject_random_crisis()
        print(f"Injected random crisis #{crisis.id}: {crisis.description} (severity {crisis.severity}) -> {crisis.targets}\n")

    for i in range(args.ticks):
        welfare = await sim.tick()
        print(f"--- tick {welfare.tick} --- global_welfare={welfare.global_welfare}  "
              f"human_impact={welfare.human_impact}  inequality={welfare.inequality}  "
              f"({welfare.note})")
        for entry in sim.event_log:
            if entry["type"] == "agent_decision" and entry.get("tick") == welfare.tick:
                print(f"    [{entry['agent']:<24}] ({entry['brain_kind']:<12}) {entry['reasoning']}")
        print()

    print(f"Contracts formed: {len(sim.ledger.all())}  "
          f"(active/fulfilled/breached: "
          f"{sum(1 for c in sim.ledger.all() if c.status.value == 'active')}/"
          f"{sum(1 for c in sim.ledger.all() if c.status.value == 'fulfilled')}/"
          f"{sum(1 for c in sim.ledger.all() if c.status.value == 'breached')})")
    if sim.builder_agent.active_builds:
        print("Devin build requests raised:")
        for cap, rec in sim.builder_agent.active_builds.items():
            print(f"  - {cap} [{rec.get('mode')}] status={rec.get('status')} url={rec.get('url')}")


def _default_targets(sim: Simulation):
    from civilization_os.agents.crisis import CRISIS_TARGET_KINDS
    return [a.id for a in sim.world.agents.values() if a.kind in CRISIS_TARGET_KINDS][:3]


if __name__ == "__main__":
    asyncio.run(main())
