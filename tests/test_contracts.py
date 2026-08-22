from civilization_os.core.contracts import ContractLedger, ContractStatus
from civilization_os.core.world import ResourceStock, World


class FakeAgent:
    """Minimal stand-in for BaseAgent -- apply_tick_flows only needs
    `.id`, `.name` and `.resources`, so we avoid constructing a full agent
    (with brain/bus/ledger wiring) just to test contract mechanics.
    """

    def __init__(self, agent_id, name, resources):
        self.id = agent_id
        self.name = name
        self.resources = resources


def make_world(**agents_resources):
    world = World()
    for agent_id, resources in agents_resources.items():
        world.register(FakeAgent(agent_id, agent_id, resources))
    return world


def test_propose_creates_proposed_contract():
    ledger = ContractLedger()
    c = ledger.propose("a", "b", "water", 10, duration_ticks=5, created_tick=0)
    assert c.status == ContractStatus.PROPOSED
    assert c.id == 1


def test_accept_moves_to_active():
    ledger = ContractLedger()
    c = ledger.propose("a", "b", "water", 10, created_tick=0)
    ledger.accept(c.id, tick=1)
    assert ledger.get(c.id).status == ContractStatus.ACTIVE


def test_reject_moves_to_rejected():
    ledger = ContractLedger()
    c = ledger.propose("a", "b", "water", 10, created_tick=0)
    ledger.reject(c.id, tick=1, reason="no thanks")
    assert ledger.get(c.id).status == ContractStatus.REJECTED
    assert "no thanks" in ledger.get(c.id).history[-1]


def test_apply_tick_flows_transfers_resources():
    world = make_world(
        a={"water": ResourceStock(stock=100, baseline=100, unit="km3")},
        b={"water": ResourceStock(stock=10, baseline=50, unit="km3")},
    )
    ledger = ContractLedger()
    c = ledger.propose("a", "b", "water", quantity=20, duration_ticks=4, created_tick=0)
    ledger.accept(c.id, tick=0)

    events = ledger.apply_tick_flows(world, tick=0)

    assert events[0]["event"] == "flow"
    assert world.agents["a"].resources["water"].stock == 95  # 100 - 20/4
    assert world.agents["b"].resources["water"].stock == 15  # 10 + 20/4
    assert ledger.get(c.id).fulfilled_ticks == 1
    assert ledger.get(c.id).status == ContractStatus.ACTIVE


def test_apply_tick_flows_marks_fulfilled_after_full_duration():
    world = make_world(
        a={"energy": ResourceStock(stock=100, baseline=100)},
        b={"energy": ResourceStock(stock=0, baseline=50)},
    )
    ledger = ContractLedger()
    c = ledger.propose("a", "b", "energy", quantity=20, duration_ticks=2, created_tick=0)
    ledger.accept(c.id, tick=0)

    ledger.apply_tick_flows(world, tick=0)
    ledger.apply_tick_flows(world, tick=1)

    assert ledger.get(c.id).status == ContractStatus.FULFILLED
    assert world.agents["b"].resources["energy"].stock == 20


def test_apply_tick_flows_breaches_when_provider_lacks_stock():
    world = make_world(
        a={"food": ResourceStock(stock=2, baseline=100)},  # not enough to cover the commitment
        b={"food": ResourceStock(stock=0, baseline=50)},
    )
    ledger = ContractLedger()
    c = ledger.propose("a", "b", "food", quantity=40, duration_ticks=4, created_tick=0)
    ledger.accept(c.id, tick=0)

    events = ledger.apply_tick_flows(world, tick=1)

    assert events[0]["event"] == "breach"
    assert ledger.get(c.id).status == ContractStatus.BREACHED
    assert world.agents["b"].resources["food"].stock == 0  # nothing transferred


def test_counter_resource_flows_both_directions():
    world = make_world(
        a={"energy": ResourceStock(stock=100, baseline=100)},
        b={"capital": ResourceStock(stock=100, baseline=100), "energy": ResourceStock(stock=0, baseline=10)},
    )
    ledger = ContractLedger()
    c = ledger.propose(
        "a", "b", "energy", quantity=10, duration_ticks=1,
        counter_resource="capital", counter_quantity=40, created_tick=0,
    )
    ledger.accept(c.id, tick=0)

    ledger.apply_tick_flows(world, tick=0)

    assert world.agents["a"].resources["energy"].stock == 90
    assert world.agents["b"].resources["energy"].stock == 10
    assert world.agents["b"].resources["capital"].stock == 60
    assert world.agents["a"].resources["capital"].stock == 40


def test_active_for_returns_only_active_contracts_touching_agent():
    ledger = ContractLedger()
    c1 = ledger.propose("a", "b", "water", 10, created_tick=0)
    ledger.propose("a", "c", "water", 10, created_tick=0)  # stays proposed
    ledger.accept(c1.id, tick=0)

    assert [c.id for c in ledger.active_for("a")] == [c1.id]
    assert [c.id for c in ledger.active_for("c")] == []
