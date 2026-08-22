"""Brain interface + the structured Decision every brain (Devin-backed or
heuristic) must produce. BaseAgent turns a Decision into real messages /
contract proposals -- brains never touch the bus or ledger directly, they
only decide.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, TYPE_CHECKING

if TYPE_CHECKING:
    from civilization_os.agents.base import BaseAgent


@dataclass
class ResourceOffer:
    to: str
    resource: str
    quantity: float
    counter_resource: Optional[str] = None
    counter_quantity: float = 0.0
    terms: str = ""


@dataclass
class ResourceRequest:
    to: str
    resource: str
    quantity: float
    urgency: float = 0.5


@dataclass
class ContractResponse:
    contract_id: int
    decision: str  # accept | reject | renegotiate
    reason: str = ""


@dataclass
class BuildRequest:
    capability: str
    justification: str = ""


@dataclass
class Decision:
    reasoning: str
    resource_offers: List[ResourceOffer] = field(default_factory=list)
    resource_requests: List[ResourceRequest] = field(default_factory=list)
    contract_responses: List[ContractResponse] = field(default_factory=list)
    build_requests: List[BuildRequest] = field(default_factory=list)
    priority_focus: str = ""
    brain_kind: str = "heuristic"

    @staticmethod
    def from_raw(raw: Dict[str, Any], brain_kind: str) -> "Decision":
        def _f(val, dflt=0.0):
            try:
                return float(val)
            except (TypeError, ValueError):
                return dflt

        offers = []
        for it in (raw.get("resource_offers") or []):
            if not isinstance(it, dict) or not it.get("to") or not it.get("resource"):
                continue
            offers.append(ResourceOffer(
                to=str(it["to"]), resource=str(it["resource"]), quantity=_f(it.get("quantity")),
                counter_resource=it.get("counter_resource") or None,
                counter_quantity=_f(it.get("counter_quantity")), terms=str(it.get("terms", "")),
            ))

        requests = []
        for it in (raw.get("resource_requests") or []):
            if not isinstance(it, dict) or not it.get("resource"):
                continue
            requests.append(ResourceRequest(
                to=str(it.get("to") or "*broadcast*"), resource=str(it["resource"]),
                quantity=_f(it.get("quantity")), urgency=_f(it.get("urgency"), 0.5),
            ))

        responses = []
        for it in (raw.get("contract_responses") or []):
            if not isinstance(it, dict) or it.get("contract_id") is None:
                continue
            try:
                cid = int(it["contract_id"])
            except (TypeError, ValueError):
                continue
            decision_val = str(it.get("decision", "reject")).lower()
            if decision_val not in ("accept", "reject", "renegotiate"):
                decision_val = "reject"
            responses.append(ContractResponse(contract_id=cid, decision=decision_val, reason=str(it.get("reason", ""))))

        builds = []
        for it in (raw.get("build_requests") or []):
            if isinstance(it, dict) and it.get("capability"):
                builds.append(BuildRequest(capability=str(it["capability"]), justification=str(it.get("justification", ""))))

        return Decision(
            reasoning=str(raw.get("reasoning", "")) or "(no reasoning provided)",
            resource_offers=offers,
            resource_requests=requests,
            contract_responses=responses,
            build_requests=builds,
            priority_focus=str(raw.get("priority_focus", "")),
            brain_kind=brain_kind,
        )


class Brain(ABC):
    kind: str = "base"

    @abstractmethod
    async def decide(self, agent: "BaseAgent", context: Dict[str, Any]) -> Decision: ...

    async def close(self) -> None:
        return None
