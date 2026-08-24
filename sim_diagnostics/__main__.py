"""CLI: run liveness + settlement diagnostics over log files.

Usage::

    python -m sim_diagnostics --ticks ticks.jsonl [--events events.jsonl] \
        [--contracts contracts.json --current-tick 950] [--apply-repairs out.json]

``ticks.jsonl``: one JSON object per line with ``tick`` and either
``state_hash`` or a raw ``snapshot`` (hashed for you). ``events.jsonl``: one
event object per line (needs ``tick``; duplicate key defaults to
``kind``+``targets``). ``contracts.json``: JSON array of contract dicts.

Exits 1 if any anomaly was found, 0 otherwise.
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, List

from sim_diagnostics.liveness import TickRecord, analyze_liveness, hash_state
from sim_diagnostics.settlement import apply_repairs, audit_contracts


def _read_jsonl(path: str) -> List[Dict[str, Any]]:
    with open(path, "r", encoding="utf-8") as fh:
        return [json.loads(line) for line in fh if line.strip()]


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="sim_diagnostics", description=__doc__)
    parser.add_argument("--ticks", help="JSONL of tick records")
    parser.add_argument("--events", help="JSONL of events (for duplicate detection)")
    parser.add_argument("--contracts", help="JSON array of contract dicts")
    parser.add_argument("--current-tick", type=int, default=0)
    parser.add_argument("--min-stall-length", type=int, default=3)
    parser.add_argument("--max-tick-gap", type=int, default=1)
    parser.add_argument("--stale-proposed-after", type=int, default=20)
    parser.add_argument(
        "--apply-repairs", metavar="OUT",
        help="write repaired contracts JSON to this path",
    )
    args = parser.parse_args(argv)

    if not args.ticks and not args.contracts:
        parser.error("provide --ticks and/or --contracts")

    output: Dict[str, Any] = {}
    healthy = True

    if args.ticks:
        records = []
        for row in _read_jsonl(args.ticks):
            state_hash = row.get("state_hash") or hash_state(row.get("snapshot"))
            records.append(TickRecord(tick=row["tick"], state_hash=state_hash))
        events = _read_jsonl(args.events) if args.events else None
        liveness = analyze_liveness(
            records, events,
            min_stall_length=args.min_stall_length,
            max_tick_gap=args.max_tick_gap,
        )
        output["liveness"] = liveness.to_dict()
        healthy = healthy and liveness.healthy

    if args.contracts:
        with open(args.contracts, "r", encoding="utf-8") as fh:
            contracts = json.load(fh)
        settlement = audit_contracts(
            contracts,
            current_tick=args.current_tick,
            stale_proposed_after=args.stale_proposed_after,
        )
        output["settlement"] = settlement.to_dict()
        healthy = healthy and settlement.healthy
        if args.apply_repairs:
            repaired = apply_repairs(contracts, settlement.repairs)
            with open(args.apply_repairs, "w", encoding="utf-8") as fh:
                json.dump(repaired, fh, indent=2)
            output["repaired_written_to"] = args.apply_repairs

    json.dump(output, sys.stdout, indent=2)
    print()
    return 0 if healthy else 1


if __name__ == "__main__":
    raise SystemExit(main())
