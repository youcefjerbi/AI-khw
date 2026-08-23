import pytest

from resource_telemetry import (
    ResourceTelemetry,
    Transfer,
    TransferDirection,
    reconcile_tick,
)


def test_tick_report_breaks_down_consumption_decay_and_transfers():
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
        10,
        TransferDirection.IN,
        counterparty="denmark",
        reference="contract-41",
    )
    telemetry.record_transfer(
        "energy",
        29,
        TransferDirection.OUT,
        counterparty="france",
        reference="contract-42",
    )

    report = telemetry.end_tick({"energy": 631})
    energy = report.resources["energy"]

    assert energy.opening == 775
    assert energy.closing == 631
    assert energy.observed_change == -144
    assert energy.consumption == 100
    assert energy.decay == 25
    assert energy.transfers_in == 10
    assert energy.transfers_out == 29
    assert energy.net_transfer == -19
    assert energy.expected_closing == 631
    assert energy.unexplained_change == 0
    assert report.reconciled
    assert report.transfers[1].reference == "contract-42"
    assert "energy: 775 -> 631 TWh" in report.render_text()


def test_reconcile_tick_exposes_unlogged_stock_drain():
    report = reconcile_tick(
        agent_id="germany",
        tick=13,
        opening_stocks={"energy": 631},
        closing_stocks={"energy": 523},
        consumption={"energy": 80},
        decay={"energy": 20},
        transfers=[
            Transfer(
                resource="energy",
                amount=5,
                direction=TransferDirection.OUT,
                counterparty="poland",
                reference="contract-43",
            )
        ],
        units={"energy": "TWh"},
    )

    energy = report.resources["energy"]

    assert energy.expected_closing == 526
    assert energy.unexplained_change == -3
    assert not energy.reconciled
    assert not report.reconciled
    assert report.to_dict()["resources"]["energy"]["unexplained_change"] == -3
    assert "unexplained -3" in report.render_text()


def test_tracker_keeps_history_and_rejects_invalid_events():
    telemetry = ResourceTelemetry(agent_id="germany")
    telemetry.start_tick(tick=1, stocks={"energy": 10})

    with pytest.raises(ValueError, match="greater than zero"):
        telemetry.record_decay("energy", 0)

    first = telemetry.end_tick({"energy": 10})
    telemetry.start_tick(tick=2, stocks={"energy": 10})
    telemetry.record_decay("energy", 1)
    second = telemetry.end_tick({"energy": 9})

    assert telemetry.history == (first, second)
    assert telemetry.latest_report is second

    with pytest.raises(ValueError, match="already been recorded"):
        telemetry.start_tick(tick=2, stocks={"energy": 9})
