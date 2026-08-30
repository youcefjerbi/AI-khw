"""CLI: ``python -m sim_liveness run.json [--json] [--min-span 3]``.

Reads a run log -- either a JSON list of tick snapshots or an object with a
``ticks``/``tick_states`` list and an optional top-level ``crises`` list --
and prints a diagnostic. Exit code 1 means the run is unhealthy, which makes
it usable as a CI or post-run gate.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, List, Mapping, Sequence, Tuple

from .diagnostic import diagnose_run


def _extract(payload: Any) -> Tuple[Sequence[Mapping[str, Any]], Any]:
    if isinstance(payload, list):
        return (payload, None)
    if isinstance(payload, Mapping):
        for key in ("ticks", "tick_states", "history", "snapshots"):
            if isinstance(payload.get(key), list):
                return (payload[key], payload.get("crises"))
    raise ValueError(
        "expected a JSON list of tick snapshots or an object with a 'ticks' list"
    )


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sim_liveness", description=__doc__)
    parser.add_argument("path", help="run log JSON file, or '-' for stdin")
    parser.add_argument(
        "--min-span",
        type=int,
        default=3,
        help="consecutive identical ticks before a stall is reported (default: 3)",
    )
    parser.add_argument(
        "--ignore",
        action="append",
        default=[],
        metavar="PATH",
        help="extra dotted state path to ignore when comparing ticks (repeatable)",
    )
    parser.add_argument(
        "--identity-key",
        action="append",
        default=[],
        metavar="FIELD",
        help="crisis field forming its identity (repeatable; overrides defaults)",
    )
    parser.add_argument("--json", action="store_true", help="emit the report as JSON")
    args = parser.parse_args(argv)

    raw = sys.stdin.read() if args.path == "-" else open(args.path, encoding="utf-8").read()
    ticks, crises = _extract(json.loads(raw))

    from .dedup import DEFAULT_IDENTITY_KEYS
    from .liveness import DEFAULT_IGNORED_PATHS

    report = diagnose_run(
        ticks,
        crises,
        min_span_ticks=args.min_span,
        ignore_paths=tuple(DEFAULT_IGNORED_PATHS) + tuple(args.ignore),
        identity_keys=tuple(args.identity_key) or DEFAULT_IDENTITY_KEYS,
    )
    print(json.dumps(report.to_dict(), indent=2) if args.json else report.summary())
    return 0 if report.is_healthy else 1


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
