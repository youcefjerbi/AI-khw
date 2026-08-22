"""DevinBrain: uses one persistent real Devin session per agent as that
agent's reasoning mind. Devin sessions are heavyweight (a real cloud sandbox,
real ACU cost, can take minutes to respond) so this brain is deliberately
conservative:

  * one session is created lazily on the agent's first decision and reused
    for the agent's entire lifetime (so Devin keeps context across ticks --
    it remembers who it is and what happened before).
  * every later tick just sends a short update message to that same session.
  * if Devin hasn't produced a structured decision within the configured
    timeout, this tick falls back to HeuristicBrain (Devin keeps working in
    the background and is picked up again next tick).
"""
from __future__ import annotations

import json
from typing import Any, Dict, Optional, TYPE_CHECKING

from civilization_os.brains.base import Brain, Decision
from civilization_os.brains.heuristic_brain import HeuristicBrain
from civilization_os.core.devin_client import DevinClientProtocol

if TYPE_CHECKING:
    from civilization_os.agents.base import BaseAgent

DECISION_SCHEMA: Dict[str, Any] = {
    "type": "object",
    "properties": {
        "reasoning": {
            "type": "string",
            "description": "1-3 plain-language sentences explaining this turn's decision, shown directly to a human on a live dashboard.",
        },
        "resource_offers": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "recipient agent id"},
                    "resource": {"type": "string"},
                    "quantity": {"type": "number"},
                    "counter_resource": {"type": ["string", "null"]},
                    "counter_quantity": {"type": "number"},
                    "terms": {"type": "string"},
                },
                "required": ["to", "resource", "quantity"],
            },
        },
        "resource_requests": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "to": {"type": "string", "description": "agent id, or '*broadcast*'"},
                    "resource": {"type": "string"},
                    "quantity": {"type": "number"},
                    "urgency": {"type": "number"},
                },
                "required": ["resource", "quantity"],
            },
        },
        "contract_responses": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "contract_id": {"type": "integer"},
                    "decision": {"type": "string", "enum": ["accept", "reject", "renegotiate"]},
                    "reason": {"type": "string"},
                },
                "required": ["contract_id", "decision"],
            },
        },
        "build_requests": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "capability": {"type": "string"},
                    "justification": {"type": "string"},
                },
                "required": ["capability"],
            },
        },
        "priority_focus": {"type": "string"},
    },
    "required": ["reasoning"],
}


def _system_prompt(agent: "BaseAgent", context: Dict[str, Any]) -> str:
    return (
        f"You are the autonomous agent representing {agent.name} ({agent.kind}) inside "
        "Civilization OS -- a live multi-agent simulation where governments, institutions, "
        "economic actors and human-system agents negotiate resource contracts to respond to "
        "crises. You persist for the whole simulation: remember prior turns in this session.\n\n"
        f"Your role: {agent.description or 'a self-interested but cooperative actor'}\n"
        f"Your objectives: {', '.join(agent.objectives) or 'general prosperity and stability'}\n"
        f"Your constraints: {json.dumps(agent.constraints)}\n\n"
        f"--- Turn {context.get('tick')} ---\n"
        f"Your resources: {json.dumps(context.get('self_resources'))}\n"
        f"Messages received: {json.dumps(context.get('inbox_summaries'))}\n"
        f"Pending contract proposals awaiting your response: {json.dumps(context.get('pending_contract_proposals'))}\n"
        f"Active global crises: {json.dumps(context.get('active_crises'))}\n"
        f"Global welfare score (if you are the coordinator): {json.dumps(context.get('global_welfare'))}\n"
        f"Current world mission: {context.get('mission')}\n\n"
        "Decide this turn's policy: what resources to offer or request, how to respond to any "
        "pending contract proposals, and whether a software/infrastructure capability is "
        "missing that should be built by the engineering team. This is a policy decision only "
        "-- respond ONLY through the structured output fields provided; do not write or execute "
        "any code yourself."
    )


def _update_prompt(context: Dict[str, Any]) -> str:
    return (
        f"--- Turn {context.get('tick')} update ---\n"
        f"Your resources: {json.dumps(context.get('self_resources'))}\n"
        f"New messages since last turn: {json.dumps(context.get('inbox_summaries'))}\n"
        f"Pending contract proposals: {json.dumps(context.get('pending_contract_proposals'))}\n"
        f"Active global crises: {json.dumps(context.get('active_crises'))}\n"
        f"Global welfare score: {json.dumps(context.get('global_welfare'))}\n"
        f"Current world mission: {context.get('mission')}\n\n"
        "Update your decision for this turn using the same structured output fields."
    )


class DevinBrain(Brain):
    kind = "devin"

    def __init__(
        self,
        client: DevinClientProtocol,
        *,
        max_acu_limit: Optional[int] = None,
        timeout: float = 180.0,
        poll_interval: float = 3.0,
    ):
        self._client = client
        self._max_acu_limit = max_acu_limit
        self._timeout = timeout
        self._poll_interval = poll_interval
        self._session_id: Optional[str] = None
        self._message_count = 0
        self._fallback = HeuristicBrain()

    async def decide(self, agent: "BaseAgent", context: Dict[str, Any]) -> Decision:
        try:
            if self._session_id is None:
                state = await self._client.create_session(
                    _system_prompt(agent, context),
                    structured_output_schema=DECISION_SCHEMA,
                    tags=["civilization-os", agent.kind, agent.id],
                    title=f"Civilization OS agent: {agent.name}"[:80],
                    max_acu_limit=self._max_acu_limit,
                )
                self._session_id = state.session_id
                agent.devin_session_url = state.url
            else:
                await self._client.send_message(self._session_id, _update_prompt(context))

            state = await self._client.wait_for_update(
                self._session_id,
                since_message_count=self._message_count,
                timeout=self._timeout,
                poll_interval=self._poll_interval,
            )
            self._message_count = len(state.messages)

            if state.structured_output:
                return Decision.from_raw(state.structured_output, brain_kind=self.kind)

            fallback = await self._fallback.decide(agent, context)
            fallback.reasoning = f"[Devin session '{state.status}' -- using interim heuristic] {fallback.reasoning}"
            fallback.brain_kind = "devin-pending"
            return fallback
        except Exception as exc:  # a Devin/network hiccup must never crash the simulation
            fallback = await self._fallback.decide(agent, context)
            fallback.reasoning = f"[Devin error: {exc} -- using interim heuristic] {fallback.reasoning}"
            fallback.brain_kind = "devin-error"
            return fallback

    async def close(self) -> None:
        await self._fallback.close()
