# energy_coordination — cross-border energy-shortage response coordination

A dependency-free Python module that answers the question a multi-country
energy shortage actually poses: **who should send how much energy, to whom,
over which corridor — and what is left unserved?**

It was built for a severity-0.75 `energy_shortage` crisis in the Asia region,
where no existing tooling could turn "these grids are short, those have
surplus" into an executable transfer schedule.

* Standard library only (no numpy, no solver), Python 3.9+.
* Deterministic and fast — safe to call inside a simulation tick or an API
  request.
* Self-contained: copy the `energy_coordination/` directory into any repo.

## What it does

Given regional supply/demand and the transmission corridors between regions,
`coordinate()` produces a schedule that

* routes surplus to deficit regions **including through transit regions**
  (Mongolia → China → Japan), respecting each corridor's shared capacity;
* accounts for **transmission losses** exactly (100 GWh sent over a 10 % loss
  corridor delivers 90 GWh);
* honours each region's **reserve margin** (surplus it keeps as self-insurance)
  and export price;
* **triages by criticality**: scarce capacity goes to the region where
  unserved load hurts most (`unserved_cost_per_gwh * criticality`);
* **refuses uneconomic transfers**: if importing costs more than the value of
  the load, the plan leaves that load shed and says so explicitly;
* reports the residual: unmet GWh per region, coverage, losses, cost, and
  per-corridor utilization (i.e. which interconnector to build next).

## Usage

```python
from energy_coordination import Interconnector, Region, Scenario, coordinate

plan = coordinate(Scenario(
    label="asia_energy_shortage",
    unserved_cost_per_gwh=1200,
    regions=[
        Region("jp", name="Japan", supply_gwh=820, demand_gwh=1150, criticality=1.6),
        Region("kr", name="Korea", supply_gwh=640, demand_gwh=760),
        Region("cn", name="China", supply_gwh=2100, demand_gwh=1750,
               reserve_margin=0.05, export_cost_per_gwh=60),
    ],
    interconnectors=[
        Interconnector("cn", "kr", capacity_gwh=180, loss_fraction=0.04, wheeling_cost_per_gwh=25),
        Interconnector("kr", "jp", capacity_gwh=150, loss_fraction=0.03, wheeling_cost_per_gwh=20),
    ],
))

print(plan.summary())
plan.to_dict()                 # JSON-serialisable, for an API or dashboard
plan.coverage                  # 0..1 fraction of the shortfall covered
plan.unmet_gwh                 # residual risk per region
plan.corridor_utilization      # which corridors are the binding constraint
plan.transfers_for("jp")       # the schedule one region has to execute
```

Command line, on a JSON scenario (see `examples/asia_region_shortage.json`):

```
python -m energy_coordination examples/asia_region_shortage.json
python -m energy_coordination examples/asia_region_shortage.json --json
cat scenario.json | python -m energy_coordination -
```

```
Coordination plan for 'asia_region_energy_shortage_sev_0.75'
  shortfall 610.0 GWh -> unmet 294.8 GWh (51.7% covered)
  delivered 315.2 GWh over 4 transfer(s), losses 29.8 GWh, cost 33,919
    cn -> jp: send 120.0 GWh, deliver 110.4 GWh (cost 12,600)
    mn -> cn -> kr -> jp: send 100.0 GWh, deliver 88.5 GWh (cost 9,199)
    ...
```

## Model

| Field | Meaning |
| --- | --- |
| `Region.supply_gwh` / `demand_gwh` | Available generation and load over the response window. |
| `Region.reserve_margin` | Fraction of own supply never exported (0.05 = keep 5 %). |
| `Region.criticality` | Priority weight for that region's unserved load (hospitals, heating). |
| `Region.export_cost_per_gwh` | Price charged for exported energy. |
| `Interconnector.capacity_gwh` | Shared corridor headroom (either direction). |
| `Interconnector.loss_fraction` | Fraction lost in transmission. |
| `Interconnector.wheeling_cost_per_gwh` | Transport cost per GWh entering the corridor. |
| `Scenario.unserved_cost_per_gwh` | Value of lost load — the yardstick every transfer is judged against. |

Units are arbitrary but must be consistent; GWh and "cost units per GWh" are
the intended reading.

## Algorithm

Losses make this a *generalized* (lossy) flow problem, so a textbook min-cost
flow — which conserves flow on every edge — cannot represent it. The optimizer
instead augments one route at a time:

1. Dijkstra from all surplus regions at once, with the distance label being the
   **cost of delivering one GWh** to a node:
   `cost(u) = (cost(v) + wheeling(v→u)) / (1 − loss(v→u))`. The label is
   non-decreasing along a path, so Dijkstra is valid, and multi-hop transit
   routes fall out for free.
2. Serve the deficit region with the highest net value
   `unserved_cost × criticality − cost(region)`; stop when no region has
   positive net value (the rest is cheaper to shed — an explicit triage
   decision, not a silent failure).
3. Push the route's bottleneck (surplus, corridor headroom net of losses,
   remaining deficit), then repeat on the residual network.

Each augmentation is optimal for the region it serves given the residual
network; the overall schedule is greedy rather than provably globally optimal —
the trade for being dependency-free, deterministic and sub-millisecond on
crisis-sized networks.

## Tests

```
cd tools && python -m pytest energy_coordination/tests -q
```

The tests cover loss-adjusted delivery, criticality-based triage, transit
wheeling, capacity/reserve limits, the "shedding is cheaper" case, input
validation and the CLI.
