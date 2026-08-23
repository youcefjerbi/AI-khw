# water_capacity

Dependency-free (stdlib only) Python toolkit for **water sourcing and desalination
capacity planning**. It answers the two questions an institution holding no water
has to answer before it can respond to a water crisis:

1. **How much capacity do I have to build?** — `size_desalination` turns a target
   volume into whole desalination trains, with capex, opex, energy, build lead
   time and levelised cost of water (LCOW).
2. **Where does each cubic metre go?** — `plan_allocation` turns a fleet of
   sources (desalination, aquifers, reservoirs, recycling, tanker imports) plus a
   set of regional shortfalls into a concrete source → region delivery plan,
   trading cost efficiency against equity.

Drop the `water_capacity/` directory into any repository; there is nothing to
install.

## Quick start

```python
from water_capacity import WaterDemand, plan_allocation, size_desalination

demands = [
    WaterDemand("asia-india", need_m3_per_day=102_000, severity=2.0),
    WaterDemand("eu-italy", need_m3_per_day=48_700, severity=1.0),
]

sizing = size_desalination(sum(d.need_m3_per_day for d in demands))
print(sizing.modules, sizing.lcow_usd_per_m3, sizing.build_days)

plan = plan_allocation(
    [sizing.to_source("desal-new")],
    demands,
    fair_share_floor=0.4,      # protect every region before ranking by severity
    day=sizing.build_days,     # plants not yet online deliver nothing
)
print(plan.served_fraction, plan.equity_gap, plan.blended_cost_usd_per_m3)
print(plan.to_dict())          # JSON-safe, ready for an API or a dashboard
```

## CLI

```bash
python -m water_capacity                        # worked demo scenario, text report
python -m water_capacity --json                 # machine-readable output
python -m water_capacity --scenario my.json     # your own sources and demands
python -m water_capacity --module brackish-ro-skid-5k --coverage 0.5
```

Scenario files look like:

```json
{
  "sources": [{"id": "aquifer", "kind": "aquifer", "capacity_m3_per_day": 150000,
               "unit_cost_usd_per_m3": 0.12, "sustainable_yield_m3_per_day": 100000}],
  "demands": [{"region": "us-florida", "need_m3_per_day": 54000, "severity": 1.2}]
}
```

## How the allocator decides

Deterministic severity-weighted greedy fill, in two phases:

1. **Equity floor** — each region is guaranteed `fair_share_floor × need` (supply
   permitting) before anything else, so a low-severity region is never starved to
   zero while water exists.
2. **Severity ranking** — remaining supply goes, chunk by chunk, to the region
   with the highest `severity × unserved_fraction`, always drawn from the
   cheapest source that still has volume.

Ties break on region name then source id, so the same inputs always produce the
same plan — important when the plan feeds a negotiation or an audit log.

Physical realism the model does capture: plant uptime derating
(`availability`), aquifer/river `sustainable_yield_m3_per_day` caps, per-region
pipeline ceilings (`max_delivery_m3_per_day`), and build lead time
(`online_after_days`, evaluated against the `day` argument).

Not modelled (deliberately, to stay solver-free): network topology and pumping
losses, storage carry-over between days, discounted cash flow, brine disposal
constraints.

## Reported metrics

| Metric | Meaning |
| --- | --- |
| `served_fraction` | share of total need the plan delivers |
| `equity_gap` | best-covered minus worst-covered region (0 = even) |
| `blended_cost_usd_per_m3` | volume-weighted cost of the whole plan |
| `total_energy_kwh_per_day` | energy footprint, for grid/emissions checks |
| `SizingResult.overshoot_m3_per_day` | capacity bought beyond the target (discrete trains) |

## Tests

```bash
python -m pytest water_capacity/tests -q
```
