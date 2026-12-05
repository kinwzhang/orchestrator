"use strict";

const TOKEN = document.querySelector('meta[name="orch-token"]').content;
const TERMINAL_STATES = new Set(["complete", "failed", "interrupted"]);
const PLANNER_STAGES = new Set(["PLAN", "PLANNING", "QA"]);
const nodeById = (nodes, id) => (nodes || []).find((node) => node.id === id) || null;
const NODE_WIDTH = 232;
const COLUMN_GAP = 26;
const ROW_GAP = 62;
const CANVAS_PAD = 18;
const OUTPUT_PREVIEW_CHARS = 320;
const SVG_NS = "http://www.w3.org/2000/svg";
// R6-I2 routing constants. Each independent edge owns one horizontal track in
// the gap below its source and one in the gap above its target, plus one
// vertical track in the gutter left of its target column. Tracks are separated
// so unrelated collinear segments never overlap, and gutters/rows expand
// instead of dropping an edge or moving a branch onto the main spine.
const TRACK_STEP = 12;
const PORT_STEP = 18;
const DEFAULT_EDGE_GAP = 26;
const EDGE_GAP_PAD = 24;
const BRIDGE_HALF_GAP = 4;

const state = {
  developments: [],
  registryRevision: null,
  run: null,
  status: null,
  revision: null,
  // R8-I1 run authority is distinct from document hashes, saved answer
  // versions and request identities. Only a validated same-run revision
  // counter may replace it, and a late older observation never regresses it.
  authorityRunId: null,
  authoritySequence: null,
  statusSequence: null,
  lastAuthority: null,
  conversationId: null,
  questionId: null,
  lastAnswer: null,
  refreshTimer: null,
  selectedNodeId: null,
  pinnedNode: null,
  settings: null,
  settingsRevision: null,
  catalogs: {},
  catalogFailed: false,
  pickedProject: null,
  pickedRequirement: null,
  pickedArchive: null,
  pendingRequestIds: {},
  pendingCreate: null,
  requestCounts: {},
  lastRequests: [],
  streamController: null,
  streamCursor: null,
  clock: () => Date.now(),
  refreshIntervalMs: 1000,
  selectedSnapshot: null,
  plan: null,
  outputRequestToken: 0,
  outputViewer: null,
  feedback: null,
  feedbackDraft: {},
  feedbackRequestToken: 0,
  feedbackBusy: false,
  feedbackSubmitting: false,
  feedbackConversation: null,
  feedbackConversationPending: null,
  feedbackEpoch: 0,
};

function uuid() {
  if (crypto.randomUUID) return crypto.randomUUID();
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  bytes[6] = (bytes[6] & 0x0f) | 0x40;
  bytes[8] = (bytes[8] & 0x3f) | 0x80;
  const hex = [...bytes].map((b) => b.toString(16).padStart(2, "0")).join("");
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

class GatewayFailure extends Error {
  constructor(error, status) {
    super(error && error.message ? error.message : "Gateway request failed");
    this.error = error || { category: "infrastructure", code: "invalid_gateway_response", message: this.message };
    this.status = status;
  }
}

function runRevisionSequence(revision, runId) {
  // Existing run revisions are a stable run identity plus a numeric counter.
  // Only a token for the same run with a numeric suffix is orderable; any
  // unknown future format stays unknown instead of being compared lexically.
  if (!runId || typeof revision !== "string") return null;
  const prefix = `run:${runId}:`;
  if (!revision.startsWith(prefix)) return null;
  const suffix = revision.slice(prefix.length);
  if (!/^\d+$/.test(suffix)) return null;
  return Number(suffix);
}

function adoptRunAuthority(revision, runId, source) {
  const sequence = runRevisionSequence(revision, runId);
  if (sequence === null) return false;
  const known = state.authorityRunId === runId ? state.authoritySequence : null;
  // Equal authority is a coherent re-observation; a strictly older reply is
  // late and must not roll the selected run backwards.
  if (known !== null && sequence < known) return false;
  state.authorityRunId = runId;
  state.authoritySequence = sequence;
  state.revision = revision;
  state.lastAuthority = {
    runId, revision, sequence, source: source || "observation",
  };
  return true;
}

function runAuthorityReady(runId) {
  if (!runId) return false;
  return state.authorityRunId === runId
    && runRevisionSequence(state.revision, runId) !== null;
}

async function ensureRunAuthority() {
  if (!state.run) return null;
  const runId = state.run.id;
  if (runAuthorityReady(runId)) return state.revision;
  // A missing or unorderable observation cannot authorize a mutation. Read
  // current status explicitly instead of guessing the next token.
  await refreshStatus();
  if (!state.run || state.run.id !== runId) return null;
  return runAuthorityReady(runId) ? state.revision : null;
}

function stableRequestId(scope, signature) {
  const pending = state.pendingRequestIds[scope];
  if (pending && pending.signature === signature) return pending.requestId;
  const requestId = uuid();
  state.pendingRequestIds[scope] = { signature, requestId };
  return requestId;
}

function clearRequestId(scope, requestId) {
  const pending = state.pendingRequestIds[scope];
  if (pending && pending.requestId === requestId) delete state.pendingRequestIds[scope];
}

async function gateway(operation, params = {}, options = {}) {
  const requestId = options.requestId || uuid();
  const body = {
    version: 1,
    request_id: requestId,
    operation,
    run_id: options.runId === undefined ? (state.run ? state.run.id : null) : options.runId,
    expected_revision: options.revision === undefined ? null : options.revision,
    params,
  };
  state.requestCounts[operation] = (state.requestCounts[operation] || 0) + 1;
  state.lastRequests.push(body);
  const response = await fetch("/api/request", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Orch-Token": TOKEN },
    body: JSON.stringify(body),
  });
  let payload;
  try {
    payload = await response.json();
  } catch (error) {
    throw new GatewayFailure({ category: "infrastructure", code: "invalid_gateway_response", message: "The local gateway returned no usable response." }, response.status);
  }
  if (payload && payload.error) throw new GatewayFailure(payload.error, response.status);
  // Central authority adoption: every successful response may report the
  // current run authority. It is ignored for a different selected run, an
  // unknown token format, or an older counter than the one already applied.
  if (payload && options.runId && state.run && options.runId === state.run.id) {
    adoptRunAuthority(payload.revision, options.runId, operation);
  }
  return payload;
}

async function postMarkdown(value) {
  const response = await fetch("/api/markdown", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Orch-Token": TOKEN },
    body: JSON.stringify({ text: value }),
  });
  if (!response.ok) throw new Error("Markdown rendering failed");
  return (await response.json()).html;
}

function showPopup(error) {
  const popup = document.getElementById("popup");
  const code = error && error.error ? error.error.code : "error";
  const message = error && error.message ? error.message : String(error);
  document.getElementById("popup-message").textContent = `${code}: ${message}`;
  popup.hidden = false;
}

function toast(message) {
  const element = document.getElementById("toast");
  element.textContent = message;
  element.hidden = false;
  window.setTimeout(() => { element.hidden = true; }, 3500);
}

function text(element, value) {
  element.textContent = value == null ? "" : String(value);
}

function localTime(value) {
  if (!value) return "unavailable";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "unavailable" : date.toLocaleString();
}

function formatDuration(seconds) {
  const total = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const rest = total % 60;
  if (hours > 0) return `${hours}h ${minutes}m ${rest}s`;
  if (minutes > 0) return `${minutes}m ${rest}s`;
  return `${rest}s`;
}

function isPlannerNode(node) {
  return node.kind === "stage" && PLANNER_STAGES.has(String(node.stage || "").toUpperCase());
}

function describeElapsed(node, nowMs) {
  if (!node) return "elapsed unavailable";
  if (isPlannerNode(node)) return null;
  if (!node.started_at) return "elapsed unavailable";
  const start = Date.parse(node.started_at);
  if (Number.isNaN(start)) return "elapsed unavailable";
  let end;
  if (node.completed_at) {
    end = Date.parse(node.completed_at);
  } else if (TERMINAL_STATES.has(node.state)) {
    return "elapsed unavailable";
  } else {
    end = nowMs;
  }
  if (Number.isNaN(end) || end < start) return "elapsed unavailable";
  return formatDuration((end - start) / 1000);
}

function runGroup(run) {
  if (run.finally_finished) return "finished";
  const stage = String(run.stage || "").toUpperCase();
  if (stage === "NEW" || (!run.planning_ready && ["INIT", "NEW"].includes(stage))) return "new";
  return "in-progress";
}

function renderDevelopments() {
  for (const name of ["new", "in-progress", "finished"]) {
    document.getElementById(`list-${name}`).replaceChildren();
  }
  for (const run of state.developments) {
    const group = runGroup(run);
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "development-tab";
    button.dataset.runId = run.id;
    button.textContent = run.slug;
    button.addEventListener("click", () => openDevelopment(run));
    item.append(button);
    document.getElementById(`list-${group}`).append(item);
  }
  window.__orchTest.developments = state.developments;
}

function openTab(run) {
  const bar = document.getElementById("tab-bar");
  if (!bar.querySelector(`[data-run-id="${CSS.escape(run.id)}"]`)) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "tab";
    button.dataset.runId = run.id;
    button.textContent = run.slug;
    button.addEventListener("click", () => openDevelopment(run));
    bar.append(button);
  }
  for (const button of bar.querySelectorAll("button")) {
    button.classList.toggle("active", button.dataset.runId === run.id);
  }
}

async function openDevelopment(run) {
  state.run = run;
  state.revision = run.revision;
  state.authorityRunId = run.id;
  state.authoritySequence = runRevisionSequence(run.revision, run.id);
  state.statusSequence = null;
  state.lastAuthority = null;
  state.selectedNodeId = null;
  state.pinnedNode = null;
  state.plan = null;
  state.outputViewer = null;
  state.outputRequestToken += 1;
  state.feedback = null;
  state.feedbackConversation = null;
  state.feedbackConversationPending = null;
  for (const scope of ["feedback.save", "feedback.submit", "feedback.conversation.start"]) {
    delete state.pendingRequestIds[scope];
  }
  state.feedbackRequestToken += 1;
  state.feedbackEpoch += 1;
  state.feedbackBusy = false;
  state.feedbackSubmitting = false;
  document.getElementById("history-banner").hidden = true;
  document.getElementById("plan-panel").hidden = true;
  document.getElementById("node-output-viewer").hidden = true;
  openTab(run);
  document.getElementById("new-development-view").hidden = true;
  document.getElementById("development-view").hidden = false;
  text(document.getElementById("development-title"), run.slug);
  await refreshStatus();
}

async function loadDevelopments() {
  const response = await gateway("development.list", {}, { runId: null, revision: null });
  state.developments = response.result.developments || [];
  state.registryRevision = response.revision || state.registryRevision;
  return response;
}

async function ensureRegistryRevision() {
  if (state.registryRevision) return state.registryRevision;
  const response = await loadDevelopments();
  return response.revision || state.registryRevision;
}

async function refreshStatus() {
  if (!state.run) return;
  const requestedRunId = state.run.id;
  const response = await gateway("status.get", {}, { runId: requestedRunId, revision: null });
  // A slow reply for a development that is no longer selected must never
  // overwrite the newly selected development.
  if (!state.run || state.run.id !== requestedRunId) return;
  const status = response.result;
  const observed = response.revision || status.run.revision;
  const sequence = runRevisionSequence(observed, requestedRunId);
  // Status payloads are ordered too: an older read cannot replace a newer
  // coherent observation even when it arrives later.
  if (sequence !== null && state.authorityRunId === requestedRunId
      && state.statusSequence !== null && sequence < state.statusSequence) return;
  adoptRunAuthority(observed, requestedRunId, "status.get");
  if (sequence !== null) state.statusSequence = sequence;
  const previousPlanDocument = state.status ? state.status.plan_document : null;
  state.status = status;
  refreshTimeline(status);
  renderWatch(status);
  updatePlanAvailability(previousPlanDocument, status.plan_document);
  const label = `${status.run.stage} · ${status.run.phase}`;
  text(document.getElementById("development-status"), label);
  text(document.getElementById("header-status"), `${status.run.slug}: ${label}`);
  text(document.getElementById("status-headline"), `${status.run.slug}: ${label}`);
  window.__orchTest.status = status;
}

function compareIdSequences(a, b) {
  const length = Math.min(a.length, b.length);
  for (let index = 0; index < length; index += 1) {
    if (a[index] < b[index]) return -1;
    if (a[index] > b[index]) return 1;
  }
  return a.length - b.length;
}

function canonicalEndpoint(actual, currentId) {
  if (!actual.length) return null;
  const current = actual.find((node) => node.id === currentId);
  if (current) return current;
  const hasSuccessor = (id) => actual.some((other) => Array.isArray(other.predecessor_ids)
    && other.predecessor_ids.includes(id));
  const frontier = actual.filter((node) => !hasSuccessor(node.id));
  const startedValue = (node) => {
    const parsed = node.started_at ? Date.parse(node.started_at) : NaN;
    return Number.isNaN(parsed) ? null : parsed;
  };
  const ordered = [...frontier].sort((a, b) => {
    const left = startedValue(a);
    const right = startedValue(b);
    if (left !== right) {
      if (left === null) return 1;
      if (right === null) return -1;
      return right - left;
    }
    if (a.id < b.id) return -1;
    if (a.id > b.id) return 1;
    return 0;
  });
  return ordered[0] || actual[actual.length - 1];
}

function measureCausalLayout(nodes, currentId) {
  const actual = nodes.filter((node) => node.kind !== "placeholder");
  const actualIds = new Set(actual.map((node) => node.id));
  const parents = new Map();
  for (const node of actual) {
    if (Array.isArray(node.predecessor_ids)) {
      parents.set(node.id, [...new Set(node.predecessor_ids.filter(
        (id) => actualIds.has(id) && id !== node.id))]);
    } else {
      parents.set(node.id, null);
    }
  }
  const endpoint = canonicalEndpoint(actual, currentId);
  const bestPath = new Map();
  const ranks = new Map();
  for (const node of actual) {
    const edges = parents.get(node.id);
    if (edges === null || edges.length === 0) {
      bestPath.set(node.id, [node.id]);
      ranks.set(node.id, 0);
    }
  }
  let changed = true;
  let guard = actual.length * 4 + 8;
  while (changed && guard-- > 0) {
    changed = false;
    for (const node of actual) {
      const edges = parents.get(node.id);
      if (!edges || edges.length === 0) continue;
      const candidates = edges.map((id) => bestPath.get(id)).filter(Boolean);
      if (!candidates.length) continue;
      const longest = Math.max(...candidates.map((path) => path.length));
      const options = candidates
        .filter((path) => path.length === longest)
        .map((path) => [...path, node.id]);
      options.sort(compareIdSequences);
      const chosen = options[0];
      const previous = bestPath.get(node.id);
      if (!previous || chosen.length > previous.length
          || (chosen.length === previous.length
            && compareIdSequences(chosen, previous) < 0)) {
        bestPath.set(node.id, chosen);
        ranks.set(node.id, chosen.length - 1);
        changed = true;
      }
    }
  }
  for (const node of actual) {
    if (!bestPath.has(node.id)) {
      bestPath.set(node.id, [node.id]);
      ranks.set(node.id, 0);
    }
  }
  const linked = new Set();
  for (const node of actual) {
    const edges = parents.get(node.id);
    if (edges === null) continue;
    if (edges.length === 0 || bestPath.get(node.id).length > 1) linked.add(node.id);
  }
  const linkedIds = [...linked];
  let spineIds;
  if (endpoint && linkedIds.length) {
    const path = bestPath.get(endpoint.id) || [endpoint.id];
    spineIds = linked.has(endpoint.id) ? path : [endpoint.id];
  } else if (endpoint) {
    spineIds = [endpoint.id];
  } else {
    spineIds = [];
  }
  spineIds = spineIds.filter((id) => actualIds.has(id));
  if (!linkedIds.length) {
    actual.forEach((node, index) => ranks.set(node.id, index));
  } else {
    const maxLinkedRank = Math.max(...linkedIds.map((id) => ranks.get(id)));
    let nextUnlinkedRank = maxLinkedRank + 1;
    for (const node of actual) {
      if (linked.has(node.id)) continue;
      ranks.set(node.id, nextUnlinkedRank);
      nextUnlinkedRank += 1;
    }
  }
  let nextPlaceholderRank = actual.length
    ? Math.max(...actual.map((node) => ranks.get(node.id))) + 1 : 0;
  for (const node of nodes) {
    if (node.kind !== "placeholder") continue;
    ranks.set(node.id, nextPlaceholderRank);
    nextPlaceholderRank += 1;
  }
  const rows = new Map();
  const rankOrder = [...new Set(nodes.map((node) => ranks.get(node.id)))].sort((a, b) => a - b);
  for (const rank of rankOrder) rows.set(rank, []);
  for (const node of nodes) rows.get(ranks.get(node.id)).push(node);

  const columns = new Map();
  const spine = new Set(spineIds);
  for (const id of spineIds) columns.set(id, 0);
  for (const rank of rankOrder) {
    const row = rows.get(rank);
    const others = row.filter((node) => !spine.has(node.id));
    if (!others.length) continue;
    const desired = new Map();
    for (const node of others) {
      const edges = (parents.get(node.id) || []).filter((id) => columns.has(id));
      desired.set(node.id, edges.length
        ? edges.reduce((total, id) => total + columns.get(id), 0) / edges.length
        : 1);
    }
    const order = [...others].sort((a, b) => (desired.get(a.id) - desired.get(b.id))
      || (nodes.indexOf(a) - nodes.indexOf(b)));
    let previous = row.some((node) => spine.has(node.id)) ? 0 : 0;
    for (const node of order) {
      let column = Math.max(1, Math.round(desired.get(node.id)));
      if (column <= previous) column = previous + 1;
      columns.set(node.id, column);
      previous = column;
    }
  }
  for (const node of nodes) {
    if (!columns.has(node.id)) columns.set(node.id, linkedIds.length ? 1 : 0);
  }
  return {
    ranks, rows, parents, columns, endpoint, spine,
    spineIds: [...spineIds], linked,
  };
}

function relationLabel(node, index, nodes, linkedParents, branch) {
  const edges = linkedParents || [];
  const successors = nodes.filter((other) => (other.predecessor_ids || []).includes(node.id)
    && Array.isArray(other.predecessor_ids));
  const parts = [];
  if (edges.length === 0) {
    if (node.kind === "placeholder") parts.push("Future placeholder; no evidence yet");
    else if (!Array.isArray(node.predecessor_ids)) {
      parts.push(index === 0
        ? "Root of this snapshot; no predecessor"
        : "Predecessor unavailable (legacy evidence gap)");
    } else parts.push("No evidenced predecessor");
  } else {
    parts.push(`${node.kind === "retry" ? "Retry after" : "Follows"}: ${edges.join(", ")}`);
  }
  if (successors.length > 1) parts.push(`Forks to ${successors.length} parallel nodes`);
  if (edges.length > 1) parts.push(`Joins ${edges.length} predecessors`);
  if (branch && branch.active) parts.push("Active parallel branch");
  else if (branch && branch.offSpine) parts.push("Off main path");
  return parts.join(" · ");
}

function makeSvg(tag, attributes) {
  const element = document.createElementNS(SVG_NS, tag);
  for (const [name, value] of Object.entries(attributes || {})) {
    element.setAttribute(name, String(value));
  }
  return element;
}

function collectCausalEdges(layout, nodes) {
  const edges = [];
  for (const node of nodes) {
    const parents = layout.parents.get(node.id) || [];
    if (!layout.ranks.has(node.id)) continue;
    for (const parentId of parents) {
      if (!layout.ranks.has(parentId)) continue;
      if (!(layout.ranks.get(parentId) < layout.ranks.get(node.id))) continue;
      edges.push({ from: parentId, to: node.id });
    }
  }
  // Stable edge order by source and destination identity: port and track
  // assignment never depends on selection, refresh order or array position.
  edges.sort((a, b) => {
    if (a.from !== b.from) return a.from < b.from ? -1 : 1;
    if (a.to !== b.to) return a.to < b.to ? -1 : 1;
    return 0;
  });
  return edges;
}

function edgePortOffset(list, edge) {
  if (!list || list.length <= 1) return 0;
  const step = Math.min(PORT_STEP, (NODE_WIDTH - 40) / (list.length - 1));
  return (list.indexOf(edge) - (list.length - 1) / 2) * step;
}

function rankColumnClear(layout, x, rankFrom, rankTo, geometry) {
  // A vertical corridor is clear when no node body in the inclusive rank range
  // spans that x. Gaps contain no node bodies, so only rows matter here.
  for (const [rank, row] of layout.rows.entries()) {
    if (rank < rankFrom || rank > rankTo) continue;
    for (const node of row) {
      const column = layout.columns.get(node.id) - geometry.minColumn;
      const left = geometry.columnX[column];
      if (left === undefined) continue;
      if (x > left + 1 && x < left + geometry.nodeWidth - 1) return false;
    }
  }
  return true;
}

function planCausalRoutes(layout, nodes, edges, geometry) {
  // R7-I2: choose the shortest clear orthogonal relationship path. Clear
  // aligned neighbors get one straight downward segment; local offsets get one
  // two-bend path inside their own gap; only genuinely obstructed long edges
  // travel through a gutter. Presentation facts only, never new causality.
  const outgoing = new Map();
  const incoming = new Map();
  for (const edge of edges) {
    if (!outgoing.has(edge.from)) outgoing.set(edge.from, []);
    outgoing.get(edge.from).push(edge);
    if (!incoming.has(edge.to)) incoming.set(edge.to, []);
    incoming.get(edge.to).push(edge);
  }
  // Order ports by lane so a right-hand branch does not depart left of
  // the main path and cross it on the way to its destination.
  const byLane = (a, b) => layout.columns.get(a) - layout.columns.get(b)
    || (a < b ? -1 : a > b ? 1 : 0);
  for (const list of outgoing.values()) {
    list.sort((a, b) => byLane(a.to, b.to));
  }
  for (const list of incoming.values()) {
    list.sort((a, b) => byLane(a.from, b.from));
  }
  for (const edge of edges) {
    const departures = outgoing.get(edge.from);
    const arrivals = incoming.get(edge.to);
    edge.offsetOut = edgePortOffset(departures, edge);
    edge.offsetIn = edgePortOffset(arrivals, edge);
    const sourceColumn = layout.columns.get(edge.from) - geometry.minColumn;
    const targetColumn = layout.columns.get(edge.to) - geometry.minColumn;
    edge.sourceColumn = sourceColumn;
    edge.targetColumn = targetColumn;
    edge.sourceRank = layout.ranks.get(edge.from);
    edge.targetRank = layout.ranks.get(edge.to);
    if (sourceColumn === targetColumn && edge.targetRank === edge.sourceRank + 1) {
      // A sole port can move without reducing clearance at a fork or join.
      if (departures.length === 1) edge.offsetOut = edge.offsetIn;
      if (arrivals.length === 1) edge.offsetIn = edge.offsetOut;
    }
    edge.x1 = geometry.columnX[sourceColumn] + geometry.nodeWidth / 2 + edge.offsetOut;
    edge.x2 = geometry.columnX[targetColumn] + geometry.nodeWidth / 2 + edge.offsetIn;
    edge.gapOut = edge.sourceRank;
    edge.gapIn = edge.targetRank - 1;
    // When a long edge returns from a right-hand lane, leave that lane
    // outward. Crossing the inner lanes immediately cuts through their
    // local retry branches before the edge has even reached its gutter.
    edge.gutter = sourceColumn > targetColumn ? sourceColumn + 1 : targetColumn;
    const aligned = Math.round(edge.x1) === Math.round(edge.x2);
    if (aligned) {
      if (rankColumnClear(layout, edge.x1, edge.sourceRank + 1,
        edge.targetRank - 1, geometry)) {
        edge.routeKind = "direct";
        edge.hGap = null;
      } else {
        // A same-lane long edge whose straight corridor is blocked must travel
        // out to a gutter; a zero-width horizontal detour would still cross the
        // intervening bodies.
        edge.routeKind = "gutter";
        edge.hGap = null;
      }
    } else if (edge.targetRank === edge.sourceRank + 1) {
      edge.routeKind = "local";
      edge.hGap = edge.sourceRank;
    } else {
      const middle = (edge.sourceRank + edge.targetRank - 1) / 2;
      const gaps = [];
      for (let gap = edge.sourceRank; gap <= edge.targetRank - 1; gap += 1) {
        gaps.push(gap);
      }
      gaps.sort((a, b) => (Math.abs(a - middle) - Math.abs(b - middle)) || (a - b));
      let chosen = null;
      for (const gap of gaps) {
        const firstClear = rankColumnClear(layout, edge.x1,
          edge.sourceRank + 1, gap, geometry);
        const secondClear = rankColumnClear(layout, edge.x2,
          gap + 1, edge.targetRank - 1, geometry);
        if (firstClear && secondClear) {
          chosen = gap;
          break;
        }
      }
      if (chosen === null) {
        edge.routeKind = "gutter";
        edge.hGap = null;
      } else {
        edge.routeKind = "long";
        edge.hGap = chosen;
      }
    }
  }
  return edges;
}

function assignRouteTracks(layout, edges) {
  // Only edges that actually own a horizontal segment consume a gap track, so
  // an unobstructed direct connection does not widen unrelated gaps.
  const spans = new Map();
  const addSpan = (gap, edge, which) => {
    if (gap === null || gap === undefined) return;
    if (!spans.has(gap)) spans.set(gap, []);
    spans.get(gap).push({
      edge, which, key: `${edge.from}|${edge.to}|${which}`,
    });
  };
  for (const edge of edges) {
    if (edge.routeKind === "local" || edge.routeKind === "long") {
      addSpan(edge.hGap, edge, "mid");
    } else if (edge.routeKind === "gutter") {
      addSpan(edge.gapOut, edge, "out");
      addSpan(edge.gapIn, edge, "in");
    }
  }
  for (const list of spans.values()) {
    // At a fork, send the outer branches across first. At a join, bring
    // the inner branches across first. Ordering by destination then source
    // in the opposite direction of travel handles both with distinct tracks.
    // A gutter return claims its arrival track first: its horizontal spans
    // from the gutter to its port, so members turning below it would cut
    // their final stubs across it and the stubs would read as one merged
    // join. With the return highest, crossings stay on long verticals where
    // bridge gaps read as crossings, never on the short arrival stubs.
    const trackOrder = ({ edge, which }) => {
      if (which === "in") return [-2, 0, 0];
      if (which !== "mid") return [0, 0, 0];
      const direction = Math.sign(edge.x2 - edge.x1);
      return [direction, -direction * edge.x2, -direction * edge.x1];
    };
    list.sort((a, b) => {
      const [directionA, targetA, sourceA] = trackOrder(a);
      const [directionB, targetB, sourceB] = trackOrder(b);
      return directionA - directionB || targetA - targetB || sourceA - sourceB
        || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0);
    });
    list.forEach((span, index) => {
      span.edge[`${span.which}Track`] = index;
    });
  }
  return spans;
}

function drawCausalEdges(layout, boxes, geometry) {
  const svg = document.getElementById("timeline-edges");
  svg.replaceChildren();
  const defs = makeSvg("defs");
  const marker = makeSvg("marker", {
    id: "timeline-arrow", viewBox: "0 0 12 12", refX: 10, refY: 6,
    markerWidth: 9, markerHeight: 9, orient: "auto-start-reverse",
    markerUnits: "userSpaceOnUse",
  });
  marker.append(makeSvg("path", { class: "edge-arrowhead", d: "M0,0 L12,6 L0,12 z" }));
  defs.append(marker);
  svg.append(defs);

  const edges = geometry.edges;
  const cards = geometry.cards || new Map();
  const gutterTrackX = (edge) => {
    const count = geometry.gutterTracks[edge.gutter];
    const left = edge.gutter === 0
      ? CANVAS_PAD
      : geometry.columnX[edge.gutter - 1] + geometry.nodeWidth;
    const width = geometry.gutterWidths[edge.gutter];
    const stride = count ? (width - 16) / count : 0;
    return Math.round(left + 8 + stride * edge.verticalIndex + stride / 2);
  };
  const trackY = (gap, index) => Math.round(geometry.gapStart.get(gap) + 12
    + (index || 0) * TRACK_STEP);

  const routes = edges.map((edge) => {
    const source = boxes.get(edge.from);
    const target = boxes.get(edge.to);
    const x1 = Math.round(source.left + source.width / 2 + edge.offsetOut);
    const y1 = Math.round(source.top + source.height);
    const x2 = Math.round(target.left + target.width / 2 + edge.offsetIn);
    const y2 = Math.round(target.top - 4);
    const segments = [];
    const pushV = (x, ya, yb) => {
      if (Math.abs(yb - ya) < 0.5) return;
      segments.push({ x1: x, y1: ya, x2: x, y2: yb, vertical: true });
    };
    const pushH = (y, xa, xb) => {
      if (Math.abs(xb - xa) < 0.5) return;
      segments.push({ x1: xa, y1: y, x2: xb, y2: y, vertical: false });
    };
    let gutterX = null;
    let outTrackY = null;
    let inTrackY = null;
    if (edge.routeKind === "direct"
        || ((edge.routeKind === "local" || edge.routeKind === "long") && x1 === x2)) {
      pushV(x1, y1, y2);
    } else if (edge.routeKind === "local" || edge.routeKind === "long") {
      const y = trackY(edge.hGap, edge.midTrack);
      outTrackY = y;
      pushV(x1, y1, y);
      pushH(y, x1, x2);
      pushV(x2, y, y2);
    } else {
      const yOut = trackY(edge.gapOut, edge.outTrack);
      const yIn = trackY(edge.gapIn, edge.inTrack);
      const gx = gutterTrackX(edge);
      gutterX = gx;
      outTrackY = yOut;
      inTrackY = yIn;
      pushV(x1, y1, yOut);
      pushH(yOut, x1, gx);
      pushV(gx, yOut, yIn);
      pushH(yIn, gx, x2);
      pushV(x2, yIn, y2);
    }
    const length = segments.reduce((total, segment) => total
      + Math.abs(segment.x2 - segment.x1) + Math.abs(segment.y2 - segment.y1), 0);
    return {
      edge, x1, y1, x2, y2, segments, gutterX, outTrackY, inTrackY,
      bendCount: Math.max(0, segments.length - 1), length,
      bridges: [],
    };
  });

  // Crossings: a vertical run crossing another relationship's horizontal run
  // is bridged, so it can never read as a fork or join.
  let bridgeCount = 0;
  const crossingPoints = [];
  for (const route of routes) {
    for (const segment of route.segments) {
      if (!segment.vertical) continue;
      const low = Math.min(segment.y1, segment.y2);
      const high = Math.max(segment.y1, segment.y2);
      const values = [];
      for (const other of routes) {
        if (other === route) continue;
        for (const horizontal of other.segments) {
          if (horizontal.vertical) continue;
          const left = Math.min(horizontal.x1, horizontal.x2);
          const right = Math.max(horizontal.x1, horizontal.x2);
          if (!(segment.x1 > left + 1 && segment.x1 < right - 1)) continue;
          if (!(horizontal.y1 > low + 4 && horizontal.y1 < high - 4)) continue;
          values.push({ x: segment.x1, y: Math.round(horizontal.y1), segment });
        }
      }
      values.sort((a, b) => a.y - b.y);
      const merged = [];
      for (const value of values) {
        if (merged.length
            && Math.abs(value.y - merged[merged.length - 1].y) < BRIDGE_HALF_GAP * 2 + 2) {
          continue;
        }
        merged.push(value);
      }
      for (const value of merged) {
        if (route.bridges.some((bridge) => bridge.x === value.x && bridge.y === value.y)) {
          continue;
        }
        route.bridges.push({
          x: value.x, y: value.y,
          top: Math.max(low + 1, value.y - BRIDGE_HALF_GAP),
          bottom: Math.min(high - 1, value.y + BRIDGE_HALF_GAP),
          segment,
        });
        bridgeCount += 1;
        crossingPoints.push({ x: value.x, y: value.y });
      }
    }
  }

  for (const route of routes) {
    const parts = [];
    if (!route.segments.length) {
      parts.push(`M ${route.x1} ${route.y1} V ${route.y2}`);
    } else {
      parts.push(`M ${route.segments[0].x1} ${route.segments[0].y1}`);
      for (const segment of route.segments) {
        if (!segment.vertical) {
          parts.push(`H ${segment.x2}`);
          continue;
        }
        const bridges = route.bridges
          .filter((bridge) => bridge.segment === segment)
          .sort((a, b) => (segment.y2 >= segment.y1 ? a.y - b.y : b.y - a.y));
        for (const bridge of bridges) {
          const top = Math.min(segment.y2, segment.y1) + 1 <= bridge.top
            ? bridge.top : null;
          const bottom = Math.max(segment.y2, segment.y1) - 1 >= bridge.bottom
            ? bridge.bottom : null;
          if (top === null || bottom === null) continue;
          if (segment.y2 >= segment.y1) {
            parts.push(`V ${top}`, `M ${segment.x1} ${bottom}`);
          } else {
            parts.push(`V ${bottom}`, `M ${segment.x1} ${top}`);
          }
        }
        parts.push(`V ${segment.y2}`);
      }
    }
    const path = makeSvg("path", {
      class: "edge-path",
      d: parts.join(" "),
      "data-from": route.edge.from,
      "data-to": route.edge.to,
      "data-kind": route.edge.routeKind,
      "data-gutter": route.edge.gutter,
      tabindex: "0",
      role: "img",
      "aria-label": `Directed connector from ${route.edge.from} to ${route.edge.to}`,
      "marker-end": "url(#timeline-arrow)",
    });
    const emphasis = (active) => {
      path.classList.toggle("edge-trace", active);
      for (const id of [route.edge.from, route.edge.to]) {
        const card = cards.get(id);
        if (card) card.classList.toggle("node-trace", active);
      }
      window.__orchTest.tracedEdge = active
        ? { from: route.edge.from, to: route.edge.to } : null;
    };
    path.addEventListener("mouseenter", () => emphasis(true));
    path.addEventListener("mouseleave", () => emphasis(false));
    path.addEventListener("focus", () => emphasis(true));
    path.addEventListener("blur", () => emphasis(false));
    svg.append(path);
    route.path = path;
  }

  const arrivalPorts = {};
  const departurePorts = {};
  for (const route of routes) {
    if (!arrivalPorts[route.edge.to]) arrivalPorts[route.edge.to] = [];
    arrivalPorts[route.edge.to].push(route.x2);
    if (!departurePorts[route.edge.from]) departurePorts[route.edge.from] = [];
    departurePorts[route.edge.from].push(route.x1);
  }
  const plainSegments = (route) => route.segments.map((segment) => ({
    x1: segment.x1, y1: segment.y1, x2: segment.x2, y2: segment.y2,
    vertical: segment.vertical,
  }));
  window.__orchTest.edgeCount = edges.length;
  window.__orchTest.arrowCount = routes.length;
  window.__orchTest.edgeEndpoints = routes.map((route) => {
    const box = route.path.getBBox();
    return {
      from: route.edge.from, to: route.edge.to,
      x1: box.x, x2: box.x + box.width, y1: box.y, y2: box.y + box.height,
    };
  });
  window.__orchTest.edgeRouting = {
    nodeWidth: geometry.nodeWidth,
    canvas: { width: geometry.canvasWidth, height: geometry.canvasHeight },
    trackStep: TRACK_STEP,
    portStep: PORT_STEP,
    arrowWidth: 9,
    boxes: Object.fromEntries([...boxes.entries()].map(([id, value]) => [id, { ...value, id }])),
    arrivalPorts,
    departurePorts,
    bridgeCount,
    crossings: crossingPoints,
    edges: routes.map((route) => ({
      from: route.edge.from, to: route.edge.to,
      kind: route.edge.routeKind,
      start: { x: route.x1, y: route.y1 },
      end: { x: route.x2, y: route.y2 },
      gutterX: route.gutterX,
      outTrackY: route.outTrackY,
      inTrackY: route.inTrackY,
      bendCount: route.bendCount,
      length: route.length,
      segments: plainSegments(route),
      horizontal: route.segments.filter((segment) => !segment.vertical).map(
        (segment) => ({ y: segment.y1, x1: segment.x1, x2: segment.x2 })),
      bridges: route.bridges.map((item) => ({
        x: item.x, y: item.y, top: item.top, bottom: item.bottom,
      })),
      d: route.path.getAttribute("d"),
      marker: route.path.getAttribute("marker-end"),
    })),
  };
}

function hasSelectedNodeText(container) {
  const selection = window.getSelection();
  return Boolean(selection && !selection.isCollapsed
    && (container.contains(selection.anchorNode) || container.contains(selection.focusNode)));
}

function refreshTimeline(status) {
  const timeline = document.getElementById("timeline");
  if (timeline.dataset.runId === status.run.id && hasSelectedNodeText(timeline)) return;
  renderTimeline(status);
}

function renderTimeline(status) {
  const timeline = document.getElementById("timeline");
  const canvas = document.getElementById("timeline-canvas");
  const scroll = document.getElementById("timeline-scroll");
  const savedScroll = { top: scroll.scrollTop, left: scroll.scrollLeft };
  const active = document.activeElement && document.activeElement.closest
    ? document.activeElement.closest("[data-node-id]") : null;
  const focusedNodeId = active ? active.dataset.nodeId : null;
  timeline.dataset.runId = status.run.id;
  timeline.replaceChildren();
  canvas.style.width = "0px";
  canvas.style.height = "0px";
  const nodes = status.nodes || [];
  if (!nodes.length) {
    const empty = document.createElement("li");
    empty.className = "timeline-empty";
    empty.textContent = "No actual stage evidence is available yet.";
    timeline.append(empty);
    canvas.style.width = "100%";
    canvas.style.height = "140px";
    renderNodeDetail(null, status);
    window.__orchTest.spineIds = [];
    window.__orchTest.primaryEndpointId = null;
    return;
  }
  const layout = measureCausalLayout(nodes, status.current_node_id);
  if (!state.selectedNodeId || !nodeById(nodes, state.selectedNodeId)) {
    state.selectedNodeId = status.current_node_id || nodes[nodes.length - 1].id;
  }
  const selected = nodeById(nodes, state.selectedNodeId) || nodeById(nodes, status.current_node_id);
  if (selected) state.selectedNodeId = selected.id;
  state.pinnedNode = selected && selected.id !== status.current_node_id ? selected : null;
  const feedbackObservation = status.testing_feedback || null;
  const gateNodeId = feedbackObservation && feedbackObservation.context
    ? feedbackObservation.context.node_id : null;

  const nextAction = (status.actions || []).find((action) => action.id === "next");
  const nowMs = state.clock();
  const rowNodes = [...layout.rows.keys()].sort((a, b) => a - b)
    .map((rank) => layout.rows.get(rank));
  const edges = collectCausalEdges(layout, nodes);
  const outgoingByNode = new Map();
  const incomingByNode = new Map();
  for (const edge of edges) {
    if (!outgoingByNode.has(edge.from)) outgoingByNode.set(edge.from, []);
    outgoingByNode.get(edge.from).push(edge);
    if (!incomingByNode.has(edge.to)) incomingByNode.set(edge.to, []);
    incomingByNode.get(edge.to).push(edge);
  }
  const degreeValues = [
    ...[...outgoingByNode.values()].map((list) => list.length),
    ...[...incomingByNode.values()].map((list) => list.length),
  ];
  const maxDegree = degreeValues.length ? Math.max(...degreeValues) : 0;
  const nodeWidth = Math.max(NODE_WIDTH, (maxDegree + 1) * PORT_STEP + 8);
  canvas.style.setProperty("--node-width", `${nodeWidth}px`);
  const columnValues = [...layout.columns.values()];
  const minColumn = Math.min(0, ...columnValues);
  const maxColumn = Math.max(0, ...columnValues);
  const columnCount = maxColumn - minColumn + 1;
  // Classify routes with ordinary column gaps first. Whether a vertical
  // corridor intersects a node depends on its column/port, not unused gutter
  // capacity. Reserve tracks only for edges that actually need a gutter;
  // counting all historical edges pushes the spine arbitrarily far right.
  const gutterTracks = new Array(columnCount + 1).fill(0);
  let gutterWidths = new Array(columnCount + 1).fill(COLUMN_GAP);
  const columnX = [];
  let cursorX;
  const positionColumns = () => {
    columnX.length = 0;
    cursorX = CANVAS_PAD + gutterWidths[0];
    for (let index = 0; index < columnCount; index += 1) {
      columnX.push(cursorX);
      cursorX += nodeWidth + gutterWidths[index + 1];
    }
  };
  positionColumns();
  const routingGeometry = { columnX, nodeWidth, minColumn, columnCount };
  planCausalRoutes(layout, nodes, edges, routingGeometry);
  for (const edge of edges) {
    if (edge.routeKind !== "gutter") continue;
    edge.verticalIndex = gutterTracks[edge.gutter];
    gutterTracks[edge.gutter] += 1;
  }
  gutterWidths = gutterTracks.map((count) => (
    count ? Math.max(COLUMN_GAP, count * TRACK_STEP + 16) : COLUMN_GAP));
  positionColumns();
  // Refresh port coordinates after necessary track space has been allocated.
  // Relative node-column order is unchanged, so corridor classification is stable.
  planCausalRoutes(layout, nodes, edges, routingGeometry);
  // Only relationships with a horizontal segment claim a gap track, so a
  // straight aligned connector never inflates an unrelated gap.
  const gapSpans = assignRouteTracks(layout, edges);
  const gapHeights = new Map();
  for (const rank of layout.rows.keys()) {
    if (!layout.rows.has(rank + 1)) continue;
    const count = (gapSpans.get(rank) || []).length;
    gapHeights.set(rank, Math.max(ROW_GAP,
      EDGE_GAP_PAD + Math.max(0, count - 1) * TRACK_STEP));
  }
  const availableWidth = Math.max(320, scroll.clientWidth - 2);
  const canvasWidth = Math.max(cursorX + CANVAS_PAD, availableWidth);
  canvas.style.width = `${canvasWidth}px`;

  const cards = new Map();
  const items = new Map();
  nodes.forEach((node, index) => {
    const item = document.createElement("li");
    item.className = `timeline-node node-${node.state}`;
    item.dataset.nodeId = node.id;
    item.dataset.state = node.state;
    item.dataset.kind = node.kind;
    item.dataset.depth = String(layout.ranks.get(node.id));
    item.dataset.lane = String(layout.columns.get(node.id));
    item.dataset.predecessorIds = (node.predecessor_ids || []).join(",");
    item.style.setProperty("--node-depth", String(layout.ranks.get(node.id)));
    if (layout.spine.has(node.id)) item.classList.add("node-spine");
    if (!Array.isArray(node.predecessor_ids)) item.classList.add("node-legacy");
    else if ((node.predecessor_ids || []).length === 0 && node.kind !== "placeholder") {
      item.classList.add("node-legacy");
    }
    if (node.kind === "placeholder") item.classList.add("node-unlinked");
    if (status.current_node_id === node.id) item.classList.add("current");
    if (gateNodeId === node.id) item.classList.add("node-gate");
    if (selected && selected.id === node.id) item.classList.add("selected");
    const offSpine = node.kind !== "placeholder" && layout.linked.has(node.id)
      && !layout.spine.has(node.id);
    const activeBranch = offSpine && !TERMINAL_STATES.has(node.state);
    if (offSpine) item.classList.add("node-off-path");
    if (activeBranch) item.classList.add("node-active-branch");

    const card = document.createElement("div");
    card.className = "node-card";
    card.tabIndex = 0;
    card.setAttribute("role", "button");
    card.setAttribute("aria-pressed", String(Boolean(selected && selected.id === node.id)));
    card.setAttribute("aria-label", `${node.stage} ${String(node.state).replaceAll("_", " ")}, select to inspect`);
    const label = document.createElement("span");
    label.className = "node-label";
    const stateText = gateNodeId === node.id
      ? "awaiting human testing" : String(node.state).replaceAll("_", " ");
    label.textContent = `${node.stage} — ${stateText}`;
    const meta = document.createElement("span");
    meta.className = "node-meta";
    meta.textContent = `${node.kind} · ${node.attempt_id ? `attempt ${node.attempt_id}` : "stage visit"} · started ${localTime(node.started_at)} · ended ${localTime(node.completed_at)}`;
    const relation = document.createElement("span");
    relation.className = "node-relation";
    relation.textContent = relationLabel(node, index, nodes, layout.parents.get(node.id),
      { offSpine, active: activeBranch });
    card.append(label, meta, relation);

    const elapsed = describeElapsed(node, nowMs);
    if (elapsed) {
      const elapsedRow = document.createElement("span");
      elapsedRow.className = "node-elapsed";
      elapsedRow.textContent = `Elapsed: ${elapsed}`;
      card.append(elapsedRow);
    } else {
      const stamp = document.createElement("span");
      stamp.className = "node-elapsed planner-stamps";
      stamp.textContent = "Planner timestamps only; no elapsed counter";
      card.append(stamp);
    }

    if (gateNodeId !== node.id && selected && selected.id === node.id
        && node.id === status.current_node_id
        && node.state !== "human_required"
        && !TERMINAL_STATES.has(node.state) && nextAction && nextAction.enabled) {
      const nextButton = document.createElement("button");
      nextButton.type = "button";
      nextButton.id = "next-button";
      nextButton.className = "node-next";
      nextButton.textContent = "Next";
      nextButton.title = nextAction.reason || "Run one normal orch next action";
      nextButton.addEventListener("click", (event) => {
        event.stopPropagation();
        nextActionClick();
      });
      card.append(nextButton);
    }

    card.addEventListener("click", (event) => {
      if (event.detail > 0 && hasSelectedNodeText(card)) return;
      selectNode(node);
    });
    card.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        selectNode(node);
      }
    });
    item.append(card);
    timeline.append(item);
    cards.set(node.id, card);
    items.set(node.id, item);
  });

  const rowHeights = new Map();
  for (const rank of layout.rows.keys()) {
    let height = 0;
    for (const node of layout.rows.get(rank)) {
      height = Math.max(height, items.get(node.id).offsetHeight);
    }
    rowHeights.set(rank, Math.max(84, height));
  }
  const orderedRanks = [...layout.rows.keys()].sort((a, b) => a - b);
  const rowY = new Map();
  const gapStart = new Map();
  let y = CANVAS_PAD;
  for (const rank of orderedRanks) {
    rowY.set(rank, y);
    y += rowHeights.get(rank);
    if (layout.rows.has(rank + 1)) {
      gapStart.set(rank, y);
      y += gapHeights.get(rank) || ROW_GAP;
    }
  }
  const positions = new Map();
  const boxes = new Map();
  for (const node of nodes) {
    const column = layout.columns.get(node.id) - minColumn;
    const left = columnX[column];
    const top = rowY.get(layout.ranks.get(node.id));
    positions.set(node.id, { left, top });
    boxes.set(node.id, {
      left, top, width: nodeWidth,
      height: items.get(node.id).offsetHeight,
    });
  }
  for (const [id, position] of positions.entries()) {
    const item = items.get(id);
    item.style.left = `${position.left}px`;
    item.style.top = `${position.top}px`;
  }
  const canvasHeight = Math.max(160, y + CANVAS_PAD);
  canvas.style.height = `${canvasHeight}px`;
  const svg = document.getElementById("timeline-edges");
  svg.setAttribute("viewBox", `0 0 ${canvasWidth} ${canvasHeight}`);
  drawCausalEdges(layout, boxes, {
    edges, gapStart, gutterWidths, gutterTracks,
    columnX, minColumn, columnCount, nodeWidth, canvasWidth, canvasHeight,
    cards,
  });

  const banner = document.getElementById("history-banner");
  banner.hidden = !state.pinnedNode;
  if (state.pinnedNode) {
    text(document.getElementById("history-label"),
      `Pinned historical view: ${state.pinnedNode.stage} (${state.pinnedNode.state}); refresh does not follow the current node.`);
  }
  renderNodeDetail(selected, status);
  // Preserve the operator's viewport and focus across rebuilds. Only an
  // explicit navigation action may move the timeline.
  scroll.scrollTop = savedScroll.top;
  scroll.scrollLeft = savedScroll.left;
  if (focusedNodeId && items.has(focusedNodeId)) {
    cards.get(focusedNodeId).focus({ preventScroll: true });
  }
  window.__orchTest.selectedNodeId = state.selectedNodeId;
  window.__orchTest.spineIds = [...layout.spineIds];
  window.__orchTest.primaryEndpointId = layout.endpoint ? layout.endpoint.id : null;
  window.__orchTest.laneById = Object.fromEntries([...layout.columns.entries()]);
  window.__orchTest.nodePositions = Object.fromEntries([...positions.entries()].map(([id, value]) => [id, { ...value }]));
}

function selectNode(node) {
  if (!node) return;
  if (state.selectedNodeId !== node.id) {
    state.outputRequestToken += 1;
    state.outputViewer = null;
    document.getElementById("node-output-viewer").hidden = true;
  }
  state.selectedNodeId = node.id;
  if (state.status) renderTimeline(state.status);
}

function scrollCurrentIntoView() {
  const id = state.selectedNodeId;
  if (!id) return;
  const element = document.querySelector(`[data-node-id="${CSS.escape(id)}"]`);
  if (!element) return;
  const scroll = document.getElementById("timeline-scroll");
  const itemRect = element.getBoundingClientRect();
  const areaRect = scroll.getBoundingClientRect();
  if (itemRect.top < areaRect.top) scroll.scrollTop -= areaRect.top - itemRect.top;
  else if (itemRect.bottom > areaRect.bottom) {
    scroll.scrollTop += itemRect.bottom - areaRect.bottom;
  }
  if (itemRect.left < areaRect.left) scroll.scrollLeft -= areaRect.left - itemRect.left;
  else if (itemRect.right > areaRect.right) {
    scroll.scrollLeft += itemRect.right - areaRect.right;
  }
}

function feedbackKey(context, runId) {
  if (!context) return null;
  const run = runId || (state.run ? state.run.id : "");
  return [run, context.node_id, context.visit_id, context.candidate_sha, context.cycle].join("|");
}

function isFeedbackGateNode(node, status) {
  const observation = status && status.testing_feedback;
  if (!observation || !observation.context || !node) return false;
  if (observation.context.node_id !== node.id) return false;
  if (observation.context.visit_id && node.visit_id
      && observation.context.visit_id !== node.visit_id) return false;
  return true;
}

function nodeAcceptsInput(node, status) {
  if (!node || !status) return false;
  if (isFeedbackGateNode(node, status)) return true;
  if (node.id !== status.current_node_id) return false;
  // A human-required node without an authoritative current-gate projection must
  // not fall back to planner chat, Approve or Next controls.
  if (node.state === "human_required") return false;
  return isPlannerNode(node);
}

function renderNodeDetail(node, status) {
  const title = document.getElementById("node-detail-title");
  const meta = document.getElementById("node-detail-meta");
  const activity = document.getElementById("node-activity");
  const output = document.getElementById("node-output");
  const viewer = document.getElementById("node-output-viewer");
  activity.replaceChildren();
  output.replaceChildren();
  const interaction = document.getElementById("interaction");
  if (!node) {
    text(title, "Node activity");
    text(meta, "Select a node to inspect its activity.");
    interaction.hidden = true;
    viewer.hidden = true;
    state.outputViewer = null;
    return;
  }
  if (state.outputViewer && state.outputViewer.nodeId !== node.id) {
    state.outputViewer = null;
    viewer.hidden = true;
    state.outputRequestToken += 1;
  }
  text(title, `${node.stage} — ${String(node.state).replaceAll("_", " ")}`);
  const elapsed = describeElapsed(node, state.clock());
  const pieces = [
    `Kind: ${node.kind}`,
    `Visit: ${node.visit_id}`,
    `Started: ${localTime(node.started_at)}`,
    `Ended: ${localTime(node.completed_at)}`,
  ];
  if (elapsed) pieces.push(`Elapsed: ${elapsed}`);
  else pieces.push("Planner session: start and end timestamps only");
  text(meta, pieces.join(" · "));

  const rows = (status.agent_activity || []).filter((entry) => {
    if (!entry) return false;
    if (node.attempt_id && entry.attempt_id) return entry.attempt_id === node.attempt_id;
    return Boolean(node.stage) && String(entry.logical_id || "").toUpperCase() === String(node.stage).toUpperCase();
  });
  if (rows.length === 0) {
    const row = document.createElement("div");
    row.className = "activity-row";
    row.textContent = "No retained agent activity is evidenced for this node.";
    activity.append(row);
  }
  for (const entry of rows) {
    const row = document.createElement("div");
    row.className = "activity-row";
    row.textContent = `${entry.logical_id || node.stage}: ${entry.status || "unknown"} · started ${localTime(entry.started_at)} · ended ${localTime(entry.completed_at)}`;
    activity.append(row);
  }
  const refs = node.output_refs || [];
  if (refs.length === 0) {
    const row = document.createElement("div");
    row.className = "output-ref";
    row.textContent = "No recorded Markdown output is available for this node.";
    output.append(row);
  }
  for (const ref of refs) {
    const row = document.createElement("div");
    row.className = "output-ref";
    const button = document.createElement("button");
    button.type = "button";
    button.className = "output-open";
    button.dataset.outputPath = ref.path;
    button.textContent = `Open recorded output: ${String(ref.path).split(/[\\/]/).pop()}`;
    button.title = `${ref.path} (sha256 ${String(ref.sha256).slice(0, 12)}…)`;
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      openNodeOutput(node, ref);
    });
    row.append(button);
    const hash = document.createElement("span");
    hash.className = "output-hash";
    hash.textContent = ` sha256 ${String(ref.sha256).slice(0, 12)}…`;
    row.append(hash);
    output.append(row);
  }

  const gate = isFeedbackGateNode(node, status);
  const plannerInteractive = !gate && node.id === status.current_node_id
    && !(node.state === "human_required") && isPlannerNode(node);
  const interactive = gate || plannerInteractive;
  interaction.hidden = !interactive;
  window.__orchTest.interactionVisible = interactive;
  const historyNote = document.getElementById("feedback-history-note");
  historyNote.hidden = true;
  if (gate) {
    renderFeedback(node, status);
  } else {
    document.getElementById("feedback-panel").hidden = true;
  }
  document.getElementById("planner-panel").hidden = !plannerInteractive;
  if (plannerInteractive) {
    text(document.getElementById("interaction-title"),
      `${node.stage} interaction — selected current session accepts input`);
  } else if (gate) {
    text(document.getElementById("interaction-title"),
      "Testing feedback — current human-test gate");
  }
  if (!gate && String(node.stage || "").toUpperCase() === "NOTIFY") {
    historyNote.hidden = false;
    historyNote.textContent = status.testing_feedback
      ? "Historical NOTIFY visit. This node is read-only; active feedback controls belong to the exact current human-test gate."
      : "No authoritative current human-test identity is available for this development, so this NOTIFY visit stays read-only and no feedback controls are offered.";
  }
}

function feedbackEditor() {
  return document.getElementById("feedback-editor");
}

function setFeedbackNotice(message, kind) {
  if (state.feedback) {
    state.feedback.notice = message || "";
    state.feedback.noticeKind = kind || "";
  }
  const element = document.getElementById("feedback-notice");
  element.hidden = !message;
  element.textContent = message || "";
  element.dataset.kind = kind || "";
}

function feedbackObservedHash(snapshot) {
  if (!snapshot || !snapshot.document || !snapshot.document.sha256) return null;
  return snapshot.document.sha256;
}

function feedbackVersionUnknown(snapshot) {
  // A document with no matching answer and no version metadata cannot be saved
  // safely: a null prior version would retry the same stale loop. Legacy
  // observations therefore report an honest capability gap instead of guessing.
  if (!snapshot) return true;
  if (!snapshot.document) return false;
  if (snapshot.latestVersion !== null && snapshot.latestVersion !== undefined) return false;
  if (snapshot.answer) return false;
  // A reported null means "no saved version yet"; an absent field on a legacy
  // observation means the version is genuinely unknown.
  return snapshot.versionKnown === false || snapshot.versionKnown === undefined;
}

function feedbackDraftFor(key) {
  const existing = state.feedbackDraft[key];
  if (existing) return existing;
  const draft = { text: "", dirty: false, baseHash: null, baseVersion: null, history: [] };
  state.feedbackDraft[key] = draft;
  return draft;
}

function feedbackSetConflict(visible) {
  const box = document.getElementById("feedback-conflict");
  if (!box) return;
  const snapshot = state.feedback;
  const draft = snapshot ? feedbackDraftFor(snapshot.key) : null;
  const restore = document.getElementById("feedback-restore-draft");
  if (restore) {
    restore.hidden = !(draft && draft.history && draft.history.length);
    restore.textContent = `Restore replaced draft (${draft && draft.history ? draft.history.length : 0})`;
  }
  box.hidden = !visible;
  if (!visible || !snapshot) return;
  text(document.getElementById("feedback-conflict-text"),
    `The canonical document changed outside this editor (observed hash ${String(snapshot.document && snapshot.document.sha256 || "").slice(0, 12)}…, latest saved version ${snapshot.latestVersion === null || snapshot.latestVersion === undefined ? "unknown" : snapshot.latestVersion}). Your draft is retained. Choose explicitly: keep and reapply it after review, or replace the editor with the canonical text. Nothing is overwritten automatically.`);
}

function keepFeedbackDraft() {
  const snapshot = state.feedback;
  if (!snapshot) return;
  snapshot.conflict = false;
  feedbackSetConflict(false);
  setFeedbackNotice(
    "Keeping your draft against the refreshed canonical document. Review it, then Save explicitly; Save is not submission, acceptance or approval.",
    "hint");
  updateFeedbackLabels();
}

function replaceFeedbackWithCanonical() {
  const snapshot = state.feedback;
  if (!snapshot) return;
  const draft = feedbackDraftFor(snapshot.key);
  const editor = feedbackEditor();
  const previous = editor ? editor.value : draft.text;
  if (previous !== snapshot.text) {
    draft.history = draft.history || [];
    draft.history.push({
      text: previous, baseHash: draft.baseHash, baseVersion: draft.baseVersion,
      at: new Date().toISOString(),
    });
  }
  draft.text = snapshot.text;
  draft.dirty = false;
  draft.baseHash = feedbackObservedHash(snapshot);
  draft.baseVersion = snapshot.latestVersion;
  if (editor) editor.value = snapshot.text;
  snapshot.conflict = false;
  feedbackSetConflict(false);
  setFeedbackNotice(
    "Editor replaced with the canonical document. The replaced draft stays recoverable; no version was saved, submitted or accepted.",
    "hint");
  updateFeedbackLabels();
}

function restoreFeedbackDraft() {
  const snapshot = state.feedback;
  if (!snapshot) return;
  const draft = feedbackDraftFor(snapshot.key);
  if (!draft.history || !draft.history.length) return;
  const previous = draft.history.pop();
  draft.text = previous.text;
  draft.dirty = true;
  draft.baseHash = previous.baseHash;
  draft.baseVersion = previous.baseVersion;
  const editor = feedbackEditor();
  if (editor) editor.value = previous.text;
  snapshot.conflict = true;
  feedbackSetConflict(true);
  setFeedbackNotice(
    "Your earlier draft was restored against the refreshed document. Save explicitly to write it as a new version.",
    "hint");
  updateFeedbackLabels();
}

function updateFeedbackLabels() {
  const snapshot = state.feedback;
  if (!snapshot) return;
  const context = snapshot.context || {};
  text(document.getElementById("feedback-context"),
    `Gate node ${context.node_id} · visit ${context.visit_id} · candidate ${String(context.candidate_sha || "").slice(0, 12)}… · cycle ${context.cycle}`);
  const answer = snapshot.answer;
  const delivery = answer && answer.delivery ? answer.delivery.state : "not saved";
  const version = answer ? `version ${answer.answer_version}` : "no saved version";
  const latest = snapshot.latestVersion === null || snapshot.latestVersion === undefined
    ? "unreported" : `version ${snapshot.latestVersion}`;
  const external = snapshot.externalChange
    ? ` · externally edited document; latest saved ${latest}` : "";
  const refused = answer && answer.redacted ? " · saved with configured-secret redaction" : "";
  text(document.getElementById("feedback-delivery"),
    `${version} · delivery ${delivery}${refused}${external} · saved, submitted and accepted are distinct; feedback never approves execution`);
  const saveButton = document.getElementById("feedback-save");
  const sendButton = document.getElementById("feedback-send");
  const reloadButton = document.getElementById("feedback-reload");
  const disabled = state.feedbackBusy || state.feedbackSubmitting;
  const versionUnknown = feedbackVersionUnknown(snapshot);
  const authorityUnknown = snapshot.authorityCurrent === false;
  saveButton.disabled = disabled || versionUnknown || authorityUnknown;
  sendButton.disabled = disabled || versionUnknown || authorityUnknown;
  reloadButton.disabled = disabled;
  saveButton.title = authorityUnknown
    ? "No current run authority is observed; reload or refresh before saving."
    : versionUnknown
      ? "This observation has no version metadata; reopen with a current gateway before saving."
      : "";
  window.__orchTest.feedback = snapshot.loaded ? {
    key: snapshot.key,
    context: { ...snapshot.context },
    document: snapshot.document ? { ...snapshot.document } : null,
    answer: snapshot.answer ? JSON.parse(JSON.stringify(snapshot.answer)) : null,
    text: snapshot.text,
    delivery: delivery,
    latestVersion: snapshot.latestVersion === undefined ? null : snapshot.latestVersion,
    externalChange: Boolean(snapshot.externalChange),
    conflict: Boolean(snapshot.conflict),
    versionKnown: !versionUnknown,
    authorityCurrent: !authorityUnknown,
    draft: {
      text: (state.feedbackDraft[snapshot.key] || {}).text || "",
      dirty: Boolean((state.feedbackDraft[snapshot.key] || {}).dirty),
      baseHash: (state.feedbackDraft[snapshot.key] || {}).baseHash || null,
      history: ((state.feedbackDraft[snapshot.key] || {}).history || []).length,
    },
  } : null;
}

function renderFeedback(node, status) {
  const observation = status.testing_feedback;
  const key = feedbackKey(observation.context);
  if (!state.feedback || state.feedback.key !== key) {
    state.feedback = {
      key,
      context: { ...observation.context },
      document: observation.document ? { ...observation.document } : null,
      answer: observation.answer,
      latestVersion: observation.latest_answer_version === undefined
        ? undefined : observation.latest_answer_version,
      versionReported: Object.prototype.hasOwnProperty.call(
        observation, "latest_answer_version"),
      text: "",
      loaded: false,
      loading: false,
      stale: false,
      externalChange: false,
      conflict: false,
      versionKnown: observation.latest_answer_version !== undefined
        || Boolean(observation.answer),
      authorityCurrent: runAuthorityReady(state.run ? state.run.id : null),
      notice: "",
    };
  } else {
    state.feedback.context = { ...observation.context };
    // Status is authoritative for the gate, but a newer save made by this open
    // editor must never be rolled back by an older observation or a late reply.
    if (observation.answer) {
      if (!state.feedback.answer
          || observation.answer.answer_version >= state.feedback.answer.answer_version) {
        state.feedback.answer = observation.answer;
        if (observation.document) state.feedback.document = observation.document;
      }
    }
    if (observation.latest_answer_version !== undefined) {
      const observed = observation.latest_answer_version;
      const current = state.feedback.latestVersion;
      if (observed !== null && (current === null || current === undefined
          || observed > current)) {
        state.feedback.latestVersion = observed;
      } else if (observed === null && current === undefined) {
        state.feedback.latestVersion = null;
      }
      state.feedback.versionReported = true;
      state.feedback.versionKnown = true;
    }
    if (observation.answer) state.feedback.versionKnown = true;
    if (!state.feedback.document && observation.document) {
      state.feedback.document = { ...observation.document };
    }
  }
  document.getElementById("feedback-panel").hidden = false;
  const editor = feedbackEditor();
  const draft = feedbackDraftFor(key);
  if (draft.dirty) {
    editor.value = draft.text;
  } else if (state.feedback.loaded) {
    editor.value = state.feedback.text;
  } else if (state.feedback.answer) {
    // A first paint may show the last saved answer while the canonical document
    // read is pending; the read replaces it without discarding a dirty draft.
    editor.value = state.feedback.answer.raw_response || "";
  } else {
    editor.value = "";
  }
  setFeedbackNotice(state.feedback.notice, state.feedback.noticeKind);
  feedbackSetConflict(state.feedback.conflict);
  updateFeedbackLabels();
  if (!state.feedback.loaded && !state.feedback.loading) {
    loadFeedback(key);
  }
}

function releaseSupersededFeedbackRead(key) {
  // A read superseded by a newer observation or write must release its
  // loading flag so later reads are not blocked by a discarded reply.
  if (state.feedback && state.feedback.key === key) state.feedback.loading = false;
}

async function loadFeedback(key) {
  const snapshot = state.feedback;
  if (!snapshot || snapshot.key !== key || snapshot.loading) return;
  if (!state.run) return;
  snapshot.loading = true;
  const token = state.feedbackRequestToken + 1;
  state.feedbackRequestToken = token;
  const epoch = state.feedbackEpoch;
  const runId = state.run.id;
  try {
    const response = await gateway("feedback.get", { context: snapshot.context },
      { runId, revision: null });
    if (token !== state.feedbackRequestToken || epoch !== state.feedbackEpoch
        || !state.feedback || state.feedback.key !== key) {
      releaseSupersededFeedbackRead(key);
      return;
    }
    if (!state.run || state.run.id !== runId) return;
    const result = response.result;
    const draft = feedbackDraftFor(key);
    const previousText = snapshot.text;
    snapshot.document = result.document ? { ...result.document } : null;
    snapshot.answer = result.answer || null;
    snapshot.text = result.text || "";
    // Recovery metadata is independent of whether the saved answer still
    // matches the external bytes; a null answer must not erase the version.
    const reported = Object.prototype.hasOwnProperty.call(result, "latest_answer_version");
    const reportedVersion = reported ? result.latest_answer_version : undefined;
    snapshot.versionReported = reported;
    snapshot.versionKnown = reported || Boolean(snapshot.answer);
    if (reportedVersion !== undefined && reportedVersion !== null) {
      snapshot.latestVersion = reportedVersion;
    } else if (snapshot.answer) {
      snapshot.latestVersion = snapshot.answer.answer_version;
    } else if (reported) {
      snapshot.latestVersion = null;
    } else if (snapshot.latestVersion === undefined) {
      snapshot.latestVersion = null;
    }
    const currentVersion = snapshot.answer ? snapshot.answer.answer_version : null;
    snapshot.externalChange = Boolean(snapshot.document) && !snapshot.answer
      && snapshot.latestVersion !== null && snapshot.latestVersion !== undefined;
    snapshot.loaded = true;
    snapshot.loading = false;
    snapshot.stale = false;
    // A read reports the authority of its own coherent observation. An older
    // observation without a revision is readable but cannot by itself
    // establish refreshed mutation authority.
    const authorityObserved = adoptRunAuthority(response.revision, runId, "feedback.get");
    snapshot.authorityCurrent = authorityObserved || runAuthorityReady(runId);
    const editor = feedbackEditor();
    if (draft.dirty) {
      const diverged = draft.text !== snapshot.text;
      snapshot.conflict = diverged;
      if (editor) editor.value = draft.text;
      if (diverged) {
        draft.baseHash = draft.baseHash || feedbackObservedHash(snapshot);
        feedbackSetConflict(true);
        setFeedbackNotice(
          "The canonical document changed outside this editor. Your draft is retained and has not been overwritten; choose explicitly keep or replace below.",
          "warn");
      } else if (snapshot.externalChange) {
        setFeedbackNotice(
          `The saved version no longer matches the external bytes (latest saved ${currentVersion === null ? "version " + snapshot.latestVersion : "version " + currentVersion}). Save writes your reviewed text as a new version; Reload never creates history.`,
          "warn");
      }
    } else {
      snapshot.conflict = false;
      draft.text = snapshot.text;
      if (editor) editor.value = snapshot.text;
      if (!result.document) {
        setFeedbackNotice(
          "No canonical testing-feedback document exists yet. The first save starts version 1 and is independent of model capability.",
          "hint");
      } else if (snapshot.externalChange) {
        setFeedbackNotice(
          `The canonical document changed outside this editor; the saved version (${snapshot.latestVersion}) is retained separately. Save writes the editor text as a new version after review.`,
          "warn");
      } else if (!result.answer) {
        setFeedbackNotice(
          "The canonical testing-feedback document is loaded; no version has been saved for this exact gate yet.",
          "hint");
      } else if (!reported) {
        setFeedbackNotice(
          "This observation predates version recovery metadata. The matching saved version is usable, but reopen with a current gateway before first creation or external-edit recovery.",
          "hint");
      } else {
        setFeedbackNotice("");
      }
    }
    if (feedbackVersionUnknown(snapshot)) {
      setFeedbackNotice(
        "This observation reports no latest saved version for an existing document. Saving a null prior version could repeat a stale loop, so Save and Send stay disabled until a current gateway observation is available. No version was written.",
        "warn");
    }
    feedbackSetConflict(snapshot.conflict);
    updateFeedbackLabels();
    if (!authorityObserved) {
      // Explicitly read current run authority before any dependent mutation;
      // never guess a token from the legacy observation.
      await refreshStatus();
      if (token !== state.feedbackRequestToken || epoch !== state.feedbackEpoch
          || !state.feedback || state.feedback.key !== key) {
        releaseSupersededFeedbackRead(key);
        return;
      }
      snapshot.authorityCurrent = runAuthorityReady(runId);
      if (!snapshot.authorityCurrent) {
        setFeedbackNotice(
          "No current run authority has been observed. Save and Send stay disabled until a current status observation is available; no token is guessed.",
          "warn");
      }
      updateFeedbackLabels();
    }
    window.__orchTest.feedbackLoadedKey = key;
  } catch (error) {
    if (token !== state.feedbackRequestToken || epoch !== state.feedbackEpoch
        || !state.feedback || state.feedback.key !== key) {
      releaseSupersededFeedbackRead(key);
      return;
    }
    state.feedback.loading = false;
    const code = error && error.error ? String(error.error.code) : "error";
    window.__orchTest.lastFeedbackError = code;
    const message = error && error.message ? error.message : "Testing feedback could not be read.";
    if (code === "stale_revision") {
      setFeedbackNotice(
        `${code}: ${message}. Reload the development; this editor keeps its draft and does not claim the old gate is current.`,
        "warn");
      state.feedback.stale = true;
    } else {
      setFeedbackNotice(`${code}: ${message}. No workflow change was made.`, "warn");
    }
    updateFeedbackLabels();
  }
}

async function saveFeedback() {
  const snapshot = state.feedback;
  if (!snapshot || state.feedbackBusy) return null;
  if (!state.run) return null;
  if (feedbackVersionUnknown(snapshot)) {
    setFeedbackNotice(
      "Save is unavailable: this observation has no latest saved version for an existing document. Reopen with a current gateway observation; no null-version retry is attempted.",
      "warn");
    return null;
  }
  if (snapshot.authorityCurrent === false) {
    setFeedbackNotice(
      "Save is unavailable: no current run authority is observed. Reload feedback or current status first; no token is guessed and nothing is written.",
      "warn");
    return null;
  }
  const editor = feedbackEditor();
  const value = editor ? editor.value : "";
  const expected = feedbackObservedHash(snapshot) || "0".repeat(64);
  // The prior version is context-local durable history, never merely the
  // presence of an answer whose hash happens to match the current bytes.
  const prior = snapshot.latestVersion === undefined ? null : snapshot.latestVersion;
  const epoch = state.feedbackEpoch;
  const requestId = stableRequestId("feedback.save",
    `${snapshot.key}\u0000${expected}\u0000${prior}\u0000${value}`);
  state.feedbackBusy = true;
  updateFeedbackLabels();
  try {
    const authority = await ensureRunAuthority();
    if (authority === null || epoch !== state.feedbackEpoch) {
      setFeedbackNotice(
        "Save did not start: no current run authority is observed. The draft is retained; reload before writing.",
        "warn");
      return null;
    }
    const response = await gateway("feedback.save", {
      context: snapshot.context,
      text: value,
      expected_document_sha256: expected,
      prior_answer_version: prior,
    }, { requestId, runId: state.run.id, revision: authority });
    clearRequestId("feedback.save", requestId);
    if (epoch !== state.feedbackEpoch) return null;
    if (!state.feedback || state.feedback.key !== snapshot.key) return null;
    const answer = response.result.answer;
    state.feedback.answer = answer;
    state.feedback.document = answer.document || state.feedback.document;
    state.feedback.text = value;
    state.feedback.latestVersion = answer.answer_version;
    state.feedback.versionReported = true;
    state.feedback.versionKnown = true;
    state.feedback.loaded = true;
    state.feedback.stale = false;
    state.feedback.externalChange = false;
    state.feedback.conflict = false;
    state.feedback.authorityCurrent = true;
    // A completed write is newer than any read already in flight. Invalidate
    // those observations so a late reply can never replace this save's bytes,
    // saved version or authority with an older coherent observation.
    state.feedbackRequestToken += 1;
    state.feedback.loading = false;
    const draft = feedbackDraftFor(snapshot.key);
    draft.text = value;
    draft.dirty = false;
    draft.baseHash = feedbackObservedHash(state.feedback);
    draft.baseVersion = answer.answer_version;
    feedbackSetConflict(false);
    setFeedbackNotice(
      `Saved version ${answer.answer_version} with delivery ${answer.delivery.state}. Saving is not submission, acceptance or execution approval.`,
      "ok");
    updateFeedbackLabels();
    window.__orchTest.lastFeedbackSave = {
      version: answer.answer_version,
      delivery: answer.delivery.state,
      expectedHash: expected,
      priorVersion: prior,
    };
    return answer;
  } catch (error) {
    if (epoch !== state.feedbackEpoch) return null;
    if (!state.feedback || state.feedback.key !== snapshot.key) return null;
    const code = error && error.error ? String(error.error.code) : "error";
    const message = error && error.message ? error.message : "The feedback could not be saved.";
    if (code === "stale_document" || code === "stale_revision" || code === "validation") {
      clearRequestId("feedback.save", requestId);
    }
    const draft = feedbackDraftFor(snapshot.key);
    draft.dirty = true;
    if (code === "stale_document" || code === "stale_revision") {
      state.feedback.stale = true;
      setFeedbackNotice(
        `${code}: ${message}. Reload feedback to refresh the observed hash and latest saved version; the unsaved draft is retained and nothing was approved or advanced.`,
        "warn");
    } else {
      setFeedbackNotice(`${code}: ${message}. The draft is retained; no model turn or lifecycle change occurred.`, "warn");
    }
    window.__orchTest.lastFeedbackError = code;
    updateFeedbackLabels();
    return null;
  } finally {
    state.feedbackBusy = false;
    updateFeedbackLabels();
  }
}

async function ensureFeedbackConversation(snapshot) {
  if (state.feedbackConversation
      && state.feedbackConversation.key === snapshot.key
      && state.feedbackConversation.id) {
    return state.feedbackConversation;
  }
  if (state.feedbackConversationPending
      && state.feedbackConversationPending.key === snapshot.key) {
    return state.feedbackConversationPending.promise;
  }
  if (!state.run) throw new GatewayFailure({
    category: "infrastructure", code: "not_ready", message: "No development is selected.",
  });
  const runId = state.run.id;
  const epoch = state.feedbackEpoch;
  const promise = (async () => {
    const authority = await ensureRunAuthority();
    if (authority === null) {
      throw new GatewayFailure({
        category: "conflict", code: "authority_unavailable",
        message: "No current run authority is observed, so a conversation was not started.",
      });
    }
    const signature = `${snapshot.key}\u0000${JSON.stringify(snapshot.context)}`;
    const requestId = stableRequestId("feedback.conversation.start", signature);
    const response = await gateway("conversation.start", {
      purpose: "testing_feedback",
      adapter: "codex",
      resume_id: null,
      feedback_context: snapshot.context,
    }, { requestId, runId, revision: authority });
    clearRequestId("feedback.conversation.start", requestId);
    const conversationId = response.result.conversation.id;
    // Startup is itself a run mutation. Await its post-effect authority before
    // constructing the dependent Send; never submit with the pre-start token.
    let nextAuthority = runRevisionSequence(response.revision, runId) !== null
      ? state.revision : null;
    if (nextAuthority === null) {
      await refreshStatus();
      nextAuthority = runAuthorityReady(runId) ? state.revision : null;
    }
    if (nextAuthority === null) {
      throw new GatewayFailure({
        category: "conflict", code: "authority_unavailable",
        message: "The started conversation did not report current run authority; Send was not attempted.",
      });
    }
    // Cache only the conversation identity. Run authority is never cached
    // here: every later Save, Submit or Reload advances or re-observes it, and
    // each Send must carry the latest authority for the selected run.
    const conversation = { key: snapshot.key, id: conversationId };
    if (epoch === state.feedbackEpoch && state.run && state.run.id === runId) {
      state.feedbackConversation = conversation;
    }
    return conversation;
  })();
  state.feedbackConversationPending = { key: snapshot.key, promise };
  try {
    return await promise;
  } finally {
    if (state.feedbackConversationPending
        && state.feedbackConversationPending.promise === promise) {
      state.feedbackConversationPending = null;
    }
  }
}

async function sendFeedback() {
  const snapshot = state.feedback;
  if (!snapshot || state.feedbackSubmitting) return;
  if (!state.run) return;
  if (feedbackVersionUnknown(snapshot)) {
    setFeedbackNotice(
      "Send is unavailable: no latest saved version is reported for the existing document, so an exact durable version cannot be bound. Reopen with a current gateway observation; nothing was sent.",
      "warn");
    return;
  }
  if (snapshot.authorityCurrent === false) {
    setFeedbackNotice(
      "Send is unavailable: no current run authority is observed. Reload feedback or current status first; nothing was sent and no token is guessed.",
      "warn");
    return;
  }
  const epoch = state.feedbackEpoch;
  state.feedbackSubmitting = true;
  updateFeedbackLabels();
  try {
    const editor = feedbackEditor();
    const value = editor ? editor.value : "";
    // Send after external divergence must never deliver the older matching
    // bytes; changed text is saved as a new version first, then only that exact
    // version is submitted.
    const changed = !snapshot.answer || snapshot.externalChange
      || value !== snapshot.answer.raw_response;
    if (changed) {
      const saved = await saveFeedback();
      if (epoch !== state.feedbackEpoch) return;
      if (!saved) return;
    }
    const answer = state.feedback.answer;
    if (!answer) {
      setFeedbackNotice("Save the feedback before sending it.", "warn");
      return;
    }
    let conversation;
    try {
      conversation = await ensureFeedbackConversation(state.feedback);
    } catch (error) {
      if (epoch !== state.feedbackEpoch) return;
      const code = error && error.error ? String(error.error.code) : "error";
      const message = error && error.message ? error.message : "No testing-feedback conversation is available.";
      setFeedbackNotice(
        `${code}: ${message}. Version ${answer.answer_version} remains saved; Send did not start a conversation and did not claim a submission.`,
        "warn");
      window.__orchTest.lastFeedbackError = code;
      return;
    }
    if (epoch !== state.feedbackEpoch) return;
    // Always submit with the latest authoritative revision for the selected
    // run. On first Send this is the post-start authority adopted from the
    // startup reply; on a reused conversation it reflects every later Save,
    // Submit or Reload. Authority adoption never rolls backwards.
    const submitAuthority = runAuthorityReady(state.run.id) ? state.revision : null;
    if (!submitAuthority) {
      setFeedbackNotice(
        `No current run authority is observed after conversation startup. Version ${answer.answer_version} remains saved and no submission was attempted.`,
        "warn");
      return;
    }
    const submitRequestId = stableRequestId("feedback.submit",
      `${snapshot.key}\u0000${answer.answer_version}\u0000${conversation.id}`);
    try {
      const response = await gateway("feedback.submit", {
        context: state.feedback.context,
        answer_version: answer.answer_version,
        conversation_id: conversation.id,
      }, { requestId: submitRequestId, runId: state.run.id, revision: submitAuthority });
      clearRequestId("feedback.submit", submitRequestId);
      if (epoch !== state.feedbackEpoch) return;
      if (!state.feedback || state.feedback.key !== snapshot.key) return;
      const result = response.result;
      if (result.answer) {
        state.feedback.answer = result.answer;
        state.feedback.latestVersion = result.answer.answer_version;
        if (result.answer.document) state.feedback.document = result.answer.document;
      }
      state.feedback.authorityCurrent = true;
      // The submission result is newer than any read in flight; discard those
      // observations so a late reply cannot revert the delivery label.
      state.feedbackRequestToken += 1;
      state.feedback.loading = false;
      if (!result.conversation) {
        setFeedbackNotice(
          `Version ${result.answer.answer_version} remains saved; no usable conversation accepted it. It is not submitted, accepted or approved.`,
          "warn");
      } else {
        setFeedbackNotice(
          `Version ${result.answer.answer_version} submitted to the testing-feedback planner conversation. Submitted is not accepted; no delivery acceptance, approval, next action or repair dispatch occurred.`,
          "ok");
      }
      window.__orchTest.lastFeedbackSubmit = {
        version: result.answer.answer_version,
        delivery: result.answer.delivery.state,
        conversation: result.conversation ? result.conversation.id : null,
        answerVersion: answer.answer_version,
      };
      updateFeedbackLabels();
    } catch (error) {
      if (epoch !== state.feedbackEpoch) return;
      const code = error && error.error ? String(error.error.code) : "error";
      const message = error && error.message ? error.message : "The feedback could not be submitted.";
      if (code === "stale_revision" || code === "stale_document"
          || code === "input_busy" || code === "validation") {
        clearRequestId("feedback.submit", submitRequestId);
      }
      if (code === "input_busy") {
        setFeedbackNotice(
          `input_busy: ${message}. Version ${answer.answer_version} remains saved and unchanged; no concurrent turn is promised.`,
          "warn");
      } else if (code === "stale_revision" || code === "stale_document") {
        // A stale submission is no longer eligible; refresh observation rather
        // than replaying the old version against changed bytes.
        setFeedbackNotice(
          `${code}: ${message}. Reload feedback to refresh the hash and version; the saved version and draft are retained and nothing was approved or advanced.`,
          "warn");
      } else {
        setFeedbackNotice(`${code}: ${message}. The saved version is unchanged.`, "warn");
      }
      window.__orchTest.lastFeedbackError = code;
      updateFeedbackLabels();
    }
  } finally {
    if (epoch === state.feedbackEpoch) {
      state.feedbackSubmitting = false;
      updateFeedbackLabels();
    }
  }
}

async function reloadFeedback() {
  const snapshot = state.feedback;
  if (!snapshot) return;
  // Invalidate every outstanding older read, save or submit result; a late
  // reply for the previous observation can never populate this editor.
  state.feedbackEpoch += 1;
  state.feedbackRequestToken += 1;
  state.feedbackSubmitting = false;
  state.feedbackBusy = false;
  snapshot.loaded = false;
  snapshot.loading = false;
  snapshot.stale = false;
  await loadFeedback(snapshot.key);
  // Reload must recover run authority as well as document hash and latest
  // version. If the read itself was legacy, read current status explicitly.
  if (state.run && state.feedback === snapshot
      && !runAuthorityReady(state.run.id)) {
    await refreshStatus();
    if (state.feedback === snapshot) {
      snapshot.authorityCurrent = runAuthorityReady(state.run.id);
      updateFeedbackLabels();
    }
  }
}

function showOutputViewerMessage(message) {
  const viewer = document.getElementById("node-output-viewer");
  viewer.hidden = false;
  const error = document.getElementById("node-output-message");
  error.hidden = false;
  error.textContent = message;
  document.getElementById("node-output-content").replaceChildren();
  document.getElementById("node-output-meta").textContent = "";
}

async function openNodeOutput(node, ref) {
  if (!state.run || !ref || !ref.path) return;
  const token = state.outputRequestToken + 1;
  state.outputRequestToken = token;
  const runId = state.run.id;
  const nodeId = node.id;
  const viewer = document.getElementById("node-output-viewer");
  viewer.hidden = false;
  document.getElementById("node-output-message").hidden = true;
  document.getElementById("node-output-content").replaceChildren();
  text(document.getElementById("node-output-title"), `Recorded output for ${node.stage}`);
  text(document.getElementById("node-output-meta"), `${ref.path} · sha256 ${String(ref.sha256)}`);
  try {
    const response = await gateway("node.output.read", {
      node_id: nodeId,
      document: { path: ref.path, sha256: ref.sha256 },
    }, { runId, revision: null });
    if (token !== state.outputRequestToken || !state.run || state.run.id !== runId
        || state.selectedNodeId !== nodeId) return;
    const result = response.result;
    state.outputViewer = { nodeId, runId, path: result.document.path };
    const html = await postMarkdown(result.text);
    if (token !== state.outputRequestToken || !state.run || state.run.id !== runId
        || state.selectedNodeId !== nodeId) return;
    document.getElementById("node-output-content").innerHTML = html;
    document.getElementById("node-output-message").hidden = true;
    text(document.getElementById("node-output-meta"),
      `${result.document.path} · sha256 ${result.document.sha256} · read-only`);
  } catch (error) {
    if (token !== state.outputRequestToken || !state.run || state.run.id !== runId
        || state.selectedNodeId !== nodeId) return;
    const code = error && error.error ? String(error.error.code) : "error";
    const message = error && error.message ? error.message : "The recorded output could not be read.";
    showOutputViewerMessage(`${code}: ${message}. The workflow was not changed.`);
  }
}

const TRANSPORT_TEXT_KEYS = [
  "text", "message", "assistant_text", "content", "reply", "output", "delta", "summary",
];

function extractTransportText(value) {
  const raw = String(value ?? "").replace(/\r\n/g, "\n");
  const trimmed = raw.trim();
  if (!trimmed.startsWith("{") && !trimmed.startsWith("[")) return raw;
  let parsed;
  try {
    parsed = JSON.parse(trimmed);
  } catch (error) {
    return raw;
  }
  const texts = [];
  const visit = (node, depth) => {
    if (depth > 8 || node === null || node === undefined) return;
    if (typeof node === "string") {
      if (node.trim()) texts.push(node);
      return;
    }
    if (Array.isArray(node)) {
      node.slice(0, 80).forEach((item) => visit(item, depth + 1));
      return;
    }
    if (typeof node !== "object") return;
    let found = false;
    for (const key of TRANSPORT_TEXT_KEYS) {
      if (typeof node[key] === "string" && node[key].trim()) {
        texts.push(node[key]);
        found = true;
      }
    }
    if (found) return;
    for (const key of ["result", "data", "payload", "params", "item", "event", "events"]) {
      if (key in node) visit(node[key], depth + 1);
    }
  };
  visit(parsed, 0);
  const joined = texts.join("\n").trim();
  return joined || raw;
}

function compactPreviewText(value) {
  const extracted = extractTransportText(value).replace(/\s+/g, " ").trim();
  if (extracted.length <= OUTPUT_PREVIEW_CHARS) return { text: extracted, truncated: false };
  return { text: `${extracted.slice(0, OUTPUT_PREVIEW_CHARS - 1)}…`, truncated: true };
}

function previewOutput(value) {
  const raw = String(value ?? "");
  if (!raw.trim()) {
    const empty = document.createElement("span");
    empty.className = "output-preview output-empty";
    empty.textContent = "(no output)";
    return { element: empty, empty: true, lines: 0, text: "", truncated: false };
  }
  const compact = compactPreviewText(raw);
  const container = document.createElement("span");
  container.className = "output-preview";
  container.textContent = compact.text;
  const lineCount = raw.replace(/\r\n/g, "\n").trimEnd().split("\n").length;
  if (compact.truncated || lineCount > 1) {
    const marker = document.createElement("span");
    marker.className = "output-marker";
    marker.textContent = " More; hover or focus for the complete frozen output";
    container.append(marker);
  }
  return {
    element: container, empty: false,
    lines: lineCount,
    text: compact.text, truncated: compact.truncated,
  };
}

let overlayCloseTimer = null;

function closeOutputOverlay() {
  if (overlayCloseTimer) {
    window.clearTimeout(overlayCloseTimer);
    overlayCloseTimer = null;
  }
  const overlay = document.getElementById("output-overlay");
  overlay.hidden = true;
  overlay.dataset.frozen = "false";
  state.selectedSnapshot = null;
}

function openOutputOverlay(cell) {
  if (overlayCloseTimer) {
    window.clearTimeout(overlayCloseTimer);
    overlayCloseTimer = null;
  }
  const frozen = String(cell.dataset.fullOutput ?? "");
  const overlay = document.getElementById("output-overlay");
  if (overlay.dataset.frozen === "true" && overlay.dataset.source === cell.dataset.rowKey) {
    return;
  }
  state.selectedSnapshot = { rowKey: cell.dataset.rowKey, text: frozen };
  overlay.dataset.frozen = "true";
  overlay.dataset.source = cell.dataset.rowKey;
  const pre = document.getElementById("output-overlay-text");
  pre.textContent = frozen.length ? frozen : "(no output)";
  const rect = cell.getBoundingClientRect();
  overlay.hidden = false;
  const width = Math.min(560, Math.max(240, window.innerWidth - 32));
  overlay.style.width = `${width}px`;
  overlay.style.left = `${Math.max(8, Math.min(window.innerWidth - width - 8, rect.left))}px`;
  const height = Math.min(window.innerHeight * 0.46, 320);
  const top = rect.top > height + 16 ? rect.top - height - 8 : rect.bottom + 8;
  overlay.style.top = `${Math.max(8, Math.min(window.innerHeight - 48, top))}px`;
  window.__orchTest.overlayFrozen = frozen;
}

function scheduleOverlayClose() {
  if (overlayCloseTimer) window.clearTimeout(overlayCloseTimer);
  overlayCloseTimer = window.setTimeout(() => { closeOutputOverlay(); }, 160);
}

function renderWatch(status) {
  const preview = document.getElementById("watch-preview");
  preview.replaceChildren();
  const snapshot = status ? status.watch_snapshot : null;
  const raw = String((status && status.watch_text) || "").replace(/\r\n/g, "\n");
  text(document.getElementById("status-text"), raw);
  const rows = snapshot && Array.isArray(snapshot.rows) ? snapshot.rows : null;
  const columns = snapshot && Array.isArray(snapshot.columns) ? snapshot.columns : null;
  if (!rows || !columns) {
    const unavailable = document.createElement("div");
    unavailable.className = "watch-unavailable";
    unavailable.textContent = "The structured watch table is unavailable for this older snapshot. The complete console watch text remains below.";
    preview.append(unavailable);
    window.__orchTest.watchTable = null;
    return;
  }
  const wrap = document.createElement("div");
  wrap.className = "watch-table-wrap";
  const table = document.createElement("table");
  table.id = "watch-table";
  const widths = [10, 8, 9, 9, 15, 7, 12, 8, 22];
  const head = document.createElement("thead");
  const headRow = document.createElement("tr");
  columns.forEach((column, index) => {
    const cell = document.createElement("th");
    cell.scope = "col";
    cell.textContent = column;
    if (widths[index]) cell.style.width = `${widths[index]}%`;
    headRow.append(cell);
  });
  head.append(headRow);
  table.append(head);
  const body = document.createElement("tbody");
  const outputIndex = columns.findIndex((column) => String(column).toLowerCase() === "output");
  const compactIndexes = new Set([
    columns.findIndex((column) => ["Provider", "Model"].includes(String(column))),
  ]);
  const previews = [];
  for (const row of rows) {
    const tr = document.createElement("tr");
    tr.dataset.logicalId = row.logical_id;
    if (row.attempt_id) tr.dataset.attemptId = row.attempt_id;
    (row.cells || []).forEach((value, index) => {
      const cell = document.createElement("td");
      const rawValue = String(value ?? "");
      if (index === outputIndex) {
        cell.className = "output-cell";
        cell.tabIndex = 0;
        cell.dataset.rowKey = `${row.logical_id}:${row.attempt_id || ""}`;
        cell.dataset.fullOutput = rawValue;
        cell.setAttribute("aria-label", `Complete output for ${row.logical_id}; focus to inspect`);
        const previewValue = previewOutput(value);
        cell.append(previewValue.element);
        cell.title = extractTransportText(rawValue).slice(0, 400);
        cell.addEventListener("mouseenter", () => openOutputOverlay(cell));
        cell.addEventListener("focusin", () => openOutputOverlay(cell));
        cell.addEventListener("mouseleave", () => scheduleOverlayClose());
        cell.addEventListener("focusout", () => scheduleOverlayClose());
        tr.dataset.outputLines = String(previewValue.lines);
        previews.push({ text: previewValue.text, truncated: previewValue.truncated });
      } else {
        cell.textContent = rawValue;
        if (compactIndexes.has(index)) {
          cell.classList.add("compact-cell");
          cell.title = rawValue;
        }
      }
      tr.append(cell);
    });
    body.append(tr);
  }
  table.append(body);
  wrap.append(table);
  preview.append(wrap);
  window.__orchTest.watchTable = {
    columns: [...columns],
    rows: rows.length,
    outputLines: [...body.querySelectorAll("tr")].map((row) => Number(row.dataset.outputLines || 0)),
    previews,
  };
}

function pinHistory(node) {
  selectNode(node);
}

async function nextActionClick() {
  if (!state.run) return;
  try {
    await gateway("workflow.action", { action: "next", notes_document: null },
      { runId: state.run.id, revision: state.revision });
    toast("One orch next action issued.");
    await refreshStatus();
  } catch (error) {
    if (error && error.error && error.error.code === "stale_revision") {
      toast("The run revision was stale; status refreshed without retrying the action.");
      await refreshStatus();
      return;
    }
    showPopup(error);
  }
}

function toggleRefresh() {
  const button = document.getElementById("refresh-toggle");
  if (state.refreshTimer) {
    window.clearInterval(state.refreshTimer);
    state.refreshTimer = null;
    button.textContent = "Start refresh";
    button.setAttribute("aria-pressed", "false");
    return;
  }
  button.setAttribute("aria-pressed", "true");
  button.textContent = "Stop refresh";
  state.refreshTimer = window.setInterval(() => {
    if (state.run) refreshStatus().catch((error) => showPopup(error));
  }, state.refreshIntervalMs);
}

function setStatusExpanded(expanded) {
  const panel = document.getElementById("status-panel");
  const toggle = document.getElementById("status-toggle");
  panel.classList.toggle("expanded", expanded);
  panel.classList.toggle("collapsed", !expanded);
  toggle.setAttribute("aria-expanded", String(expanded));
  text(document.getElementById("status-headline"), expanded
    ? "Expanded; scroll the timeline while this stays capped at a quarter of the window"
    : "Collapsed; open to inspect the watch table");
  window.__orchTest.statusExpanded = expanded;
}

async function pickPath(kind, target) {
  try {
    const response = await gateway("files.pick", { kind, initial_path: null }, { runId: null, revision: null });
    if (response.result.cancelled) {
      toast("Picker cancelled; no path changed.");
      return null;
    }
    target.textContent = response.result.path;
    return response.result.path;
  } catch (error) {
    showPopup(error);
    return null;
  }
}

function slugFromRequirement(path) {
  const base = String(path || "").split(/[\\/]/).pop().replace(/\.md$/i, "");
  let slug = base.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "");
  if (!slug) slug = "development";
  return slug;
}

function uniqueSlug(base) {
  const taken = new Set(state.developments.map((run) => run.slug));
  if (!taken.has(base)) return base;
  let counter = 2;
  while (taken.has(`${base}-${counter}`)) counter += 1;
  return `${base}-${counter}`;
}

async function startPlanning() {
  if (!state.pickedProject || !state.pickedRequirement) {
    toast("Pick a project root and its requirement Markdown first.");
    return;
  }
  const signature = `${state.pickedProject}\u0000${state.pickedRequirement}`;
  const revision = await ensureRegistryRevision();
  if (state.pendingCreate && state.pendingCreate.signature !== signature) {
    state.pendingCreate = null;
  }
  if (!state.pendingCreate) {
    state.pendingCreate = { signature, requestId: uuid() };
  }
  try {
    const response = await gateway("development.create", {
      slug: uniqueSlug(slugFromRequirement(state.pickedRequirement)),
      project_root: state.pickedProject,
      requirement_path: state.pickedRequirement,
      target_ref: null,
    }, { requestId: state.pendingCreate.requestId, runId: null, revision });
    state.pendingCreate = null;
    state.registryRevision = response.revision || state.registryRevision;
    state.developments.push(response.result.run);
    renderDevelopments();
    await openDevelopment(response.result.run);
    await startConversation();
  } catch (error) {
    // The request identity is retained so an explicit retry reuses it.
    showPopup(error);
  }
}

async function startConversation() {
  if (!state.run) return;
  try {
    const response = await gateway("conversation.start", {
      purpose: "planning",
      adapter: "codex",
      resume_id: null,
    }, { runId: state.run.id, revision: state.revision });
    state.conversationId = response.result.conversation.id;
    appendMessage("activity", "Planning conversation ready.");
    await loadConversationHistory(state.conversationId);
    startConversationStream(state.conversationId).catch((error) => showPopup(error));
  } catch (error) {
    showPopup(error);
  }
}

async function ensureConversation() {
  if (state.conversationId) return state.conversationId;
  if (!state.run) return null;
  const response = await gateway("conversation.start", {
    purpose: "planning",
    adapter: "codex",
    resume_id: null,
  }, { runId: state.run.id, revision: state.revision });
  state.conversationId = response.result.conversation.id;
  return state.conversationId;
}

async function loadConversationHistory(conversationId) {
  try {
    const response = await gateway("conversation.history", { conversation_id: conversationId },
      { runId: state.run.id, revision: null });
    for (const exchange of response.result.exchanges || []) {
      appendMessage("user", exchange.user_text);
      if (exchange.assistant_text) appendMessage("assistant", exchange.assistant_text);
      if (!exchange.complete) appendMessage("activity", "Retained reply was incomplete.");
    }
    if (response.result.transient_history_available === false) {
      appendMessage("activity", "Transient tool activity is not replayed; only retained replies remain.");
    }
  } catch (error) {
    showPopup(error);
  }
}

async function startConversationStream(conversationId) {
  if (state.streamController) state.streamController.abort();
  const controller = new AbortController();
  state.streamController = controller;
  const body = {
    version: 1,
    request_id: uuid(),
    operation: "events.subscribe",
    run_id: state.run ? state.run.id : null,
    expected_revision: null,
    params: { source: "conversation", conversation_id: conversationId, after: state.streamCursor },
  };
  const response = await fetch("/api/events", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Orch-Token": TOKEN },
    body: JSON.stringify(body),
    signal: controller.signal,
  });
  if (!response.ok || !response.body) {
    throw new GatewayFailure({ category: "infrastructure", code: "invalid_gateway_response",
      message: "Live conversation streaming is unavailable; reconnect to read retained replies." }, response.status);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let index;
    while ((index = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, index).trim();
      buffer = buffer.slice(index + 1);
      if (!line) continue;
      let frame;
      try { frame = JSON.parse(line); } catch (error) { continue; }
      if (frame.cursor) state.streamCursor = frame.cursor;
      if (frame.kind === "heartbeat") continue;
      if (frame.kind === "gap") {
        appendMessage("activity", "Some transient history is missing; retained replies and status stay available.");
        continue;
      }
      if (frame.kind === "end") return;
      if (frame.kind === "error") {
        showPopup(new GatewayFailure(frame.payload || {}));
        return;
      }
      if (frame.kind !== "event" || !frame.payload) continue;
      const type = frame.payload.type;
      const data = frame.payload.data || {};
      if (type === "assistant_text" && data.text) appendMessage("assistant", data.text);
      else if (type === "activity" && data.text) appendMessage("activity", data.text);
    }
  }
}

function appendMessage(kind, value) {
  if (kind === "assistant_text") kind = "assistant";
  const log = document.getElementById("chat-log");
  const message = document.createElement("div");
  message.className = `message ${kind}`;
  message.textContent = value;
  log.append(message);
  log.scrollTop = log.scrollHeight;
}

async function sendChat() {
  if (!state.run) return;
  const input = document.getElementById("chat-input");
  const value = input.value;
  if (!value) return;
  const purpose = state.questionId ? "answer" : "testing_feedback";
  try {
    await ensureConversation();
    const response = await gateway("chat.send", {
      conversation_id: state.conversationId || "conversation-current",
      purpose,
      question_id: purpose === "answer" ? state.questionId : null,
      text: value,
      prior_answer_version: state.lastAnswer ? state.lastAnswer.answer_version : null,
    }, { runId: state.run.id, revision: state.revision });
    appendMessage("user", value);
    state.lastAnswer = response.result.answer;
    state.questionId = response.result.answer.question_id;
    // The shared gateway helper already adopted any newer authority; never
    // replace it with an older revision echoed by this reply.
    input.value = "";
    text(document.getElementById("delivery-state"),
      `Chat recorded once; delivery state: ${response.result.answer.delivery.state}.`);
  } catch (error) {
    showPopup(error);
  }
}

async function saveAnswer() {
  if (!state.run) return;
  const input = document.getElementById("chat-input");
  const value = input.value;
  if (!value) return;
  const sha = state.lastAnswer && state.lastAnswer.document
    ? state.lastAnswer.document.sha256 : "0".repeat(64);
  try {
    const response = await gateway("answers.save", {
      question_id: state.questionId || "question-current",
      raw_response: value,
      prior_answer_version: state.lastAnswer ? state.lastAnswer.answer_version : null,
      expected_document_sha256: sha,
    }, { runId: state.run.id, revision: state.revision });
    state.lastAnswer = response.result.answer;
    state.questionId = response.result.answer.question_id;
    // Authority was adopted by the shared gateway helper; an older reply
    // cannot roll the selected run backwards here.
    document.getElementById("save-notice").hidden = false;
    text(document.getElementById("delivery-state"),
      `Saved version ${response.result.answer.answer_version}; delivery: ${response.result.answer.delivery.state}. This is not approval.`);
  } catch (error) {
    showPopup(error);
  }
}

async function approvalStep() {
  if (!state.run) return;
  const button = document.getElementById("approval-button");
  if (button.textContent === "Approve") {
    try {
      await gateway("conversation.finish_planning", {
        conversation_id: state.conversationId || "conversation-current",
      }, { runId: state.run.id, revision: state.revision });
      button.textContent = "Exit Interaction";
      toast("Planning finalization requested. Execution approval remains separate.");
    } catch (error) {
      showPopup(error);
    }
  } else {
    try {
      await gateway("conversation.exit", {
        conversation_id: state.conversationId || "conversation-current",
      }, { runId: state.run.id, revision: state.revision });
      text(document.getElementById("delivery-state"),
        "Graceful exit requested; only a terminal history state proves actual exit.");
    } catch (error) {
      showPopup(error);
    }
  }
}

function planRevisionLabel(planDocument, observed) {
  if (!planDocument || !planDocument.document) return "Plan reference unavailable";
  if (!planDocument.approved_sha256) return "Approval identity unavailable";
  if (!observed || !observed.sha256) return "Observed revision unavailable";
  return planDocument.approved_sha256 === observed.sha256
    ? "Approved revision" : "Current unapproved draft";
}

function renderPlanObservation() {
  const plan = state.plan;
  if (!plan) return;
  const observed = plan.observed;
  text(document.getElementById("plan-revision"), planRevisionLabel(plan.planDocument, observed));
  text(document.getElementById("plan-path"),
    `${observed.path} · sha256 ${observed.sha256}`);
  const approved = plan.planDocument && plan.planDocument.approved_sha256;
  text(document.getElementById("plan-approval-hash"),
    approved ? `Recorded approval hash ${approved}` : "No recorded approval hash is available for this input.");
  const label = planRevisionLabel(plan.planDocument, observed);
  const note = document.getElementById("plan-note");
  if (label === "Approved revision") {
    note.textContent = "This exact document matches the recorded approval hash. Saving it still requires renewed approval.";
  } else if (label === "Current unapproved draft") {
    note.textContent = "The current document differs from the recorded approval hash; it is a draft and is not approved.";
  } else {
    note.textContent = "Approval identity is unavailable for this document; the interface does not claim it is approved.";
  }
  document.getElementById("plan-content").innerHTML = plan.html || "";
  document.getElementById("plan-editor").value = plan.text || "";
  document.getElementById("plan-viewer").hidden = false;
}

function updatePlanAvailability(previous, current) {
  const panel = document.getElementById("plan-panel");
  if (panel.hidden) return;
  if (!current || !current.document) {
    text(document.getElementById("plan-revision"), "Plan reference unavailable");
    text(document.getElementById("plan-path"),
      "No canonical plan metadata is recorded for this development.");
    document.getElementById("plan-message").hidden = false;
    document.getElementById("plan-message").textContent =
      "The run has no usable canonical plan reference; the interface will not fall back to the project root or another development.";
    document.getElementById("plan-viewer").hidden = true;
    state.plan = null;
    return;
  }
  const changed = !previous || !previous.document
    || previous.document.path !== current.document.path
    || previous.document.sha256 !== current.document.sha256;
  if (changed) {
    // A status refresh observed a different plan document; an old observation
    // must never be relabelled as the new approved revision.
    if (state.plan && state.plan.observed
        && state.plan.observed.path === current.document.path) {
      return;
    }
    state.plan = null;
    document.getElementById("plan-viewer").hidden = true;
  }
}

async function showPlan() {
  if (!state.run) return;
  const panel = document.getElementById("plan-panel");
  panel.hidden = false;
  document.getElementById("plan-message").hidden = true;
  if (!state.status || state.status.run.id !== state.run.id) {
    // Never read a plan using another development's stale status.
    await refreshStatus();
    if (!state.run || !state.status || state.status.run.id !== state.run.id) return;
  }
  const planDocument = state.status ? state.status.plan_document : null;
  if (!planDocument || !planDocument.document) {
    state.plan = null;
    text(document.getElementById("plan-revision"), "Plan reference unavailable");
    text(document.getElementById("plan-path"),
      "No canonical plan metadata is recorded for this development.");
    document.getElementById("plan-viewer").hidden = true;
    document.getElementById("plan-message").hidden = false;
    document.getElementById("plan-message").textContent =
      "No canonical plan reference was recorded for this run. The interface refuses to guess a project-root plan or another development's plan.";
    return;
  }
  const runId = state.run.id;
  const path = planDocument.document.path;
  try {
    const response = await gateway("files.read", { kind: "plan", path },
      { runId, revision: null });
    if (!state.run || state.run.id !== runId) return;
    const observed = response.result.document;
    state.plan = {
      runId,
      planDocument,
      observed,
      text: response.result.text,
      html: "",
    };
    const html = await postMarkdown(response.result.text);
    if (!state.run || state.run.id !== runId || !state.plan
        || state.plan.observed.path !== observed.path) return;
    state.plan.html = html;
    renderPlanObservation();
    document.getElementById("plan-message").hidden = true;
    document.getElementById("plan-edit").hidden = false;
    document.getElementById("plan-editor").hidden = true;
    document.getElementById("plan-save").hidden = true;
  } catch (error) {
    if (!state.run || state.run.id !== runId) return;
    document.getElementById("plan-viewer").hidden = true;
    document.getElementById("plan-message").hidden = false;
    const code = error && error.error ? error.error.code : "error";
    document.getElementById("plan-message").textContent =
      `${code}: ${error && error.message ? error.message : "The canonical plan could not be read."}`;
  }
}

async function savePlan() {
  if (!state.run) return;
  if (!state.plan) {
    toast("Open the canonical plan before saving; no document hash is known.");
    return;
  }
  const runId = state.run.id;
  const snapshot = state.plan;
  const value = document.getElementById("plan-editor").value;
  try {
    const response = await gateway("files.save", {
      kind: "plan",
      path: snapshot.observed.path,
      text: value,
      expected_document_sha256: snapshot.observed.sha256,
    }, { runId, revision: state.revision });
    if (!state.run || state.run.id !== runId) return;
    state.plan = {
      ...snapshot,
      observed: response.result.document,
      text: value,
      html: await postMarkdown(value),
    };
    if (!state.run || state.run.id !== runId) return;
    renderPlanObservation();
    document.getElementById("plan-editor").hidden = true;
    document.getElementById("plan-save").hidden = true;
    toast("Plan saved. Approval must be renewed if approved inputs changed.");
  } catch (error) {
    if (!state.run || state.run.id !== runId) return;
    const code = error && error.error ? error.error.code : "error";
    const message = error && error.message ? error.message : "The plan could not be saved.";
    document.getElementById("plan-message").hidden = false;
    document.getElementById("plan-message").textContent = `${code}: ${message}`;
    toast(`Plan not saved: ${code}.`);
  }
}

async function openSettings() {
  document.getElementById("settings-panel").hidden = false;
  state.catalogFailed = false;
  try {
    const response = await gateway("settings.get",
      { scope: "global", target_project: null }, { runId: null, revision: null });
    state.settings = response.result;
    state.settingsRevision = response.result.config_revision;
    renderSettings();
    setSettingsEditing(false);
    await loadCatalogs();
  } catch (error) {
    showPopup(error);
  }
}

function renderSettings() {
  const body = document.querySelector("#settings-roles tbody");
  body.replaceChildren();
  for (const role of state.settings.roles) {
    const row = document.createElement("tr");
    row.dataset.role = role.role;
    const name = document.createElement("td");
    name.textContent = role.role;
    const adapterCell = document.createElement("td");
    const adapter = document.createElement("span");
    adapter.className = "adapter-name";
    adapter.textContent = role.adapter;
    adapterCell.append(adapter);
    const modelCell = document.createElement("td");
    const select = document.createElement("select");
    select.className = "model-select";
    select.disabled = true;
    select.dataset.role = role.role;
    const current = document.createElement("option");
    current.value = role.model;
    current.textContent = role.model;
    select.append(current);
    modelCell.append(select);
    const reasoningCell = document.createElement("td");
    const reasoning = document.createElement("input");
    reasoning.className = "reasoning-input";
    reasoning.value = role.reasoning || "";
    reasoning.disabled = true;
    reasoningCell.append(reasoning);
    row.append(name, adapterCell, modelCell, reasoningCell);
    body.append(row);
  }
  text(document.getElementById("settings-archive"),
    state.settings.archive_destination || "No archive destination");
  state.pickedArchive = state.settings.archive_destination;
}

async function loadCatalogs() {
  for (const adapter of ["codex", "opencode"]) {
    try {
      const response = await gateway("models.catalog", { adapter }, { runId: null, revision: null });
      state.catalogs[adapter] = response.result.models || [];
    } catch (error) {
      state.catalogs[adapter] = null;
      state.catalogFailed = true;
      showPopup(error);
    }
  }
  for (const select of document.querySelectorAll(".model-select")) {
    const role = state.settings.roles.find((item) => item.role === select.dataset.role);
    const models = state.catalogs[role.adapter];
    if (!models) continue;
    const existing = select.value;
    select.replaceChildren();
    for (const model of models) {
      const option = document.createElement("option");
      option.value = model.id;
      option.textContent = `${model.display_name} (${model.provider})`;
      option.dataset.reasoning = (model.reasoning_choices || []).join(",");
      select.append(option);
    }
    if ([...select.options].some((option) => option.value === existing)) select.value = existing;
  }
  window.__orchTest.catalogs = state.catalogs;
}

function setSettingsEditing(editing) {
  for (const select of document.querySelectorAll(".model-select")) select.disabled = !editing;
  for (const input of document.querySelectorAll(".reasoning-input")) input.disabled = !editing;
  document.getElementById("pick-archive").disabled = !editing;
  document.getElementById("settings-save").disabled = !editing || state.catalogFailed;
  document.getElementById("settings-mode").textContent = editing
    ? "Edit mode. Changes affect future agent summons only."
    : "Display mode. Choose Edit to change future agent summons.";
  document.getElementById("settings-edit").textContent = editing ? "Done" : "Edit";
  window.__orchTest.settingsEditing = editing;
}

async function saveSettings() {
  if (!state.settings) return;
  try {
    for (const row of document.querySelectorAll("#settings-roles tbody tr")) {
      const role = state.settings.roles.find((item) => item.role === row.dataset.role);
      const model = row.querySelector(".model-select").value;
      const reasoning = row.querySelector(".reasoning-input").value || null;
      if (model !== role.model || reasoning !== role.reasoning) {
        const response = await gateway("settings.models.set", {
          scope: "global",
          target_project: null,
          role: role.role,
          adapter: role.adapter,
          model,
          reasoning,
        }, { runId: null, revision: state.settingsRevision });
        state.settings = response.result;
        state.settingsRevision = response.result.config_revision;
      }
    }
    if (state.pickedArchive && state.pickedArchive !== state.settings.archive_destination) {
      const response = await gateway("settings.archive.set", {
        scope: "global",
        target_project: null,
        archive_destination: state.pickedArchive,
      }, { runId: null, revision: state.settingsRevision });
      state.settings = response.result;
      state.settingsRevision = response.result.config_revision;
    }
    toast("Settings saved. Future summons use them; approval is required again.");
    renderSettings();
    setSettingsEditing(false);
  } catch (error) {
    showPopup(error);
  }
}

function bindPanelResize() {
  const panel = document.getElementById("project-panel");
  const resizer = document.getElementById("panel-resizer");
  let startX = 0;
  let startWidth = 0;
  resizer.addEventListener("pointerdown", (event) => {
    startX = event.clientX;
    startWidth = panel.getBoundingClientRect().width;
    const move = (moveEvent) => {
      panel.style.width = `${Math.max(150, Math.min(520, startWidth + moveEvent.clientX - startX))}px`;
    };
    const up = () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
    };
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
  });
}

function setPanelCollapsed(collapsed) {
  const panel = document.getElementById("project-panel");
  const toggle = document.getElementById("panel-toggle");
  panel.classList.toggle("collapsed", collapsed);
  toggle.textContent = collapsed ? "\u25B6" : "\u25C0";
  toggle.setAttribute("aria-expanded", String(!collapsed));
  toggle.setAttribute("aria-label", collapsed ? "Expand project panel" : "Collapse project panel");
  toggle.title = collapsed ? "Expand project panel" : "Collapse project panel";
}

function bind() {
  document.getElementById("panel-toggle").addEventListener("click", () => {
    const panel = document.getElementById("project-panel");
    setPanelCollapsed(!panel.classList.contains("collapsed"));
  });
  document.getElementById("new-development").addEventListener("click", () => {
    state.run = null;
    state.status = null;
    state.selectedNodeId = null;
    document.getElementById("new-development-view").hidden = false;
    document.getElementById("development-view").hidden = true;
  });
  document.getElementById("pick-project").addEventListener("click", async () => {
    state.pickedProject = await pickPath("project_directory", document.getElementById("project-path"));
    updateStart();
  });
  document.getElementById("pick-requirement").addEventListener("click", async () => {
    state.pickedRequirement = await pickPath("requirement_markdown", document.getElementById("requirement-path"));
    updateStart();
  });
  document.getElementById("start-planning").addEventListener("click", startPlanning);
  document.getElementById("refresh-toggle").addEventListener("click", toggleRefresh);
  document.getElementById("return-current").addEventListener("click", () => {
    if (!state.status) return;
    state.outputRequestToken += 1;
    state.outputViewer = null;
    document.getElementById("node-output-viewer").hidden = true;
    state.selectedNodeId = state.status.current_node_id;
    state.pinnedNode = null;
    renderTimeline(state.status);
    // This explicit navigation action is the only automatic way the timeline
    // moves the viewport to the current node.
    scrollCurrentIntoView();
  });
  document.getElementById("chat-send").addEventListener("click", sendChat);
  document.getElementById("chat-save").addEventListener("click", saveAnswer);
  document.getElementById("feedback-save").addEventListener("click", saveFeedback);
  document.getElementById("feedback-send").addEventListener("click", sendFeedback);
  document.getElementById("feedback-reload").addEventListener("click", reloadFeedback);
  document.getElementById("feedback-keep-draft").addEventListener("click", keepFeedbackDraft);
  document.getElementById("feedback-replace-canonical").addEventListener("click", replaceFeedbackWithCanonical);
  document.getElementById("feedback-restore-draft").addEventListener("click", restoreFeedbackDraft);
  document.getElementById("feedback-editor").addEventListener("input", (event) => {
    if (!state.feedback) return;
    const value = event.currentTarget.value;
    const draft = feedbackDraftFor(state.feedback.key);
    draft.text = value;
    draft.dirty = value !== state.feedback.text;
    if (draft.dirty && draft.baseHash === undefined) {
      draft.baseHash = feedbackObservedHash(state.feedback);
    }
  });
  document.getElementById("approval-button").addEventListener("click", approvalStep);
  document.getElementById("plan-action").addEventListener("click", showPlan);
  document.getElementById("plan-close").addEventListener("click", () => {
    document.getElementById("plan-panel").hidden = true;
    state.plan = null;
  });
  document.getElementById("plan-edit").addEventListener("click", () => {
    document.getElementById("plan-editor").hidden = false;
    document.getElementById("plan-save").hidden = false;
  });
  document.getElementById("plan-save").addEventListener("click", savePlan);
  document.getElementById("node-output-close").addEventListener("click", () => {
    state.outputRequestToken += 1;
    state.outputViewer = null;
    document.getElementById("node-output-viewer").hidden = true;
  });
  document.getElementById("settings-button").addEventListener("click", openSettings);
  document.getElementById("status-toggle").addEventListener("click", () => {
    const panel = document.getElementById("status-panel");
    setStatusExpanded(!panel.classList.contains("expanded"));
  });
  document.getElementById("output-overlay").addEventListener("mouseenter", () => {
    if (overlayCloseTimer) {
      window.clearTimeout(overlayCloseTimer);
      overlayCloseTimer = null;
    }
  });
  document.getElementById("output-overlay").addEventListener("mouseleave", () => {
    scheduleOverlayClose();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && !document.getElementById("output-overlay").hidden) {
      closeOutputOverlay();
    }
  });
  window.addEventListener("resize", () => {
    if (state.status) {
      window.requestAnimationFrame(() => {
        if (state.status) refreshTimeline(state.status);
      });
    }
  });
  document.getElementById("settings-close").addEventListener("click", () => {
    document.getElementById("settings-panel").hidden = true;
  });
  document.getElementById("settings-edit").addEventListener("click", (event) => {
    setSettingsEditing(event.currentTarget.textContent !== "Done");
  });
  document.getElementById("pick-archive").addEventListener("click", async () => {
    state.pickedArchive = await pickPath("archive_directory", document.getElementById("settings-archive"));
  });
  document.getElementById("settings-save").addEventListener("click", saveSettings);
  document.getElementById("popup-close").addEventListener("click", () => {
    document.getElementById("popup").hidden = true;
  });
  bindPanelResize();
}

function updateStart() {
  document.getElementById("start-planning").disabled = !(state.pickedProject && state.pickedRequirement);
}

async function boot() {
  bind();
  try {
    await loadDevelopments();
    renderDevelopments();
    if (state.developments.length > 0) await openDevelopment(state.developments[0]);
  } catch (error) {
    showPopup(error);
  }
  window.__orchTest.ready = true;
}

window.__orchTest = {
  state,
  ready: false,
  openDevelopment,
  refreshStatus,
  toggleRefresh,
  setStatusExpanded,
  closeOutputOverlay,
  showPopup,
  requestCounts: state.requestCounts,
  lastRequests: state.lastRequests,
  refreshIntervalMs: state.refreshIntervalMs,
  setNow(value) {
    const fixed = value === null || value === undefined ? null : Date.parse(value);
    state.clock = fixed === null || Number.isNaN(fixed) ? () => Date.now() : () => fixed;
  },
  describeElapsed(node) {
    return describeElapsed(node, state.clock());
  },
  slugFromRequirement,
  extractTransportText,
  compactPreviewText,
  showPlan,
  savePlan,
  saveFeedback,
  sendFeedback,
  reloadFeedback,
};

boot();
