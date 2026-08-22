"""Factory for picking an agent's brain based on config (real Devin session
vs. free heuristic fallback), keyed by hierarchy "level" so the operator can
dial Devin usage up/down without touching agent code.
"""
from __future__ import annotations

from civilization_os.brains.base import Brain
from civilization_os.brains.devin_brain import DevinBrain
from civilization_os.brains.heuristic_brain import HeuristicBrain
from civilization_os.core.devin_client import DevinClientProtocol


def make_brain(level: str, client: DevinClientProtocol, settings) -> Brain:
    if settings.is_level_devin_backed(level):
        return DevinBrain(
            client,
            max_acu_limit=settings.devin_max_acu_limit,
            timeout=settings.devin_timeout_seconds,
            poll_interval=settings.devin_poll_interval,
        )
    return HeuristicBrain()
