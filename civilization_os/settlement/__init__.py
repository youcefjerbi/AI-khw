"""Capital-to-goods settlement: convert financial resources into physical supply.

Unconditional capital transfers do not reduce physical deficits. This module
turns a capital budget into explicit, delivery-conditional procurement
contracts against supplier quotes, and books the resulting deliveries.
"""

from .engine import SettlementEngine, SettlementError
from .models import (
    ContractState,
    Deficit,
    SettlementContract,
    SettlementPlan,
    SupplyQuote,
)
from .planner import plan_settlement

__all__ = [
    "ContractState",
    "Deficit",
    "SettlementContract",
    "SettlementEngine",
    "SettlementError",
    "SettlementPlan",
    "SupplyQuote",
    "plan_settlement",
]
