"""Inter-agent messaging: the only way agents talk to each other or to the
outside world. There is no shared mutable "god object" that reaches into an
agent and changes its state -- every effect an agent has on another agent
happens through a Message on the MessageBus, and it's up to the receiving
agent's own decide/act loop to react to it. This is what keeps the whole
system "composed of agents" instead of a hardcoded orchestration script.
"""
from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional

BROADCAST = "*broadcast*"


class MessageType(str, Enum):
    NEED_ANNOUNCEMENT = "need_announcement"       # "I need X"
    CAPABILITY_ANNOUNCEMENT = "capability_announcement"  # "I can supply X"
    OFFER = "offer"                               # concrete resource offer
    REQUEST = "request"                           # concrete resource request
    CONTRACT_PROPOSAL = "contract_proposal"
    CONTRACT_ACCEPT = "contract_accept"
    CONTRACT_REJECT = "contract_reject"
    CONTRACT_COUNTER = "contract_counter"
    CONTRACT_BREACH = "contract_breach"
    CONTRACT_FULFILLED = "contract_fulfilled"
    CRISIS_ALERT = "crisis_alert"
    STATUS_UPDATE = "status_update"
    BUILD_REQUEST = "build_request"               # ask DevinBuilderAgent for a tool
    BUILD_COMPLETE = "build_complete"
    ESCALATION = "escalation"                      # child -> parent in hierarchy


@dataclass
class Message:
    type: MessageType
    sender: str
    recipient: str  # agent_id or BROADCAST
    payload: Dict[str, Any] = field(default_factory=dict)
    id: int = field(default=0)
    timestamp: float = field(default_factory=time.time)
    in_reply_to: Optional[int] = None

    def summary(self) -> str:
        return f"[{self.type.value}] {self.sender} -> {self.recipient}: {self.payload}"


class MessageBus:
    """Simple pub/sub bus with per-agent inboxes plus a broadcast channel and
    a rolling global log (used by the dashboard's live event feed).
    """

    def __init__(self, log_capacity: int = 500):
        self._inboxes: Dict[str, List[Message]] = {}
        self._subscribers = set()
        self._id_counter = itertools.count(1)
        self._log: List[Message] = []
        self._log_capacity = log_capacity

    def register(self, agent_id: str) -> None:
        self._inboxes.setdefault(agent_id, [])
        self._subscribers.add(agent_id)

    def send(self, message: Message) -> Message:
        message.id = next(self._id_counter)
        if message.recipient == BROADCAST:
            for agent_id in self._subscribers:
                if agent_id != message.sender:
                    self._inboxes.setdefault(agent_id, []).append(message)
        else:
            self._inboxes.setdefault(message.recipient, []).append(message)
        self._log.append(message)
        if len(self._log) > self._log_capacity:
            self._log.pop(0)
        return message

    def fetch_inbox(self, agent_id: str) -> List[Message]:
        """Drain and return all pending messages for an agent."""
        pending = self._inboxes.get(agent_id, [])
        self._inboxes[agent_id] = []
        return pending

    def recent_log(self, limit: int = 50) -> List[Message]:
        return self._log[-limit:]
