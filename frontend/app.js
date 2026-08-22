// Civilization OS — realistic geopolitical command-center dashboard.
// Vanilla JS + D3 (no build step). Single source of truth for full state is
// GET /api/world; the WebSocket only tells us *when* something changed and
// drives the live event feed + "thinking" pulses in real time.

const KIND_COLOR = {
  global: "#2e3a59",
  institution: "#6a3d9a",
  region: "#7a8699",
  country: "#1f6f8b",
  state: "#2f9e6e",
  economic: "#c07a1e",
  human_system: "#b0413e",
  crisis: "#c0392b",
  builder: "#444444",
};

const KIND_RADIUS = {
  global: 13, institution: 11, region: 9, country: 9,
  state: 6.5, economic: 8, human_system: 8, crisis: 8, builder: 8,
};

const RESOURCE_COLOR = {
  energy: "#e07b1e", water: "#1f77b4", food: "#3aa156", capital: "#b8860b",
  semiconductors: "#8854d0", medical_capacity: "#c0392b", logistics: "#795548",
  workforce: "#009688", water_tech: "#00acc1",
};

const state = {
  world: null,          // last full snapshot from /api/world
  selectedAgentId: null,
  projection: null,
  path: null,
  ws: null,
};

const $ = (sel) => document.querySelector(sel);

// ------------------------------------------------------------------ init --
async function init() {
  await setupMap();
  await refreshWorld();
  await refreshDevinStatus();
  await populateMissions();
  wireControls();
  connectWebSocket();
  setInterval(refreshDevinStatus, 15000);
}

async function setupMap() {
  const panel = $("#map-panel");
  const width = panel.clientWidth || 900;
  const height = panel.clientHeight || 600;
  const svg = d3.select("#map").attr("viewBox", `0 0 ${width} ${height}`);

  const projection = d3.geoNaturalEarth1().scale(width / 6.2).translate([width / 2, height / 1.85]);
  const path = d3.geoPath(projection);
  state.projection = projection;
  state.path = path;

  svg.append("g").attr("id", "layer-land");
  svg.append("g").attr("id", "layer-flows");
  svg.append("g").attr("id", "layer-nodes");

  try {
    const world = await d3.json("https://cdn.jsdelivr.net/npm/world-atlas@2/countries-110m.json");
    const land = topojson.feature(world, world.objects.countries);
    d3.select("#layer-land").selectAll("path").data(land.features).join("path")
      .attr("class", "land").attr("d", path);
  } catch (err) {
    console.warn("world map basemap failed to load (offline?)", err);
  }

  renderLegend();
}

function renderLegend() {
  const legend = $("#map-legend");
  legend.innerHTML = "";
  Object.entries(KIND_COLOR).forEach(([kind, color]) => {
    if (kind === "crisis" || kind === "builder") return;
    const item = document.createElement("div");
    item.className = "legend-item";
    item.innerHTML = `<span class="legend-swatch" style="background:${color}"></span>${kind.replace("_", " ")}`;
    legend.appendChild(item);
  });
}

// --------------------------------------------------------------- fetch ---
async function refreshWorld() {
  const res = await fetch("/api/world");
  state.world = await res.json();
  renderAll();
}

async function refreshDevinStatus() {
  try {
    const res = await fetch("/api/devin/status");
    const status = await res.json();
    const dot = $("#devin-dot");
    const label = $("#devin-label");
    dot.className = "dot " + (status.live ? "live" : "mock");
    label.textContent = status.live
      ? `LIVE — Devin backing: ${status.backed_levels.join(", ") || "none"}`
      : "MOCK MODE — no DEVIN_API_KEY configured";
    renderBuilder(status.active_builds || {});
  } catch (err) {
    console.warn("devin status fetch failed", err);
  }
}

async function populateMissions() {
  const res = await fetch("/api/missions");
  const missions = await res.json();
  const select = $("#mission-select");
  Object.entries(missions).forEach(([key, m]) => {
    const opt = document.createElement("option");
    opt.value = key;
    opt.textContent = m.title;
    opt.title = m.description;
    select.appendChild(opt);
  });
}

// ------------------------------------------------------------- render ----
function renderAll() {
  if (!state.world) return;
  renderTopbar();
  renderNodesAndFlows();
  if (state.selectedAgentId) renderDetail(state.selectedAgentId);
}

function renderTopbar() {
  const w = state.world;
  $("#tick-counter").textContent = `tick ${w.tick}`;
  const welfare = w.welfare || {};
  const score = welfare.global_welfare ?? "--";
  const el = $("#welfare-score");
  el.textContent = score;
  el.style.color = score >= 70 ? "#2e7d32" : score >= 45 ? "#b8860b" : "#c0392b";
  $("#welfare-breakdown").textContent = welfare.note || "";
}

function agentXY(agent) {
  if (agent.lat == null || agent.lon == null) return null;
  return state.projection([agent.lon, agent.lat]);
}

function renderNodesAndFlows() {
  const w = state.world;
  const agents = Object.values(w.agents).filter((a) => a.lat != null && a.lon != null);

  // -------- flows (contracts) as arcs behind the nodes --------
  const flows = (w.contracts || []).map((c) => {
    const p = w.agents[c.provider];
    const r = w.agents[c.receiver];
    if (!p || !r) return null;
    const a = agentXY(p);
    const b = agentXY(r);
    if (!a || !b) return null;
    return { ...c, a, b };
  }).filter(Boolean);

  const flowSel = d3.select("#layer-flows").selectAll("path.flow-line")
    .data(flows, (d) => d.id);

  flowSel.exit().remove();

  flowSel.enter().append("path")
    .attr("class", (d) => `flow-line ${d.status}`)
    .merge(flowSel)
    .attr("d", (d) => arcPath(d.a, d.b))
    .attr("stroke", (d) => RESOURCE_COLOR[d.resource] || "#888")
    .attr("stroke-width", (d) => Math.max(1.5, Math.min(6, Math.sqrt(d.quantity || 1) * 0.6)))
    .attr("class", (d) => `flow-line ${d.status === "active" ? "flow" : d.status === "breached" ? "breach" : ""}`)
    .on("click", (event, d) => showContractDetail(d))
    .append("title").text((d) => `${d.provider} -> ${d.receiver}: ${d.quantity} ${d.resource} (${d.status})`);

  // second pass to make sure title updates on merge (enter+update both need title)
  d3.select("#layer-flows").selectAll("path.flow-line").each(function (d) {
    d3.select(this).select("title").text(`${d.provider} -> ${d.receiver}: ${d.quantity} ${d.resource} (${d.status})\n${d.rationale || ""}`);
  });

  // -------------------------- agent nodes --------------------------
  const nodeSel = d3.select("#layer-nodes").selectAll("g.agent-node")
    .data(agents, (d) => d.id);

  nodeSel.exit().remove();

  const entered = nodeSel.enter().append("g").attr("class", "agent-node")
    .on("click", (event, d) => selectAgent(d.id));

  entered.append("circle").attr("class", "hit");
  entered.append("circle").attr("class", "ring");
  entered.append("circle").attr("class", "core");
  entered.append("text");

  const merged = entered.merge(nodeSel);
  merged.attr("transform", (d) => {
    const xy = agentXY(d);
    return xy ? `translate(${xy[0]},${xy[1]})` : "translate(-9999,-9999)";
  });
  merged.classed("thinking", (d) => !!d.thinking);
  merged.classed("selected", (d) => d.id === state.selectedAgentId);

  merged.select("circle.hit")
    .attr("r", (d) => (KIND_RADIUS[d.kind] || 7) + 9)
    .attr("fill", "#000")
    .attr("fill-opacity", 0.001);

  merged.select("circle.core")
    .attr("r", (d) => KIND_RADIUS[d.kind] || 7)
    .attr("fill", (d) => KIND_COLOR[d.kind] || "#666")
    .attr("fill-opacity", 0.88);

  merged.select("circle.ring")
    .attr("stroke", (d) => KIND_COLOR[d.kind] || "#666");

  merged.select("text")
    .attr("x", (d) => (KIND_RADIUS[d.kind] || 7) + 4)
    .attr("y", 3)
    .text((d) => d.name);
}

function arcPath(a, b) {
  const dx = b[0] - a[0];
  const dy = b[1] - a[1];
  const dist = Math.sqrt(dx * dx + dy * dy);
  const mx = (a[0] + b[0]) / 2;
  const my = (a[1] + b[1]) / 2;
  const offset = Math.min(60, dist * 0.18);
  // perpendicular offset for a gentle "flight path" curve
  const nx = -dy / (dist || 1);
  const ny = dx / (dist || 1);
  const cx = mx + nx * offset;
  const cy = my + ny * offset;
  return `M${a[0]},${a[1]} Q${cx},${cy} ${b[0]},${b[1]}`;
}

// -------------------------------------------------------------- detail ---
function selectAgent(id) {
  state.selectedAgentId = id;
  renderNodesAndFlows();
  renderDetail(id);
}

async function renderDetail(id) {
  const res = await fetch(`/api/agents/${encodeURIComponent(id)}`);
  if (!res.ok) return;
  const agent = await res.json();

  $("#detail-empty").classList.add("hidden");
  const box = $("#detail-agent");
  box.classList.remove("hidden");

  const resRows = Object.entries(agent.resources || {}).map(([name, r]) => {
    const pct = Math.max(0, Math.min(100, Math.round((r.stock / (r.baseline || r.stock || 1)) * 100)));
    const color = pct >= 90 ? "#2e7d32" : pct >= 60 ? "#b8860b" : "#c0392b";
    return `<div class="res-row">
      <div class="res-label"><span>${name}${r.unit ? " (" + r.unit + ")" : ""}</span><span>${r.stock} / ${r.baseline}</span></div>
      <div class="res-bar-bg"><div class="res-bar-fill" style="width:${pct}%;background:${color}"></div></div>
    </div>`;
  }).join("") || `<div class="empty-note">No tracked resources.</div>`;

  const reasoningRows = (agent.reasoning_log || []).slice().reverse().slice(0, 6).map((r) => `
    <div class="reasoning-quote">
      "${escapeHtml(r.reasoning)}"
      <span class="brain-badge ${r.brain_kind && r.brain_kind.startsWith("devin") ? "devin" : ""}">${r.brain_kind || "n/a"}</span>
      <div style="color:#8a8f98;font-size:10px;margin-top:2px;">tick ${r.tick} &middot; focus: ${r.priority_focus || "n/a"}</div>
    </div>`).join("") || `<div class="empty-note">No decisions logged yet.</div>`;

  const contractsRows = (agent.active_contracts || []).map((c) => `
    <div class="contract-mini">${c.provider} &rarr; ${c.receiver}: <b>${c.quantity} ${c.resource}</b> (${c.status})</div>
  `).join("");

  const devinLink = agent.devin_session_url
    ? `<div class="devin-link"><a href="${agent.devin_session_url}" target="_blank" rel="noopener">View live Devin session &#8599;</a></div>`
    : "";

  box.innerHTML = `
    <h2>${escapeHtml(agent.name)}</h2>
    <div class="kind-badge" style="background:${KIND_COLOR[agent.kind] || "#666"}">${agent.kind}</div>
    <div class="desc">${escapeHtml(agent.description || "")}</div>
    ${devinLink}
    <h4 style="margin:10px 0 4px;font-size:11px;color:#5b6675;text-transform:uppercase;">Resources</h4>
    ${resRows}
    <h4 style="margin:10px 0 4px;font-size:11px;color:#5b6675;text-transform:uppercase;">Objectives</h4>
    <div style="font-size:12px;color:#333;">${(agent.objectives || []).join(" &middot; ") || "—"}</div>
    <h4 style="margin:10px 0 4px;font-size:11px;color:#5b6675;text-transform:uppercase;">Recent reasoning</h4>
    ${reasoningRows}
    <h4 style="margin:10px 0 4px;font-size:11px;color:#5b6675;text-transform:uppercase;">Active contracts</h4>
    ${contractsRows || '<div class="empty-note">None active.</div>'}
  `;
}

function showContractDetail(contract) {
  addEvent({
    type: "contract_flow",
    text: `Contract #${contract.id}: ${contract.provider} \u2192 ${contract.receiver} — ${contract.quantity} ${contract.resource} (${contract.status}). ${contract.rationale || ""}`,
  });
}

function renderBuilder(builds) {
  const list = $("#builder-list");
  const entries = Object.entries(builds);
  if (entries.length === 0) {
    list.innerHTML = `<div class="empty-note">No capability gaps identified yet.</div>`;
    return;
  }
  list.innerHTML = entries.map(([cap, rec]) => `
    <div class="builder-item">
      <div class="cap">${escapeHtml(cap)}</div>
      <div class="status">[${rec.mode}] ${rec.status}${rec.url ? ` — <a href="${rec.url}" target="_blank" rel="noopener">session</a>` : ""}${rec.pull_request_url ? ` — <a href="${rec.pull_request_url}" target="_blank" rel="noopener">PR</a>` : ""}</div>
    </div>
  `).join("");
}

// ---------------------------------------------------------------- feed ---
function addEvent(evt) {
  const list = $("#event-list");
  const div = document.createElement("div");
  const cls = classifyEvent(evt.type);
  div.className = `event-item ${cls}`;
  div.innerHTML = `<span class="tag">[${evt.type}]</span>${escapeHtml(evt.text || summarizeEvent(evt))}`;
  list.prepend(div);
  while (list.children.length > 150) list.removeChild(list.lastChild);
}

function classifyEvent(type) {
  if (type === "agent_decision") return "decision";
  if (type === "contract_flow") return "contract_flow";
  if (type === "contract_breach") return "contract_breach";
  if (type === "crisis_injected") return "crisis";
  if (type === "welfare") return "welfare";
  if (type === "build_complete") return "build";
  return "";
}

function summarizeEvent(evt) {
  switch (evt.type) {
    case "agent_decision":
      return `${evt.agent} (${evt.brain_kind}): ${evt.reasoning}`;
    case "contract_flow":
      return `${evt.from} \u2192 ${evt.to}: ${evt.quantity} ${evt.resource} delivered`;
    case "contract_breach":
      return `${evt.from} \u2192 ${evt.to}: contract BREACHED (${evt.resource})`;
    case "crisis_injected":
      return `${evt.kind} hit ${(evt.targets || []).join(", ")} (severity ${evt.severity})`;
    case "welfare":
      return `global welfare ${evt.global_welfare} — ${evt.note || ""}`;
    case "mission_set":
      return `mission activated: ${evt.title}`;
    case "reset":
      return "simulation reset";
    default:
      return JSON.stringify(evt);
  }
}

// ------------------------------------------------------------- sockets ---
function connectWebSocket() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  state.ws = ws;

  ws.onmessage = async (msg) => {
    const evt = JSON.parse(msg.data);
    if (evt.type === "snapshot") return; // initial full state, we already fetched via REST
    if (evt.type === "thinking_status") {
      (state.world?.agents && evt.agents || []).forEach((id) => {
        if (state.world.agents[id]) state.world.agents[id].thinking = true;
      });
      Object.values(state.world?.agents || {}).forEach((a) => {
        if (!evt.agents.includes(a.id)) a.thinking = false;
      });
      renderNodesAndFlows();
      return;
    }
    addEvent(evt);
    if (["welfare", "crisis_injected", "mission_set", "reset", "contract_flow", "contract_breach"].includes(evt.type)) {
      await refreshWorld();
    }
  };

  ws.onclose = () => setTimeout(connectWebSocket, 2000);
  ws.onerror = () => ws.close();
}

// ------------------------------------------------------------- controls --
function wireControls() {
  $("#btn-start").addEventListener("click", () => fetch("/api/simulation/start", { method: "POST" }));
  $("#btn-pause").addEventListener("click", () => fetch("/api/simulation/pause", { method: "POST" }));
  $("#btn-step").addEventListener("click", () => fetch("/api/simulation/tick", { method: "POST" }));
  $("#btn-reset").addEventListener("click", async () => {
    await fetch("/api/simulation/reset", { method: "POST" });
    state.selectedAgentId = null;
    $("#detail-agent").classList.add("hidden");
    $("#detail-empty").classList.remove("hidden");
    await refreshWorld();
  });

  $("#btn-mission").addEventListener("click", () => {
    const mission = $("#mission-select").value;
    if (!mission) return;
    fetch("/api/mission", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ mission }),
    });
  });

  document.querySelectorAll("[data-crisis]").forEach((btn) => {
    btn.addEventListener("click", () => {
      fetch("/api/crisis", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ kind: btn.dataset.crisis, severity: 0.75 }),
      });
    });
  });

  $("#btn-random-crisis").addEventListener("click", () => {
    fetch("/api/crisis/random", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ num_targets: 3 }),
    });
  });
}

function escapeHtml(str) {
  return String(str ?? "").replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}

init();
