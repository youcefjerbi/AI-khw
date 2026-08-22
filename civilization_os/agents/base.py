"""BaseAgent: the one and only decision-making unit type in Civilization OS.
Every actor in the simulation -- from the Global Coordinator down to a single
economic agent -- is a BaseAgent (or subclass) running the same perceive ->
decide -> act loop. There is no separate "coordination engine" that reaches
in and moves resources around; a contract only ever gets created/accepted/
rejected because some agent's brain (Devin or heuristic) decided to do so.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from civilization_os.brains.base import Brain, Decision
from civilization_os.core.contracts import ContractLedger
from civilization_os.core.messaging import BROADCAST, Message, MessageBus, MessageType
from civilization_os.core.world import ResourceStock, World


class BaseAgent:
    def __init__(
        self,
        agent_id: str,
        name: str,
        kind: str,
        *,
        parent_id: Optional[str] = None,
        description: str = "",
        objectives: Optional[List[str]] = None,
        constraints: Optional[Dict[str, Any]] = None,
        resources: Optional[Dict[str, ResourceStock]] = None,
        lat: Optional[float] = None,
        lon: Optional[float] = None,
        population: Optional[float] = None,
        brain: Optional[Brain] = None,
    ):
        self.id = agent_id
        self.name = name
        self.kind = kind
        self.parent_id = parent_id
        self.description = description
        self.objectives = objectives or []
        self.constraints = constraints or {}
        self.resources: Dict[str, ResourceStock] = resources or {}
        self.lat = lat
        self.lon = lon
        self.population = population
        self.brain = brain

        self.bus: Optional[MessageBus] = None
        self.ledger: Optional[ContractLedger] = None
        self.world: Optional[World] = None

        self.thinking = False
        self.devin_session_url: Optional[str] = None
        self.reasoning_log: List[Dict[str, Any]] = []
        # memory of NEED_ANNOUNCEMENT broadcasts seen: resource -> {agent_id: urgency}
        self._known_needs: Dict[str, Dict[str, float]] = {}

    def bind(self, bus: MessageBus, ledger: ContractLedger, world: World) -> None:
        self.bus = bus
        self.ledger = ledger
        self.world = world
        bus.register(self.id)

    # ------------------------------------------------------------------ #
    # Perceive -> Decide -> Act
    # ------------------------------------------------------------------ #
    async def step(self) -> Optional[Decision]:
        assert self.bus and self.world, f"agent {self.id} was never bound to the world"
        inbox = self.bus.fetch_inbox(self.id)
        context = self._perceive(inbox)

        if self.brain is None:
            return None

        self.thinking = True
        try:
            decision = await self.brain.decide(self, context)
        finally:
            self.thinking = False

        tick = self.world.tick
        self.reasoning_log.append({
            "tick": tick,
            "reasoning": decision.reasoning,
            "brain_kind": decision.brain_kind,
            "priority_focus": decision.priority_focus,
        })
        self.reasoning_log = self.reasoning_log[-20:]
        self._act(decision, tick)
        return decision

    def _perceive(self, inbox: List[Message]) -> Dict[str, Any]:
        pending_contract_proposals = []
        inbox_summaries = []
        for m in inbox:
            inbox_summaries.append({"type": m.type.value, "from": m.sender, "payload": m.payload})
            if m.type == MessageType.NEED_ANNOUNCEMENT:
                resource = m.payload.get("resource")
                if resource:
                    self._known_needs.setdefault(resource, {})[m.sender] = m.payload.get("urgency", 0.5)
            if m.type == MessageType.CONTRACT_PROPOSAL and self.ledger is not None:
                contract = self.ledger.get(m.payload.get("contract_id"))
                if contract is not None:
                    pending_contract_proposals.append({
                        "id": contract.id, "resource": contract.resource,
                        "provider": contract.provider, "receiver": contract.receiver,
                        "quantity": contract.quantity,
                    })

        neediest_peer_for = {
            resource: max(requesters, key=requesters.get)
            for resource, requesters in self._known_needs.items() if requesters
        }

        active_crises = [c.to_dict() for c in self.world.active_crises()] if self.world else []

        global_welfare = None
        if self.kind == "global":
            from civilization_os.core.objective import score_world
            global_welfare = score_world(self.world).to_dict()

        return {
            "tick": self.world.tick if self.world else 0,
            "self_resources": {k: v.to_dict() for k, v in self.resources.items()},
            "inbox_summaries": inbox_summaries,
            "pending_contract_proposals": pending_contract_proposals,
            "neediest_peer_for": neediest_peer_for,
            "active_crises": active_crises,
            "global_welfare": global_welfare,
            "mission": self.world.mission if self.world else None,
        }

    def _act(self, decision: Decision, tick: int) -> None:
        assert self.bus is not None and self.ledger is not None

        for req in decision.resource_requests:
            self.bus.send(Message(MessageType.NEED_ANNOUNCEMENT, self.id, BROADCAST, {
                "resource": req.resource, "quantity": req.quantity, "urgency": req.urgency,
            }))
            if req.to and req.to != BROADCAST:
                self.bus.send(Message(MessageType.REQUEST, self.id, req.to, {
                    "resource": req.resource, "quantity": req.quantity,
                }))

        for offer in decision.resource_offers:
            if not offer.to or offer.quantity <= 0:
                continue
            contract = self.ledger.propose(
                provider=self.id, receiver=offer.to, resource=offer.resource, quantity=offer.quantity,
                counter_resource=offer.counter_resource, counter_quantity=offer.counter_quantity,
                terms=offer.terms, rationale=decision.reasoning, created_tick=tick,
            )
            self.bus.send(Message(MessageType.CONTRACT_PROPOSAL, self.id, offer.to, {"contract_id": contract.id}))

        for resp in decision.contract_responses:
            contract = self.ledger.get(resp.contract_id)
            if not contract:
                continue
            other = contract.provider if contract.receiver == self.id else contract.receiver
            if resp.decision == "accept":
                self.ledger.accept(contract.id, tick)
                self.bus.send(Message(MessageType.CONTRACT_ACCEPT, self.id, other, {
                    "contract_id": contract.id, "reason": resp.reason,
                }))
            elif resp.decision == "renegotiate":
                self.ledger.request_renegotiation(contract.id, tick, resp.reason)
                self.bus.send(Message(MessageType.CONTRACT_COUNTER, self.id, other, {
                    "contract_id": contract.id, "reason": resp.reason,
                }))
            else:
                self.ledger.reject(contract.id, tick, resp.reason)
                self.bus.send(Message(MessageType.CONTRACT_REJECT, self.id, other, {
                    "contract_id": contract.id, "reason": resp.reason,
                }))

        for build in decision.build_requests:
            self.bus.send(Message(MessageType.BUILD_REQUEST, self.id, "devin-builder", {
                "capability": build.capability, "justification": build.justification,
            }))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "parent_id": self.parent_id,
            "description": self.description,
            "objectives": self.objectives,
            "population": self.population,
            "lat": self.lat,
            "lon": self.lon,
            "resources": {k: v.to_dict() for k, v in self.resources.items()},
            "thinking": self.thinking,
            "brain_kind": getattr(self.brain, "kind", "none"),
            "devin_session_url": self.devin_session_url,
            "reasoning_log": self.reasoning_log[-5:],
        }
