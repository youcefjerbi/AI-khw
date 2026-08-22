from civilization_os.brains.base import Decision
from civilization_os.brains.devin_brain import DevinBrain
from civilization_os.brains.heuristic_brain import HeuristicBrain
from civilization_os.core.devin_client import MockDevinClient, SessionState
from civilization_os.core.world import ResourceStock
from tests.conftest import FakeAgent


# --------------------------------------------------------------- HeuristicBrain --
async def test_requests_resource_when_deficit_above_threshold():
    agent = FakeAgent("ca", {"water": ResourceStock(stock=20, baseline=40)}, parent_id="us-federal")
    brain = HeuristicBrain()
    decision = await brain.decide(agent, context={"pending_contract_proposals": [], "active_crises": []})
    assert len(decision.resource_requests) == 1
    req = decision.resource_requests[0]
    assert req.resource == "water"
    assert req.to == "us-federal"
    assert "water" in decision.reasoning


async def test_holds_position_when_resources_nominal():
    agent = FakeAgent("fr", {"energy": ResourceStock(stock=100, baseline=100)})
    brain = HeuristicBrain()
    decision = await brain.decide(agent, context={"pending_contract_proposals": [], "active_crises": []})
    assert decision.resource_requests == []
    assert decision.resource_offers == []
    assert "nominal" in decision.reasoning


async def test_offers_surplus_to_known_neediest_peer():
    agent = FakeAgent("ca-surplus", {"energy": ResourceStock(stock=150, baseline=100)})
    brain = HeuristicBrain()
    decision = await brain.decide(agent, context={
        "pending_contract_proposals": [], "active_crises": [],
        "neediest_peer_for": {"energy": "needy-neighbor"},
    })
    assert len(decision.resource_offers) == 1
    assert decision.resource_offers[0].to == "needy-neighbor"
    assert decision.resource_offers[0].resource == "energy"


async def test_accepts_contract_proposal_that_fulfils_a_need():
    agent = FakeAgent("italy", {"water": ResourceStock(stock=20, baseline=50)})
    brain = HeuristicBrain()
    decision = await brain.decide(agent, context={
        "active_crises": [],
        "pending_contract_proposals": [{"id": 7, "resource": "water", "receiver": "italy", "provider": "brazil", "quantity": 5}],
    })
    assert decision.contract_responses[0].contract_id == 7
    assert decision.contract_responses[0].decision == "accept"


async def test_rejects_contract_proposal_offering_unneeded_resource():
    agent = FakeAgent("france", {"energy": ResourceStock(stock=100, baseline=100)})
    brain = HeuristicBrain()
    decision = await brain.decide(agent, context={
        "active_crises": [],
        "pending_contract_proposals": [{"id": 3, "resource": "energy", "receiver": "france", "provider": "spain", "quantity": 5}],
    })
    assert decision.contract_responses[0].decision == "reject"


async def test_raises_build_request_for_severe_targeted_crisis():
    agent = FakeAgent("mexico", {"water": ResourceStock(stock=100, baseline=100)})
    brain = HeuristicBrain()
    decision = await brain.decide(agent, context={
        "pending_contract_proposals": [],
        "active_crises": [{"kind": "drought", "targets": ["mexico"], "severity": 0.9}],
    })
    assert len(decision.build_requests) == 1
    assert "drought" in decision.build_requests[0].capability


# ------------------------------------------------------------------ DevinBrain --
class SlowFakeClient:
    """Implements DevinClientProtocol but simulates a Devin session that
    hasn't produced a decision yet (still 'working'), to exercise DevinBrain's
    fallback-to-heuristic path.
    """

    is_mock = False

    def __init__(self):
        self.created = []
        self.messages_sent = []

    async def create_session(self, prompt, **kwargs):
        self.created.append((prompt, kwargs))
        return SessionState(session_id="sess-slow", status="working", status_enum="working", url="https://app.devin.ai/sessions/sess-slow")

    async def get_session(self, session_id):
        return SessionState(session_id=session_id, status="working", status_enum="working")

    async def send_message(self, session_id, message):
        self.messages_sent.append(message)

    async def wait_for_update(self, session_id, **kwargs):
        return SessionState(session_id=session_id, status="working", status_enum="working")

    async def aclose(self):
        pass


class ExplodingClient(SlowFakeClient):
    async def create_session(self, prompt, **kwargs):
        raise RuntimeError("devin is down")


async def test_devin_brain_uses_structured_output_from_mock_client():
    client = MockDevinClient(responder=lambda p, s: {
        "reasoning": "Sharing surplus hydropower with the US grid.",
        "resource_offers": [{"to": "us-federal", "resource": "energy", "quantity": 50}],
    })
    brain = DevinBrain(client, max_acu_limit=2, timeout=5, poll_interval=0.01)
    agent = FakeAgent("canada", {"energy": ResourceStock(stock=430, baseline=380)})
    agent.description = "Hydropower surplus"
    agent.objectives = ["export surplus"]
    agent.constraints = {}
    agent.devin_session_url = None

    decision = await brain.decide(agent, context={"tick": 0, "self_resources": {}, "inbox_summaries": [],
                                                     "pending_contract_proposals": [], "active_crises": [], "mission": None})
    assert decision.brain_kind == "devin"
    assert decision.resource_offers[0].to == "us-federal"
    assert agent.devin_session_url == f"mock://sessions/mock-session-1"


async def test_devin_brain_reuses_session_and_sends_followup_message():
    sent = []
    client = MockDevinClient(responder=lambda p, s: sent.append(p) or {"reasoning": "ok"})
    brain = DevinBrain(client, max_acu_limit=None, timeout=5, poll_interval=0.01)
    agent = FakeAgent("japan", {})
    agent.description, agent.objectives, agent.constraints, agent.devin_session_url = "", [], {}, None

    ctx = {"tick": 0, "self_resources": {}, "inbox_summaries": [], "pending_contract_proposals": [], "active_crises": [], "mission": None}
    await brain.decide(agent, ctx)
    await brain.decide(agent, {**ctx, "tick": 1})
    assert len(client._sessions) == 1  # same session reused, not a second one created


async def test_devin_brain_falls_back_to_heuristic_when_pending():
    client = SlowFakeClient()
    brain = DevinBrain(client, max_acu_limit=2, timeout=1, poll_interval=0.01)
    agent = FakeAgent("germany", {"semiconductors": ResourceStock(stock=30, baseline=70)})
    agent.description, agent.objectives, agent.constraints, agent.devin_session_url = "", [], {}, None

    decision = await brain.decide(agent, context={"tick": 0, "self_resources": {}, "inbox_summaries": [],
                                                     "pending_contract_proposals": [], "active_crises": [], "mission": None})
    assert decision.brain_kind == "devin-pending"
    assert "interim heuristic" in decision.reasoning
    assert len(decision.resource_requests) == 1  # heuristic fallback still requested the deficit


async def test_devin_brain_falls_back_to_heuristic_on_error():
    client = ExplodingClient()
    brain = DevinBrain(client, max_acu_limit=2, timeout=1, poll_interval=0.01)
    agent = FakeAgent("spain", {"water": ResourceStock(stock=10, baseline=40)})
    agent.description, agent.objectives, agent.constraints, agent.devin_session_url = "", [], {}, None

    decision = await brain.decide(agent, context={"tick": 0, "self_resources": {}, "inbox_summaries": [],
                                                     "pending_contract_proposals": [], "active_crises": [], "mission": None})
    assert decision.brain_kind == "devin-error"
    assert "devin is down" in decision.reasoning
