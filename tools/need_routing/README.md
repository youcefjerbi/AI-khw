# need_routing — need-matched contract routing

`need_routing` is a dependency-free, deterministic Python module that checks
resource contract proposals against announced deficits before a contract is
created.  It rejects unmatched proposals and automatically suggests the
highest-urgency receiver that can use the resource.

This closes a coordination failure observed in the simulation: agents
`us-washington` (85.94 energy) and `americas-canada` (158.43 energy) proposed
energy to the coordinator for 18 straight ticks while `inst-eu` announced a
1431 energy deficit.  The router rejects those coordinator-bound matches and
reroutes them to `inst-eu`, with repeat detection making the 18-tick pathology
visible in the decision output.

The package uses only the Python standard library and can be copied into
another repository.  Python 3.9+ is supported.

## Quickstart

```python
from need_routing import ContractProposal, NeedDeclaration, NeedRouter

router = NeedRouter()
router.announce(NeedDeclaration("inst-eu", "energy", 1431, criticality=2.0))

decision = router.route(
    ContractProposal("us-washington", "coordinator", "energy", 85.94)
)
print(decision.decision.value)       # reroute
print(decision.suggested_receiver)   # inst-eu
print(decision.suggested_quantity)   # 85.94
```

For several proposals in one tick, use `route_batch()`.  It allocates against
a batch-local remaining-deficit snapshot, so a covered receiver is skipped and
the next ranked receiver receives the spillover.  Call `fulfil()` or
`record_delivery()` after an actual delivery to reduce the stored deficit.

## CLI

```text
cd tools
python -m need_routing need_routing/examples/energy_glut.json
cat scenario.json | python -m need_routing -
```

The scenario JSON has `tick`, `needs`, and `proposals` fields matching the
dataclass fields.  The CLI prints a readable verdict table and urgency ranking
and always exits successfully after parsing a valid scenario.

## Urgency and ordering

For a need with deficit `D`, criticality `C`, and
`ticks_to_exhaustion = T`, urgency is:

```text
urgency = C * D * (1 + max(0, H - T) / H)
```

`H` is `urgency_horizon`, 10 by default.  When `T` is unknown (`None`), the
exhaustion multiplier is 1.0.  Fresh needs are ordered by descending urgency.
Ties are broken by oldest announcement tick first, then `agent_id`
alphabetically, making output stable and reproducible.

## Decision semantics

* **ACCEPT** — the proposed receiver has a fresh, non-trivial deficit for the
  resource.  The suggested quantity is clipped to its remaining deficit when
  necessary.
* **REROUTE** — the proposed receiver has no usable fresh deficit, but another
  fresh receiver does.  The provider itself is never suggested as the receiver.
* **REJECT** — no eligible receiver announced a fresh deficit for the resource.

Every decision includes its matched need, ranking, human-readable reason, and
the repeat count for the provider/receiver/resource tuple.  Repeated
non-accepted proposals include an escalation note after the configurable
repeat threshold (3 by default).

## Configuration

* `need_ttl_ticks=5`: announcements older than this many ticks are ignored.
* `min_deficit=0.0`: deficits at or below this threshold are not eligible.
* `urgency_horizon=10.0`: exhaustion horizon used by the urgency formula.
* `repeat_threshold=3`: number of non-accepted repeats before the reason calls
  out a looping proposal.

The latest announcement for each `(agent_id, resource)` pair wins.  Routing
itself does not settle needs; record completed deliveries explicitly.
