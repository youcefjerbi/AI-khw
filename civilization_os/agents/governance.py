"""Governance agents: the hierarchical backbone of Civilization OS
(Global -> Region/Continent -> Country -> State -> City). Each level is just
a BaseAgent with a fixed `kind`; the hierarchy itself is expressed purely via
`parent_id`, so zooming from World -> Country -> State -> City is just a
`world.children_of(id)` graph walk, not a separate data structure.
"""
from __future__ import annotations

from typing import Any, Dict

from civilization_os.agents.base import BaseAgent
from civilization_os.brains.base import Decision
from civilization_os.core.messaging import BROADCAST, Message, MessageType


class GlobalCoordinatorAgent(BaseAgent):
    """Sits at the top of the hierarchy. It does NOT allocate resources by
    fiat -- it has no special powers over other agents' resources. It simply
    reads the global welfare score every tick (see core/objective.py) and
    broadcasts it, same as any other agent broadcasting a status update; the
    only reason it "coordinates" anything is that every other agent chooses
    to listen to it.
    """

    kind = "global"

    def _act(self, decision: Decision, tick: int) -> None:
        super()._act(decision, tick)
        welfare = None
        if self.world is not None:
            from civilization_os.core.objective import score_world
            welfare = score_world(self.world).to_dict()
        if self.bus is not None:
            self.bus.send(Message(MessageType.STATUS_UPDATE, self.id, BROADCAST, {
                "global_welfare": welfare, "priority_focus": decision.priority_focus,
            }))


class RegionAgent(BaseAgent):
    """A continental grouping (e.g. Asia, Americas) with no supranational
    government of its own -- just an aggregation point in the hierarchy
    between GlobalCoordinator and its member CountryAgents.
    """

    kind = "region"


class CountryAgent(BaseAgent):
    kind = "country"


class StateAgent(BaseAgent):
    """Sub-national governance (US states, etc.)."""

    kind = "state"


class CityAgent(BaseAgent):
    kind = "city"
