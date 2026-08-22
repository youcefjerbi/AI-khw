"""Human-system agents: population groups, hospitals, universities and NGOs.
These are the agents whose "resources" are mostly about human welfare
(medical capacity, food/water access, education) rather than macro
economic/geopolitical levers, giving the objective function's "human impact"
term a direct, first-class voice in the negotiation instead of only being
inferred from country-level aggregates.
"""
from __future__ import annotations

from civilization_os.agents.base import BaseAgent


class HumanSystemAgent(BaseAgent):
    kind = "human_system"
