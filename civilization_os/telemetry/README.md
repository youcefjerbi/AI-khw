# Waste attribution telemetry

Per-transfer waste attribution: for every shipment (one tick's delivery under
a contract) this records the amount delivered alongside the receiver's
**stated deficit** at delivery time, and attributes the **overshoot** --
`max(0, delivered - stated_deficit)` -- to the **sending** agent.

## Why

`resource_waste` is the single most volatile term in global welfare (it has
swung between ~5 and ~22), but the objective function only reports it as a
world-level aggregate. Without per-shipment attribution a coordinator can only
advise blanket per-tick shipment caps; with it, the specific over-delivering
agents can be targeted directly.

## Usage

The module is self-contained (stdlib only) and can be dropped into any repo:

```python
from civilization_os.telemetry import WasteTelemetry

telemetry = WasteTelemetry()

# Call this every time a shipment lands. stated_deficit is the receiver's
# shortfall (e.g. baseline - stock) measured just before delivery.
telemetry.record_shipment(
    tick=3, sender="canada", receiver="usa", resource="energy",
    delivered=12.0, stated_deficit=8.0, shipment_id=42, unit="TWh",
)

telemetry.overshoot_by_sender()        # {"canada": 4.0}
telemetry.top_offenders(n=5)           # [("canada", 4.0)]
telemetry.tick_report(3)               # shipment-level report for one tick
telemetry.summary()                    # dashboard-ready aggregate
```

## Civilization OS wiring

- `ContractLedger.apply_tick_flows(world, tick, telemetry=...)` records every
  contract flow automatically, measuring the receiver's stated deficit
  (`baseline - stock`) immediately before the delivery lands. Flow events
  gain `stated_deficit` and `overshoot` fields.
- `Simulation` owns a `WasteTelemetry` instance (fresh on reset), so
  `contract_flow` events on the live event stream carry per-shipment
  overshoot, and the dashboard snapshot includes a `waste_attribution`
  summary.

## Semantics

- Attribution goes to the **sender**: the receiver's need was observable when
  the shipment was sized, so over-delivery is the sender's call.
- Overshoot is floored at zero: under-delivery is not negative waste (it shows
  up in the `human_impact` deficit term instead).
- Purely observational: recording never blocks or modifies a transfer.
