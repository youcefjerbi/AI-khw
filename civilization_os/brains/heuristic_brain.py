"""Deterministic, explainable fallback brain used when an agent isn't
Devin-backed (no key configured, tier not in DEVIN_BACKED_LEVELS, or Devin
hasn't answered yet). It is still a genuine autonomous decision process --
just utility-rule-based instead of LLM-based -- which is what keeps the whole
simulation runnable (and testable) with zero external cost.
"""
from __future__ import annotations

from typing import Any, Dict

from civilization_os.brains.base import (
    Brain,
    BuildRequest,
    ContractResponse,
    Decision,
    ResourceOffer,
    ResourceRequest,
)

NEED_THRESHOLD = 0.15
SURPLUS_THRESHOLD = 0.10
CRISIS_BUILD_SEVERITY_THRESHOLD = 0.7


class HeuristicBrain(Brain):
    kind = "heuristic"

    async def decide(self, agent: "Any", context: Dict[str, Any]) -> Decision:
        offers = []
        requests = []
        contract_responses = []
        build_requests = []
        notes = []

        for name, res in agent.resources.items():
            dr = res.deficit_ratio()
            if dr >= NEED_THRESHOLD:
                target = agent.parent_id or "*broadcast*"
                qty = round((res.baseline - res.stock) * 0.6, 2)
                if qty > 0:
                    requests.append(ResourceRequest(to=target, resource=name, quantity=qty, urgency=dr))
                    notes.append(f"{name} at {round((1 - dr) * 100)}% of baseline -> requesting {qty} from {target}")
            else:
                sr = res.surplus_ratio()
                if sr >= SURPLUS_THRESHOLD:
                    peer = context.get("neediest_peer_for", {}).get(name)
                    if peer and peer != agent.id:
                        qty = round(res.stock * min(0.3, sr), 2)
                        if qty > 0:
                            offers.append(ResourceOffer(to=peer, resource=name, quantity=qty, terms="mutual aid"))
                            notes.append(f"{name} surplus {round(sr * 100)}% -> offering {qty} to {peer}")

        for proposal in context.get("pending_contract_proposals", []):
            resource = proposal.get("resource")
            is_receiver = proposal.get("receiver") == agent.id
            res_state = agent.resources.get(resource)
            if is_receiver:
                if res_state and res_state.deficit_ratio() > 0:
                    contract_responses.append(ContractResponse(proposal["id"], "accept", "fulfils an active need"))
                else:
                    contract_responses.append(ContractResponse(proposal["id"], "reject", "no current need for this resource"))
            else:
                give_res = agent.resources.get(resource)
                if give_res and give_res.surplus_ratio() > 0.05:
                    contract_responses.append(ContractResponse(proposal["id"], "accept", "surplus available to share"))
                else:
                    contract_responses.append(ContractResponse(proposal["id"], "reject", "insufficient surplus to commit"))

        active_crises = context.get("active_crises") or []
        for crisis in active_crises:
            if agent.id in (crisis.get("targets") or []) and crisis.get("severity", 0) >= CRISIS_BUILD_SEVERITY_THRESHOLD:
                build_requests.append(BuildRequest(
                    capability=f"cross-border {crisis['kind']} response coordination tool",
                    justification=f"Severity {crisis['severity']:.2f} crisis affecting {agent.name} with no existing tooling",
                ))

        reasoning = "; ".join(notes) if notes else "Resource levels nominal; holding current position."
        return Decision(
            reasoning=reasoning,
            resource_offers=offers,
            resource_requests=requests,
            contract_responses=contract_responses,
            build_requests=build_requests,
            priority_focus="crisis_response" if active_crises else "stability",
            brain_kind=self.kind,
        )
