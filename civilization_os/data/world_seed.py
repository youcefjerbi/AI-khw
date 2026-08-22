"""Seed data for Civilization OS's hackathon-scale world: enough agents to
demonstrate real intercontinental coordination without trying to model every
country on Earth.

Scope (deliberately bounded, per the original design brief):
  USA        -> Federal + California, Texas, New York, Florida, Washington
  EU         -> EU institution + Germany, France, Italy, Spain, Netherlands
  Asia       -> Japan, India, South Korea
  Americas   -> Canada, Mexico, Brazil
  + a handful of Economic and Human-System agents
  + the Global Coordinator, a CrisisAgent, and the DevinBuilderAgent

Starting resource levels are deliberately *already* a little lopsided
(California under water baseline, Germany short on semiconductors, Canada
sitting on a hydropower surplus, ...) so the agents have real work to do the
moment the simulation starts, before anyone even injects a crisis.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Type

from civilization_os.agents.base import BaseAgent
from civilization_os.agents.builder import DevinBuilderAgent
from civilization_os.agents.crisis import CrisisAgent
from civilization_os.agents.economic import EconomicAgent
from civilization_os.agents.governance import (
    CountryAgent,
    GlobalCoordinatorAgent,
    RegionAgent,
    StateAgent,
)
from civilization_os.agents.human_system import HumanSystemAgent
from civilization_os.agents.institutional import InstitutionAgent
from civilization_os.brains.factory import make_brain
from civilization_os.core.contracts import ContractLedger
from civilization_os.core.devin_client import DevinClientProtocol
from civilization_os.core.messaging import MessageBus
from civilization_os.core.world import ResourceStock, World

BUILDER_AGENT_ID = "devin-builder"
CRISIS_AGENT_ID = "crisis-engine"


def R(stock: float, baseline: float, capacity: float = 0.0, unit: str = "") -> ResourceStock:
    return ResourceStock(stock=stock, baseline=baseline, capacity=capacity, unit=unit)


@dataclass
class AgentSpec:
    id: str
    name: str
    cls: Type[BaseAgent]
    level: str  # drives Devin-backing decision: global/institution/country/state/region/economic/human/crisis
    parent_id: Optional[str]
    description: str
    objectives: List[str]
    constraints: Dict[str, Any]
    resources: Dict[str, ResourceStock] = field(default_factory=dict)
    lat: Optional[float] = None
    lon: Optional[float] = None
    population: Optional[float] = None


def _specs() -> List[AgentSpec]:
    return [
        AgentSpec(
            id="global-coordinator", name="Global Coordinator", cls=GlobalCoordinatorAgent,
            level="global", parent_id=None,
            description="Reads the shared global welfare score and broadcasts it; has no unilateral authority over any other agent's resources.",
            objectives=["minimize human impact", "minimize inequality between regions", "shorten crisis duration"],
            constraints={"authority": "advisory only", "can_reallocate_resources": False},
            resources={"capital": R(50, 50, 5, "B$ operating budget")},
            lat=10.0, lon=-30.0,
        ),
        AgentSpec(
            id="region-asia", name="Asia Region", cls=RegionAgent, level="region", parent_id="global-coordinator",
            description="Aggregation point for East/South Asian member countries; no supranational authority of its own.",
            objectives=["facilitate intra-Asia resource sharing"], constraints={"authority": "aggregation only"},
            resources={}, lat=34.0, lon=100.6,
        ),
        AgentSpec(
            id="region-americas", name="Americas Region (non-US)", cls=RegionAgent, level="region",
            parent_id="global-coordinator",
            description="Aggregation point for Canada, Mexico and Brazil; no supranational authority of its own.",
            objectives=["facilitate intra-Americas resource sharing"], constraints={"authority": "aggregation only"},
            resources={}, lat=5.0, lon=-70.0,
        ),
        AgentSpec(
            id="inst-eu", name="European Union", cls=InstitutionAgent, level="institution",
            parent_id="global-coordinator",
            description="Real supranational institution with pooled budget and energy policy authority over member states.",
            objectives=["energy security", "internal cohesion", "climate targets"],
            constraints={"budget_billion_usd": 2000, "sovereignty": "member states retain final say"},
            resources={
                "capital": R(1800, 2000, 150, "B$"),
                "energy": R(2600, 2800, 220, "TWh"),
            },
            lat=50.85, lon=4.35,
        ),

        # ---------------------------------------------------------- USA ---
        AgentSpec(
            id="us-federal", name="United States (Federal)", cls=CountryAgent, level="country",
            parent_id="global-coordinator",
            description="Federal government coordinating national grid stability, capital markets and semiconductor strategy.",
            objectives=["grid stability", "semiconductor supply security", "disaster response funding"],
            constraints={"budget_billion_usd": 6000, "sovereignty": "full"},
            resources={
                "capital": R(24000, 25000, 2000, "B$"),
                "energy": R(3850, 4000, 400, "TWh"),
                "semiconductors": R(52, 60, 5, "capacity index"),
                "food": R(480, 500, 40, "Mt"),
            },
            lat=39.83, lon=-98.58, population=335_000_000,
        ),
        AgentSpec(
            id="us-california", name="California", cls=StateAgent, level="state", parent_id="us-federal",
            description="Severe multi-year drought; world-class tech/semiconductor R&D capacity.",
            objectives=["water security", "maintain tech-sector output"],
            constraints={"budget_billion_usd": 320, "sovereignty": "state authority under federal law"},
            resources={
                "water": R(22, 40, 3, "km3"),
                "energy": R(240, 260, 24, "TWh"),
                "semiconductors": R(85, 90, 9, "capacity index"),
                "capital": R(3500, 3600, 260, "B$"),
            },
            lat=36.78, lon=-119.42, population=39_000_000,
        ),
        AgentSpec(
            id="us-texas", name="Texas", cls=StateAgent, level="state", parent_id="us-federal",
            description="Huge solar and wind capacity; independent grid (ERCOT).",
            objectives=["export surplus renewable energy", "grid independence"],
            constraints={"budget_billion_usd": 260, "sovereignty": "state authority; independent grid"},
            resources={
                "energy": R(520, 480, 90, "TWh"),
                "capital": R(2350, 2400, 190, "B$"),
                "water": R(55, 60, 5, "km3"),
            },
            lat=31.97, lon=-99.90, population=30_000_000,
        ),
        AgentSpec(
            id="us-newyork", name="New York", cls=StateAgent, level="state", parent_id="us-federal",
            description="Surplus medical/hospital capacity; major financial capital.",
            objectives=["export surplus medical capacity", "financial stability"],
            constraints={"budget_billion_usd": 210, "sovereignty": "state authority"},
            resources={
                "medical_capacity": R(88, 75, 8, "index 0-100"),
                "capital": R(2050, 2100, 170, "B$"),
                "energy": R(150, 155, 14, "TWh"),
            },
            lat=42.17, lon=-74.95, population=19_500_000,
        ),
        AgentSpec(
            id="us-florida", name="Florida", cls=StateAgent, level="state", parent_id="us-federal",
            description="Coastal, hurricane-exposed; growing population strains water and energy.",
            objectives=["storm resilience", "water infrastructure"],
            constraints={"budget_billion_usd": 150, "sovereignty": "state authority"},
            resources={
                "water": R(46, 55, 4, "km3"),
                "energy": R(230, 245, 20, "TWh"),
                "capital": R(1500, 1550, 110, "B$"),
            },
            lat=27.99, lon=-81.76, population=22_000_000,
        ),
        AgentSpec(
            id="us-washington", name="Washington State", cls=StateAgent, level="state", parent_id="us-federal",
            description="Hydropower surplus; strong technology sector.",
            objectives=["export hydropower surplus", "tech sector growth"],
            constraints={"budget_billion_usd": 120, "sovereignty": "state authority"},
            resources={
                "energy": R(210, 175, 22, "TWh"),
                "capital": R(870, 900, 70, "B$"),
                "semiconductors": R(58, 55, 6, "capacity index"),
            },
            lat=47.75, lon=-120.74, population=7_800_000,
        ),

        # ----------------------------------------------------------- EU ---
        AgentSpec(
            id="eu-germany", name="Germany", cls=CountryAgent, level="country", parent_id="inst-eu",
            description="Automotive/industrial chip demand outstrips domestic supply.",
            objectives=["secure automotive semiconductor supply", "industrial energy security"],
            constraints={"budget_billion_usd": 900, "sovereignty": "EU member, national authority retained"},
            resources={
                "semiconductors": R(38, 70, 4, "capacity index"),
                "energy": R(500, 550, 45, "TWh"),
                "capital": R(4300, 4500, 340, "B$"),
            },
            lat=51.17, lon=10.45, population=84_000_000,
        ),
        AgentSpec(
            id="eu-france", name="France", cls=CountryAgent, level="country", parent_id="inst-eu",
            description="Large nuclear baseload capacity; net energy exporter.",
            objectives=["export surplus nuclear energy", "grid interconnection"],
            constraints={"budget_billion_usd": 700, "sovereignty": "EU member, national authority retained"},
            resources={
                "energy": R(560, 520, 60, "TWh"),
                "capital": R(2900, 3000, 220, "B$"),
            },
            lat=46.60, lon=1.89, population=68_000_000,
        ),
        AgentSpec(
            id="eu-italy", name="Italy", cls=CountryAgent, level="country", parent_id="inst-eu",
            description="Water stress from recurring Mediterranean drought.",
            objectives=["water security", "agricultural resilience"],
            constraints={"budget_billion_usd": 500, "sovereignty": "EU member, national authority retained"},
            resources={
                "water": R(28, 45, 3, "km3"),
                "food": R(58, 70, 5, "Mt"),
                "capital": R(2050, 2100, 150, "B$"),
            },
            lat=41.87, lon=12.57, population=59_000_000,
        ),
        AgentSpec(
            id="eu-spain", name="Spain", cls=CountryAgent, level="country", parent_id="inst-eu",
            description="Severe drought; world-class solar generation capacity.",
            objectives=["water security", "export surplus solar energy"],
            constraints={"budget_billion_usd": 380, "sovereignty": "EU member, national authority retained"},
            resources={
                "water": R(18, 38, 2, "km3"),
                "energy": R(230, 210, 30, "TWh"),
                "capital": R(1450, 1500, 110, "B$"),
            },
            lat=40.46, lon=-3.75, population=47_000_000,
        ),
        AgentSpec(
            id="eu-netherlands", name="Netherlands", cls=CountryAgent, level="country", parent_id="inst-eu",
            description="World-leading water-management engineering and semiconductor lithography equipment.",
            objectives=["export water-management expertise", "export semiconductor equipment"],
            constraints={"budget_billion_usd": 320, "sovereignty": "EU member, national authority retained"},
            resources={
                "water_tech": R(92, 70, 10, "capability index"),
                "semiconductors": R(80, 60, 9, "capacity index"),
                "capital": R(980, 1000, 80, "B$"),
            },
            lat=52.13, lon=5.29, population=17_800_000,
        ),

        # --------------------------------------------------------- Asia ---
        AgentSpec(
            id="asia-japan", name="Japan", cls=CountryAgent, level="country", parent_id="region-asia",
            description="Deep semiconductor materials expertise and precision manufacturing.",
            objectives=["export semiconductor materials expertise", "energy import diversification"],
            constraints={"budget_billion_usd": 900, "sovereignty": "full"},
            resources={
                "semiconductors": R(88, 80, 9, "capacity index"),
                "capital": R(4100, 4200, 300, "B$"),
                "energy": R(340, 360, 30, "TWh"),
            },
            lat=36.20, lon=138.25, population=124_000_000,
        ),
        AgentSpec(
            id="asia-india", name="India", cls=CountryAgent, level="country", parent_id="region-asia",
            description="Fast-growing manufacturing base and large engineering workforce.",
            objectives=["expand manufacturing capacity", "water security for agriculture"],
            constraints={"budget_billion_usd": 800, "sovereignty": "full"},
            resources={
                "workforce": R(90, 80, 8, "capability index"),
                "capital": R(3550, 3700, 260, "B$"),
                "water": R(58, 75, 5, "km3"),
                "food": R(300, 310, 26, "Mt"),
            },
            lat=20.59, lon=78.96, population=1_428_000_000,
        ),
        AgentSpec(
            id="asia-southkorea", name="South Korea", cls=CountryAgent, level="country", parent_id="region-asia",
            description="World's largest advanced semiconductor fabrication capacity.",
            objectives=["maximize fabrication output", "export chips to allied economies"],
            constraints={"budget_billion_usd": 480, "sovereignty": "full"},
            resources={
                "semiconductors": R(96, 90, 10, "capacity index"),
                "capital": R(1750, 1800, 130, "B$"),
                "energy": R(300, 310, 26, "TWh"),
            },
            lat=35.91, lon=127.77, population=51_700_000,
        ),

        # ------------------------------------------------------ Americas ---
        AgentSpec(
            id="americas-canada", name="Canada", cls=CountryAgent, level="country", parent_id="region-americas",
            description="Large hydropower surplus available for export to the US grid.",
            objectives=["export hydropower surplus", "critical minerals development"],
            constraints={"budget_billion_usd": 900, "sovereignty": "full"},
            resources={
                "energy": R(430, 380, 45, "TWh"),
                "capital": R(2050, 2100, 150, "B$"),
                "water": R(95, 90, 8, "km3"),
            },
            lat=56.13, lon=-106.35, population=39_000_000,
        ),
        AgentSpec(
            id="americas-mexico", name="Mexico", cls=CountryAgent, level="country", parent_id="region-americas",
            description="Northern states face severe water scarcity; growing manufacturing sector (nearshoring).",
            objectives=["water security", "grow manufacturing exports"],
            constraints={"budget_billion_usd": 420, "sovereignty": "full"},
            resources={
                "water": R(24, 42, 3, "km3"),
                "capital": R(1350, 1400, 100, "B$"),
                "workforce": R(70, 65, 6, "capability index"),
            },
            lat=23.63, lon=-102.55, population=128_000_000,
        ),
        AgentSpec(
            id="americas-brazil", name="Brazil", cls=CountryAgent, level="country", parent_id="region-americas",
            description="Major agricultural surplus and hydropower/water surplus (Amazon basin).",
            objectives=["export agricultural surplus", "export agricultural expertise"],
            constraints={"budget_billion_usd": 550, "sovereignty": "full"},
            resources={
                "food": R(210, 180, 22, "Mt"),
                "water": R(140, 120, 12, "km3"),
                "capital": R(2000, 2100, 150, "B$"),
            },
            lat=-14.24, lon=-51.93, population=216_000_000,
        ),

        # --------------------------------------------------------- Economic ---
        AgentSpec(
            id="econ-energy-grid", name="Global Energy Grid Consortium", cls=EconomicAgent, level="economic",
            parent_id="global-coordinator",
            description="Cross-border transmission investor; profits from arbitraging energy surplus/deficit between grids.",
            objectives=["profitable cross-border transmission deals", "grid interconnection investment"],
            constraints={"budget_billion_usd": 200, "sovereignty": "private/commercial actor"},
            resources={"capital": R(180, 200, 25, "B$"), "energy": R(40, 40, 15, "TWh trading buffer")},
            lat=8.0, lon=-25.0,
        ),
        AgentSpec(
            id="econ-logistics-network", name="Global Shipping & Logistics Network", cls=EconomicAgent, level="economic",
            parent_id="global-coordinator",
            description="Operates cross-border freight/shipping capacity; sensitive to shipping-lane disruption crises.",
            objectives=["maintain trade-lane throughput", "reroute around disruptions profitably"],
            constraints={"budget_billion_usd": 150, "sovereignty": "private/commercial actor"},
            resources={"logistics": R(78, 85, 9, "capacity index"), "capital": R(140, 150, 18, "B$")},
            lat=1.35, lon=103.82,
        ),
        AgentSpec(
            id="econ-agri-bank", name="International Agricultural Development Bank", cls=EconomicAgent, level="economic",
            parent_id="global-coordinator",
            description="Development-bank style lender financing agricultural resilience and food-security infrastructure.",
            objectives=["finance food-security infrastructure", "de-risk agricultural investment"],
            constraints={"budget_billion_usd": 260, "sovereignty": "multilateral financial institution"},
            resources={"capital": R(230, 260, 28, "B$")},
            lat=38.91, lon=-77.04,
        ),

        # ----------------------------------------------------- Human-system ---
        AgentSpec(
            id="human-global-health", name="Global Health Response Network", cls=HumanSystemAgent, level="human",
            parent_id="global-coordinator",
            description="Coordinates surge medical capacity across borders during crises (WHO-style rapid response).",
            objectives=["minimize loss of life", "rebalance medical surge capacity globally"],
            constraints={"budget_billion_usd": 40, "sovereignty": "multilateral humanitarian mandate"},
            resources={"medical_capacity": R(70, 70, 12, "index 0-100")},
            lat=46.20, lon=6.14,
        ),
        AgentSpec(
            id="human-asia-health-alliance", name="Pan-Asian Public Health Alliance", cls=HumanSystemAgent, level="human",
            parent_id="region-asia",
            description="Regional public-health coordination body for Asia.",
            objectives=["regional disease/heat-illness response", "medical supply pooling"],
            constraints={"budget_billion_usd": 18, "sovereignty": "regional humanitarian mandate"},
            resources={"medical_capacity": R(60, 65, 7, "index 0-100")},
            lat=13.76, lon=100.50,
        ),
        AgentSpec(
            id="human-latam-corps", name="Latin America Humanitarian Corps", cls=HumanSystemAgent, level="human",
            parent_id="region-americas",
            description="Regional disaster-relief and food/water distribution corps for the Americas (ex-US).",
            objectives=["disaster relief logistics", "food/water distribution"],
            constraints={"budget_billion_usd": 15, "sovereignty": "regional humanitarian mandate"},
            resources={"medical_capacity": R(55, 60, 6, "index 0-100"), "food": R(20, 25, 4, "Mt reserve")},
            lat=8.98, lon=-79.52,
        ),
    ]


def build_world(
    client: DevinClientProtocol, settings, *, crisis_autonomous: bool = False,
) -> Tuple[World, MessageBus, ContractLedger, CrisisAgent, DevinBuilderAgent]:
    """Construct the full agent population, bind them to a fresh World/
    MessageBus/ContractLedger, and return handles the simulation engine and
    API layer need directly (the crisis agent, to inject crises on demand;
    the builder agent, to inspect in-flight Devin builds).
    """
    world = World()
    bus = MessageBus()
    ledger = ContractLedger()

    for spec in _specs():
        brain = make_brain(spec.level, client, settings)
        agent = spec.cls(
            agent_id=spec.id, name=spec.name, kind=spec.cls.kind, parent_id=spec.parent_id,
            description=spec.description, objectives=spec.objectives, constraints=spec.constraints,
            resources=spec.resources, lat=spec.lat, lon=spec.lon, population=spec.population,
            brain=brain,
        )
        agent.bind(bus, ledger, world)
        world.register(agent)

    crisis_agent = CrisisAgent(
        agent_id=CRISIS_AGENT_ID, name="Crisis Engine", kind="crisis", parent_id=None,
        description="Originates crisis events (manual or autonomous); the only agent allowed to create a Crisis record.",
        objectives=["stress-test global coordination"], constraints={},
        resources={}, brain=make_brain("crisis", client, settings), autonomous=crisis_autonomous,
    )
    crisis_agent.bind(bus, ledger, world)
    world.register(crisis_agent)

    builder_agent = DevinBuilderAgent(
        agent_id=BUILDER_AGENT_ID, name="Devin Infrastructure Builder", kind="builder", parent_id=None,
        description="Real Devin coding sessions that build tools civilization agents identify as missing.",
        objectives=["ship working infrastructure for identified capability gaps"], constraints={},
        resources={}, client=client, max_acu_limit=settings.devin_max_acu_limit,
        target_repo=getattr(settings, "devin_target_repo", None),
    )
    builder_agent.bind(bus, ledger, world)
    world.register(builder_agent)

    return world, bus, ledger, crisis_agent, builder_agent
