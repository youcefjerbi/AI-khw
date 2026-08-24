"""Contract settlement audit and repair.

A stuck or double-fired tick loop corrupts the settlement ledger in
predictable ways: contracts get over-fulfilled (settled more ticks than
their duration), stay ACTIVE past their duration, duplicate contracts get
opened by a re-entrant tick, or proposals rot forever because the loop that
would accept them never ran.

:func:`audit_contracts` finds those anomalies on plain contract dicts (the
shape produced by a ledger's ``to_dict()``) and proposes :class:`Repair`
patches; :func:`apply_repairs` applies them non-destructively (returns new
dicts, never mutates the input).

Required contract fields: ``id``, ``status``, ``duration_ticks``,
``fulfilled_ticks``, ``created_tick``. Optional (used for duplicate
detection): ``provider``, ``receiver``, ``resource``, ``quantity``.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Sequence, Tuple

ACTIVE = "active"
PROPOSED = "proposed"
FULFILLED = "fulfilled"
CANCELLED = "cancelled"

DUPLICATE_KEY_FIELDS: Tuple[str, ...] = (
    "provider", "receiver", "resource", "quantity", "created_tick",
)


@dataclass
class Finding:
    kind: str
    contract_id: Any
    detail: str

    def to_dict(self) -> Dict[str, Any]:
        return {"kind": self.kind, "contract_id": self.contract_id, "detail": self.detail}


@dataclass
class Repair:
    contract_id: Any
    action: str
    patch: Dict[str, Any]
    reason: str

    def to_dict(self) -> Dict[str, Any]:
        return {
            "contract_id": self.contract_id,
            "action": self.action,
            "patch": self.patch,
            "reason": self.reason,
        }


@dataclass
class SettlementReport:
    findings: List[Finding] = field(default_factory=list)
    repairs: List[Repair] = field(default_factory=list)

    @property
    def healthy(self) -> bool:
        return not self.findings

    def to_dict(self) -> Dict[str, Any]:
        return {
            "healthy": self.healthy,
            "findings": [f.to_dict() for f in self.findings],
            "repairs": [r.to_dict() for r in self.repairs],
        }

    def summary(self) -> str:
        if self.healthy:
            return "settlement OK: no contract anomalies"
        return "; ".join(f"{f.kind} (contract {f.contract_id}): {f.detail}" for f in self.findings)


def audit_contracts(
    contracts: Iterable[Dict[str, Any]],
    *,
    current_tick: int,
    stale_proposed_after: int = 20,
    duplicate_key_fields: Sequence[str] = DUPLICATE_KEY_FIELDS,
) -> SettlementReport:
    """Audit a list of contract dicts and build a repair plan.

    Anomalies detected:

    * ``overfulfilled`` -- ``fulfilled_ticks > duration_ticks`` (a tick was
      settled more than once). Repair: clamp to ``duration_ticks`` and mark
      fulfilled.
    * ``expired_active`` -- ACTIVE with ``fulfilled_ticks >= duration_ticks``
      (settlement ran but the status transition never fired). Repair: mark
      fulfilled.
    * ``stale_proposed`` -- PROPOSED for more than ``stale_proposed_after``
      ticks. Repair: cancel.
    * ``duplicate_contract`` -- several PROPOSED/ACTIVE contracts sharing
      the same ``duplicate_key_fields`` (a re-entrant tick opened the same
      deal twice). Repair: keep the lowest id, cancel the rest.
    * ``invalid_terms`` -- non-positive quantity or duration. Repair: cancel.
    """
    report = SettlementReport()
    contracts = list(contracts)

    for c in contracts:
        cid = c.get("id")
        status = c.get("status")
        duration = c.get("duration_ticks", 0)
        fulfilled = c.get("fulfilled_ticks", 0)

        if c.get("quantity", 1) <= 0 or duration <= 0:
            report.findings.append(Finding(
                "invalid_terms", cid,
                f"quantity={c.get('quantity')} duration_ticks={duration}",
            ))
            if status in (PROPOSED, ACTIVE):
                report.repairs.append(Repair(
                    cid, "cancel", {"status": CANCELLED},
                    "non-positive quantity or duration",
                ))
            continue

        if fulfilled > duration:
            report.findings.append(Finding(
                "overfulfilled", cid,
                f"fulfilled_ticks={fulfilled} > duration_ticks={duration}",
            ))
            report.repairs.append(Repair(
                cid, "clamp_and_fulfill",
                {"fulfilled_ticks": duration, "status": FULFILLED},
                "settled more ticks than the contract duration (double-settled tick)",
            ))
        elif status == ACTIVE and fulfilled >= duration:
            report.findings.append(Finding(
                "expired_active", cid,
                f"still active with fulfilled_ticks={fulfilled} >= duration_ticks={duration}",
            ))
            report.repairs.append(Repair(
                cid, "mark_fulfilled", {"status": FULFILLED},
                "fully settled but status transition never fired",
            ))

        if status == PROPOSED and current_tick - c.get("created_tick", 0) > stale_proposed_after:
            report.findings.append(Finding(
                "stale_proposed", cid,
                f"proposed at tick {c.get('created_tick')}, still pending at tick {current_tick}",
            ))
            report.repairs.append(Repair(
                cid, "cancel", {"status": CANCELLED},
                f"proposal older than {stale_proposed_after} ticks was never accepted or rejected",
            ))

    groups: Dict[Tuple, List[Dict[str, Any]]] = {}
    for c in contracts:
        if c.get("status") in (PROPOSED, ACTIVE):
            key = tuple(c.get(f) for f in duplicate_key_fields)
            groups.setdefault(key, []).append(c)
    for key, group in groups.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda c: c.get("id", 0))
        keeper = group[0]
        for dup in group[1:]:
            report.findings.append(Finding(
                "duplicate_contract", dup.get("id"),
                f"duplicate of contract {keeper.get('id')} (key={key})",
            ))
            report.repairs.append(Repair(
                dup.get("id"), "cancel", {"status": CANCELLED},
                f"duplicate of contract {keeper.get('id')} opened by a re-entrant tick",
            ))
    return report


def apply_repairs(
    contracts: Iterable[Dict[str, Any]], repairs: Iterable[Repair]
) -> List[Dict[str, Any]]:
    """Return a new list of contract dicts with the repair patches applied.
    The input dicts are never mutated. Each applied repair is recorded in the
    contract's ``history`` list (created if absent)."""
    patched = [copy.deepcopy(c) for c in contracts]
    by_id = {c.get("id"): c for c in patched}
    for r in repairs:
        c = by_id.get(r.contract_id)
        if c is None:
            continue
        c.update(r.patch)
        c.setdefault("history", []).append(f"repair[{r.action}]: {r.reason}")
    return patched
