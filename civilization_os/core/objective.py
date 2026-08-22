"""Global objective function: scores the *state of the world* so the
GlobalCoordinatorAgent (and the dashboard) have a shared notion of "how are
we doing", per the brief:

    Minimize: human impact, economic damage, resource waste, inequality,
              crisis duration
    Subject to: sovereignty, budgets, infrastructure, political constraints,
                existing agreements, resource availability

This module does NOT allocate resources or make decisions -- it only
measures. The GlobalCoordinatorAgent reads this score and feeds it back into
its own (Devin- or heuristic-backed) reasoning, same as any other agent
would read any other signal.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import List

from civilization_os.core.world import World

WEIGHTS = {
    "human_impact": 0.30,
    "economic_damage": 0.20,
    "resource_waste": 0.15,
    "inequality": 0.20,
    "crisis_duration_penalty": 0.15,
}


@dataclass
class WelfareScore:
    tick: int
    human_impact: float
    economic_damage: float
    resource_waste: float
    inequality: float
    crisis_duration_penalty: float
    global_welfare: float
    note: str = ""

    def to_dict(self) -> dict:
        return {
            "tick": self.tick,
            "human_impact": self.human_impact,
            "economic_damage": self.economic_damage,
            "resource_waste": self.resource_waste,
            "inequality": self.inequality,
            "crisis_duration_penalty": self.crisis_duration_penalty,
            "global_welfare": self.global_welfare,
            "note": self.note,
        }


def score_world(world: World) -> WelfareScore:
    agents = [a for a in world.agents.values() if getattr(a, "resources", None)]
    if not agents:
        return WelfareScore(world.tick, 0, 0, 0, 0, 0, 100.0, "no agents with resources yet")

    deficit_ratios: List[float] = []
    waste_ratios: List[float] = []
    per_agent_deficit: List[float] = []

    for agent in agents:
        agent_deficits = []
        for res in agent.resources.values():
            dr = res.deficit_ratio()
            if dr > 0:
                deficit_ratios.append(dr)
                agent_deficits.append(dr)
            else:
                sr = res.surplus_ratio()
                if sr > 0:
                    waste_ratios.append(sr)
                agent_deficits.append(0.0)
        per_agent_deficit.append(sum(agent_deficits) / len(agent_deficits) if agent_deficits else 0.0)

    human_impact = min(100.0, 100.0 * (sum(deficit_ratios) / max(1, len(agents))))
    resource_waste = min(100.0, 100.0 * (sum(waste_ratios) / max(1, len(agents)))) if waste_ratios else 0.0

    if len(per_agent_deficit) > 1:
        mean = sum(per_agent_deficit) / len(per_agent_deficit)
        variance = sum((x - mean) ** 2 for x in per_agent_deficit) / len(per_agent_deficit)
        inequality = min(100.0, 100.0 * (variance ** 0.5) * 3.0)
    else:
        inequality = 0.0

    active = world.active_crises()
    economic_damage = min(100.0, sum(c.severity for c in active) * 25.0)
    crisis_duration_penalty = min(
        100.0, sum((world.tick - c.started_tick) for c in active) * 1.5
    )

    cost = (
        WEIGHTS["human_impact"] * human_impact
        + WEIGHTS["economic_damage"] * economic_damage
        + WEIGHTS["resource_waste"] * resource_waste
        + WEIGHTS["inequality"] * inequality
        + WEIGHTS["crisis_duration_penalty"] * crisis_duration_penalty
    )
    global_welfare = max(0.0, round(100.0 - cost, 2))

    return WelfareScore(
        tick=world.tick,
        human_impact=round(human_impact, 2),
        economic_damage=round(economic_damage, 2),
        resource_waste=round(resource_waste, 2),
        inequality=round(inequality, 2),
        crisis_duration_penalty=round(crisis_duration_penalty, 2),
        global_welfare=global_welfare,
        note=(
            f"{len(active)} active crisis(es); {len(deficit_ratios)} resource "
            f"deficits across {len(agents)} agents"
        ),
    )
