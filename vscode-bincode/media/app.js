(function () {
  // @ts-ignore
  const vscode = acquireVsCodeApi();

  let state = {
    messages: [],
    models: [],
    visionModels: [],
    mcpServers: [],
    mcpTools: [],
    sessions: [],
    activeSessionId: null,
    model: null,
    controllerModel: null,
    agentModel: null,
    visionModel: null,
    mode: "auto",
    stream: true,
    reasoning: "medium",
    summary: "brief",
    maxRpmTotal: 9,
    maxRpmController: 9,
    maxRpmAgent: 9,
    webSearch: true,
    autoSwitch: true,
    busy: false,
    image: null,
    textAttachments: [],
    traces: [],
    subAgents: [],
    orchestratorActive: false,
    experimentalEnabled: true,
    experimentalModes: false,
    experimentalMultiAgent: false,
  };

  const $ = (id) => document.getElementById(id);

  const tabs = {
    chat: { btn: $("tabChat"), view: $("viewChat") },
    agents: { btn: $("tabAgents"), view: $("viewAgents") },
    settings: { btn: $("tabSettings"), view: $("viewSettings") },
  };

  const messagesEl = $("messages");
  const inputEl = $("composerInput");
  const sendBtn = $("sendBtn");
  const statusEl = $("statusText");
  const statusDot = $("statusDot");
  const attachmentBar = $("attachmentBar");

  const modelSelect = $("modelSelect");
  const modeSelect = $("modeSelect");
  const newChatBtn = $("newChatBtn");
  const refreshBtn = $("refreshBtn");
  const attachBtn = $("attachBtn");

  const controllerModelSelect = $("controllerModelSelect");
  const agentModelSelect = $("agentModelSelect");
  const visionModelSelect = $("visionModelSelect");
  const reasoningSelect = $("reasoningSelect");
  const summarySelect = $("summarySelect");

  const maxRpmInput = $("maxRpmInput");
  const maxRpmControllerInput = $("maxRpmControllerInput");
  const maxRpmAgentInput = $("maxRpmAgentInput");
  const rpmUnifiedRow = $("rpmUnifiedRow");
  const rpmSplitGrid = $("rpmSplitGrid");

  const streamToggle = $("streamToggle");
  const webSearchToggle = $("webSearchToggle");
  const autoSwitchToggle = $("autoSwitchToggle");
  const experimentalEnabledToggle = $("experimentalEnabledToggle");
  const experimentalModesToggle = $("experimentalModesToggle");
  const experimentalMultiAgentToggle = $("experimentalMultiAgentToggle");

  const sessionSelect = $("sessionSelect");
  const sessionLoadBtn = $("sessionLoadBtn");
  const sessionDeleteBtn = $("sessionDeleteBtn");
  const sessionNewBtn = $("sessionNewBtn");

  const mcpServerSelect = $("mcpServerSelect");
  const mcpConnectBtn = $("mcpConnectBtn");
  const mcpDisconnectBtn = $("mcpDisconnectBtn");
  const mcpRefreshBtn = $("mcpRefreshBtn");
  const mcpToolsBox = $("mcpToolsBox");

  const agentsInline = $("agentsInline");
  const agentsList = $("agentsList");
  const agentsEmpty = $("agentsEmpty");
  const traceBox = $("traceBox");

  let deltaRaf = 0;

  function esc(text) {
    return String(text)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
  }

  function setTab(name) {
    Object.entries(tabs).forEach(([key, node]) => {
      if (node.btn) node.btn.classList.toggle("active", key === name);
      if (node.view) node.view.classList.toggle("hidden", key !== name);
    });
  }

  function setStatus(text, type) {
    if (statusEl) statusEl.textContent = text || "Ready";
    if (statusDot) {
      statusDot.className = "status-dot";
      if (type === "busy") statusDot.classList.add("busy");
      if (type === "error") statusDot.classList.add("error");
    }
  }

  function setSelectOptions(select, rows, selectedValue) {
    if (!select) return;
    select.innerHTML = "";

    if (!rows || !rows.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "(empty)";
      select.appendChild(opt);
      return;
    }

    rows.forEach((row) => {
      const opt = document.createElement("option");
      opt.value = row.id;
      opt.textContent = row.displayName || row.id;
      opt.selected = row.id === selectedValue;
      select.appendChild(opt);
    });
  }

  function activeControllerModel() {
    return state.controllerModel || state.model || "";
  }

  function activeAgentModel() {
    return state.agentModel || activeControllerModel();
  }

  function isUnifiedModels() {
    return String(activeControllerModel()).toLowerCase() === String(activeAgentModel()).toLowerCase();
  }

  function renderModels() {
    const c = activeControllerModel();
    setSelectOptions(modelSelect, state.models, c);
    setSelectOptions(controllerModelSelect, state.models, c);
    setSelectOptions(agentModelSelect, state.models, activeAgentModel());
    setSelectOptions(visionModelSelect, state.visionModels, state.visionModel);
  }

  function formatContent(content) {
    let html = esc(content || "");
    html = html.replace(/```(\w*)\n([\s\S]*?)```/g, function (_, lang, code) {
      return '<pre><code class="lang-' + lang + '">' + code + "</code></pre>";
    });
    html = html.replace(/`([^`]+)`/g, "<code>$1</code>");
    html = html.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
    return html;
  }

  function renderAttachmentBar() {
    if (!attachmentBar) return;
    const chips = [];
    if (Array.isArray(state.textAttachments)) {
      state.textAttachments.forEach((file) => {
        chips.push(`<div class="attachment-chip"><span class="attachment-chip-name">${esc(file.name)}</span><span class="attachment-chip-kind">text</span></div>`);
      });
    }
    if (state.image) {
      chips.push(`<div class="attachment-chip"><span class="attachment-chip-name">image</span><span class="attachment-chip-kind">vision</span></div>`);
    }
    if (!chips.length) {
      attachmentBar.classList.add("hidden");
      attachmentBar.innerHTML = "";
      return;
    }
    attachmentBar.classList.remove("hidden");
    attachmentBar.innerHTML = chips.join("");
  }

  function renderMessages() {
    if (!messagesEl) return;

    if (!state.messages.length) {
      messagesEl.innerHTML =
        '<div class="empty-state"><div class="empty-icon">Chat</div><div class="empty-title">Start a conversation</div><div class="empty-desc">Ask, code, architect, or analyze images</div></div>';
      return;
    }

    messagesEl.innerHTML = state.messages
      .map((msg) => {
        const avatar = msg.role === "assistant" ? "AI" : msg.role === "user" ? "You" : "Sys";
        const badge = msg.agentId ? `<span class="badge badge-accent">${esc(msg.agentId)}</span>` : "";
        return `
          <div class="message ${msg.role}">
            <div class="message-header">
              <div class="message-avatar ${msg.role}">${avatar}</div>
              <span class="message-role">${msg.role}</span>
              ${badge}
            </div>
            <div class="message-content">${formatContent(msg.displayContent || msg.content)}</div>
          </div>
        `;
      })
      .join("");

    messagesEl.scrollTop = messagesEl.scrollHeight;
  }

  function renderAgents() {
    if (!(state.experimentalEnabled && state.experimentalMultiAgent)) {
      if (agentsInline) agentsInline.classList.add("hidden");
      if (agentsList) agentsList.classList.add("hidden");
      if (agentsEmpty) agentsEmpty.classList.remove("hidden");
      return;
    }
    const all = Array.isArray(state.subAgents) ? state.subAgents : [];
    const inlineAgents = all.filter((a) => a && (a.status === "running" || a.status === "idle"));

    if (!all.length) {
      if (agentsInline) agentsInline.classList.add("hidden");
      if (agentsList) agentsList.classList.add("hidden");
      if (agentsEmpty) agentsEmpty.classList.remove("hidden");
      return;
    }

    if (agentsEmpty) agentsEmpty.classList.add("hidden");

    const renderCards = (rows) => rows
      .map((agent) => {
        return `
          <div class="agent-card ${agent.status}">
            <div class="agent-header">
              <span class="agent-mode">${esc(agent.mode)}</span>
              <span class="agent-status ${agent.status}">${esc(agent.status)}</span>
            </div>
            <div class="agent-task">${esc(agent.task || "").slice(0, 120)}</div>
            <div class="agent-progress"><div class="agent-progress-bar" style="width:${Number(agent.progress || 0)}%"></div></div>
          </div>
        `;
      })
      .join("");

    if (agentsInline) {
      if (!inlineAgents.length) {
        agentsInline.classList.add("hidden");
        agentsInline.innerHTML = "";
      } else {
        agentsInline.classList.remove("hidden");
        agentsInline.innerHTML = renderCards(inlineAgents);
      }
    }

    if (agentsList) {
      agentsList.classList.remove("hidden");
      agentsList.innerHTML = renderCards(all);
    }
  }

  function renderTraces() {
    if (!traceBox) return;

    if (!state.traces.length) {
      traceBox.innerHTML = '<div class="trace-line">No activity</div>';
      return;
    }

    traceBox.innerHTML = state.traces
      .slice(-25)
      .map((line) => {
        const lower = String(line).toLowerCase();
        const cls = lower.includes("error") ? "error" : lower.includes("->") ? "action" : "";
        return `<div class="trace-line ${cls}">${esc(line)}</div>`;
      })
      .join("");

    traceBox.scrollTop = traceBox.scrollHeight;
  }

  function renderMCP() {
    if (mcpServerSelect) {
      mcpServerSelect.innerHTML = "";
      if (!state.mcpServers.length) {
        const opt = document.createElement("option");
        opt.value = "";
        opt.textContent = "No servers";
        mcpServerSelect.appendChild(opt);
      } else {
        state.mcpServers.forEach((s) => {
          const opt = document.createElement("option");
          opt.value = s.name;
          opt.textContent = `${s.name} [${s.status}]`;
          mcpServerSelect.appendChild(opt);
        });
      }
    }

    if (mcpToolsBox) {
      if (!state.mcpTools.length) {
        mcpToolsBox.innerHTML = '<div class="trace-line">No MCP tools discovered</div>';
      } else {
        mcpToolsBox.innerHTML = state.mcpTools
          .slice(0, 120)
          .map((t) => `<div class="trace-line">${esc(t.server)}.${esc(t.name)}${t.description ? ` - ${esc(t.description)}` : ""}</div>`)
          .join("");
      }
    }
  }

  function renderSessions() {
    if (!sessionSelect) return;
    const sessions = Array.isArray(state.sessions) ? state.sessions.slice() : [];
    sessions.sort((a, b) => String(b.updatedAt || "").localeCompare(String(a.updatedAt || "")));

    sessionSelect.innerHTML = "";
    if (!sessions.length) {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = "(no sessions)";
      sessionSelect.appendChild(opt);
      return;
    }

    sessions.forEach((s) => {
      const opt = document.createElement("option");
      opt.value = s.id;
      const marker = s.id === state.activeSessionId ? "* " : "";
      opt.textContent = `${marker}${s.title || "Chat"}`;
      opt.selected = s.id === state.activeSessionId;
      sessionSelect.appendChild(opt);
    });
  }

    function syncSettings() {
    if (modeSelect) modeSelect.value = state.mode || "auto";
    if (reasoningSelect) reasoningSelect.value = state.reasoning || "medium";
    if (summarySelect) summarySelect.value = state.summary || "brief";

    if (streamToggle) streamToggle.checked = !!state.stream;
    if (webSearchToggle) webSearchToggle.checked = !!state.webSearch;
    if (autoSwitchToggle) autoSwitchToggle.checked = !!state.autoSwitch;

    if (experimentalEnabledToggle) experimentalEnabledToggle.checked = !!state.experimentalEnabled;
    if (experimentalModesToggle) {
      experimentalModesToggle.checked = !!state.experimentalModes;
      experimentalModesToggle.disabled = !state.experimentalEnabled;
    }
    if (experimentalMultiAgentToggle) {
      experimentalMultiAgentToggle.checked = !!state.experimentalMultiAgent;
      experimentalMultiAgentToggle.disabled = !state.experimentalEnabled;
    }

    const unified = isUnifiedModels();
    const controllerRpm = Number(state.maxRpmController || state.maxRpmTotal || 9);
    const agentRpm = Number(state.maxRpmAgent || controllerRpm || 9);

    if (maxRpmInput) maxRpmInput.value = String(controllerRpm);
    if (maxRpmControllerInput) maxRpmControllerInput.value = String(controllerRpm);
    if (maxRpmAgentInput) maxRpmAgentInput.value = String(agentRpm);

    if (rpmUnifiedRow) rpmUnifiedRow.style.display = unified ? "" : "none";
    if (rpmSplitGrid) rpmSplitGrid.style.display = unified ? "none" : "grid";

    if (modeSelect) {
      const enableModes = !!state.experimentalEnabled && !!state.experimentalModes;
      modeSelect.classList.toggle("hidden", !enableModes);
    }

    if (tabs.agents && tabs.agents.btn) {
      const showAgents = !!state.experimentalEnabled && !!state.experimentalMultiAgent;
      tabs.agents.btn.classList.toggle("hidden", !showAgents);
      if (!showAgents && tabs.agents.view && !tabs.agents.view.classList.contains("hidden")) {
        setTab("chat");
      }
    }
  }

  function scheduleMessagesRender() {
    if (deltaRaf) return;
    deltaRaf = requestAnimationFrame(() => {
      deltaRaf = 0;
      renderMessages();
    renderAttachmentBar();
    });
  }

  function render() {
    renderModels();
    renderMessages();
    renderAttachmentBar();
    renderAgents();
    renderTraces();
    renderMCP();
    renderSessions();
    syncSettings();

    if (sendBtn) sendBtn.disabled = false;
    setStatus(state.busy ? "Working..." : "Ready", state.busy ? "busy" : "idle");
  }

  Object.entries(tabs).forEach(([name, node]) => {
    if (node.btn) node.btn.addEventListener("click", () => setTab(name));
  });

  function submitMessage() {
    const text = (inputEl && inputEl.value ? inputEl.value : "").trim();
    const hasAttachments = !!((state.textAttachments && state.textAttachments.length) || state.image);
    if (!text && !hasAttachments) return;
    if (inputEl) {
      inputEl.value = "";
      inputEl.style.height = "auto";
    }
    vscode.postMessage({ type: "send", text });
  }

  if (sendBtn) sendBtn.addEventListener("click", submitMessage);

  if (inputEl) {
    inputEl.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submitMessage();
      }
    });

    inputEl.addEventListener("input", () => {
      inputEl.style.height = "auto";
      inputEl.style.height = Math.min(inputEl.scrollHeight, 160) + "px";
    });
  }

  if (newChatBtn) newChatBtn.addEventListener("click", () => vscode.postMessage({ type: "newChat" }));
  if (refreshBtn) refreshBtn.addEventListener("click", () => vscode.postMessage({ type: "refresh" }));
  if (attachBtn) attachBtn.addEventListener("click", () => vscode.postMessage({ type: "attachFile" }));

  if (modelSelect) modelSelect.addEventListener("change", () => vscode.postMessage({ type: "setControllerModel", value: modelSelect.value }));
  if (controllerModelSelect) controllerModelSelect.addEventListener("change", () => vscode.postMessage({ type: "setControllerModel", value: controllerModelSelect.value }));
  if (agentModelSelect) agentModelSelect.addEventListener("change", () => vscode.postMessage({ type: "setAgentModel", value: agentModelSelect.value }));
  if (modeSelect) modeSelect.addEventListener("change", () => vscode.postMessage({ type: "setMode", value: modeSelect.value }));

  if (visionModelSelect) visionModelSelect.addEventListener("change", () => vscode.postMessage({ type: "setVisionModel", value: visionModelSelect.value }));
  if (reasoningSelect) reasoningSelect.addEventListener("change", () => vscode.postMessage({ type: "setReason", value: reasoningSelect.value }));
  if (summarySelect) summarySelect.addEventListener("change", () => vscode.postMessage({ type: "setSummary", value: summarySelect.value }));

  if (maxRpmInput) maxRpmInput.addEventListener("change", () => vscode.postMessage({ type: "setMaxRpmController", value: maxRpmInput.value }));
  if (maxRpmControllerInput) maxRpmControllerInput.addEventListener("change", () => vscode.postMessage({ type: "setMaxRpmController", value: maxRpmControllerInput.value }));
  if (maxRpmAgentInput) maxRpmAgentInput.addEventListener("change", () => vscode.postMessage({ type: "setMaxRpmAgent", value: maxRpmAgentInput.value }));

  if (streamToggle) streamToggle.addEventListener("change", () => vscode.postMessage({ type: "setStream", value: streamToggle.checked }));
  if (webSearchToggle) webSearchToggle.addEventListener("change", () => vscode.postMessage({ type: "setWebSearch", value: webSearchToggle.checked }));
  if (autoSwitchToggle) autoSwitchToggle.addEventListener("change", () => vscode.postMessage({ type: "setAutoSwitch", value: autoSwitchToggle.checked }));
  if (experimentalEnabledToggle) experimentalEnabledToggle.addEventListener("change", () => vscode.postMessage({ type: "setExperimentalEnabled", value: experimentalEnabledToggle.checked }));
  if (experimentalModesToggle) experimentalModesToggle.addEventListener("change", () => vscode.postMessage({ type: "setExperimentalModes", value: experimentalModesToggle.checked }));
  if (experimentalMultiAgentToggle) experimentalMultiAgentToggle.addEventListener("change", () => vscode.postMessage({ type: "setExperimentalMultiAgent", value: experimentalMultiAgentToggle.checked }));

  if (sessionNewBtn) sessionNewBtn.addEventListener("click", () => vscode.postMessage({ type: "newChat" }));
  if (sessionLoadBtn) sessionLoadBtn.addEventListener("click", () => {
    const id = sessionSelect && sessionSelect.value ? sessionSelect.value : "";
    if (id) vscode.postMessage({ type: "loadSession", value: id });
  });
  if (sessionDeleteBtn) sessionDeleteBtn.addEventListener("click", () => {
    const id = sessionSelect && sessionSelect.value ? sessionSelect.value : "";
    if (id) vscode.postMessage({ type: "deleteSession", value: id });
  });

  if (mcpConnectBtn) {
    mcpConnectBtn.addEventListener("click", () => {
      const value = mcpServerSelect && mcpServerSelect.value ? mcpServerSelect.value : undefined;
      vscode.postMessage({ type: "mcpConnect", value });
    });
  }

  if (mcpDisconnectBtn) {
    mcpDisconnectBtn.addEventListener("click", () => {
      const value = mcpServerSelect && mcpServerSelect.value ? mcpServerSelect.value : undefined;
      vscode.postMessage({ type: "mcpDisconnect", value });
    });
  }

  if (mcpRefreshBtn) {
    mcpRefreshBtn.addEventListener("click", () => vscode.postMessage({ type: "mcpRefresh" }));
  }

  window.addEventListener("message", (event) => {
    const msg = event.data || {};

    switch (msg.type) {
      case "state":
        if (msg.state) {
          state = Object.assign({}, state, msg.state);
          render();
        }
        break;
      case "delta":
        if (msg.text) {
          const last = state.messages[state.messages.length - 1];
          if (!last || last.role !== "assistant") state.messages.push({ role: "assistant", content: String(msg.text) });
          else last.content += String(msg.text);
          scheduleMessagesRender();
        }
        break;
      case "status":
        setStatus(msg.text || "Ready", "idle");
        break;
      case "error":
        state.busy = false;
        render();
        setStatus(msg.text || "Error", "error");
        break;
      case "info":
        setStatus(msg.text || "Ready", "idle");
        break;
      case "trace":
        state.traces.push(String(msg.text || ""));
        renderTraces();
        break;
      case "agentUpdate":
        if (msg.agent) {
          const idx = state.subAgents.findIndex((a) => a.id === msg.agent.id);
          if (idx >= 0) state.subAgents[idx] = msg.agent;
          else state.subAgents.push(msg.agent);
          renderAgents();
        }
        break;
      case "agentRemove":
        state.subAgents = state.subAgents.filter((a) => a.id !== msg.id);
        renderAgents();
        break;
    }
  });

  setTab("chat");
  render();
  vscode.postMessage({ type: "ready" });
})();





