import pytest

from contract_sizing import (
    ContractSizer,
    Coordinator,
    Proposal,
    Provider,
    SizingPolicy,
    Verdict,
)


def _sizer(policy: SizingPolicy | None = None) -> ContractSizer:
    sizer = ContractSizer(policy)
    sizer.register_coordinator(Coordinator("coord", capacity=12.0))
    sizer.register_provider(Provider("gov-a", balance=100.0))
    sizer.register_provider(Provider("gov-b", balance=4.0))
    return sizer


def test_batch_never_oversubscribes_headroom():
    sizer = _sizer()
    report = sizer.settle_batch(
        [
            Proposal("1", "gov-a", "coord", amount=6.0, priority=0.5),
            Proposal("2", "gov-b", "coord", amount=8.0, priority=2.0),
            Proposal("3", "gov-a", "coord", amount=10.0, priority=1.0),
        ]
    )

    assert report.settled_total <= 12.0 + 1e-9
    assert sizer.coordinators["coord"].headroom == pytest.approx(0.0)
    assert report.requested_total == pytest.approx(24.0)
    assert report.waste_avoided == pytest.approx(12.0)


def test_batch_serves_high_priority_first():
    sizer = _sizer()
    report = sizer.settle_batch(
        [
            Proposal("low", "gov-a", "coord", amount=12.0, priority=0.1),
            Proposal("high", "gov-a", "coord", amount=12.0, priority=9.0),
        ]
    )
    by_id = {d.contract_id: d for d in report.decisions}

    assert by_id["high"].approved_amount == pytest.approx(12.0)
    assert by_id["low"].verdict is Verdict.REJECT


def test_equal_priority_keeps_input_order():
    sizer = _sizer()
    report = sizer.settle_batch(
        [
            Proposal("first", "gov-a", "coord", amount=9.0),
            Proposal("second", "gov-a", "coord", amount=9.0),
        ]
    )

    assert [d.contract_id for d in report.decisions] == ["first", "second"]
    assert report.decisions[0].approved_amount == pytest.approx(9.0)
    assert report.decisions[1].approved_amount == pytest.approx(3.0)


def test_report_summary_counts_every_verdict():
    sizer = _sizer(SizingPolicy(min_viable_fraction=0.5))
    report = sizer.settle_batch(
        [
            Proposal("ok", "gov-a", "coord", amount=5.0, priority=3.0),
            Proposal("clamped", "gov-a", "coord", amount=9.0, priority=2.0),
            Proposal("rejected", "gov-a", "coord", amount=9.0, priority=1.0),
        ]
    )

    assert len(report.by_verdict(Verdict.ACCEPT)) == 1
    assert len(report.by_verdict(Verdict.CLAMP)) == 1
    assert len(report.by_verdict(Verdict.REJECT)) == 1
    assert "3 proposals" in report.summary()
