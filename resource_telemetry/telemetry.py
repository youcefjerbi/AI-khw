from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import math
from typing import Dict, List, Mapping, Optional, Sequence, Tuple


class TransferDirection(str, Enum):
    IN = "in"
    OUT = "out"


@dataclass(frozen=True)
class Transfer:
    resource: str
    amount: float
    direction: TransferDirection
    counterparty: Optional[str] = None
    reference: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return {
            "resource": self.resource,
            "amount": self.amount,
            "direction": self.direction.value,
            "counterparty": self.counterparty,
            "reference": self.reference,
        }


@dataclass(frozen=True)
class ResourceBreakdown:
    opening: float
    closing: float
    consumption: float
    decay: float
    transfers_in: float
    transfers_out: float
    unexplained_change: float
    reconciled: bool
    unit: Optional[str] = None

    @property
    def observed_change(self) -> float:
        return self.closing - self.opening

    @property
    def net_transfer(self) -> float:
        return self.transfers_in - self.transfers_out

    @property
    def accounted_change(self) -> float:
        return -self.consumption - self.decay + self.net_transfer

    @property
    def expected_closing(self) -> float:
        return self.opening + self.accounted_change

    def to_dict(self) -> Dict[str, object]:
        return {
            "opening": self.opening,
            "closing": self.closing,
            "observed_change": self.observed_change,
            "consumption": self.consumption,
            "decay": self.decay,
            "transfers_in": self.transfers_in,
            "transfers_out": self.transfers_out,
            "net_transfer": self.net_transfer,
            "accounted_change": self.accounted_change,
            "expected_closing": self.expected_closing,
            "unexplained_change": self.unexplained_change,
            "reconciled": self.reconciled,
            "unit": self.unit,
        }


@dataclass(frozen=True)
class TickReport:
    agent_id: str
    tick: int
    resources: Mapping[str, ResourceBreakdown]
    transfers: Tuple[Transfer, ...]

    @property
    def reconciled(self) -> bool:
        return all(item.reconciled for item in self.resources.values())

    def to_dict(self) -> Dict[str, object]:
        return {
            "agent_id": self.agent_id,
            "tick": self.tick,
            "reconciled": self.reconciled,
            "resources": {
                resource: breakdown.to_dict()
                for resource, breakdown in self.resources.items()
            },
            "transfers": [transfer.to_dict() for transfer in self.transfers],
        }

    def render_text(self) -> str:
        lines = [
            f"Resource telemetry for {self.agent_id}, tick {self.tick} "
            f"({'reconciled' if self.reconciled else 'unreconciled'}):"
        ]
        for resource, item in self.resources.items():
            unit = f" {item.unit}" if item.unit else ""
            lines.append(
                f"- {resource}: {_format_amount(item.opening)} -> "
                f"{_format_amount(item.closing)}{unit}; "
                f"consumption -{_format_amount(item.consumption)}, "
                f"decay -{_format_amount(item.decay)}, "
                f"transfers +{_format_amount(item.transfers_in)}"
                f"/-{_format_amount(item.transfers_out)}, "
                f"unexplained {_format_signed(item.unexplained_change)}"
            )
        return "\n".join(lines)


@dataclass
class _TickState:
    tick: int
    opening: Dict[str, float]
    units: Dict[str, str]
    consumption: Dict[str, float] = field(default_factory=dict)
    decay: Dict[str, float] = field(default_factory=dict)
    transfers: List[Transfer] = field(default_factory=list)


class ResourceTelemetry:
    def __init__(self, agent_id: str, tolerance: float = 1e-6):
        self.agent_id = _required_text(agent_id, "agent_id")
        self.tolerance = _nonnegative_number(tolerance, "tolerance")
        self._current: Optional[_TickState] = None
        self._history: List[TickReport] = []
        self._seen_ticks = set()

    @property
    def history(self) -> Tuple[TickReport, ...]:
        return tuple(self._history)

    @property
    def latest_report(self) -> TickReport:
        if not self._history:
            raise RuntimeError("no tick has been completed")
        return self._history[-1]

    def start_tick(
        self,
        tick: int,
        stocks: Mapping[str, float],
        units: Optional[Mapping[str, str]] = None,
    ) -> None:
        if self._current is not None:
            raise RuntimeError(f"tick {self._current.tick} is already in progress")
        if isinstance(tick, bool) or not isinstance(tick, int) or tick < 0:
            raise ValueError("tick must be a non-negative integer")
        if tick in self._seen_ticks:
            raise ValueError(f"tick {tick} has already been recorded")

        normalised_units = {
            _required_text(resource, "resource"): _required_text(unit, "unit")
            for resource, unit in (units or {}).items()
        }
        self._current = _TickState(
            tick=tick,
            opening=_normalise_stocks(stocks),
            units=normalised_units,
        )

    def record_consumption(self, resource: str, amount: float) -> None:
        state = self._require_current()
        _add_amount(state.consumption, resource, amount, "consumption")

    def record_decay(self, resource: str, amount: float) -> None:
        state = self._require_current()
        _add_amount(state.decay, resource, amount, "decay")

    def record_transfer(
        self,
        resource: str,
        amount: float,
        direction: TransferDirection | str,
        counterparty: Optional[str] = None,
        reference: Optional[str] = None,
    ) -> None:
        state = self._require_current()
        try:
            transfer_direction = TransferDirection(direction)
        except ValueError as error:
            raise ValueError("direction must be 'in' or 'out'") from error

        state.transfers.append(
            Transfer(
                resource=_required_text(resource, "resource"),
                amount=_positive_number(amount, "transfer amount"),
                direction=transfer_direction,
                counterparty=_optional_text(counterparty, "counterparty"),
                reference=_optional_text(reference, "reference"),
            )
        )

    def end_tick(self, stocks: Mapping[str, float]) -> TickReport:
        state = self._require_current()
        closing = _normalise_stocks(stocks)
        resources = set(state.opening) | set(closing)
        resources.update(state.consumption)
        resources.update(state.decay)
        resources.update(transfer.resource for transfer in state.transfers)

        transfers_in: Dict[str, float] = {}
        transfers_out: Dict[str, float] = {}
        for transfer in state.transfers:
            target = (
                transfers_in
                if transfer.direction is TransferDirection.IN
                else transfers_out
            )
            target[transfer.resource] = target.get(transfer.resource, 0.0) + transfer.amount

        breakdowns: Dict[str, ResourceBreakdown] = {}
        for resource in sorted(resources):
            opening = state.opening.get(resource, 0.0)
            closing_amount = closing.get(resource, 0.0)
            consumption = state.consumption.get(resource, 0.0)
            decay = state.decay.get(resource, 0.0)
            incoming = transfers_in.get(resource, 0.0)
            outgoing = transfers_out.get(resource, 0.0)
            expected_closing = opening - consumption - decay + incoming - outgoing
            unexplained = closing_amount - expected_closing
            if abs(unexplained) <= self.tolerance:
                unexplained = 0.0

            breakdowns[resource] = ResourceBreakdown(
                opening=opening,
                closing=closing_amount,
                consumption=consumption,
                decay=decay,
                transfers_in=incoming,
                transfers_out=outgoing,
                unexplained_change=unexplained,
                reconciled=unexplained == 0.0,
                unit=state.units.get(resource),
            )

        report = TickReport(
            agent_id=self.agent_id,
            tick=state.tick,
            resources=breakdowns,
            transfers=tuple(state.transfers),
        )
        self._history.append(report)
        self._seen_ticks.add(state.tick)
        self._current = None
        return report

    def _require_current(self) -> _TickState:
        if self._current is None:
            raise RuntimeError("start_tick() must be called first")
        return self._current


def reconcile_tick(
    agent_id: str,
    tick: int,
    opening_stocks: Mapping[str, float],
    closing_stocks: Mapping[str, float],
    consumption: Optional[Mapping[str, float]] = None,
    decay: Optional[Mapping[str, float]] = None,
    transfers: Sequence[Transfer] = (),
    units: Optional[Mapping[str, str]] = None,
    tolerance: float = 1e-6,
) -> TickReport:
    telemetry = ResourceTelemetry(agent_id=agent_id, tolerance=tolerance)
    telemetry.start_tick(tick=tick, stocks=opening_stocks, units=units)
    for resource, amount in (consumption or {}).items():
        telemetry.record_consumption(resource, amount)
    for resource, amount in (decay or {}).items():
        telemetry.record_decay(resource, amount)
    for transfer in transfers:
        telemetry.record_transfer(
            resource=transfer.resource,
            amount=transfer.amount,
            direction=transfer.direction,
            counterparty=transfer.counterparty,
            reference=transfer.reference,
        )
    return telemetry.end_tick(closing_stocks)


def _normalise_stocks(stocks: Mapping[str, float]) -> Dict[str, float]:
    normalised: Dict[str, float] = {}
    for resource, amount in stocks.items():
        name = _required_text(resource, "resource")
        if name in normalised:
            raise ValueError(f"duplicate resource after normalisation: {name}")
        normalised[name] = _nonnegative_number(amount, f"{name} stock")
    return normalised


def _add_amount(
    target: Dict[str, float],
    resource: str,
    amount: float,
    label: str,
) -> None:
    name = _required_text(resource, "resource")
    target[name] = target.get(name, 0.0) + _positive_number(amount, label)


def _positive_number(value: float, label: str) -> float:
    number = _number(value, label)
    if number <= 0:
        raise ValueError(f"{label} must be greater than zero")
    return number


def _nonnegative_number(value: float, label: str) -> float:
    number = _number(value, label)
    if number < 0:
        raise ValueError(f"{label} must be non-negative")
    return number


def _number(value: float, label: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{label} must be a finite number")
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{label} must be a finite number") from error
    if not math.isfinite(number):
        raise ValueError(f"{label} must be a finite number")
    return number


def _required_text(value: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    return value.strip()


def _optional_text(value: Optional[str], label: str) -> Optional[str]:
    if value is None:
        return None
    return _required_text(value, label)


def _format_amount(value: float) -> str:
    return f"{value:.6g}"


def _format_signed(value: float) -> str:
    return f"{value:+.6g}"
