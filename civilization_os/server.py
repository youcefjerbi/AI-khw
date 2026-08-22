"""FastAPI server: REST + WebSocket surface over the Simulation, plus static
hosting for the vanilla-JS/D3 dashboard. This layer contains no simulation
logic itself -- every endpoint is a thin wrapper that either reads a
snapshot or forwards a human "game master" action (inject crisis, set
mission, start/pause) to the Simulation.
"""
from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from civilization_os.config import settings
from civilization_os.simulation import MISSIONS, Simulation

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("civilization_os.server")

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

sim: Optional[Simulation] = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global sim
    sim = Simulation(settings)
    await sim.start()
    logger.info(
        "Civilization OS started: %d agents, devin_live=%s, backed_levels=%s",
        len(sim.world.agents), settings.devin_live, sorted(settings.devin_backed_levels),
    )
    yield
    if sim is not None:
        await sim.pause()


app = FastAPI(title="Civilization OS", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)


def get_sim() -> Simulation:
    if sim is None:
        raise HTTPException(503, "simulation not initialized yet")
    return sim


# --------------------------------------------------------------- schemas --
class CrisisRequest(BaseModel):
    kind: str
    targets: Optional[List[str]] = None
    severity: float = Field(0.7, ge=0.0, le=1.0)
    description: Optional[str] = None


class RandomCrisisRequest(BaseModel):
    num_targets: int = Field(3, ge=1, le=20)


class MissionRequest(BaseModel):
    mission: str


# ------------------------------------------------------------------ REST --
@app.get("/api/world")
async def get_world() -> Dict[str, Any]:
    return get_sim().snapshot()


@app.get("/api/agents/{agent_id}")
async def get_agent(agent_id: str) -> Dict[str, Any]:
    s = get_sim()
    agent = s.world.agents.get(agent_id)
    if agent is None:
        raise HTTPException(404, f"unknown agent '{agent_id}'")
    data = agent.to_dict()
    data["reasoning_log"] = agent.reasoning_log  # full history for the detail panel
    data["active_contracts"] = [c.to_dict() for c in s.ledger.active_for(agent_id)]
    return data


@app.get("/api/contracts")
async def get_contracts() -> List[Dict[str, Any]]:
    return [c.to_dict() for c in get_sim().ledger.all_flows()]


@app.get("/api/events")
async def get_events(limit: int = 100) -> List[Dict[str, Any]]:
    return get_sim().event_log[-limit:]


@app.get("/api/deficits")
async def get_deficits() -> Dict[str, Any]:
    return get_sim().deficit_dashboard.to_dict()


@app.get("/api/deficits/dashboard", response_class=HTMLResponse)
async def get_deficit_dashboard() -> str:
    return get_sim().deficit_dashboard.render_html("Civilization OS deficit trajectories")


@app.get("/api/devin/status")
async def devin_status() -> Dict[str, Any]:
    s = get_sim()
    return {
        "live": settings.devin_live,
        "backed_levels": sorted(settings.devin_backed_levels) if settings.devin_live else [],
        "max_acu_limit": settings.devin_max_acu_limit,
        "max_concurrent_sessions": settings.devin_max_concurrent_sessions,
        "target_repo": settings.devin_target_repo,
        "active_builds": s.builder_agent.active_builds,
    }


@app.get("/api/missions")
async def get_missions() -> Dict[str, Any]:
    return MISSIONS


@app.post("/api/mission")
async def post_mission(req: MissionRequest) -> Dict[str, Any]:
    s = get_sim()
    try:
        mission = s.set_mission(req.mission)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    await s.publish_event({"type": "mission_set", "mission": req.mission, **mission})
    return mission


@app.post("/api/crisis")
async def post_crisis(req: CrisisRequest) -> Dict[str, Any]:
    s = get_sim()
    targets = req.targets or [a.id for a in s.world.agents.values() if a.kind in ("country", "state", "region")][:3]
    crisis = s.inject_crisis(req.kind, targets, req.severity, req.description)
    await s.publish_event({"type": "crisis_injected", **crisis.to_dict()})
    return crisis.to_dict()


@app.post("/api/crisis/random")
async def post_random_crisis(req: RandomCrisisRequest) -> Dict[str, Any]:
    s = get_sim()
    crisis = s.inject_random_crisis(req.num_targets)
    await s.publish_event({"type": "crisis_injected", **crisis.to_dict()})
    return crisis.to_dict()


@app.post("/api/crisis/{crisis_id}/resolve")
async def post_resolve_crisis(crisis_id: int) -> Dict[str, str]:
    get_sim().resolve_crisis(crisis_id)
    return {"status": "resolved", "crisis_id": str(crisis_id)}


@app.post("/api/simulation/start")
async def post_start() -> Dict[str, bool]:
    await get_sim().start()
    return {"running": get_sim().running}


@app.post("/api/simulation/pause")
async def post_pause() -> Dict[str, bool]:
    await get_sim().pause()
    return {"running": get_sim().running}


@app.post("/api/simulation/reset")
async def post_reset() -> Dict[str, bool]:
    await get_sim().reset()
    await get_sim().start()
    return {"running": get_sim().running}


@app.post("/api/simulation/tick")
async def post_tick() -> Dict[str, Any]:
    """Force exactly one tick right now (useful for step-by-step demos)."""
    welfare = await get_sim().tick()
    return welfare.to_dict()


# ------------------------------------------------------------- WebSocket --
@app.websocket("/ws")
async def ws_endpoint(websocket: WebSocket) -> None:
    await websocket.accept()
    s = get_sim()
    await websocket.send_json({"type": "snapshot", **s.snapshot()})
    queue = s.subscribe()
    try:
        while True:
            event = await queue.get()
            await websocket.send_json(event)
    except WebSocketDisconnect:
        pass
    finally:
        s.unsubscribe(queue)


# ---------------------------------------------------------------- static --
if FRONTEND_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(str(FRONTEND_DIR / "index.html"))
