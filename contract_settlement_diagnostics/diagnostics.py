from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from math import isclose, isfinite
from typing import Iterable, Mapping, Optional, Sequence, Tuple


DEFAULT_SETTLEMENT_EVENTS = frozenset(
    {
        "contract_flow",
        "contract_fulfilled",
        "contract_settled",
        "flow",
        "fulfilled",
        "settled",
        "settlement",
    }
)
DEFAULT_FAILURE_EVENTS = frozenset(
    {
        "breach",
        "contract_breach",
        "contract_failed",
        "settlement_failed",
    }
)


class Outcome(str, Enum):
    PASSED = "passed"
    WARNING = "warning"
    FAILED = "failed"
    SILENT_DROP = "silent_drop"
    NOT_APPLICABLE = "not_applicable"


@dataclass(frozen=True)
class ContractRef:
    contract_id: str
    provider: str
    receiver: str
    resource: str
    quantity: float
    accepted: bool = True

    def __post_init__(self) -> None:
        if not self.contract_id:
            raise ValueError("contract_id must not be empty")
        if not self.provider or not self.receiver:
            raise ValueError("provider and receiver must not be empty")
        if self.provider == self.receiver:
            raise ValueError("provider and receiver must differ")
        if not self.resource:
            raise ValueError("resource must not be empty")
        if not isfinite(self.quantity) or self.quantity <= 0:
            raise ValueError("quantity must be a finite positive number")


@dataclass(frozen=True)
class PartySnapshot:
    stock: float
    need: Optional[float] = None

    def __post_init__(self) -> None:
        if not isfinite(self.stock):
            raise ValueError("stock must be finite")
        if self.need is not None and not isfinite(self.need):
            raise ValueError("need must be finite when supplied")


@dataclass(frozen=True)
class SettlementObservation:
    contract: ContractRef
    provider_before: PartySnapshot
    provider_after: PartySnapshot
    receiver_before: PartySnapshot
    receiver_after: PartySnapshot
    events: Tuple[Mapping[str, object], ...] = ()


@dataclass(frozen=True)
class PartyTrace:
    party_id: str
    role: str
    stock_before: float
    stock_after: float
    stock_delta: float
    expected_stock_delta: float
    need_before: Optional[float]
    need_after: Optional[float]
    need_delta: Optional[float]

    def to_dict(self) -> dict[str, object]:
        return {
            "party_id": self.party_id,
            "role": self.role,
            "stock": {
                "before": self.stock_before,
                "after": self.stock_after,
                "delta": self.stock_delta,
                "expected_delta": self.expected_stock_delta,
            },
            "need": {
                "before": self.need_before,
                "after": self.need_after,
                "delta": self.need_delta,
            },
        }


@dataclass(frozen=True)
class DiagnosticIssue:
    code: str
    severity: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
        }


@dataclass(frozen=True)
class SettlementTrace:
    contract: ContractRef
    outcome: Outcome
    provider: PartyTrace
    receiver: PartyTrace
    matching_event_types: Tuple[str, ...]
    issues: Tuple[DiagnosticIssue, ...]

    @property
    def ok(self) -> bool:
        return self.outcome in {Outcome.PASSED, Outcome.NOT_APPLICABLE}

    def to_dict(self) -> dict[str, object]:
        return {
            "contract": {
                "id": self.contract.contract_id,
                "accepted": self.contract.accepted,
                "provider": self.contract.provider,
                "receiver": self.contract.receiver,
                "resource": self.contract.resource,
                "quantity": self.contract.quantity,
            },
            "outcome": self.outcome.value,
            "provider": self.provider.to_dict(),
            "receiver": self.receiver.to_dict(),
            "matching_event_types": list(self.matching_event_types),
            "issues": [issue.to_dict() for issue in self.issues],
        }


def diagnose_settlement(
    observation: SettlementObservation,
    *,
    tolerance: float = 1e-6,
    settlement_event_types: Iterable[str] = DEFAULT_SETTLEMENT_EVENTS,
    failure_event_types: Iterable[str] = DEFAULT_FAILURE_EVENTS,
) -> SettlementTrace:
    if tolerance < 0 or not isfinite(tolerance):
        raise ValueError("tolerance must be a finite non-negative number")

    contract = observation.contract
    provider = _party_trace(
        contract.provider,
        "provider",
        observation.provider_before,
        observation.provider_after,
        -contract.quantity,
    )
    receiver = _party_trace(
        contract.receiver,
        "receiver",
        observation.receiver_before,
        observation.receiver_after,
        contract.quantity,
    )
    settlement_types = {value.lower() for value in settlement_event_types}
    failure_types = {value.lower() for value in failure_event_types}
    matching_event_types = _matching_event_types(observation.events, contract.contract_id)
    settlement_event_found = any(value in settlement_types for value in matching_event_types)
    failure_event_found = any(value in failure_types for value in matching_event_types)

    issues: list[DiagnosticIssue] = []
    provider_stock_ok = isclose(
        provider.stock_delta,
        provider.expected_stock_delta,
        abs_tol=tolerance,
        rel_tol=0,
    )
    receiver_stock_ok = isclose(
        receiver.stock_delta,
        receiver.expected_stock_delta,
        abs_tol=tolerance,
        rel_tol=0,
    )
    provider_unchanged = isclose(provider.stock_delta, 0, abs_tol=tolerance, rel_tol=0)
    receiver_unchanged = isclose(receiver.stock_delta, 0, abs_tol=tolerance, rel_tol=0)

    if not contract.accepted:
        issues.append(
            DiagnosticIssue(
                "contract_not_accepted",
                "info",
                "Settlement checks were skipped because the contract was not accepted.",
            )
        )
        return SettlementTrace(
            contract,
            Outcome.NOT_APPLICABLE,
            provider,
            receiver,
            matching_event_types,
            tuple(issues),
        )

    if provider_unchanged and receiver_unchanged and not matching_event_types:
        issues.append(
            DiagnosticIssue(
                "silent_drop",
                "error",
                "Accepted contract produced no stock movement and no matching event.",
            )
        )
        _append_need_issues(issues, provider, receiver, tolerance)
        return SettlementTrace(
            contract,
            Outcome.SILENT_DROP,
            provider,
            receiver,
            matching_event_types,
            tuple(issues),
        )

    if failure_event_found:
        issues.append(
            DiagnosticIssue(
                "settlement_failure_event",
                "error",
                "A matching failure event was emitted for the accepted contract.",
            )
        )
    if not provider_stock_ok:
        issues.append(
            DiagnosticIssue(
                "provider_stock_mismatch",
                "error",
                f"Provider stock changed by {provider.stock_delta}, expected {-contract.quantity}.",
            )
        )
    if not receiver_stock_ok:
        issues.append(
            DiagnosticIssue(
                "receiver_stock_mismatch",
                "error",
                f"Receiver stock changed by {receiver.stock_delta}, expected {contract.quantity}.",
            )
        )
    if provider_stock_ok and receiver_stock_ok and not settlement_event_found:
        issues.append(
            DiagnosticIssue(
                "missing_settlement_event",
                "warning",
                "Stocks settled correctly, but no matching settlement event was emitted.",
            )
        )

    _append_need_issues(issues, provider, receiver, tolerance)

    if any(issue.severity == "error" for issue in issues):
        outcome = Outcome.FAILED
    elif any(issue.severity == "warning" for issue in issues):
        outcome = Outcome.WARNING
    else:
        outcome = Outcome.PASSED

    return SettlementTrace(
        contract,
        outcome,
        provider,
        receiver,
        matching_event_types,
        tuple(issues),
    )


def observation_from_dict(payload: Mapping[str, object]) -> SettlementObservation:
    contract_payload = _mapping(payload, "contract")
    before_payload = _mapping(payload, "before")
    after_payload = _mapping(payload, "after")
    events_payload = payload.get("events", ())
    if not isinstance(events_payload, Sequence) or isinstance(events_payload, (str, bytes)):
        raise ValueError("events must be an array")

    events: list[Mapping[str, object]] = []
    for event in events_payload:
        if not isinstance(event, Mapping):
            raise ValueError("each event must be an object")
        events.append(event)

    return SettlementObservation(
        contract=ContractRef(
            contract_id=str(_required(contract_payload, "id")),
            provider=str(_required(contract_payload, "provider")),
            receiver=str(_required(contract_payload, "receiver")),
            resource=str(_required(contract_payload, "resource")),
            quantity=float(_required(contract_payload, "quantity")),
            accepted=_boolean(contract_payload.get("accepted", True), "accepted"),
        ),
        provider_before=_snapshot(_mapping(before_payload, "provider")),
        provider_after=_snapshot(_mapping(after_payload, "provider")),
        receiver_before=_snapshot(_mapping(before_payload, "receiver")),
        receiver_after=_snapshot(_mapping(after_payload, "receiver")),
        events=tuple(events),
    )


def _party_trace(
    party_id: str,
    role: str,
    before: PartySnapshot,
    after: PartySnapshot,
    expected_stock_delta: float,
) -> PartyTrace:
    need_delta = None
    if before.need is not None and after.need is not None:
        need_delta = after.need - before.need
    return PartyTrace(
        party_id=party_id,
        role=role,
        stock_before=before.stock,
        stock_after=after.stock,
        stock_delta=after.stock - before.stock,
        expected_stock_delta=expected_stock_delta,
        need_before=before.need,
        need_after=after.need,
        need_delta=need_delta,
    )


def _matching_event_types(
    events: Sequence[Mapping[str, object]],
    contract_id: str,
) -> Tuple[str, ...]:
    matches: list[str] = []
    for event in events:
        event_contract_id = event.get("contract_id", event.get("id"))
        if event_contract_id is None or str(event_contract_id) != contract_id:
            continue
        for key in ("type", "event"):
            value = event.get(key)
            if value is not None:
                normalized = str(value).lower()
                if normalized not in matches:
                    matches.append(normalized)
    return tuple(matches)


def _append_need_issues(
    issues: list[DiagnosticIssue],
    provider: PartyTrace,
    receiver: PartyTrace,
    tolerance: float,
) -> None:
    if provider.need_delta is not None and provider.need_delta < -tolerance:
        issues.append(
            DiagnosticIssue(
                "provider_need_moved_wrong_direction",
                "warning",
                "Provider need decreased while its stock was transferred out.",
            )
        )
    if receiver.need_delta is not None and receiver.need_delta > tolerance:
        issues.append(
            DiagnosticIssue(
                "receiver_need_moved_wrong_direction",
                "warning",
                "Receiver need increased while its stock was replenished.",
            )
        )


def _mapping(payload: Mapping[str, object], key: str) -> Mapping[str, object]:
    value = payload.get(key)
    if not isinstance(value, Mapping):
        raise ValueError(f"{key} must be an object")
    return value


def _required(payload: Mapping[str, object], key: str) -> object:
    if key not in payload:
        raise ValueError(f"missing required field: {key}")
    return payload[key]


def _snapshot(payload: Mapping[str, object]) -> PartySnapshot:
    need = payload.get("need")
    return PartySnapshot(
        stock=float(_required(payload, "stock")),
        need=None if need is None else float(need),
    )


def _boolean(value: object, field: str) -> bool:
    if not isinstance(value, bool):
        raise ValueError(f"{field} must be a boolean")
    return value
