"""Economic agents: energy companies, logistics networks, manufacturers,
banks and agricultural producers. They sit alongside governance agents in the
hierarchy (usually parented to the country/region they primarily operate in)
but act in their own commercial interest -- a heuristic or Devin brain for an
EconomicAgent is instructed to weigh profitability/capacity alongside the
shared objective function, which is what makes their cooperation emergent
rather than assumed.
"""
from __future__ import annotations

from civilization_os.agents.base import BaseAgent


class EconomicAgent(BaseAgent):
    kind = "economic"
