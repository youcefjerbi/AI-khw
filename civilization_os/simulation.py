"""The simulation engine: an async tick loop that does nothing more than
ask every agent to perceive/decide/act, then mechanically apply whatever
contracts they agreed to, then score the resulting world state. It contains
no domain decision logic of its own -- every "what should happen" question is
answered inside some agent's brain.

Human ("game master") inputs -- injecting a crisis, picking a mission --
are treated the same way a tabletop RPG's game master introduces a plot
event: they change the *situation* agents react to, they do not dictate the
agents' response.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, List, Optional

from civilization_os.agents.builder import DevinBuilderAgent
from civilization_os.agents.crisis import CrisisAgent
from civilization_os.core.devin_client import DevinClientProtocol, build_devin_client
from civilization_os.core.objective import score_world
from civilization_os.data.world_seed import build_world
from civilization_os.deficit_trajectory import DeficitDashboard

logger = logging.getLogger("civilization_os.simulation")

MISSIONS: Dict[str, Dict[str, str]] = {
    "zero_hunger": {
        "title": "Zero Hunger",
        "description": "Reduce global food insecurity by 80% within 10 simulated years by re-routing surplus food, water and capital to deficit regions.",
    },
    "clean_energy_transition": {
        "title": "Clean Energy Transition",
        "description": "Replace 70% of fossil-fuel electricity within 15 simulated years while keeping energy prices affordable.",
    },
    "disaster_response": {
        "title": "Global Disaster Response",
        "description": "Coordinate real-time response to a cascading multi-crisis disaster scenario.",
    },
    "solve_for_humanity": {
        "title": "Solve For Humanity",
        "description": "No fixed target: continuously minimize human impact, inequality and resource waste across all active crises.",
    },
}


class Simulation:
    def __init__(self, settings, client: Optional[DevinClientProtocol] = None):
        self.settings = settings
        self.client = client or build_devin_client(settings)
        self.world, self.bus, self.ledger, self.crisis_agent, self.builder_agent = build_world(
            self.client, self.settings
        )
        self.deficit_dashboard = DeficitDashboard()
        self._record_deficits()
        self.crisis_agent: CrisisAgent
        self.builder_agent: DevinBuilderAgent
        self.running = False
        self._task: Optional[asyncio.Task] = None
        self._heartbeat_task: Optional[asyncio.Task] = None
        self.event_log: List[Dict[str, Any]] = []
        self._listeners: List[asyncio.Queue] = []
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------ pub/sub --
    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue()
        self._listeners.append(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        if q in self._listeners:
            self._listeners.remove(q)

    async def _publish(self, event: Dict[str, Any]) -> None:
        self.event_log.append(event)
        self.event_log = self.event_log[-300:]
        for q in list(self._listeners):
            await q.put(event)

    async def publish_event(self, event: Dict[str, Any]) -> None:
        """Public hook for external layers (e.g. the API server handling a
        human game-master action) to push an event into the same log/stream
        the tick loop uses, so the dashboard sees it immediately.
        """
        await self._publish(event)

    # ------------------------------------------------------------- control --
    async def start(self) -> None:
        if self.running:
            return
        self.running = True
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_loop())
        if self._heartbeat_task is None or self._heartbeat_task.done():
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

    async def pause(self) -> None:
        self.running = False

    async def resume(self) -> None:
        await self.start()

    async def reset(self) -> None:
        self.running = False
        if self._task:
            self._task.cancel()
            self._task = None
        if self._heartbeat_task:
            self._heartbeat_task.cancel()
            self._heartbeat_task = None
        self.world, self.bus, self.ledger, self.crisis_agent, self.builder_agent = build_world(
            self.client, self.settings
        )
        self.deficit_dashboard = DeficitDashboard()
        self._record_deficits()
        self.event_log.clear()
        await self._publish({"type": "reset", "tick": 0})

    async def _heartbeat_loop(self) -> None:
        """Publishes which agents currently have a Devin session (or
        heuristic brain) in flight, independent of tick boundaries, so the
        dashboard can show a live "thinking" pulse even during a long-running
        Devin session (which can take minutes).
        """
        while self.running:
            thinking = [a.id for a in self.world.agents.values() if a.thinking]
            if thinking:
                await self._publish({"type": "thinking_status", "agents": thinking})
            await asyncio.sleep(1.0)

    async def _run_loop(self) -> None:
        while self.running:
            try:
                await self.tick()
            except Exception:
                logger.exception("simulation tick failed")
            await asyncio.sleep(self.settings.simulation_tick_interval)

    # --------------------------------------------------------------- tick --
    async def tick(self):
        async with self._lock:
            await self._publish({"type": "tick_start", "tick": self.world.tick})

            agents = list(self.world.agents.values())
            results = await asyncio.gather(*(a.step() for a in agents), return_exceptions=True)

            for agent, result in zip(agents, results):
                if isinstance(result, Exception):
                    logger.warning("agent %s raised during step(): %s", agent.id, result)
                    await self._publish({"type": "agent_error", "agent": agent.id, "error": str(result)})
                elif result is not None:
                    await self._publish({
                        "type": "agent_decision", "agent": agent.id, "reasoning": result.reasoning,
                        "brain_kind": result.brain_kind, "priority_focus": result.priority_focus,
                        "tick": self.world.tick,
                    })

            for ev in self.ledger.apply_tick_flows(self.world, self.world.tick):
                await self._publish({"type": f"contract_{ev['event']}", "tick": self.world.tick, **ev})

            welfare = score_world(self.world)
            await self._publish({"type": "welfare", "tick": self.world.tick, **welfare.to_dict()})

            self.world.tick += 1
            flagged = self._record_deficits()
            if flagged:
                await self._publish({
                    "type": "deficit_alert",
                    "tick": self.world.tick,
                    "needs": [
                        {
                            "agent": point.agent,
                            "resource": point.resource,
                            "deficit": point.deficit,
                            "delta": point.delta,
                            "urgency": point.urgency,
                            "growth_streak": point.growth_streak,
                        }
                        for point in flagged
                    ],
                })
            return welfare

    # ------------------------------------------------------- game-master --
    def inject_crisis(self, kind: str, targets: List[str], severity: float, description: Optional[str] = None):
        return self.crisis_agent.trigger_crisis(kind, targets, severity, description)

    def inject_random_crisis(self, num_targets: int = 3):
        return self.crisis_agent.trigger_random_crisis(num_targets)

    def resolve_crisis(self, crisis_id: int) -> None:
        self.crisis_agent.resolve_crisis(crisis_id)

    def set_mission(self, mission_key: str) -> Dict[str, str]:
        mission = MISSIONS.get(mission_key)
        if mission is None:
            raise ValueError(f"unknown mission '{mission_key}', options: {list(MISSIONS)}")
        self.world.mission = mission["description"]
        self.world.mission_started_tick = self.world.tick
        return mission

    # ------------------------------------------------------------- views --
    def _record_deficits(self):
        needs = {
            agent.id: {
                resource: stock.deficit_ratio() * 100
                for resource, stock in agent.resources.items()
            }
            for agent in self.world.agents.values()
            if agent.resources
        }
        self.deficit_dashboard.add_tick(self.world.tick, needs)
        return self.deficit_dashboard.flagged_needs()

    def snapshot(self) -> Dict[str, Any]:
        return {
            **self.world.snapshot(),
            "welfare": score_world(self.world).to_dict(),
            "contracts": [c.to_dict() for c in self.ledger.all_flows()],
            "running": self.running,
            "devin_live": self.client is not None and not getattr(self.client, "is_mock", True),
            "missions": MISSIONS,
            "deficit_alerts": self.deficit_dashboard.to_dict()["flagged"],
        }
