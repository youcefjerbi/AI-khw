"""CrisisAgent: the only agent allowed to originate a Crisis record. This
keeps "nature" (crises) modeled the same way as everything else -- an agent
with a decide loop -- rather than a hardcoded random event script.

Crises are either:
  * requested explicitly (dashboard "inject crisis" / "GENERATE RANDOM
    CRISIS" buttons) -- a human game-master action, analogous to weather
    happening *to* the simulation, exactly like a player choosing when a
    random encounter fires in a game; or
  * decided autonomously by this agent's own brain if `autonomous=True`, so
    the scenario can escalate without a human in the loop.
Either way, the RESPONSE to a crisis is 100% decided by the affected agents.
"""
from __future__ import annotations

import random
from typing import List, Optional

from civilization_os.agents.base import BaseAgent
from civilization_os.core.messaging import BROADCAST, Message, MessageType
from civilization_os.core.world import Crisis

CRISIS_TEMPLATES = [
    {"kind": "heatwave", "emoji": "\U0001F321\uFE0F", "resource": "energy",
     "description": "Extreme heatwave spikes energy demand and strains power grids"},
    {"kind": "drought", "emoji": "\U0001F4A7", "resource": "water",
     "description": "Severe drought collapses water reserves"},
    {"kind": "energy_shortage", "emoji": "\u26A1", "resource": "energy",
     "description": "Energy shortage forces rationing"},
    {"kind": "crop_failure", "emoji": "\U0001F33E", "resource": "food",
     "description": "Crop failure sharply cuts food production"},
    {"kind": "earthquake", "emoji": "\U0001F3DA\uFE0F", "resource": "infrastructure",
     "description": "Major earthquake damages critical infrastructure"},
    {"kind": "shipping_disruption", "emoji": "\U0001F6A2", "resource": "logistics",
     "description": "Major shipping-lane disruption stalls global trade"},
    {"kind": "semiconductor_shortage", "emoji": "\U0001F50C", "resource": "semiconductors",
     "description": "Global semiconductor shortfall hits manufacturing"},
]

CRISIS_TARGET_KINDS = ("country", "state", "region", "institution")


class CrisisAgent(BaseAgent):
    kind = "crisis"

    def __init__(self, *, autonomous: bool = False, **kwargs):
        super().__init__(**kwargs)
        self.autonomous = autonomous

    async def step(self):
        assert self.bus is not None and self.world is not None
        inbox = self.bus.fetch_inbox(self.id)
        tick = self.world.tick

        if self.autonomous and self.brain is not None:
            context = self._perceive(inbox)
            decision = await self.brain.decide(self, context)
            self.reasoning_log.append({
                "tick": tick, "reasoning": decision.reasoning,
                "brain_kind": decision.brain_kind, "priority_focus": decision.priority_focus,
            })
            self.reasoning_log = self.reasoning_log[-20:]
            if decision.priority_focus == "trigger_crisis" and not self.world.active_crises():
                self.trigger_random_crisis()
        return None

    def trigger_crisis(
        self, kind: str, targets: List[str], severity: float, description: Optional[str] = None,
    ) -> Crisis:
        assert self.bus is not None and self.world is not None
        tick = self.world.tick
        crisis = Crisis(
            id=self.world.next_crisis_id(), kind=kind, description=description or kind,
            targets=list(targets), severity=max(0.0, min(1.0, severity)), started_tick=tick,
        )
        self.world.crises[crisis.id] = crisis

        template = next((t for t in CRISIS_TEMPLATES if t["kind"] == kind), None)
        affected_resource = template["resource"] if template else None

        for target_id in targets:
            agent = self.world.agents.get(target_id)
            if agent is None:
                continue
            if affected_resource and affected_resource in agent.resources:
                res = agent.resources[affected_resource]
                res.stock = max(0.0, res.stock * (1.0 - crisis.severity * 0.5))
                res.capacity = max(0.0, res.capacity * (1.0 - crisis.severity * 0.3))
                crisis.resource_effects[target_id] = {affected_resource: -crisis.severity}
            self.bus.send(Message(MessageType.CRISIS_ALERT, self.id, target_id, {
                "crisis_id": crisis.id, "kind": crisis.kind,
                "description": crisis.description, "severity": crisis.severity,
            }))

        self.bus.send(Message(MessageType.CRISIS_ALERT, self.id, BROADCAST, {
            "crisis_id": crisis.id, "kind": crisis.kind, "description": crisis.description,
            "severity": crisis.severity, "targets": list(targets),
        }))
        return crisis

    def trigger_random_crisis(self, num_targets: int = 3) -> Crisis:
        assert self.world is not None
        template = random.choice(CRISIS_TEMPLATES)
        candidates = [a.id for a in self.world.agents.values() if a.kind in CRISIS_TARGET_KINDS]
        targets = random.sample(candidates, k=min(num_targets, len(candidates))) if candidates else []
        severity = round(random.uniform(0.4, 0.9), 2)
        return self.trigger_crisis(template["kind"], targets, severity, template["description"])

    def resolve_crisis(self, crisis_id: int) -> None:
        assert self.bus is not None and self.world is not None
        tick = self.world.tick
        crisis = self.world.crises.get(crisis_id)
        if crisis is not None:
            crisis.resolved_tick = tick
            self.bus.send(Message(MessageType.STATUS_UPDATE, self.id, BROADCAST, {
                "crisis_id": crisis_id, "resolved": True,
            }))
