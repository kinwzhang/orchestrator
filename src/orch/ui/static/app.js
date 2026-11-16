"use strict";

const TOKEN = document.querySelector('meta[name="orch-token"]').content;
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
  pinnedNode: null,
  settings: null,
  settingsRevision: null,
  catalogs: {},
  catalogFailed: false,
  pickedProject: null,
  pickedRequirement: null,
  pickedArchive: null,
  pendingRequestIds: {},
  requestCounts: {},
  lastRequests: [],
  streamController: null,
  streamCursor: null,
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
  if (payload && payload.result !== undefined && payload.result !== null) {
    lastResponse[operation] = payload;
  }
  return payload;
}

const lastResponse = {};

async function postMarkdown(text) {
  const response = await fetch("/api/markdown", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Orch-Token": TOKEN },
    body: JSON.stringify({ text }),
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
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString();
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
  state.pinnedNode = null;
  openTab(run);
  document.getElementById("new-development-view").hidden = true;
  document.getElementById("development-view").hidden = false;
  text(document.getElementById("development-title"), run.slug);
  await refreshStatus();
}

async function refreshStatus() {
  if (!state.run) return;
  const response = await gateway("status.get", {}, { runId: state.run.id, revision: null });
  const status = response.result;
  state.status = status;
  state.revision = response.revision || status.run.revision;
  renderTimeline(status);
  text(document.getElementById("status-text"), status.watch_text || "");
  document.getElementById("header-status").textContent =
    `${status.run.slug}: ${status.run.stage} (${status.run.phase})`;
  const nextButton = document.getElementById("next-button");
  const nextAction = (status.actions || []).find((action) => action.id === "next");
  nextButton.disabled = nextAction ? !nextAction.enabled : false;
  nextButton.title = nextAction && nextAction.reason ? nextAction.reason : "Run one normal orch next action";
  window.__orchTest.status = status;
}

function renderTimeline(status) {
  const timeline = document.getElementById("timeline");
  timeline.replaceChildren();
  for (const node of status.nodes || []) {
    const item = document.createElement("li");
    item.className = `node-${node.state}`;
    item.dataset.nodeId = node.id;
    item.dataset.state = node.state;
    item.dataset.kind = node.kind;
    if (status.current_node_id === node.id && !state.pinnedNode) item.classList.add("current");
    const label = document.createElement("span");
    label.className = "node-label";
    label.textContent = `${node.stage} — ${node.state.replaceAll("_", " ")}`;
    const meta = document.createElement("span");
    meta.className = "node-meta";
    meta.textContent = `${node.kind} · ${localTime(node.started_at)} → ${localTime(node.completed_at)}`;
    item.append(label, meta);
    item.addEventListener("click", () => pinHistory(node));
    timeline.append(item);
  }
}

function pinHistory(node) {
  state.pinnedNode = node;
  for (const item of document.querySelectorAll("#timeline li")) {
    item.classList.toggle("current", item.dataset.nodeId === node.id);
  }
  const banner = document.getElementById("history-banner");
  banner.hidden = false;
  text(document.getElementById("history-label"),
    `Pinned historical view: ${node.stage} (${node.state}); no auto-follow while pinned.`);
}

async function nextAction() {
  if (!state.run) return;
  try {
    await gateway("workflow.action", { action: "next", notes_document: null },
      { runId: state.run.id, revision: state.revision });
    toast("One orch next action issued.");
    await refreshStatus();
  } catch (error) {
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

async function startPlanning() {
  if (!state.pickedProject || !state.pickedRequirement) return;
  try {
    const response = await gateway("development.create", {
      slug: state.pickedRequirement.split(/[\\/]/).pop().replace(/\.md$/i, "").replace(/[^A-Za-z0-9-_]/g, "-").toLowerCase() || "development",
      project_root: state.pickedProject,
      requirement_path: state.pickedRequirement,
      target_ref: null,
    }, { runId: null, revision: state.registryRevision });
    state.developments.push(response.result.run);
    renderDevelopments();
    await openDevelopment(response.result.run);
    await startConversation();
  } catch (error) {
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
  try {
    const response = await gateway("settings.get",
      { scope: "global", target_project: null }, { runId: null, revision: null });
    state.settings = response.result;
    state.settingsRevision = response.result.config_revision;
    renderSettings();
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

function bind() {
  document.getElementById("panel-toggle").addEventListener("click", () => {
    const panel = document.getElementById("project-panel");
    panel.classList.toggle("collapsed");
    const collapsed = panel.classList.contains("collapsed");
    document.getElementById("panel-toggle").textContent = collapsed ? "Expand panel" : "Collapse panel";
    document.getElementById("panel-toggle").setAttribute("aria-expanded", String(!collapsed));
  });
  document.getElementById("new-development").addEventListener("click", () => {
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
  document.getElementById("next-button").addEventListener("click", nextAction);
  document.getElementById("refresh-toggle").addEventListener("click", toggleRefresh);
  document.getElementById("return-current").addEventListener("click", () => {
    state.pinnedNode = null;
    document.getElementById("history-banner").hidden = true;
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
    const response = await gateway("development.list", {}, { runId: null, revision: null });
    state.developments = response.result.developments || [];
    state.registryRevision = response.revision;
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
};

boot();
