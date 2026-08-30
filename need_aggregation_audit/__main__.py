"""CLI: audit a JSON log of need announcements.

    python -m need_aggregation_audit asks.json [--ttl 3] [--tolerance 0.02] [--json]

The input is a JSON list (or an object with an "asks" key) of records shaped like
{"agent_id": "city-lagos", "resource": "water", "quantity": 46.39, "tick": 7}.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import List, Sequence

from need_aggregation_audit.report import asks_from_records, audit_asks


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="need_aggregation_audit")
    parser.add_argument("path", help="JSON file of ask records, or - for stdin")
    parser.add_argument("--ttl", type=int, default=3, help="ticks a standing ask survives")
    parser.add_argument(
        "--tolerance", type=float, default=0.02, help="relative restatement tolerance"
    )
    parser.add_argument("--json", action="store_true", help="emit the report as JSON")
    args = parser.parse_args(argv)

    raw = sys.stdin.read() if args.path == "-" else open(args.path, encoding="utf-8").read()
    payload = json.loads(raw)
    records: List[dict] = payload["asks"] if isinstance(payload, dict) else payload

    report = audit_asks(
        asks_from_records(records), ttl_ticks=args.ttl, tolerance=args.tolerance
    )
    print(json.dumps(report.to_dict(), indent=2) if args.json else report.render())
    return 0 if report.clean else 1


if __name__ == "__main__":
    raise SystemExit(main())
