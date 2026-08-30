"""Turn nested tick snapshots into flat ``dotted.path -> scalar`` mappings."""
from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping

Scalar = Any


def flatten(obj: Any, prefix: str = "", sep: str = ".") -> Dict[str, Scalar]:
    """Flatten nested mappings/sequences into a single-level dict.

    Lists are indexed positionally (``crises.0.kind``); scalars are kept as-is.
    """
    flat: Dict[str, Scalar] = {}
    if isinstance(obj, Mapping):
        for key, value in obj.items():
            path = f"{prefix}{sep}{key}" if prefix else str(key)
            flat.update(flatten(value, path, sep))
    elif isinstance(obj, (list, tuple)):
        for index, value in enumerate(obj):
            path = f"{prefix}{sep}{index}" if prefix else str(index)
            flat.update(flatten(value, path, sep))
    else:
        flat[prefix] = obj
    return flat


def drop_paths(flat: Mapping[str, Scalar], ignore: Iterable[str]) -> Dict[str, Scalar]:
    """Remove entries whose path equals or is nested under an ignored path."""
    ignored = tuple(ignore)
    if not ignored:
        return dict(flat)
    return {
        path: value
        for path, value in flat.items()
        if not any(path == item or path.startswith(f"{item}.") for item in ignored)
    }
