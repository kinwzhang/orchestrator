"use strict";

const TOKEN = document.querySelector('meta[name="orch-token"]').content;
const TERMINAL_STATES = new Set(["complete", "failed", "interrupted"]);
const PLANNER_STAGES = new Set(["PLAN", "PLANNING", "QA"]);
const nodeById = (nodes, id) => (nodes || []).find((node) => node.id === id) || null;

const state = {
  developments: [],
  registryRevision: null,
  run: null,
  status: null,
  revision: null,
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
  state.selectedNodeId = null;
  state.pinnedNode = null;
  document.getElementById("history-banner").hidden = true;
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
  const response = await gateway("status.get", {}, { runId: state.run.id, revision: null });
  const status = response.result;
  state.status = status;
  state.revision = response.revision || status.run.revision;
  renderTimeline(status);
  renderWatch(status.watch_text || "");
  const label = `${status.run.stage} · ${status.run.phase}`;
  text(document.getElementById("development-status"), label);
  text(document.getElementById("header-status"), `${status.run.slug}: ${label}`);
  window.__orchTest.status = status;
}

function graphLevels(nodes) {
  const known = new Set(nodes.map((node) => node.id));
  const levels = new Map();
  const pending = [...nodes];
  let guard = nodes.length + 1;
  while (pending.length && guard-- > 0) {
    for (let index = pending.length - 1; index >= 0; index -= 1) {
      const node = pending[index];
      const parents = (node.predecessor_ids || []).filter((id) => known.has(id));
      if (parents.every((id) => levels.has(id))) {
        levels.set(node.id, parents.length ? Math.max(...parents.map((id) => levels.get(id))) + 1 : 0);
        pending.splice(index, 1);
      }
    }
  }
  for (const node of pending) levels.set(node.id, 0);
  return levels;
}

function relationLabel(node, index, nodes) {
  const parents = node.predecessor_ids || [];
  const successors = nodes.filter((other) => (other.predecessor_ids || []).includes(node.id));
  const parts = [];
  if (parents.length === 0) {
    if (node.kind === "placeholder") parts.push("Future placeholder; no evidence yet");
    else if (index === 0) parts.push("Root of this snapshot; no predecessor");
    else parts.push("Predecessor unavailable (legacy evidence gap)");
  } else {
    parts.push(`${node.kind === "retry" ? "Retry after" : "Follows"}: ${parents.join(", ")}`);
  }
  if (successors.length > 1) parts.push(`Forks to ${successors.length} parallel nodes`);
  if (parents.length > 1) parts.push(`Joins ${parents.length} predecessors`);
  return parts.join(" · ");
}

function renderTimeline(status) {
  const timeline = document.getElementById("timeline");
  timeline.replaceChildren();
  const nodes = status.nodes || [];
  if (!nodes.length) {
    const empty = document.createElement("li");
    empty.className = "timeline-empty";
    empty.textContent = "No actual stage evidence is available yet.";
    timeline.append(empty);
    renderNodeDetail(null, status);
    return;
  }
  const levels = graphLevels(nodes);
  if (!state.selectedNodeId || !nodeById(nodes, state.selectedNodeId)) {
    state.selectedNodeId = status.current_node_id;
  }
  const selected = nodeById(nodes, state.selectedNodeId) || nodeById(nodes, status.current_node_id);
  if (selected) state.selectedNodeId = selected.id;
  state.pinnedNode = selected && selected.id !== status.current_node_id ? selected : null;

  const nextAction = (status.actions || []).find((action) => action.id === "next");
  const nowMs = state.clock();
  nodes.forEach((node, index) => {
    const item = document.createElement("li");
    item.className = `timeline-node node-${node.state}`;
    item.dataset.nodeId = node.id;
    item.dataset.state = node.state;
    item.dataset.kind = node.kind;
    item.dataset.depth = String(levels.get(node.id) || 0);
    item.dataset.predecessorIds = (node.predecessor_ids || []).join(",");
    item.style.setProperty("--node-depth", String(levels.get(node.id) || 0));
    if ((node.predecessor_ids || []).length === 0 && index > 0 && node.kind !== "placeholder") {
      item.classList.add("node-legacy");
    }
    if (status.current_node_id === node.id) item.classList.add("current");
    if (selected && selected.id === node.id) item.classList.add("selected");

    const card = document.createElement("div");
    card.className = "node-card";
    const label = document.createElement("span");
    label.className = "node-label";
    label.textContent = `${node.stage} — ${String(node.state).replaceAll("_", " ")}`;
    const meta = document.createElement("span");
    meta.className = "node-meta";
    meta.textContent = `${node.kind} · ${node.attempt_id ? `attempt ${node.attempt_id}` : "stage visit"} · started ${localTime(node.started_at)} · ended ${localTime(node.completed_at)}`;
    const relation = document.createElement("span");
    relation.className = "node-relation";
    relation.textContent = relationLabel(node, index, nodes);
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

    if (selected && selected.id === node.id && node.id === status.current_node_id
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

    item.append(card);
    if ((node.predecessor_ids || []).length > 0) {
      const connector = document.createElement("span");
      connector.className = "edge-down";
      connector.setAttribute("aria-hidden", "true");
      connector.dataset.from = (node.predecessor_ids || []).join(",");
      item.prepend(connector);
    }
    card.addEventListener("click", () => selectNode(node));
    timeline.append(item);
  });

  const banner = document.getElementById("history-banner");
  banner.hidden = !state.pinnedNode;
  if (state.pinnedNode) {
    text(document.getElementById("history-label"),
      `Pinned historical view: ${state.pinnedNode.stage} (${state.pinnedNode.state}); refresh does not follow the current node.`);
  }
  renderNodeDetail(selected, status);
  window.__orchTest.selectedNodeId = state.selectedNodeId;
}

function selectNode(node) {
  state.selectedNodeId = node.id;
  if (state.status) renderTimeline(state.status);
}

function nodeAcceptsInput(node, status) {
  if (!node || !status || node.id !== status.current_node_id) return false;
  if (node.state === "human_required") return true;
  return isPlannerNode(node);
}

function renderNodeDetail(node, status) {
  const title = document.getElementById("node-detail-title");
  const meta = document.getElementById("node-detail-meta");
  const activity = document.getElementById("node-activity");
  const output = document.getElementById("node-output");
  activity.replaceChildren();
  output.replaceChildren();
  const interaction = document.getElementById("interaction");
  if (!node) {
    text(title, "Node activity");
    text(meta, "Select a node to inspect its activity.");
    interaction.hidden = true;
    return;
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
    row.textContent = "No output references are retained for this node.";
    output.append(row);
  }
  for (const ref of refs) {
    const row = document.createElement("div");
    row.className = "output-ref";
    row.textContent = `Output: ${ref.path} (sha256 ${String(ref.sha256).slice(0, 12)}…)`;
    output.append(row);
  }

  const interactive = nodeAcceptsInput(node, status);
  interaction.hidden = !interactive;
  window.__orchTest.interactionVisible = interactive;
  if (interactive) {
    text(document.getElementById("interaction-title"),
      `${node.stage} interaction — selected current session accepts input`);
  }
}

function renderWatch(watchText) {
  const preview = document.getElementById("watch-preview");
  preview.replaceChildren();
  const raw = String(watchText || "").replace(/\r\n/g, "\n");
  const all = raw.length ? raw.split("\n") : [];
  while (all.length && all[all.length - 1] === "") all.pop();
  text(document.getElementById("status-text"), raw);
  if (all.length === 0) {
    const row = document.createElement("div");
    row.className = "watch-line";
    row.textContent = "No watch output yet.";
    preview.append(row);
    return;
  }
  const limit = 5;
  const lines = all.length > limit ? all.slice(0, limit - 1) : all;
  for (const line of lines) {
    const row = document.createElement("div");
    row.className = "watch-line";
    row.textContent = line;
    preview.append(row);
  }
  if (all.length > limit) {
    const row = document.createElement("div");
    row.className = "watch-line truncation";
    row.textContent = `… truncated: showing ${limit - 1} of ${all.length} lines; full output available below.`;
    preview.append(row);
  }
  window.__orchTest.watchLines = all.length;
  window.__orchTest.watchShown = preview.querySelectorAll(".watch-line").length;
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
  }, 1000);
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
    state.revision = response.revision || state.revision;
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
    state.revision = response.revision || state.revision;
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

async function showPlan() {
  if (!state.run) return;
  const path = `${state.run.project_root}/plan.md`;
  try {
    const response = await gateway("files.read", { kind: "plan", path },
      { runId: state.run.id, revision: null });
    const html = await postMarkdown(response.result.text);
    document.getElementById("plan-content").innerHTML = html;
    document.getElementById("plan-editor").value = response.result.text;
    document.getElementById("plan-viewer").hidden = false;
  } catch (error) {
    showPopup(error);
  }
}

async function savePlan() {
  if (!state.run) return;
  const value = document.getElementById("plan-editor").value;
  const path = `${state.run.project_root}/plan.md`;
  try {
    await gateway("files.save", {
      kind: "plan",
      path,
      text: value,
      expected_document_sha256: "0".repeat(64),
    }, { runId: state.run.id, revision: state.revision });
    toast("Plan saved; approval must be renewed if approved inputs changed.");
  } catch (error) {
    showPopup(error);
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
    if (state.status) state.selectedNodeId = state.status.current_node_id;
    state.pinnedNode = null;
    if (state.status) renderTimeline(state.status);
  });
  document.getElementById("chat-send").addEventListener("click", sendChat);
  document.getElementById("chat-save").addEventListener("click", saveAnswer);
  document.getElementById("approval-button").addEventListener("click", approvalStep);
  document.getElementById("show-plan").addEventListener("click", showPlan);
  document.getElementById("plan-edit").addEventListener("click", () => {
    document.getElementById("plan-editor").hidden = false;
    document.getElementById("plan-save").hidden = false;
  });
  document.getElementById("plan-save").addEventListener("click", savePlan);
  document.getElementById("settings-button").addEventListener("click", openSettings);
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
  showPopup,
  requestCounts: state.requestCounts,
  lastRequests: state.lastRequests,
  setNow(value) {
    const fixed = value === null || value === undefined ? null : Date.parse(value);
    state.clock = fixed === null || Number.isNaN(fixed) ? () => Date.now() : () => fixed;
  },
  describeElapsed(node) {
    return describeElapsed(node, state.clock());
  },
  slugFromRequirement,
};

boot();
