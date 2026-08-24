from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Mapping

from .diagnostics import Outcome, diagnose_settlement, observation_from_dict


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Trace an accepted contract through stock, need, and event updates."
    )
    parser.add_argument("observation", help="JSON file path, or '-' to read stdin")
    args = parser.parse_args()

    try:
        payload = _load_payload(args.observation)
        trace = diagnose_settlement(observation_from_dict(payload))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        parser.error(str(error))

    print(json.dumps(trace.to_dict(), indent=2, sort_keys=True))
    if trace.outcome in {Outcome.PASSED, Outcome.NOT_APPLICABLE}:
        return 0
    if trace.outcome == Outcome.WARNING:
        return 1
    return 2


def _load_payload(path: str) -> Mapping[str, object]:
    raw = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
    payload = json.loads(raw)
    if not isinstance(payload, Mapping):
        raise ValueError("top-level JSON value must be an object")
    return payload


if __name__ == "__main__":
    raise SystemExit(main())
