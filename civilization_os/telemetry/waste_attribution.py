"""Per-transfer waste attribution telemetry.

Records every shipment (one tick's delivery under a contract) together with
the receiver's *stated deficit* at the moment of delivery, and attributes any
overshoot -- ``max(0, delivered - stated_deficit)`` -- to the *sending* agent.
This turns the aggregate ``resource_waste`` welfare term into a per-agent,
per-shipment signal, so a coordinator can target the specific over-delivering
agents instead of imposing blanket per-tick shipment caps.

The module is deliberately self-contained (stdlib only, no imports from the
rest of Civilization OS) so it can be dropped into any repo: callers just
feed it numbers via :meth:`WasteTelemetry.record_shipment`.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class ShipmentRecord:
    """One delivery event: who sent what to whom, and how much of it was
    beyond the receiver's stated need at delivery time."""

    tick: int
    sender: str
    receiver: str
    resource: str
    delivered: float
    stated_deficit: float
    shipment_id: Optional[int] = None  # e.g. the contract id
    unit: str = ""

    @property
    def overshoot(self) -> float:
        """Delivered minus stated deficit, floored at zero -- the portion of
        the shipment the receiver did not need, attributed to the sender."""
        return max(0.0, self.delivered - self.stated_deficit)

    def to_dict(self) -> dict:
        return {
            "tick": self.tick,
            "shipment_id": self.shipment_id,
            "sender": self.sender,
            "receiver": self.receiver,
            "resource": self.resource,
            "delivered": round(self.delivered, 4),
            "stated_deficit": round(self.stated_deficit, 4),
            "overshoot": round(self.overshoot, 4),
            "unit": self.unit,
        }


class WasteTelemetry:
    """Accumulates :class:`ShipmentRecord` entries and answers attribution
    queries (per-sender totals, per-tick reports, top offenders). Purely
    observational: it never blocks or modifies a transfer.
    """

    def __init__(self, max_records: int = 10_000):
        if max_records <= 0:
            raise ValueError("max_records must be positive")
        self._max_records = max_records
        self._records: List[ShipmentRecord] = []

    # ------------------------------------------------------------ record --
    def record_shipment(
        self,
        *,
        tick: int,
        sender: str,
        receiver: str,
        resource: str,
        delivered: float,
        stated_deficit: float,
        shipment_id: Optional[int] = None,
        unit: str = "",
    ) -> ShipmentRecord:
        if delivered < 0:
            raise ValueError(f"delivered must be >= 0, got {delivered}")
        if stated_deficit < 0:
            raise ValueError(f"stated_deficit must be >= 0, got {stated_deficit}")
        record = ShipmentRecord(
            tick=tick,
            sender=sender,
            receiver=receiver,
            resource=resource,
            delivered=delivered,
            stated_deficit=stated_deficit,
            shipment_id=shipment_id,
            unit=unit,
        )
        self._records.append(record)
        if len(self._records) > self._max_records:
            self._records = self._records[-self._max_records:]
        return record

    # ----------------------------------------------------------- queries --
    def records(
        self,
        tick: Optional[int] = None,
        sender: Optional[str] = None,
        resource: Optional[str] = None,
    ) -> List[ShipmentRecord]:
        return [
            r for r in self._records
            if (tick is None or r.tick == tick)
            and (sender is None or r.sender == sender)
            and (resource is None or r.resource == resource)
        ]

    def overshoot_by_sender(self, since_tick: Optional[int] = None) -> Dict[str, float]:
        """Total overshoot attributed to each sender (only senders with a
        positive overshoot appear)."""
        totals: Dict[str, float] = {}
        for r in self._records:
            if since_tick is not None and r.tick < since_tick:
                continue
            if r.overshoot > 0:
                totals[r.sender] = totals.get(r.sender, 0.0) + r.overshoot
        return {sender: round(total, 4) for sender, total in totals.items()}

    def top_offenders(self, n: int = 5, since_tick: Optional[int] = None) -> List[Tuple[str, float]]:
        """Senders ranked by total attributed overshoot, worst first."""
        totals = self.overshoot_by_sender(since_tick=since_tick)
        return sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[:n]

    def tick_report(self, tick: int) -> dict:
        """Per-tick shipment-level report: every shipment that tick plus
        per-sender overshoot totals."""
        shipments = self.records(tick=tick)
        by_sender: Dict[str, float] = {}
        for r in shipments:
            if r.overshoot > 0:
                by_sender[r.sender] = by_sender.get(r.sender, 0.0) + r.overshoot
        return {
            "tick": tick,
            "shipments": [r.to_dict() for r in shipments],
            "total_delivered": round(sum(r.delivered for r in shipments), 4),
            "total_overshoot": round(sum(r.overshoot for r in shipments), 4),
            "overshoot_by_sender": {s: round(v, 4) for s, v in by_sender.items()},
        }

    def summary(self, since_tick: Optional[int] = None) -> dict:
        """Aggregate view suitable for a dashboard snapshot / API response."""
        records = [
            r for r in self._records
            if since_tick is None or r.tick >= since_tick
        ]
        return {
            "shipments_recorded": len(records),
            "total_delivered": round(sum(r.delivered for r in records), 4),
            "total_overshoot": round(sum(r.overshoot for r in records), 4),
            "overshoot_by_sender": self.overshoot_by_sender(since_tick=since_tick),
            "top_offenders": [
                {"sender": s, "overshoot": v}
                for s, v in self.top_offenders(since_tick=since_tick)
            ],
        }

    def to_dict(self) -> dict:
        return {
            "records": [r.to_dict() for r in self._records],
            "summary": self.summary(),
        }
