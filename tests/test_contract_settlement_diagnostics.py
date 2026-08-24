from contract_settlement_diagnostics import (
    ContractRef,
    Outcome,
    PartySnapshot,
    SettlementObservation,
    diagnose_settlement,
    observation_from_dict,
)


def make_observation(
    *,
    provider_after_stock=95,
    receiver_after_stock=25,
    provider_after_need=0,
    receiver_after_need=25,
    events=({"type": "contract_flow", "contract_id": "energy-2167"},),
):
    return SettlementObservation(
        contract=ContractRef(
            contract_id="energy-2167",
            provider="grid",
            receiver="city",
            resource="energy",
            quantity=5,
        ),
        provider_before=PartySnapshot(stock=100, need=0),
        provider_after=PartySnapshot(stock=provider_after_stock, need=provider_after_need),
        receiver_before=PartySnapshot(stock=20, need=30),
        receiver_after=PartySnapshot(stock=receiver_after_stock, need=receiver_after_need),
        events=events,
    )


def test_reports_complete_two_sided_settlement():
    trace = diagnose_settlement(make_observation())

    assert trace.outcome == Outcome.PASSED
    assert trace.ok
    assert trace.provider.stock_delta == -5
    assert trace.receiver.stock_delta == 5
    assert trace.receiver.need_delta == -5
    assert trace.matching_event_types == ("contract_flow",)
    assert trace.issues == ()


def test_detects_silent_drop_when_accepted_contract_has_no_effects():
    trace = diagnose_settlement(
        make_observation(
            provider_after_stock=100,
            receiver_after_stock=20,
            provider_after_need=0,
            receiver_after_need=30,
            events=(),
        )
    )

    assert trace.outcome == Outcome.SILENT_DROP
    assert not trace.ok
    assert [issue.code for issue in trace.issues] == ["silent_drop"]


def test_reports_one_sided_stock_update_and_wrong_need_direction():
    trace = diagnose_settlement(
        make_observation(
            receiver_after_stock=20,
            receiver_after_need=31,
        )
    )

    assert trace.outcome == Outcome.FAILED
    assert {issue.code for issue in trace.issues} == {
        "receiver_stock_mismatch",
        "receiver_need_moved_wrong_direction",
    }


def test_parses_civilization_os_event_shape():
    observation = observation_from_dict(
        {
            "contract": {
                "id": 7,
                "provider": "grid",
                "receiver": "city",
                "resource": "energy",
                "quantity": 5,
                "accepted": True,
            },
            "before": {
                "provider": {"stock": 100, "need": 0},
                "receiver": {"stock": 20, "need": 30},
            },
            "after": {
                "provider": {"stock": 95, "need": 0},
                "receiver": {"stock": 25, "need": 25},
            },
            "events": [
                {
                    "type": "contract_flow",
                    "event": "flow",
                    "contract_id": 7,
                }
            ],
        }
    )

    trace = diagnose_settlement(observation)

    assert trace.outcome == Outcome.PASSED
    assert trace.matching_event_types == ("contract_flow", "flow")
