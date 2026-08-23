"""Deterministic resource routing with an auditable settlement outbox."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from enum import Enum
from threading import RLock
from typing import Iterable, Mapping, TypeAlias

Amount: TypeAlias = Decimal | int | float | str


class OfferOutcome(str, Enum):
    ACCEPTED = "accepted"
    REJECTED = "rejected"


class RepairOutcome(str, Enum):
    REPAIRED = "repaired"
    REJECTED = "rejected"


@dataclass(frozen=True)
class Offer:
    offer_id: str
    sender: str
    recipient: str
    resource: str
    amount: Amount


@dataclass(frozen=True)
class TransferRepair:
    transfer_id: str
    actual_recipient: str
    intended_recipient: str
    resource: str
    amount: Amount


@dataclass(frozen=True)
class OfferEvent:
    offer_id: str
    outcome: OfferOutcome
    sender: str
    recipient: str
    resource: str
    amount: Decimal
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {
            "event": f"offer_{self.outcome.value}",
            "offer_id": self.offer_id,
            "outcome": self.outcome.value,
            "sender": self.sender,
            "recipient": self.recipient,
            "resource": self.resource,
            "amount": str(self.amount),
            "reason": self.reason,
        }


@dataclass(frozen=True)
class RepairEvent:
    transfer_id: str
    outcome: RepairOutcome
    actual_recipient: str
    intended_recipient: str
    resource: str
    amount: Decimal
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {
            "event": f"transfer_{self.outcome.value}",
            "transfer_id": self.transfer_id,
            "outcome": self.outcome.value,
            "actual_recipient": self.actual_recipient,
            "intended_recipient": self.intended_recipient,
            "resource": self.resource,
            "amount": str(self.amount),
            "reason": self.reason,
        }


SettlementEvent: TypeAlias = OfferEvent | RepairEvent


class SettlementRouter:
    """Moves resources and retains an event for every settlement decision.

    Offer and repair identifiers are idempotency keys. Replaying an identical
    request returns its original event without moving resources twice.
    """

    def __init__(
        self,
        balances: Mapping[str, Mapping[str, Amount]] | None = None,
    ) -> None:
        self._balances: dict[str, dict[str, Decimal]] = {}
        self._offer_results: dict[str, tuple[tuple[str, ...], OfferEvent]] = {}
        self._repair_results: dict[str, tuple[tuple[str, ...], RepairEvent]] = {}
        self._events: list[SettlementEvent] = []
        self._lock = RLock()

        for account, resources in (balances or {}).items():
            self._balances[account] = {
                resource: self._decimal(amount)
                for resource, amount in resources.items()
            }

    def balance(self, account: str, resource: str) -> Decimal:
        with self._lock:
            return self._balances.get(account, {}).get(resource, Decimal("0"))

    @property
    def events(self) -> tuple[SettlementEvent, ...]:
        with self._lock:
            return tuple(self._events)

    def balances(self) -> dict[str, dict[str, Decimal]]:
        with self._lock:
            return {
                account: dict(resources)
                for account, resources in self._balances.items()
            }

    def settle_offers(self, offers: Iterable[Offer]) -> list[OfferEvent]:
        return [self.settle_offer(offer) for offer in offers]

    def settle_offer(self, offer: Offer) -> OfferEvent:
        with self._lock:
            amount, amount_error = self._parse_amount(offer.amount)
            fingerprint = (
                offer.sender,
                offer.recipient,
                offer.resource,
                str(amount),
                amount_error,
            )
            previous = self._offer_results.get(offer.offer_id)
            if previous:
                if previous[0] == fingerprint:
                    return previous[1]
                return self._emit_offer(
                    offer,
                    amount,
                    OfferOutcome.REJECTED,
                    "offer_id_conflict",
                )

            reason = self._offer_rejection_reason(offer, amount, amount_error)
            if reason:
                event = self._emit_offer(
                    offer,
                    amount,
                    OfferOutcome.REJECTED,
                    reason,
                )
            else:
                self._move(offer.sender, offer.recipient, offer.resource, amount)
                event = self._emit_offer(
                    offer,
                    amount,
                    OfferOutcome.ACCEPTED,
                    "settled",
                )

            self._offer_results[offer.offer_id] = (fingerprint, event)
            return event

    def repair_transfer(self, repair: TransferRepair) -> RepairEvent:
        with self._lock:
            amount, amount_error = self._parse_amount(repair.amount)
            fingerprint = (
                repair.actual_recipient,
                repair.intended_recipient,
                repair.resource,
                str(amount),
                amount_error,
            )
            previous = self._repair_results.get(repair.transfer_id)
            if previous:
                if previous[0] == fingerprint:
                    return previous[1]
                return self._emit_repair(
                    repair,
                    amount,
                    RepairOutcome.REJECTED,
                    "transfer_id_conflict",
                )

            reason = self._repair_rejection_reason(repair, amount, amount_error)
            if reason:
                event = self._emit_repair(
                    repair,
                    amount,
                    RepairOutcome.REJECTED,
                    reason,
                )
            else:
                self._move(
                    repair.actual_recipient,
                    repair.intended_recipient,
                    repair.resource,
                    amount,
                )
                event = self._emit_repair(
                    repair,
                    amount,
                    RepairOutcome.REPAIRED,
                    "rerouted_to_intended_recipient",
                )

            self._repair_results[repair.transfer_id] = (fingerprint, event)
            return event

    def _offer_rejection_reason(
        self,
        offer: Offer,
        amount: Decimal,
        amount_error: str,
    ) -> str:
        if not offer.offer_id.strip():
            return "missing_offer_id"
        if not offer.sender.strip() or not offer.recipient.strip():
            return "missing_party"
        if not offer.resource.strip():
            return "missing_resource"
        if amount_error:
            return amount_error
        if offer.sender == offer.recipient:
            return "sender_is_recipient"
        if self.balance(offer.sender, offer.resource) < amount:
            return "insufficient_balance"
        return ""

    def _repair_rejection_reason(
        self,
        repair: TransferRepair,
        amount: Decimal,
        amount_error: str,
    ) -> str:
        if not repair.transfer_id.strip():
            return "missing_transfer_id"
        if (
            not repair.actual_recipient.strip()
            or not repair.intended_recipient.strip()
        ):
            return "missing_party"
        if not repair.resource.strip():
            return "missing_resource"
        if amount_error:
            return amount_error
        if repair.actual_recipient == repair.intended_recipient:
            return "already_correctly_routed"
        if self.balance(repair.actual_recipient, repair.resource) < amount:
            return "insufficient_balance_at_actual_recipient"
        return ""

    def _move(
        self,
        sender: str,
        recipient: str,
        resource: str,
        amount: Decimal,
    ) -> None:
        sender_resources = self._balances.setdefault(sender, {})
        recipient_resources = self._balances.setdefault(recipient, {})
        sender_resources[resource] = sender_resources.get(
            resource,
            Decimal("0"),
        ) - amount
        recipient_resources[resource] = recipient_resources.get(
            resource,
            Decimal("0"),
        ) + amount

    def _emit_offer(
        self,
        offer: Offer,
        amount: Decimal,
        outcome: OfferOutcome,
        reason: str,
    ) -> OfferEvent:
        event = OfferEvent(
            offer_id=offer.offer_id,
            outcome=outcome,
            sender=offer.sender,
            recipient=offer.recipient,
            resource=offer.resource,
            amount=amount,
            reason=reason,
        )
        self._events.append(event)
        return event

    def _emit_repair(
        self,
        repair: TransferRepair,
        amount: Decimal,
        outcome: RepairOutcome,
        reason: str,
    ) -> RepairEvent:
        event = RepairEvent(
            transfer_id=repair.transfer_id,
            outcome=outcome,
            actual_recipient=repair.actual_recipient,
            intended_recipient=repair.intended_recipient,
            resource=repair.resource,
            amount=amount,
            reason=reason,
        )
        self._events.append(event)
        return event

    @classmethod
    def _parse_amount(cls, amount: Amount) -> tuple[Decimal, str]:
        try:
            parsed = cls._decimal(amount)
        except (InvalidOperation, TypeError, ValueError):
            return Decimal("0"), "invalid_amount"
        if not parsed.is_finite():
            return Decimal("0"), "invalid_amount"
        if parsed <= 0:
            return parsed, "amount_must_be_positive"
        return parsed, ""

    @staticmethod
    def _decimal(amount: Amount) -> Decimal:
        return Decimal(str(amount))
