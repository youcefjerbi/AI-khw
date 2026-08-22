"""Institutional agents: real supranational bodies with pooled authority and
budget (EU, UN-like bodies, development banks, IMF-like funds) -- distinct
from a plain RegionAgent because they hold their own resources/capital and
act as first-class parties to contracts on behalf of (and sometimes despite)
their members, not just an aggregation label in the hierarchy.
"""
from __future__ import annotations

from civilization_os.agents.base import BaseAgent


class InstitutionAgent(BaseAgent):
    kind = "institution"
