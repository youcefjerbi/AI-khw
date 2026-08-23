"""Need-matched contract routing for decentralized agent proposals.

The package is standard-library only and can be dropped into another
repository.  It rejects proposals that have no announced deficit to serve,
or reroutes them to the highest-urgency receiver that does.
"""
from .model import (
    ContractProposal,
    Decision,
    NeedDeclaration,
    RoutingDecision,
)
from .router import NeedRouter

__all__ = [
    "ContractProposal",
    "Decision",
    "NeedDeclaration",
    "NeedRouter",
    "RoutingDecision",
]
