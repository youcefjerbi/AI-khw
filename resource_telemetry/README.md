# Agent-side resource telemetry

A dependency-free Python module for explaining every change to an agent's own
resource stocks. Each tick is split into consumption, decay, incoming
transfers, outgoing transfers, and any remaining unexplained change.

Negative unexplained change means stock disappeared without a recorded cause.
Positive unexplained change means an unrecorded gain occurred.

## Usage

```python
from resource_telemetry import ResourceTelemetry, TransferDirection

telemetry = ResourceTelemetry(agent_id="germany")

telemetry.start_tick(
    tick=12,
    stocks={"energy": 775},
    units={"energy": "TWh"},
)

telemetry.record_consumption("energy", 100)
telemetry.record_decay("energy", 25)
telemetry.record_transfer(
    "energy",
    19,
    TransferDirection.OUT,
    counterparty="france",
    reference="contract-42",
)

report = telemetry.end_tick({"energy": 631})

print(report.render_text())
payload = report.to_dict()
```

The report above reconciles exactly:

```text
Resource telemetry for germany, tick 12 (reconciled):
- energy: 775 -> 631 TWh; consumption -100, decay -25, transfers +0/-19, unexplained +0
```

For systems that already aggregate each category, use the one-shot helper:

```python
from resource_telemetry import Transfer, TransferDirection, reconcile_tick

report = reconcile_tick(
    agent_id="germany",
    tick=13,
    opening_stocks={"energy": 631},
    closing_stocks={"energy": 523},
    consumption={"energy": 80},
    decay={"energy": 20},
    transfers=[
        Transfer("energy", 5, TransferDirection.OUT, "poland", "contract-43"),
    ],
    units={"energy": "TWh"},
)
```

This yields an unexplained change of `-3 TWh`, identifying an unlogged drain
instead of silently attributing it to an offer or transfer.

## Integration pattern

1. Call `start_tick()` with a snapshot of only the current agent's stocks.
2. Record consumption, decay, and transfers where those mutations execute.
3. Call `end_tick()` with the post-tick stocks.
4. Put `report.to_dict()` in an API response or agent context, or use
   `report.render_text()` directly in a reasoning prompt.

The tracker keeps completed reports in `telemetry.history`. Missing resources
in either stock snapshot are treated as zero, which supports depleted stocks
and resources first acquired during a tick.
