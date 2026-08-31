"""CLI: ``python -m pipeline_diagnostics {aggregate,liveness} [file]``.

Both subcommands read JSON from a file or stdin and print a JSON report.
Exit code 0 means healthy, 1 means the diagnostic found a problem, 2 means bad
input.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, List

from pipeline_diagnostics.aggregation_audit import (
    AggregateReport,
    Contribution,
    audit_aggregation,
)
from pipeline_diagnostics.liveness import Verdict, diagnose_sequence


def _load(path: str) -> Any:
    text = sys.stdin.read() if path == "-" else open(path, "r", encoding="utf-8").read()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise SystemExit(f"error: could not parse JSON input: {exc}")


def _aggregate(payload: Any, args: argparse.Namespace) -> int:
    if not isinstance(payload, dict):
        raise SystemExit('error: expected an object with "aggregates" and "contributions" keys')
    reports: List[AggregateReport] = [
        AggregateReport(
            metric=str(item["metric"]),
            value=float(item["value"]),
            component_count=item.get("component_count"),
        )
        for item in payload.get("aggregates", [])
    ]
    contributions: List[Contribution] = [
        Contribution(
            metric=str(item["metric"]),
            key=str(item["key"]),
            value=float(item["value"]),
            source=str(item.get("source", "")),
        )
        for item in payload.get("contributions", [])
    ]
    result = audit_aggregation(
        reports,
        contributions,
        abs_tolerance=args.abs_tolerance,
        rel_tolerance=args.rel_tolerance,
    )
    print(json.dumps(result.to_dict(), indent=2))
    print(result.summary(), file=sys.stderr)
    return 0 if result.ok else 1


def _liveness(payload: Any, args: argparse.Namespace) -> int:
    states = payload.get("states") if isinstance(payload, dict) else payload
    if not isinstance(states, list):
        raise SystemExit('error: expected a JSON array of states or an object with a "states" array')
    report = diagnose_sequence(
        states,
        stall_threshold=args.stall_threshold,
        cycle_lookback=args.cycle_lookback,
    )
    print(json.dumps(report.to_dict(), indent=2))
    print(report.summary(), file=sys.stderr)
    return 0 if report.verdict == Verdict.PROGRESSING else 1


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="pipeline_diagnostics", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    agg = sub.add_parser("aggregate", help="audit reported aggregates against contributions")
    agg.add_argument("path", nargs="?", default="-", help="JSON file, or - for stdin")
    agg.add_argument("--abs-tolerance", type=float, default=1e-6)
    agg.add_argument("--rel-tolerance", type=float, default=1e-9)

    live = sub.add_parser("liveness", help="detect fixed points and cycles in a state sequence")
    live.add_argument("path", nargs="?", default="-", help="JSON file, or - for stdin")
    live.add_argument("--stall-threshold", type=int, default=2)
    live.add_argument("--cycle-lookback", type=int, default=64)

    args = parser.parse_args(argv)
    payload = _load(args.path)
    if args.command == "aggregate":
        return _aggregate(payload, args)
    return _liveness(payload, args)


if __name__ == "__main__":
    sys.exit(main())
