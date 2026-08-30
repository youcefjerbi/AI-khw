# need_aggregation_audit

Stops a coordinator's aggregate demand from re-inflating when agents re-broadcast
the same standing ask, and audits an existing aggregate series for the echo
signature (46.39 → 92.78 → 46.39 with no underlying change).

Pure stdlib, no dependencies; drop the `need_aggregation_audit/` directory into
any repo.

## The bug it fixes

Agents re-announce an unmet need every tick. A coordinator that sums every ask it
hears counts one 46.39-unit water ask twice on the next tick and three times on
the tick after, so its "demand" tracks its inbox volume rather than reality.
`NeedAggregator` keeps **one standing ask per (agent, resource)**: a restatement
replaces the standing quantity, a materially different quantity is a revision,
and an ask nobody repeats for `ttl_ticks` expires.

## Use as a live aggregator

```python
from need_aggregation_audit import Ask, NeedAggregator

agg = NeedAggregator(ttl_ticks=3, tolerance=0.02)

for tick in ticks:
    snapshot = agg.ingest_tick(tick, [
        Ask(agent_id=m.sender, resource=m.payload["resource"],
            quantity=m.payload["quantity"], tick=tick,
            ask_id=m.payload.get("ask_id"), urgency=m.payload.get("urgency", 0.5))
        for m in need_announcements_this_tick
    ])

    snapshot.totals        # {"water": 46.39} -- fundable demand
    snapshot.per_agent     # {"water": {"city-lagos": 46.39}}
    snapshot.naive_totals  # {"water": 92.78} -- what summing everything gives
    snapshot.echo_ratio("water")  # 2.0 -> the aggregate was double-counting
```

`ask_id` is the reliable dedup key when the producer can supply one; without it,
quantities within `tolerance` (relative) of the standing ask count as
restatements.

In Civilization OS terms, the asks are the `NEED_ANNOUNCEMENT` messages a
coordinator drains from its inbox (`resource`, `quantity`, `urgency` payload
fields), so the loop above replaces any `total += payload["quantity"]` pattern.

## Use as an audit over a log

```python
from need_aggregation_audit import asks_from_records, audit_asks

report = audit_asks(asks_from_records(json_records), ttl_ticks=3)
report.fundable["water"]     # [46.39, 46.39, 46.39]
report.naive["water"]        # [46.39, 92.78, 139.17]
report.inflation("water")    # 3.0 (peak naive/fundable)
report.clean                 # False -> echo artefacts found
print(report.render())
```

CLI over a JSON list of `{"agent_id", "resource", "quantity", "tick"}` records
(exit code 1 when echo artefacts are found, so it works as a CI check):

```bash
python -m need_aggregation_audit asks.json            # human-readable
python -m need_aggregation_audit asks.json --json     # machine-readable
cat asks.json | python -m need_aggregation_audit -
```

## Auditing a series you already have

```python
from need_aggregation_audit import detect_echo

detect_echo([46.39, 92.78, 46.39])
# [EchoFinding(kind='multiple', ...), EchoFinding(kind='oscillation', ...)]
```

`multiple` flags a jump by an exact integer factor (≥ 2x); `oscillation` flags a
value that jumps by such a factor and collapses straight back. Organic movement
(46.39 → 51.02 → 58.71) is not flagged.

## Tests

```bash
pytest need_aggregation_audit
```
