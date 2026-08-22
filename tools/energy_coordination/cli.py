"""Command line entry point: ``python -m energy_coordination scenario.json``."""
from __future__ import annotations

import argparse
import json
import sys
from typing import List, Optional

from .coordinator import coordinate
from .model import Scenario


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="energy_coordination",
        description="Coordinate cross-border energy transfers during a shortage.",
    )
    parser.add_argument("scenario", help="path to a scenario JSON file, or '-' for stdin")
    parser.add_argument("--json", action="store_true", help="emit the plan as JSON instead of text")
    args = parser.parse_args(argv)

    raw = sys.stdin.read() if args.scenario == "-" else open(args.scenario, encoding="utf-8").read()
    try:
        scenario = Scenario.from_dict(json.loads(raw))
    except (ValueError, KeyError, TypeError) as exc:
        parser.error(f"invalid scenario: {exc}")

    plan = coordinate(scenario)
    print(json.dumps(plan.to_dict(), indent=2) if args.json else plan.summary())
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
