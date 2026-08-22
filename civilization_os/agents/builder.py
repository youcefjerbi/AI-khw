"""DevinBuilderAgent: the infrastructure-building arm of Civilization OS.

This is Devin used for what it's actually built for -- real software
engineering -- as opposed to DevinBrain (brains/devin_brain.py) which uses
Devin sessions as a *policy reasoning* brain. When civilization agents
identify a missing capability (e.g. "we need a cross-border logistics
optimizer"), they send a BUILD_REQUEST message to this agent, which opens a
real Devin coding session to actually build the tool (and, if a target repo
is configured, open a pull request).
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from civilization_os.agents.base import BaseAgent
from civilization_os.core.devin_client import DevinClientProtocol
from civilization_os.core.messaging import BROADCAST, Message, MessageType


class DevinBuilderAgent(BaseAgent):
    kind = "builder"

    def __init__(
        self,
        *,
        client: DevinClientProtocol,
        max_acu_limit: Optional[int] = None,
        target_repo: Optional[str] = None,
        **kwargs: Any,
    ):
        kwargs.setdefault("brain", None)
        super().__init__(**kwargs)
        self._client = client
        self._max_acu_limit = max_acu_limit
        self._target_repo = target_repo
        # capability -> {session_id, url, status, requested_by:set, ...}
        self.active_builds: Dict[str, Dict[str, Any]] = {}

    async def step(self):
        assert self.bus is not None and self.world is not None
        inbox = self.bus.fetch_inbox(self.id)
        tick = self.world.tick

        for m in inbox:
            if m.type != MessageType.BUILD_REQUEST:
                continue
            capability = m.payload.get("capability", "unspecified capability")
            justification = m.payload.get("justification", "")
            record = self.active_builds.get(capability)
            if record is None:
                record = await self._start_build(capability, justification, requested_by=m.sender, tick=tick)
                self.active_builds[capability] = record
            else:
                record["requested_by"].add(m.sender)

        for capability, record in list(self.active_builds.items()):
            if record.get("status") in ("finished", "expired", "error") or record.get("session_id") is None:
                continue
            try:
                state = await self._client.get_session(record["session_id"])
            except Exception as exc:  # keep the builder alive even if a poll fails
                record["last_poll_error"] = str(exc)
                continue
            record["status"] = state.status_enum or state.status
            if state.pull_request_url:
                record["pull_request_url"] = state.pull_request_url
            if state.is_terminal and not record.get("announced"):
                record["announced"] = True
                self.bus.send(Message(MessageType.BUILD_COMPLETE, self.id, BROADCAST, {
                    "capability": capability, "status": record["status"],
                    "pull_request_url": record.get("pull_request_url"), "session_url": record.get("url"),
                }))

        self.reasoning_log.append({
            "tick": tick,
            "reasoning": f"Tracking {len(self.active_builds)} infrastructure build(s): "
                         f"{', '.join(self.active_builds.keys()) or 'none pending'}",
            "brain_kind": "builder",
            "priority_focus": "infrastructure",
        })
        self.reasoning_log = self.reasoning_log[-20:]
        return None

    async def _start_build(self, capability: str, justification: str, *, requested_by: str, tick: int) -> Dict[str, Any]:
        prompt = self._build_prompt(capability, justification)
        base_record = {
            "capability": capability, "justification": justification,
            "requested_by": {requested_by}, "started_tick": tick,
            "mode": "live" if not self._client.is_mock else "mock",
        }
        try:
            state = await self._client.create_session(
                prompt,
                tags=["civilization-os", "builder"],
                title=f"Civilization OS builder: {capability}"[:80],
                max_acu_limit=self._max_acu_limit,
            )
            return {
                **base_record,
                "session_id": state.session_id, "url": state.url,
                "status": state.status_enum or state.status,
                "pull_request_url": state.pull_request_url,
                "announced": False,
            }
        except Exception as exc:
            return {
                **base_record,
                "session_id": None, "url": None, "status": "error",
                "pull_request_url": None, "error": str(exc), "announced": False,
            }

    def _build_prompt(self, capability: str, justification: str) -> str:
        repo_line = (
            f"Target repository: {self._target_repo}\n"
            if self._target_repo else
            "No target repository is configured -- build a small, self-contained "
            "Python module (with a short README and a couple of unit tests) that "
            "could be dropped into any repo.\n"
        )
        return (
            "You are the infrastructure-building arm of Civilization OS, a live "
            "multi-agent crisis-response simulation. The civilization agents have "
            f"identified a missing capability: '{capability}'.\n"
            f"Why it's needed: {justification or 'not specified'}\n\n"
            f"{repo_line}"
            "Design and build a working, tested tool that provides this capability "
            "(e.g. an optimizer, data pipeline, API, or dashboard component). Commit "
            "your work and open a pull request that summarizes what you built, why, "
            "and how to use it."
        )

    def to_dict(self) -> Dict[str, Any]:
        base = super().to_dict()
        base["active_builds"] = {
            capability: {
                **{k: v for k, v in record.items() if k != "requested_by"},
                "requested_by": sorted(record.get("requested_by", set())),
            }
            for capability, record in self.active_builds.items()
        }
        return base
