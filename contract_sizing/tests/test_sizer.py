import pytest

from contract_sizing import (
    ContractSizer,
    Coordinator,
    Proposal,
    Provider,
    SizingPolicy,
    UnknownActorError,
    Verdict,
)


def _sizer(policy: SizingPolicy | None = None, **provider_kwargs) -> ContractSizer:
    sizer = ContractSizer(policy)
    sizer.register_coordinator(Coordinator("coord", capacity=40.0, committed=36.4))
    sizer.register_provider(Provider("gov", **({"balance": 500.0} | provider_kwargs)))
    return sizer


def test_contract_2989_rejected_when_provider_declares_deficit():
    sizer = _sizer(SizingPolicy(min_viable_fraction=0.2), balance=120.0, declared_deficit=975.0)
    decision = sizer.settle(Proposal("2989", "gov", "coord", amount=29.16))

    assert decision.verdict is Verdict.REJECT
    assert decision.approved_amount == 0.0
    assert sizer.coordinators["coord"].committed == pytest.approx(36.4)
    assert sizer.providers["gov"].balance == pytest.approx(120.0)


def test_clamped_to_coordinator_headroom():
    sizer = _sizer()
    decision = sizer.settle(Proposal("2990", "gov", "coord", amount=29.16))

    assert decision.verdict is Verdict.CLAMP
    assert decision.approved_amount == pytest.approx(3.6)
    assert decision.projected_waste == 0.0
    assert sizer.coordinators["coord"].headroom == pytest.approx(0.0)
    assert sizer.providers["gov"].balance == pytest.approx(496.4)


def test_proposal_within_headroom_is_accepted_untouched():
    sizer = _sizer()
    decision = sizer.settle(Proposal("2991", "gov", "coord", amount=3.0))

    assert decision.verdict is Verdict.ACCEPT
    assert decision.approved_amount == pytest.approx(3.0)
    assert decision.reasons == []


def test_small_overflow_within_waste_tolerance_is_accepted():
    sizer = _sizer(SizingPolicy(waste_tolerance=0.1))
    decision = sizer.settle(Proposal("2992", "gov", "coord", amount=3.9))

    assert decision.verdict is Verdict.ACCEPT
    assert decision.projected_waste == pytest.approx(0.3)
    # Only the absorbable part is committed; the rest is reported as waste.
    assert sizer.coordinators["coord"].committed == pytest.approx(40.0)


def test_funding_shortfall_is_never_forgiven_by_waste_tolerance():
    sizer = _sizer(SizingPolicy(waste_tolerance=0.5), balance=2.0)
    decision = sizer.settle(Proposal("2993", "gov", "coord", amount=3.9))

    assert decision.verdict is Verdict.CLAMP
    assert decision.approved_amount == pytest.approx(2.0)


def test_clamp_below_viability_floor_is_rejected():
    sizer = _sizer(SizingPolicy(min_viable_fraction=0.5))
    decision = sizer.settle(Proposal("2994", "gov", "coord", amount=29.16))

    assert decision.verdict is Verdict.REJECT
    assert "viability floor" in " ".join(decision.reasons)


def test_clamping_can_be_disabled():
    sizer = _sizer(SizingPolicy(allow_clamp=False))
    decision = sizer.evaluate(Proposal("2995", "gov", "coord", amount=29.16))

    assert decision.verdict is Verdict.REJECT
    assert "clamping disabled by policy" in decision.reasons


def test_evaluate_does_not_mutate_state():
    sizer = _sizer()
    sizer.evaluate(Proposal("2996", "gov", "coord", amount=3.0))

    assert sizer.coordinators["coord"].committed == pytest.approx(36.4)
    assert sizer.providers["gov"].balance == pytest.approx(500.0)


def test_reserve_fraction_shrinks_headroom():
    sizer = ContractSizer()
    sizer.register_coordinator(
        Coordinator("coord", capacity=100.0, committed=80.0, reserve_fraction=0.1)
    )
    sizer.register_provider(Provider("gov", balance=100.0))
    decision = sizer.evaluate(Proposal("2997", "gov", "coord", amount=15.0))

    assert decision.coordinator_headroom == pytest.approx(10.0)
    assert decision.approved_amount == pytest.approx(10.0)


def test_unknown_actor_raises():
    sizer = _sizer()
    with pytest.raises(UnknownActorError):
        sizer.evaluate(Proposal("2998", "gov", "missing", amount=1.0))


@pytest.mark.parametrize(
    "kwargs",
    [
        {"capacity": -1.0},
        {"capacity": 1.0, "reserve_fraction": 1.0},
    ],
)
def test_invalid_coordinator(kwargs):
    with pytest.raises(ValueError):
        Coordinator("coord", **kwargs)


def test_invalid_proposal_amount():
    with pytest.raises(ValueError):
        Proposal("x", "gov", "coord", amount=-1.0)
