"""Command-line interface for need-matched contract routing."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

from .model import ContractProposal, NeedDeclaration
from .router import NeedRouter


def _scenario(raw: Dict[str, Any]) -> tuple[int, List[NeedDeclaration], List[ContractProposal]]:
    tick = int(raw.get("tick", 0))
    needs = [NeedDeclaration(**item) for item in raw.get("needs", [])]
    proposals = [ContractProposal(**item) for item in raw.get("proposals", [])]
    return tick, needs, proposals


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="need_routing",
        description="Route resource proposals to agents with announced deficits.",
    )
    parser.add_argument("scenario", help="path to a scenario JSON file, or '-' for stdin")
    parser.add_argument("--need-ttl", type=int, default=5, help="freshness window in ticks")
    parser.add_argument("--min-deficit", type=float, default=0.0)
    parser.add_argument("--urgency-horizon", type=float, default=10.0)
    args = parser.parse_args(argv)

    if args.scenario == "-":
        raw = sys.stdin.read()
    else:
        raw = Path(args.scenario).read_text(encoding="utf-8")
    try:
        tick, needs, proposals = _scenario(json.loads(raw))
        router = NeedRouter(
            need_ttl_ticks=args.need_ttl,
            min_deficit=args.min_deficit,
            urgency_horizon=args.urgency_horizon,
        )
        router.announce_many(needs)
        decisions = router.route_batch(proposals, tick=tick)
    except (ValueError, KeyError, TypeError, json.JSONDecodeError) as exc:
        parser.error(f"invalid scenario: {exc}")

    print(f"Need-matched routing at tick {tick}")
    print("Urgency ranking by resource:")
    resources = []
    for need in needs:
        if need.resource not in resources:
            resources.append(need.resource)
    for resource in resources:
        ranking = router.ranking(resource, tick=tick)
        rendered = ", ".join(f"{agent} ({urgency:.2f})" for agent, urgency in ranking)
        print(f"  {resource}: {rendered or 'none'}")
    print()
    print("Proposal verdicts:")
    print(
        "  provider -> receiver  resource  quantity  decision  repeat  suggestion  reason"
    )
    for verdict in decisions:
        proposal = verdict.proposal
        suggestion = (
            f"{verdict.suggested_receiver} / {verdict.suggested_quantity:g}"
            if verdict.suggested_receiver
            else "-"
        )
        print(
            f"  {proposal.provider} -> {proposal.receiver}  {proposal.resource}  "
            f"{proposal.quantity:g}  {verdict.decision.value.upper():8}  "
            f"{verdict.repeat_count:>6}  {suggestion}  {verdict.reason}"
        )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
