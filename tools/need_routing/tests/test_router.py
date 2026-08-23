import json
from pathlib import Path

from need_routing import ContractProposal, Decision, NeedDeclaration, NeedRouter
from need_routing.cli import main


EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "energy_glut.json"


def test_accepts_when_receiver_has_a_deficit():
    router = NeedRouter()
    router.announce(NeedDeclaration("receiver", "energy", 20))

    decision = router.route(ContractProposal("provider", "receiver", "energy", 10))

    assert decision.decision is Decision.ACCEPT
    assert decision.suggested_receiver == "receiver"
    assert decision.suggested_quantity == 10


def test_clips_quantity_to_remaining_deficit():
    router = NeedRouter()
    router.announce(NeedDeclaration("receiver", "energy", 5))

    decision = router.route(ContractProposal("provider", "receiver", "energy", 10))

    assert decision.suggested_quantity == 5
    assert "clipped" in decision.reason


def test_motivating_case_reroutes_to_inst_eu():
    router = NeedRouter()
    router.announce(NeedDeclaration("inst-eu", "energy", 1431, criticality=2))
    router.announce(NeedDeclaration("coordinator", "energy", 0))

    washington = ContractProposal("us-washington", "coordinator", "energy", 85.94)
    canada = ContractProposal("americas-canada", "coordinator", "energy", 158.43)
    decisions = [router.route(washington), router.route(canada)]

    assert [decision.decision for decision in decisions] == [Decision.REROUTE] * 2
    assert [decision.suggested_receiver for decision in decisions] == ["inst-eu"] * 2

    repeated_washington = [router.route(washington) for _ in range(17)]
    repeated_canada = [router.route(canada) for _ in range(17)]
    assert repeated_washington[-1].repeat_count == 18
    assert repeated_canada[-1].repeat_count == 18
    assert "repeated non-accepted routing detected" in repeated_washington[-1].reason


def test_rejects_when_nobody_needs_the_resource():
    router = NeedRouter()
    decision = router.route(ContractProposal("provider", "receiver", "water", 10))

    assert decision.decision is Decision.REJECT
    assert decision.suggested_receiver is None
    assert "unmatched" in decision.reason


def test_stale_announcement_is_ignored():
    router = NeedRouter(need_ttl_ticks=2)
    router.announce(NeedDeclaration("receiver", "energy", 10, tick=1))

    decision = router.route(
        ContractProposal("provider", "other", "energy", 10, tick=4)
    )

    assert decision.decision is Decision.REJECT


def test_provider_is_excluded_from_reroute_receiver():
    router = NeedRouter()
    router.announce(NeedDeclaration("provider", "energy", 100, criticality=10))
    router.announce(NeedDeclaration("other", "energy", 10))

    decision = router.route(ContractProposal("provider", "coordinator", "energy", 5))

    assert decision.decision is Decision.REROUTE
    assert decision.suggested_receiver == "other"


def test_urgency_ordering_is_deterministic_with_tiebreaks():
    router = NeedRouter(urgency_horizon=10)
    router.announce(NeedDeclaration("later", "energy", 10, tick=3))
    router.announce(NeedDeclaration("older", "energy", 10, tick=1))
    router.announce(
        NeedDeclaration("urgent", "energy", 6, tick=2, ticks_to_exhaustion=0)
    )

    assert [agent for agent, _ in router.ranking("energy")] == [
        "urgent",
        "older",
        "later",
    ]

    tie_router = NeedRouter()
    tie_router.announce(NeedDeclaration("zeta", "energy", 10, tick=2))
    tie_router.announce(NeedDeclaration("alpha", "energy", 10, tick=2))
    assert [agent for agent, _ in tie_router.ranking("energy")] == ["alpha", "zeta"]


def test_repeat_count_escalates_in_reason():
    router = NeedRouter(repeat_threshold=3)
    proposal = ContractProposal("provider", "coordinator", "energy", 10)
    router.announce(NeedDeclaration("receiver", "water", 10))

    decisions = [router.route(proposal) for _ in range(4)]

    assert [decision.repeat_count for decision in decisions] == [1, 2, 3, 4]
    assert "repeated non-accepted routing detected" in decisions[-1].reason


def test_batch_spills_to_second_ranked_receiver():
    router = NeedRouter()
    router.announce(NeedDeclaration("first", "energy", 10, criticality=2))
    router.announce(NeedDeclaration("second", "energy", 20, criticality=1))

    decisions = router.route_batch(
        [ContractProposal("a", "coordinator", "energy", 12),
         ContractProposal("b", "coordinator", "energy", 8)]
    )

    assert [decision.suggested_receiver for decision in decisions] == ["first", "second"]
    assert [decision.suggested_quantity for decision in decisions] == [10, 8]


def test_fulfil_reduces_remaining_deficit():
    router = NeedRouter()
    router.announce(NeedDeclaration("receiver", "energy", 10))

    assert router.fulfil("receiver", "energy", 4) == 6
    assert router.remaining_deficits("energy") == {"receiver": 6}
    assert router.record_delivery("receiver", "energy", 6) == 0


def test_cli_reads_example_and_prints_verdicts(capsys):
    assert main([str(EXAMPLE)]) == 0
    output = capsys.readouterr().out
    assert "inst-eu" in output
    assert "REROUTE" in output
    json.loads(EXAMPLE.read_text())
