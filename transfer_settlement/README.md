# Transfer settlement repair

A dependency-free Python module for repairing misrouted resource transfers and
settling offers without silent drops. Every unique offer produces an
`offer_accepted` or `offer_rejected` event, retained in an in-memory outbox.
Offer and transfer IDs are idempotency keys, so retries do not move balances
twice.

```python
from decimal import Decimal

from transfer_settlement import Offer, SettlementRouter, TransferRepair

router = SettlementRouter(
    {
        "misdirected-pool": {"energy": 704},
        "inst-eu": {"energy": 0},
        "capital-fund": {"capital": Decimal("29.16")},
    }
)

repair = router.repair_transfer(
    TransferRepair(
        transfer_id="energy-repair-704",
        actual_recipient="misdirected-pool",
        intended_recipient="inst-eu",
        resource="energy",
        amount=704,
    )
)
assert repair.to_dict()["event"] == "transfer_repaired"
assert router.balance("inst-eu", "energy") == Decimal("704")

events = router.settle_offers(
    [
        Offer("capital-grant-1", "capital-fund", "inst-eu", "capital", "29.16"),
        Offer("bad-offer", "capital-fund", "inst-eu", "capital", "100"),
    ]
)
assert [event.outcome.value for event in events] == ["accepted", "rejected"]
```

Use `router.events` as the auditable outbox and publish each event's
`to_dict()` value to the application's message bus, database, or event stream.
