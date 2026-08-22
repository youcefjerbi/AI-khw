"""Escrowed execution of settlement plans against a treasury and inventory."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List

from .models import ContractState, Deficit, SettlementContract, SettlementPlan, SupplyQuote
from .planner import plan_settlement

_EPS = 1e-9


class SettlementError(RuntimeError):
    """Raised when a settlement operation would violate ledger invariants."""


@dataclass
class SettlementEngine:
    """Holds capital, escrows it against contracts, and books deliveries.

    Invariant: ``capital + escrow + paid_out`` is constant, so no capital is
    ever created or lost by planning, delivery or default.
    """

    capital: float = 0.0
    inventory: Dict[str, float] = field(default_factory=dict)
    escrow: float = 0.0
    paid_out: Dict[str, float] = field(default_factory=dict)
    contracts: Dict[str, SettlementContract] = field(default_factory=dict)
    log: List[str] = field(default_factory=list)

    def plan(
        self,
        deficits: Iterable[Deficit],
        quotes: Iterable[SupplyQuote],
        reserve: float = 0.0,
    ) -> SettlementPlan:
        """Plan procurement against the engine's current free capital."""
        return plan_settlement(self.capital, deficits, quotes, reserve=reserve)

    def commit(self, plan: SettlementPlan) -> List[SettlementContract]:
        """Move the plan's capital into escrow and register its contracts."""
        required = plan.capital_committed
        if required > self.capital + _EPS:
            raise SettlementError(
                f"plan requires {required:g} capital but only {self.capital:g} is free"
            )
        self.capital -= required
        self.escrow += required
        for contract in plan.contracts:
            self.contracts[contract.contract_id] = contract
            self.log.append(f"escrow {contract.contract_id}: {contract.terms}")
        return list(plan.contracts)

    def confirm_delivery(self, contract_id: str, delivered_quantity: float) -> SettlementContract:
        """Book a delivery: pay for what arrived, refund the rest.

        A short delivery releases only the pro-rata capital; the shortfall
        returns to free capital so it can be re-planned against other quotes.
        """
        contract = self._open_contract(contract_id)
        if delivered_quantity < 0:
            raise SettlementError(f"delivered quantity must not be negative: {delivered_quantity}")
        if delivered_quantity > contract.quantity + _EPS:
            raise SettlementError(
                f"delivery of {delivered_quantity:g} exceeds contracted "
                f"{contract.quantity:g} {contract.resource}"
            )

        payout = delivered_quantity * contract.price_per_unit
        refund = contract.capital_committed - payout
        self.escrow -= contract.capital_committed
        self.capital += refund
        self.paid_out[contract.supplier] = self.paid_out.get(contract.supplier, 0.0) + payout
        self.inventory[contract.resource] = (
            self.inventory.get(contract.resource, 0.0) + delivered_quantity
        )
        contract.delivered_quantity = delivered_quantity
        contract.capital_released = payout
        contract.state = (
            ContractState.SETTLED
            if delivered_quantity >= contract.quantity - _EPS
            else ContractState.PARTIALLY_SETTLED
        )
        self.log.append(
            f"{contract.state.value} {contract.contract_id}: received "
            f"{delivered_quantity:g} {contract.resource}, released {payout:g} capital, "
            f"refunded {refund:g}"
        )
        return contract

    def cancel(self, contract_id: str) -> SettlementContract:
        """Release a contract without delivery, returning all escrowed capital."""
        contract = self._open_contract(contract_id)
        self.escrow -= contract.capital_committed
        self.capital += contract.capital_committed
        contract.state = ContractState.CANCELLED
        self.log.append(
            f"cancelled {contract.contract_id}: refunded {contract.capital_committed:g} capital"
        )
        return contract

    def _open_contract(self, contract_id: str) -> SettlementContract:
        try:
            contract = self.contracts[contract_id]
        except KeyError:
            raise SettlementError(f"unknown contract: {contract_id}") from None
        if contract.state is not ContractState.ESCROWED:
            raise SettlementError(
                f"contract {contract_id} is already {contract.state.value}"
            )
        return contract
