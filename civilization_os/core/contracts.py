"""Resource contracts between agents -- the durable, renegotiable agreements
described in the design ("Canada ships 50 TWh hydropower to the US in
exchange for $4B infrastructure investment"). Contracts persist across ticks
and can be breached (e.g. a drought stops Canada fulfilling its side), which
forces agents to renegotiate rather than the simulation just re-solving
everything from scratch each tick.
"""
from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Optional, TYPE_CHECKING

from civilization_os.core.world import ResourceStock

if TYPE_CHECKING:
    from civilization_os.core.world import World
    from civilization_os.telemetry import WasteTelemetry


class ContractStatus(str, Enum):
    PROPOSED = "proposed"
    ACTIVE = "active"
    FULFILLED = "fulfilled"
    BREACHED = "breached"
    RENEGOTIATING = "renegotiating"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


@dataclass
class Contract:
    id: int
    provider: str
    receiver: str
    resource: str
    quantity: float
    duration_ticks: int
    counter_resource: Optional[str] = None
    counter_quantity: float = 0.0
    terms: str = ""
    status: ContractStatus = ContractStatus.PROPOSED
    created_tick: int = 0
    fulfilled_ticks: int = 0
    rationale: str = ""  # human-readable "why" surfaced by the dashboard
    history: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return {
            "id": self.id,
            "provider": self.provider,
            "receiver": self.receiver,
            "resource": self.resource,
            "quantity": self.quantity,
            "counter_resource": self.counter_resource,
            "counter_quantity": self.counter_quantity,
            "duration_ticks": self.duration_ticks,
            "terms": self.terms,
            "status": self.status.value,
            "created_tick": self.created_tick,
            "fulfilled_ticks": self.fulfilled_ticks,
            "rationale": self.rationale,
            "history": self.history[-10:],
        }


class ContractLedger:
    """Owns the authoritative list of contracts. Agents propose/accept/breach
    through this ledger, but the *decision* to do any of those things is
    always made inside an agent's own brain -- the ledger just records it.
    """

    def __init__(self):
        self._contracts: Dict[int, Contract] = {}
        self._id_counter = itertools.count(1)

    def propose(
        self,
        provider: str,
        receiver: str,
        resource: str,
        quantity: float,
        *,
        duration_ticks: int = 5,
        counter_resource: Optional[str] = None,
        counter_quantity: float = 0.0,
        terms: str = "",
        rationale: str = "",
        created_tick: int = 0,
    ) -> Contract:
        cid = next(self._id_counter)
        contract = Contract(
            id=cid,
            provider=provider,
            receiver=receiver,
            resource=resource,
            quantity=quantity,
            duration_ticks=duration_ticks,
            counter_resource=counter_resource,
            counter_quantity=counter_quantity,
            terms=terms,
            rationale=rationale,
            created_tick=created_tick,
            history=[f"tick {created_tick}: proposed by {provider} -> {receiver}"],
        )
        self._contracts[cid] = contract
        return contract

    def get(self, contract_id: int) -> Optional[Contract]:
        return self._contracts.get(contract_id)

    def accept(self, contract_id: int, tick: int) -> Optional[Contract]:
        c = self._contracts.get(contract_id)
        if c and c.status in (ContractStatus.PROPOSED, ContractStatus.RENEGOTIATING):
            c.status = ContractStatus.ACTIVE
            c.history.append(f"tick {tick}: accepted, now active")
        return c

    def reject(self, contract_id: int, tick: int, reason: str = "") -> Optional[Contract]:
        c = self._contracts.get(contract_id)
        if c:
            c.status = ContractStatus.REJECTED
            c.history.append(f"tick {tick}: rejected ({reason})")
        return c

    def breach(self, contract_id: int, tick: int, reason: str = "") -> Optional[Contract]:
        c = self._contracts.get(contract_id)
        if c:
            c.status = ContractStatus.BREACHED
            c.history.append(f"tick {tick}: breached ({reason})")
        return c

    def request_renegotiation(self, contract_id: int, tick: int, reason: str = "") -> Optional[Contract]:
        c = self._contracts.get(contract_id)
        if c:
            c.status = ContractStatus.RENEGOTIATING
            c.history.append(f"tick {tick}: renegotiation requested ({reason})")
        return c

    def mark_fulfilled_tick(self, contract_id: int, tick: int) -> Optional[Contract]:
        c = self._contracts.get(contract_id)
        if c:
            c.fulfilled_ticks += 1
            if c.fulfilled_ticks >= c.duration_ticks:
                c.status = ContractStatus.FULFILLED
                c.history.append(f"tick {tick}: fully fulfilled")
        return c

    def active_for(self, agent_id: str) -> List[Contract]:
        return [
            c for c in self._contracts.values()
            if c.status == ContractStatus.ACTIVE and agent_id in (c.provider, c.receiver)
        ]

    def all_flows(self) -> List[Contract]:
        """Contracts worth drawing as a line on the map (active or recently settled)."""
        return [
            c for c in self._contracts.values()
            if c.status in (ContractStatus.ACTIVE, ContractStatus.FULFILLED, ContractStatus.RENEGOTIATING)
        ]

    def all(self) -> List[Contract]:
        return list(self._contracts.values())

    def apply_tick_flows(
        self, world: "World", tick: int, telemetry: Optional["WasteTelemetry"] = None
    ) -> List[Dict]:
        """Move real resource stock for every ACTIVE contract this tick. This
        is mechanical bookkeeping for an agreement agents already decided to
        enter -- like a bank clearing a signed transaction, not a new
        decision. Breaches a contract instead of transferring if the
        provider no longer actually has the promised resource (e.g. a
        drought hit them after the deal was struck).

        When a ``telemetry`` collector is passed, each flow is recorded as a
        shipment with the receiver's stated deficit (baseline - stock)
        measured just before delivery, attributing any overshoot to the
        provider.
        """
        events: List[Dict] = []
        for c in list(self._contracts.values()):
            if c.status != ContractStatus.ACTIVE:
                continue
            provider = world.agents.get(c.provider)
            receiver = world.agents.get(c.receiver)
            if not provider or not receiver:
                continue

            per_tick_qty = c.quantity / max(1, c.duration_ticks)
            provider_res = provider.resources.get(c.resource)
            if not provider_res or provider_res.stock < per_tick_qty:
                self.breach(c.id, tick, f"{provider.name} no longer has sufficient {c.resource}")
                events.append({"contract_id": c.id, "event": "breach", "resource": c.resource,
                                "from": c.provider, "to": c.receiver})
                continue

            provider_res.stock -= per_tick_qty
            receiver_res = receiver.resources.setdefault(
                c.resource, ResourceStock(baseline=provider_res.baseline, unit=provider_res.unit)
            )
            stated_deficit = max(0.0, receiver_res.baseline - receiver_res.stock)
            receiver_res.stock += per_tick_qty

            shipment = None
            if telemetry is not None:
                shipment = telemetry.record_shipment(
                    tick=tick,
                    sender=c.provider,
                    receiver=c.receiver,
                    resource=c.resource,
                    delivered=per_tick_qty,
                    stated_deficit=stated_deficit,
                    shipment_id=c.id,
                    unit=receiver_res.unit,
                )

            if c.counter_resource and c.counter_quantity:
                per_tick_counter = c.counter_quantity / max(1, c.duration_ticks)
                receiver_counter_res = receiver.resources.get(c.counter_resource)
                if receiver_counter_res and receiver_counter_res.stock >= per_tick_counter:
                    receiver_counter_res.stock -= per_tick_counter
                    provider_counter_res = provider.resources.setdefault(
                        c.counter_resource, ResourceStock(unit=receiver_counter_res.unit)
                    )
                    provider_counter_res.stock += per_tick_counter

            self.mark_fulfilled_tick(c.id, tick)
            event = {"contract_id": c.id, "event": "flow", "resource": c.resource,
                     "quantity": round(per_tick_qty, 2), "from": c.provider, "to": c.receiver}
            if shipment is not None:
                event["stated_deficit"] = round(shipment.stated_deficit, 2)
                event["overshoot"] = round(shipment.overshoot, 2)
            events.append(event)
        return events
