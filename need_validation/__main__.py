"""Validate need announcements from JSON/JSONL on stdin or a file.

    python -m need_validation needs.jsonl
    cat needs.jsonl | python -m need_validation
"""
from __future__ import annotations

import argparse
import json
import sys
from typing import Any, Dict, Iterator, List

from .models import NeedAnnouncement
from .validator import NeedValidator, ValidatorConfig


def _iter_payloads(text: str) -> Iterator[Dict[str, Any]]:
    stripped = text.strip()
    if not stripped:
        return
    if stripped[0] == "[":
        for item in json.loads(stripped):
            yield item
        return
    for line in stripped.splitlines():
        line = line.strip()
        if line:
            yield json.loads(line)


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="need_validation", description=__doc__)
    parser.add_argument("path", nargs="?", help="JSON array or JSONL file; default stdin")
    parser.add_argument("--horizon-ticks", type=float, default=ValidatorConfig().horizon_ticks)
    parser.add_argument("--buffer-ratio", type=float, default=ValidatorConfig().buffer_ratio)
    args = parser.parse_args(argv)

    text = open(args.path, encoding="utf-8").read() if args.path else sys.stdin.read()
    announcements = [NeedAnnouncement.from_dict(p) for p in _iter_payloads(text)]
    announcements.sort(key=lambda a: a.tick)

    validator = NeedValidator(
        ValidatorConfig(horizon_ticks=args.horizon_ticks, buffer_ratio=args.buffer_ratio)
    )
    report = validator.validate_many(announcements)
    json.dump(report.to_dict(), sys.stdout, indent=2)
    sys.stdout.write("\n")
    return 1 if report.rejected else 0


if __name__ == "__main__":
    raise SystemExit(main())
