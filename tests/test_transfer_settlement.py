from decimal import Decimal

from transfer_settlement import (
    Offer,
    OfferOutcome,
    RepairOutcome,
    SettlementRouter,
    TransferRepair,
)


def test_repairs_704_misdirected_energy_units_to_inst_eu_once():
    router = SettlementRouter(
        {
            "misdirected-pool": {"energy": 704},
            "inst-eu": {"energy": 12},
        }
    )
    repair = TransferRepair(
        transfer_id="repair-energy-704",
        actual_recipient="misdirected-pool",
        intended_recipient="inst-eu",
        resource="energy",
        amount=704,
    )

    first = router.repair_transfer(repair)
    replay = router.repair_transfer(repair)

    assert first.outcome == RepairOutcome.REPAIRED
    assert replay == first
    assert router.balance("misdirected-pool", "energy") == 0
    assert router.balance("inst-eu", "energy") == 716
    assert router.events == (first,)


def test_emits_accept_or_reject_event_for_every_offer():
    router = SettlementRouter(
        {
            "capital-fund": {"capital": "29.16"},
            "grid": {"energy": 20},
            "inst-eu": {"capital": 0, "energy": 0},
        }
    )
    offers = [
        Offer(
            offer_id="capital-grant",
            sender="capital-fund",
            recipient="inst-eu",
            resource="capital",
            amount="29.16",
        ),
        Offer(
            offer_id="oversubscribed-energy",
            sender="grid",
            recipient="inst-eu",
            resource="energy",
            amount=30,
        ),
        Offer(
            offer_id="invalid-energy",
            sender="grid",
            recipient="inst-eu",
            resource="energy",
            amount=-1,
        ),
    ]

    events = router.settle_offers(offers)

    assert len(events) == len(offers)
    assert [event.outcome for event in events] == [
        OfferOutcome.ACCEPTED,
        OfferOutcome.REJECTED,
        OfferOutcome.REJECTED,
    ]
    assert events[0].to_dict()["event"] == "offer_accepted"
    assert events[1].reason == "insufficient_balance"
    assert events[2].reason == "amount_must_be_positive"
    assert router.balance("inst-eu", "capital") == Decimal("29.16")
    assert router.balance("capital-fund", "capital") == 0
    assert len(router.events) == len(offers)


def test_offer_replay_is_idempotent_and_conflicting_id_is_rejected():
    router = SettlementRouter(
        {
            "grid": {"energy": 100},
            "inst-eu": {"energy": 0},
            "other": {"energy": 0},
        }
    )
    offer = Offer("energy-1", "grid", "inst-eu", "energy", 40)

    accepted = router.settle_offer(offer)
    replay = router.settle_offer(offer)
    conflict = router.settle_offer(
        Offer("energy-1", "grid", "other", "energy", 40)
    )

    assert replay == accepted
    assert conflict.outcome == OfferOutcome.REJECTED
    assert conflict.reason == "offer_id_conflict"
    assert router.balance("grid", "energy") == 60
    assert router.balance("inst-eu", "energy") == 40
    assert router.balance("other", "energy") == 0
