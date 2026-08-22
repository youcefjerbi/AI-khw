"""Shared pytest fixtures/helpers for Civilization OS tests."""
from __future__ import annotations

from civilization_os.core.world import World


class FakeAgent:
    """Minimal stand-in for BaseAgent for tests that only need `.resources`
    (objective scoring, ledger mechanics) without the full brain/bus wiring.
    """

    def __init__(self, agent_id, resources=None, kind="country", parent_id=None):
        self.id = agent_id
        self.name = agent_id
        self.kind = kind
        self.parent_id = parent_id
        self.resources = resources or {}


def make_world(**agents_resources) -> World:
    world = World()
    for agent_id, resources in agents_resources.items():
        world.register(FakeAgent(agent_id, resources))
    return world
