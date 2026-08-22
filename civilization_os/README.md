# Civilization OS

> "No human designed this solution. We only defined the objective, constraints, and world."

An AI coordination layer for problems no single government can solve alone —
built as a live multi-agent simulation that is **only ever composed of
agents**. There is no hardcoded orchestration script that allocates
resources or resolves crises; every contract, every resource transfer, every
response to a drought or a chip shortage happens because some autonomous
agent's brain (a real Devin session, or a heuristic fallback) decided to make
it happen.

## Table of contents
- [Concept](#concept)
- [Architecture](#architecture)
- [The four agent classes](#the-four-agent-classes)
- [How Devin is used (twice)](#how-devin-is-used-twice)
- [World scope](#world-scope)
- [Running it](#running-it)
- [Configuration](#configuration)
- [API reference](#api-reference)
- [Dashboard](#dashboard)
- [Testing](#testing)
- [Design notes / tradeoffs](#design-notes--tradeoffs)

## Concept

Every government, institution, economic actor and human-system organization
in scope gets an autonomous agent representing its resources, constraints,
objectives and capabilities. Agents are arranged in a **hierarchy**
(Global Coordinator → Region/Institution → Country → State) purely via a
`parent_id` pointer — there's no separate tree data structure — so the system
scales without every agent needing to talk to every other agent.

Agents perceive the world (their own resources, messages from peers, active
crises), decide what to do (request resources, offer surplus, accept/reject/
renegotiate contracts, flag a missing capability), and act by sending
messages / proposing contracts on a shared bus. A `GlobalCoordinatorAgent`
reads a shared **objective function** (global welfare score) and broadcasts
it — it has *no authority* to move anyone else's resources, exactly like the
original design brief: "advisory only".

A `CrisisAgent` plays the role of "nature" / the game master: it is the only
agent allowed to originate a crisis (heatwave, drought, energy shortage, crop
failure, earthquake, shipping disruption, semiconductor shortage), either on
human command (the dashboard's crisis buttons) or, optionally, autonomously.
The **response** to a crisis is always 100% decided by the affected agents.

## Architecture

```
civilization_os/
  config.py                 Settings (env-driven: Devin key, cost caps, tick interval, ...)
  core/
    world.py                World: passive registry of agents + crises (ResourceStock, Crisis)
    messaging.py             Message + MessageBus (pub/sub, the ONLY way agents affect each other)
    contracts.py              Contract + ContractLedger (propose/accept/reject/breach/renegotiate
                               + apply_tick_flows: the mechanical "physics" of moving resources
                               for an already-agreed contract)
    objective.py               score_world(): global welfare function (human impact, economic
                               damage, resource waste, inequality, crisis duration)
    devin_client.py             Real Devin v1 API HTTP client + MockDevinClient offline twin
  telemetry/
    waste_attribution.py       WasteTelemetry: per-shipment overshoot (delivered - stated
                               deficit) attributed to the sending agent (see telemetry/README.md)
  brains/
    base.py                    Brain ABC + Decision (the structured shape every brain returns)
    heuristic_brain.py           Deterministic utility-rule fallback brain (free, instant)
    devin_brain.py                Real Devin-session-backed reasoning brain
    factory.py                     make_brain(level, client, settings) — picks Devin vs heuristic
  agents/
    base.py                    BaseAgent: perceive -> decide -> act loop every agent shares
    governance.py                GlobalCoordinatorAgent, RegionAgent, CountryAgent, StateAgent, CityAgent
    institutional.py              InstitutionAgent (EU-like real supranational bodies)
    economic.py                    EconomicAgent (energy grids, logistics, development banks)
    human_system.py                 HumanSystemAgent (health networks, humanitarian corps)
    crisis.py                        CrisisAgent (the only source of Crisis events)
    builder.py                        DevinBuilderAgent (real Devin coding sessions)
  data/world_seed.py           The ~29-agent world (see "World scope" below)
  simulation.py                Async tick engine (perceive/decide/act for every agent, apply
                               contract flows, score welfare) + mission presets
  server.py                    FastAPI: REST + WebSocket + serves frontend/
  run_cli.py                   Headless runner for quick validation without a browser
frontend/                    Vanilla JS + D3 realistic-geopolitical world map dashboard
tests/                        pytest suite (Devin API fully mocked/respx'd — no network calls)
```

## The four agent classes

1. **Governance** — `CountryAgent`, `StateAgent`, `CityAgent`, `RegionAgent`,
   `GlobalCoordinatorAgent`. Countries, states/provinces, cities, and the
   advisory global coordinator.
2. **Institutional** — `InstitutionAgent`. Real supranational bodies with
   pooled budget/authority (modeled: the EU).
3. **Economic** — `EconomicAgent`. Energy grid consortium, shipping/logistics
   network, agricultural development bank.
4. **Human-system** — `HumanSystemAgent`. Global/regional public-health and
   humanitarian-response networks.

Plus two infrastructure agents that aren't part of the "four classes" framing
but are essential to the system: `CrisisAgent` (nature/game-master) and
`DevinBuilderAgent` (the engineering arm, see below).

## How Devin is used (twice)

Devin is used for two genuinely different jobs:

1. **`DevinBrain` — policy reasoning.** Each Devin-backed agent gets one
   persistent Devin session as its "mind" for the whole simulation. Every
   tick it either creates the session (first time) or sends a follow-up
   message, then polls for a **structured output** (`structured_output_schema`
   on `POST /v1/sessions`) matching the `Decision` shape: reasoning text,
   resource offers/requests, contract accept/reject/renegotiate, and flagged
   capability gaps. If Devin hasn't answered within the timeout, that tick
   falls back to `HeuristicBrain` — the session keeps running in the
   background and is picked up again next tick.

2. **`DevinBuilderAgent` — real software engineering.** When any agent's
   brain flags a missing capability (e.g. *"cross-border drought response
   coordination tool"*), it sends a `BUILD_REQUEST` message. The builder
   agent opens a **real Devin coding session** asking it to actually build
   and commit a working tool (and open a PR if `DEVIN_TARGET_REPO` is set).
   This is Devin doing what it's actually built for.

Both paths go through the same `DevinClientProtocol` (`DevinClient` for the
real v1 API, `MockDevinClient` as a network-free stand-in), so the entire
system runs end-to-end for free with **zero API key configured** — every
agent just uses `HeuristicBrain` and the builder reports `mode: "mock"`.

### Devin API contract used (v1, legacy personal API key)
```
POST /v1/sessions                      {prompt, structured_output_schema, max_acu_limit, tags, title}
GET  /v1/sessions/{session_id}          -> status_enum, structured_output, messages[], pull_request
POST /v1/sessions/{session_id}/message  {message}
Authorization: Bearer <DEVIN_API_KEY>   (Personal API Key, apk_user_*)
```

### Cost & latency reality check
Devin sessions are a real cloud sandbox running an autonomous engineer, not a
cheap low-latency chat completion — a single session can take minutes and
costs real ACU credits. This implementation is deliberately conservative:
- `DEVIN_BACKED_LEVELS` (default `global,institution`) limits *which tiers*
  get a real Devin session at all — start small, widen with `all` if you
  want every country/state Devin-backed.
- `DEVIN_MAX_ACU_LIMIT` caps spend per session.
- `DEVIN_MAX_CONCURRENT_SESSIONS` caps how many Devin calls are in flight at
  once process-wide.
- A per-tick timeout (`DEVIN_TIMEOUT_SECONDS`) means a slow Devin session
  never freezes the whole simulation — it just falls back to the heuristic
  brain for that tick.

## World scope

Deliberately bounded (matches the original hackathon-scope brief) rather
than modeling every country on Earth:

| Region | Agents |
|---|---|
| 🇺🇸 USA | Federal + California, Texas, New York, Florida, Washington |
| 🇪🇺 EU | EU institution + Germany, France, Italy, Spain, Netherlands |
| 🌏 Asia | Japan, India, South Korea |
| 🌎 Americas (ex-US) | Canada, Mexico, Brazil |
| Economic | Global Energy Grid Consortium, Global Shipping & Logistics Network, International Agricultural Development Bank |
| Human-system | Global Health Response Network, Pan-Asian Public Health Alliance, Latin America Humanitarian Corps |
| + | Global Coordinator, Crisis Engine, Devin Infrastructure Builder |

Starting resource levels are deliberately already a little lopsided
(California under its water baseline, Germany short on semiconductors,
Canada sitting on a hydropower surplus, Netherlands strong in water-tech and
lithography equipment, ...) so agents have real negotiating to do the moment
the simulation starts, before anyone injects a crisis.

## Running it

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # edit DEVIN_API_KEY if you have one -- optional
uvicorn civilization_os.server:app --reload --host 0.0.0.0 --port 8000
# open http://localhost:8000
```

Headless (no browser, no server, great for quick checks):
```bash
python -m civilization_os.run_cli --ticks 5
python -m civilization_os.run_cli --ticks 8 --crisis drought
python -m civilization_os.run_cli --ticks 5 --mission zero_hunger
python -m civilization_os.run_cli --ticks 5 --random-crisis
```

## Configuration

All via environment variables (see `.env.example`):

| Variable | Default | Meaning |
|---|---|---|
| `DEVIN_API_KEY` | *(empty)* | Personal API key from app.devin.ai/settings/api-keys. Empty = full mock mode. |
| `DEVIN_TARGET_REPO` | *(empty)* | `owner/repo` for `DevinBuilderAgent` to target (must already be connected to Devin's GitHub App). |
| `DEVIN_BACKED_LEVELS` | `global,institution` | Comma list of `global,institution,country,state,region,economic,human,crisis,all,none`. |
| `DEVIN_MAX_ACU_LIMIT` | `2` | Per-session ACU cap. |
| `DEVIN_MAX_CONCURRENT_SESSIONS` | `4` | Process-wide concurrent Devin session cap. |
| `DEVIN_POLL_INTERVAL` | `3` | Seconds between polls while waiting on a Devin reply. |
| `DEVIN_TIMEOUT_SECONDS` | `180` | Max wait per tick before falling back to heuristic. |
| `SIMULATION_TICK_INTERVAL` | `5` | Seconds between simulation ticks. |
| `HOST` / `PORT` | `0.0.0.0` / `8000` | Server bind address. |

## API reference

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/world` | GET | Full snapshot (agents, crises, contracts, welfare score) |
| `/api/agents/{id}` | GET | One agent's full detail incl. reasoning history |
| `/api/contracts` | GET | All active/settled contracts (for the map's flow lines) |
| `/api/events` | GET | Recent event log tail |
| `/api/devin/status` | GET | Live/mock mode, backed tiers, in-flight builds |
| `/api/missions` | GET | Available mission presets |
| `/api/mission` | POST | Activate a mission (`{"mission": "zero_hunger"}`) |
| `/api/crisis` | POST | Inject a specific crisis (`{"kind","targets","severity"}`) |
| `/api/crisis/random` | POST | "GENERATE RANDOM CRISIS" |
| `/api/crisis/{id}/resolve` | POST | Manually resolve a crisis |
| `/api/simulation/start` `/pause` `/reset` `/tick` | POST | Simulation control |
| `/ws` | WebSocket | Live event stream (snapshot on connect, then tick/decision/contract/crisis events) |

## Dashboard

Realistic-geopolitical style: a true world map (D3 + world-atlas topojson),
muted per-kind node colors, animated flight-path arcs for active resource
contracts (color = resource, thickness = quantity, dashed+animated while
active, click for the contract's rationale), a pulsing ring on any agent
currently mid-Devin-session, a live global welfare score, mission/crisis
controls, a Devin builder panel, and a live event feed.

## Testing

```bash
pytest
```
54 tests covering the message bus, contract lifecycle/mechanics (including
breach-on-insufficient-stock and two-way counter-resource flows), the
objective function, both brains (including Devin timeout/error fallback
paths), and a full simulation smoke test — all with the real Devin API
fully mocked via `respx` (no network calls in the test suite).

## Design notes / tradeoffs

- **Round-based semantics.** Every tick is one simultaneous
  perceive→decide→act round for all agents (like a standard agent-based
  model / Conway's-Game-of-Life step), not a strict child-before-parent
  causal ordering — effects become visible to peers starting next tick.
- **Human "game master" inputs are not a design violation.** Injecting a
  crisis or picking a mission changes the *situation*, exactly like a
  tabletop RPG game master or the weather — it never dictates an agent's
  *response*, which always comes from that agent's own brain.
- **Contract flow mechanics live in `ContractLedger.apply_tick_flows`**, not
  on `BaseAgent`, so the "physics" of an already-agreed transfer (including
  breaching a contract if the provider genuinely no longer has the stock) is
  defined once, not duplicated per agent subclass.
