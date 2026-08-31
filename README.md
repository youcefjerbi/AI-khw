# AI-khw — Civilization OS

Repo for the Devin project in EHL.

## 🌍 Civilization OS

An AI coordination layer for problems no government can solve alone — implemented
as a live multi-agent simulation, **composed entirely of autonomous agents**
(no hardcoded central orchestration script decides anything). Governments,
supranational institutions, economic actors and human-system organizations
each get their own agent, which negotiates resource contracts with its peers
to respond to crises. Agent reasoning is powered by real **Devin API**
sessions (with a deterministic heuristic fallback so the whole system also
runs for free, offline, with no API key).

```
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env        # optionally add your Devin API key
uvicorn civilization_os.server:app --reload
# open http://localhost:8000
```

See [`civilization_os/README.md`](civilization_os/README.md) for the full
architecture write-up, environment variables, API reference, and how the
Devin integration works (including expected cost/latency behavior).

Headless smoke test (no browser, no Devin key required):
```
python -m civilization_os.run_cli --ticks 5 --random-crisis
```

Capacity-aware contract sizing (reject/clamp proposals that exceed coordinator
headroom or provider solvency) is available as a standalone, dependency-free
module — see [`contract_sizing/README.md`](contract_sizing/README.md):
```
python -m contract_sizing
```

Run the test suite:
```
pytest
```
