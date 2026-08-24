"""Command line front end: `python -m bulk_allocator`.

Reads a JSON clearing request from a file or stdin and prints the resulting
allocation report as JSON, so the allocator can be used from a shell, a
simulation tick, or another language without importing Python.

Request shape:
    {
      "supply": 4000,
      "policy": {"max_share": 0.5, "granularity": 1, "reserve": 100},
      "claims": [
        {"claimant": "eu_bloc", "requested": 1500, "weight": 1.0, "floor": 400}
      ]
    }
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Dict, List

from bulk_allocator.allocator import allocate
from bulk_allocator.models import Claim, FairnessPolicy, InfeasibleAllocation

DEMO_REQUEST: Dict = {
    "supply": 3906,
    "policy": {"max_share": 0.45, "granularity": 1, "reserve": 0},
    "claims": [
        {"claimant": "pacifica", "requested": 1600, "weight": 1.0, "floor": 300},
        {"claimant": "eurasia", "requested": 1200, "weight": 1.0, "floor": 300},
        {"claimant": "sahel_union", "requested": 900, "weight": 1.5, "floor": 300},
        {"claimant": "atlantic_ngo", "requested": 600, "weight": 0.5, "floor": 150},
    ],
}


def build_request(payload: Dict) -> tuple[float, List[Claim], FairnessPolicy]:
    if "supply" not in payload:
        raise InfeasibleAllocation("request is missing 'supply'")
    claims = [Claim(**claim) for claim in payload.get("claims", [])]
    policy = FairnessPolicy(**payload.get("policy", {}))
    return float(payload["supply"]), claims, policy


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="bulk_allocator", description=__doc__)
    parser.add_argument(
        "request",
        nargs="?",
        help="path to a JSON request file ('-' or omitted reads stdin)",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="run the built-in four-agent energy crisis example",
    )
    parser.add_argument("--indent", type=int, default=2, help="JSON output indent")
    args = parser.parse_args(argv)

    if args.demo:
        payload = DEMO_REQUEST
    else:
        source = sys.stdin if args.request in (None, "-") else open(args.request)
        with source as handle:
            payload = json.load(handle)

    try:
        supply, claims, policy = build_request(payload)
        report = allocate(supply, claims, policy)
    except (InfeasibleAllocation, TypeError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1

    print(json.dumps(report.to_dict(), indent=args.indent))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
