# Contract settlement diagnostics

A dependency-free Python module for tracing an accepted resource contract
through both parties' stock and need changes and the corresponding event log.
It distinguishes a normal settlement from mismatched/one-sided updates,
failure events, missing telemetry, and the key `silent_drop` signature:
accepted contract + no stock movement + no event.

## Library use

```python
from contract_settlement_diagnostics import (
    ContractRef,
    PartySnapshot,
    SettlementObservation,
    diagnose_settlement,
)

trace = diagnose_settlement(SettlementObservation(
    contract=ContractRef(
        contract_id="energy-2167",
        provider="grid",
        receiver="city",
        resource="energy",
        quantity=5,
    ),
    provider_before=PartySnapshot(stock=100, need=0),
    provider_after=PartySnapshot(stock=95, need=0),
    receiver_before=PartySnapshot(stock=20, need=30),
    receiver_after=PartySnapshot(stock=25, need=25),
    events=({"type": "contract_flow", "contract_id": "energy-2167"},),
))

assert trace.ok
print(trace.to_dict())
```

`quantity` is the amount expected in the observed settlement step. For a
multi-turn contract, pass the per-turn amount. `need` is optional because
simulations define it differently; when supplied, the report records its
before/after/delta and warns if it moves opposite to the stock transfer.

## Command line

The CLI accepts the same observation as JSON:

```json
{
  "contract": {
    "id": "energy-2167",
    "accepted": true,
    "provider": "grid",
    "receiver": "city",
    "resource": "energy",
    "quantity": 5
  },
  "before": {
    "provider": {"stock": 100, "need": 0},
    "receiver": {"stock": 20, "need": 30}
  },
  "after": {
    "provider": {"stock": 95, "need": 0},
    "receiver": {"stock": 25, "need": 25}
  },
  "events": [
    {"type": "contract_flow", "contract_id": "energy-2167"}
  ]
}
```

```bash
python -m contract_settlement_diagnostics observation.json
```

The command prints a JSON trace. Exit codes are `0` for passed/not applicable,
`1` for warnings, and `2` for failed or silent-drop settlements. Copy the
`contract_settlement_diagnostics/` directory into any Python repository to
reuse it.
