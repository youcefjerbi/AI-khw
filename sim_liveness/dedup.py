"""Crisis de-duplication: collapse repeated injections of the same event.

Duplicate crises are not harmless noise: five copies of the same tick-902
``energy_shortage`` each carry the same damage and duration, so aggregate
damage saturates at its cap and stays pinned there for the rest of the run.
De-duplicating on a stable identity key restores a meaningful signal, and the
saturation check names the fields that were pinned.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

DEFAULT_IDENTITY_KEYS: Tuple[str, ...] = ("kind", "started_tick", "targets")
DEFAULT_SATURATION_FIELDS: Tuple[str, ...] = ("damage", "duration", "severity")

CrisisKey = Tuple[Any, ...]


def _normalize(value: Any) -> Any:
    if isinstance(value, (list, tuple, set)):
        return tuple(sorted(_normalize(item) for item in value))
    if isinstance(value, Mapping):
        return tuple(sorted((k, _normalize(v)) for k, v in value.items()))
    if isinstance(value, str):
        return value.strip().lower()
    return value


def crisis_key(
    crisis: Mapping[str, Any], identity_keys: Iterable[str] = DEFAULT_IDENTITY_KEYS
) -> CrisisKey:
    """Identity of a crisis: order-insensitive, case-insensitive, hashable."""
    return tuple(_normalize(crisis.get(key)) for key in identity_keys)


@dataclass(frozen=True)
class DuplicateGroup:
    key: CrisisKey
    identity_keys: Tuple[str, ...]
    canonical: Mapping[str, Any]
    duplicates: Tuple[Mapping[str, Any], ...]
    pinned_fields: Tuple[str, ...] = ()

    @property
    def copies(self) -> int:
        return len(self.duplicates) + 1

    def identity(self) -> Dict[str, Any]:
        return {name: self.canonical.get(name) for name in self.identity_keys}

    def to_dict(self) -> dict:
        return {
            "identity": self.identity(),
            "copies": self.copies,
            "canonical": dict(self.canonical),
            "duplicate_ids": [d.get("id") for d in self.duplicates],
            "pinned_fields": list(self.pinned_fields),
        }


@dataclass
class DedupReport:
    unique: List[Mapping[str, Any]] = field(default_factory=list)
    groups: List[DuplicateGroup] = field(default_factory=list)
    input_count: int = 0

    @property
    def removed_count(self) -> int:
        return self.input_count - len(self.unique)

    @property
    def pinned_fields(self) -> List[str]:
        seen: List[str] = []
        for group in self.groups:
            for name in group.pinned_fields:
                if name not in seen:
                    seen.append(name)
        return seen

    @property
    def is_healthy(self) -> bool:
        return not self.groups

    def to_dict(self) -> dict:
        return {
            "input_count": self.input_count,
            "unique_count": len(self.unique),
            "removed_count": self.removed_count,
            "duplicate_groups": [group.to_dict() for group in self.groups],
            "pinned_fields": self.pinned_fields,
        }

    def summary(self) -> str:
        lines = [
            f"crises: {len(self.unique)} unique of {self.input_count} "
            f"({self.removed_count} duplicates collapsed)"
        ]
        for group in self.groups:
            identity = ", ".join(f"{k}={v!r}" for k, v in group.identity().items())
            line = f"  x{group.copies} {identity}"
            if group.pinned_fields:
                line += f" -- pinned {', '.join(group.pinned_fields)}"
            lines.append(line)
        return "\n".join(lines)


def _pinned_fields(
    members: Sequence[Mapping[str, Any]], fields: Iterable[str]
) -> Tuple[str, ...]:
    """Fields whose value is identical across every copy of a duplicate group."""
    pinned = []
    for name in fields:
        values = [m[name] for m in members if name in m]
        if len(values) == len(members) and len(set(map(_normalize, values))) == 1:
            pinned.append(name)
    return tuple(pinned)


def deduplicate_crises(
    crises: Sequence[Mapping[str, Any]],
    *,
    identity_keys: Iterable[str] = DEFAULT_IDENTITY_KEYS,
    saturation_fields: Iterable[str] = DEFAULT_SATURATION_FIELDS,
    choose_canonical: Optional[Callable[[Sequence[Mapping[str, Any]]], Mapping[str, Any]]] = None,
) -> DedupReport:
    """Collapse crises that share an identity key, keeping one canonical copy.

    Insertion order of the first occurrence of each key is preserved. By
    default the canonical record is that first occurrence; pass
    ``choose_canonical`` to pick differently (e.g. the most severe copy).
    """
    keys = tuple(identity_keys)
    if not keys:
        raise ValueError("identity_keys must not be empty")

    grouped: Dict[CrisisKey, List[Mapping[str, Any]]] = {}
    for crisis in crises:
        grouped.setdefault(crisis_key(crisis, keys), []).append(crisis)

    unique: List[Mapping[str, Any]] = []
    groups: List[DuplicateGroup] = []
    for key, members in grouped.items():
        canonical = choose_canonical(members) if choose_canonical else members[0]
        unique.append(canonical)
        if len(members) > 1:
            duplicates = tuple(m for m in members if m is not canonical)
            groups.append(
                DuplicateGroup(
                    key=key,
                    identity_keys=keys,
                    canonical=canonical,
                    duplicates=duplicates,
                    pinned_fields=_pinned_fields(members, saturation_fields),
                )
            )
    return DedupReport(unique=unique, groups=groups, input_count=len(crises))
