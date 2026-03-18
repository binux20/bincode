(function () {
  const vscode = acquireVsCodeApi();

  const tabChat = document.getElementById("tabChat");
  const tabSessions = document.getElementById("tabSessions");
  const tabSettings = document.getElementById("tabSettings");
  const viewChat = document.getElementById("viewChat");
  const viewSessions = document.getElementById("viewSessions");
  const viewSettings = document.getElementById("viewSettings");

  const messagesEl = document.getElementById("messages");
  const sessionsListEl = document.getElementById("sessionsList");
  const traceBoxEl = document.getElementById("traceBox");
  const inputEl = document.getElementById("input");
  const sendBtn = document.getElementById("sendBtn");
  const statusEl = document.getElementById("status");
  const modeSelect = document.getElementById("modeSelect");
  const modelSelect = document.getElementById("modelSelect");
  const visionModelSelect = document.getElementById("visionModelSelect");
  const streamToggle = document.getElementById("streamToggle");
  const webSearchToggle = document.getElementById("webSearchToggle");
  const autoSwitchToggle = document.getElementById("autoSwitchToggle");
  const reasoningSelect = document.getElementById("reasoningSelect");
  const summarySelect = document.getElementById("summarySelect");
  const maxRpmInput = document.getElementById("maxRpmInput");
  const imageBtn = document.getElementById("imageBtn");
  const refreshBtn = document.getElementById("refreshBtn");
  const clearBtn = document.getElementById("clearBtn");
  const newChatBtn = document.getElementById("newChatBtn");
  const thinkBtn = document.getElementById("thinkBtn");

  let state = {
    messages: [],
    models: [],
    visionModels: [],
    sessions: [],
    activeSessionId: null,
    model: null,
    visionModel: null,
    mode: "ask",
    stream: true,
    reason: "medium",
    summary: "brief",
    maxRpmTotal: 9,
    webSearch: true,
    autoSwitch: true,
    busy: false,
    image: null,
    traces: []
  };

  function esc(text) {
    return String(text)
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;");
  }

  function setStatus(text, cls = "") {
    statusEl.textContent = text || "";
    statusEl.className = "status";
    if (cls) statusEl.classList.add(cls);
  }

  function setTab(name) {
    const map = {
      chat: [tabChat, viewChat],
      sessions: [tabSessions, viewSessions],
      settings: [tabSettings, viewSettings]
    };
    Object.keys(map).forEach((k) => {
      map[k][0].classList.toggle("active", k === name);
      map[k][1].classList.toggle("hidden", k !== name);
    });
  }

  function renderModels() {
    modelSelect.innerHTML = "";
    if (!state.models.length) {
      const o = document.createElement("option");
      o.value = "";
      o.textContent = "(no models)";
      modelSelect.appendChild(o);
    } else {
      for (const m of state.models) {
        const o = document.createElement("option");
        o.value = m.id;
        o.textContent = m.display_name ? `${m.display_name} [${m.id}]` : m.id;
        modelSelect.appendChild(o);
      }
      if (state.model) modelSelect.value = state.model;
    }

    visionModelSelect.innerHTML = "";
    const source = state.visionModels && state.visionModels.length ? state.visionModels : state.models;
    if (!source.length) {
      const o = document.createElement("option");
      o.value = "";
      o.textContent = "(no vision models)";
      visionModelSelect.appendChild(o);
    } else {
      for (const m of source) {
        const o = document.createElement("option");
        o.value = m.id;
        o.textContent = m.display_name ? `${m.display_name} [${m.id}]` : m.id;
        visionModelSelect.appendChild(o);
      }
      if (state.visionModel) visionModelSelect.value = state.visionModel;
    }
  }

  function renderMessages() {
    messagesEl.innerHTML = "";
    for (const msg of state.messages) {
      const row = document.createElement("div");
      row.className = `msg ${msg.role}`;
      row.innerHTML = `<div class="role">${esc(msg.role)}</div><div>${esc(msg.content)}</div>`;
      messagesEl.appendChild(row);
    }
    if (state.image) {
      const row = document.createElement("div");
      row.className = "msg system";
      row.innerHTML = `<div class="role">system</div><div>Attached image: ${esc(state.image)}</div>`;
      messagesEl.appendChild(row);
    }
    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function renderSessions() {
    sessionsListEl.innerHTML = "";
    if (!state.sessions || !state.sessions.length) {
      sessionsListEl.innerHTML = `<div class="session-empty">No saved sessions.</div>`;
      return;
    }
    state.sessions.forEach((s) => {
      const row = document.createElement("div");
      row.className = `session-row ${s.id === state.activeSessionId ? "active" : ""}`;
      row.innerHTML = `
        <div class="session-meta">
          <div class="session-title">${esc(s.title || "New chat")}</div>
          <div class="session-time">${esc((s.updatedAt || "").replace("T", " ").slice(0, 16))}</div>
        </div>
        <div class="session-actions">
          <button data-load="${esc(s.id)}">Open</button>
          <button data-del="${esc(s.id)}">Delete</button>
        </div>
      `;
      sessionsListEl.appendChild(row);
    });
    sessionsListEl.querySelectorAll("button[data-load]").forEach((btn) => {
      btn.addEventListener("click", () => vscode.postMessage({ type: "loadSession", id: btn.getAttribute("data-load") }));
    });
    sessionsListEl.querySelectorAll("button[data-del]").forEach((btn) => {
      btn.addEventListener("click", () => vscode.postMessage({ type: "deleteSession", id: btn.getAttribute("data-del") }));
    });
  }

  function renderTraces() {
    const traces = Array.isArray(state.traces) ? state.traces.slice(-80) : [];
    traceBoxEl.innerHTML = traces.map((t) => `<div class="trace-line">${esc(t)}</div>`).join("");
    traceBoxEl.scrollTop = traceBoxEl.scrollHeight;
  }

  function patchDelta(text) {
    if (!text) return;
    const last = state.messages[state.messages.length - 1];
    if (!last || last.role !== "assistant") state.messages.push({ role: "assistant", content: text });
    else last.content += text;
    renderMessages();
  }

  sendBtn.addEventListener("click", () => {
    const text = inputEl.value.trim();
    if (!text) return;
    inputEl.value = "";
    vscode.postMessage({ type: "send", text });
  });

  inputEl.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      sendBtn.click();
    }
  });

  tabChat.addEventListener("click", () => setTab("chat"));
  tabSessions.addEventListener("click", () => setTab("sessions"));
  tabSettings.addEventListener("click", () => setTab("settings"));

  newChatBtn.addEventListener("click", () => vscode.postMessage({ type: "newChat" }));
  modeSelect.addEventListener("change", () => vscode.postMessage({ type: "setMode", value: modeSelect.value }));
  modelSelect.addEventListener("change", () => vscode.postMessage({ type: "setModel", value: modelSelect.value }));
  visionModelSelect.addEventListener("change", () => vscode.postMessage({ type: "setVisionModel", value: visionModelSelect.value }));
  streamToggle.addEventListener("change", () => vscode.postMessage({ type: "setStream", value: streamToggle.checked }));
  webSearchToggle.addEventListener("change", () => vscode.postMessage({ type: "setWebSearch", value: webSearchToggle.checked }));
  autoSwitchToggle.addEventListener("change", () => vscode.postMessage({ type: "setAutoSwitch", value: autoSwitchToggle.checked }));
  reasoningSelect.addEventListener("change", () => vscode.postMessage({ type: "setReason", value: reasoningSelect.value }));
  summarySelect.addEventListener("change", () => vscode.postMessage({ type: "setSummary", value: summarySelect.value }));
  maxRpmInput.addEventListener("change", () => vscode.postMessage({ type: "setMaxRpm", value: maxRpmInput.value }));
  imageBtn.addEventListener("click", () => vscode.postMessage({ type: "image" }));
  refreshBtn.addEventListener("click", () => vscode.postMessage({ type: "refresh" }));
  clearBtn.addEventListener("click", () => vscode.postMessage({ type: "clear" }));
  thinkBtn.addEventListener("click", () => {
    const next = reasoningSelect.value === "high" ? "medium" : "high";
    reasoningSelect.value = next;
    vscode.postMessage({ type: "setReason", value: next });
    setStatus(next === "high" ? "Thinking: high" : "Thinking: medium", "info");
  });

  window.addEventListener("message", (event) => {
    const msg = event.data || {};
    if (msg.type === "state" && msg.state) {
      state = msg.state;
      renderModels();
      renderMessages();
      renderSessions();
      renderTraces();
      modeSelect.value = state.mode || "ask";
      streamToggle.checked = !!state.stream;
      reasoningSelect.value = state.reason || "medium";
      summarySelect.value = state.summary || "brief";
      maxRpmInput.value = String(state.maxRpmTotal || 9);
      webSearchToggle.checked = !!state.webSearch;
      autoSwitchToggle.checked = !!state.autoSwitch;
      sendBtn.disabled = !!state.busy;
      return;
    }
    if (msg.type === "delta") return patchDelta(String(msg.text || ""));
    if (msg.type === "status") return setStatus(String(msg.text || ""));
    if (msg.type === "trace") {
      state.traces = Array.isArray(state.traces) ? state.traces : [];
      state.traces.push(String(msg.text || ""));
      renderTraces();
      return;
    }
    if (msg.type === "error") return setStatus(String(msg.text || ""), "error");
    if (msg.type === "info") return setStatus(String(msg.text || ""), "info");
    if (msg.type === "tool") return setStatus(String(msg.text || ""), "info");
  });

  setTab("chat");
  vscode.postMessage({ type: "ready" });
})();
