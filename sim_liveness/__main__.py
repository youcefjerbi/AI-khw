"""CLI: diagnose a recorded tick trace.

    python -m sim_liveness trace.jsonl --counter contracts_settled
    cat trace.jsonl | python -m sim_liveness - --json

Each input line is a JSON object with a ``tick`` key; see ``Sample.from_record``.
Exit code is 0 when the run is live, 1 when it is not advancing, 2 on bad input.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import IO, Iterator, List, Mapping

from sim_liveness.monitor import DEFAULT_TOLERANCE, DEFAULT_WINDOW, diagnose_records


def _read_records(stream: IO[str]) -> Iterator[Mapping[str, object]]:
    for lineno, line in enumerate(stream, start=1):
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError as exc:
            raise SystemExit(f"line {lineno}: invalid JSON ({exc})") from exc
        if not isinstance(record, Mapping):
            raise SystemExit(f"line {lineno}: expected a JSON object")
        yield record


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sim_liveness", description=__doc__)
    parser.add_argument("trace", help="path to a JSONL trace, or - for stdin")
    parser.add_argument(
        "--counter",
        action="append",
        default=[],
        dest="counters",
        help="activity counter that must grow (repeatable)",
    )
    parser.add_argument("--window", type=int, default=DEFAULT_WINDOW)
    parser.add_argument("--tolerance", type=float, default=DEFAULT_TOLERANCE)
    parser.add_argument("--json", action="store_true", help="emit JSON instead of text")
    args = parser.parse_args(argv)

    if args.trace == "-":
        records = list(_read_records(sys.stdin))
    else:
        try:
            with open(args.trace, "r", encoding="utf-8") as handle:
                records = list(_read_records(handle))
        except OSError as exc:
            raise SystemExit(f"cannot read {args.trace}: {exc}") from exc

    if not records:
        raise SystemExit("trace contained no samples")

    try:
        diagnosis = diagnose_records(
            records,
            window=args.window,
            tolerance=args.tolerance,
            activity_counters=args.counters,
        )
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc

    print(json.dumps(diagnosis.to_dict(), indent=2) if args.json else diagnosis.report())
    return 0 if diagnosis.is_live else 1


if __name__ == "__main__":  # pragma: no cover
    try:
        sys.exit(main())
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            sys.exit(2)
        raise
