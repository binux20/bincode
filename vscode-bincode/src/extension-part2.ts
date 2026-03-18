import * as vscode from "vscode";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { spawnSync } from "child_process";
import {
  Mode,
  Message,
  SubAgent,
  AgentAction,
  UIState,
  ChatSession,
  KeyPool,
  DEFAULT_BASE_URL,
  STORAGE,
  DEFAULT_PROVIDER_ID,
  getProvider,
  PROVIDERS,
} from "./extension-part1";
import type { ProviderDef } from "./extension-part1";

export class BinCodeProvider implements vscode.WebviewViewProvider {
  static readonly viewId = "bincode.chatView";

  private view?: vscode.WebviewView;
  private state: UIState;
  private apiKeys: string[] = [];
  private baseUrl = DEFAULT_BASE_URL;
  private keyPool?: KeyPool;
  private controllerPool?: KeyPool;
  private agentPool?: KeyPool;
  private subAgents = new Map<string, SubAgent>();
  private agentKeyMap = new Map<string, number>();
  private agentCounter = 0;
  private projectSnapshot = "";
  private projectSnapshotAt = 0;
  private toolCache = new Map<string, { at: number; result: string }>();
  private modelCooldownUntil = new Map<string, number>();
  private model429History = new Map<string, number[]>();
  private activeProviderId: string;

  constructor(private ctx: vscode.ExtensionContext) {
    this.activeProviderId = ctx.globalState.get<string>(STORAGE.activeProvider, DEFAULT_PROVIDER_ID) || DEFAULT_PROVIDER_ID;
    this.state = {
      messages: ctx.globalState.get(STORAGE.history, []),
      models: [],
      visionModels: [],
      mcpServers: [],
      mcpTools: [],
      sessions: ctx.globalState.get(STORAGE.sessions, []),
      activeSessionId: ctx.globalState.get(STORAGE.activeSession, null),
      model: ctx.globalState.get(STORAGE.model, null),
      controllerModel: ctx.globalState.get(STORAGE.controllerModel, ctx.globalState.get(STORAGE.model, null)),
      agentModel: ctx.globalState.get(STORAGE.agentModel, ctx.globalState.get(STORAGE.model, null)),
      visionModel: null,
      mode: (ctx.globalState.get(STORAGE.mode, "auto") as Mode) || "auto",
      modeLocked: true,
      stream: true,
      reasoning: "medium",
      summary: "brief",
      maxRpmTotal: Number(ctx.globalState.get(STORAGE.maxRpmController, 9)) || 9,
      maxRpmController: Number(ctx.globalState.get(STORAGE.maxRpmController, 9)) || 9,
      maxRpmAgent: Number(ctx.globalState.get(STORAGE.maxRpmAgent, 9)) || 9,
      webSearch: true,
      autoSwitch: true,
      busy: false,
      image: null,
      textAttachments: [],
      traces: [],
      subAgents: [],
      orchestratorActive: false,
      experimentalEnabled: Boolean(ctx.globalState.get(STORAGE.experimentalEnabled, true)),
      experimentalModes: Boolean(ctx.globalState.get(STORAGE.experimentalModes, false)),
      experimentalMultiAgent: Boolean(ctx.globalState.get(STORAGE.experimentalMultiAgent, false)),
    };
    this.loadApiKeys();
    this.initializeSessions();
  }

  /** Get current active provider definition. */
  getActiveProvider(): ProviderDef {
    return getProvider(this.activeProviderId) || getProvider(DEFAULT_PROVIDER_ID)!;
  }

  /** Switch the active provider and reload keys. */
  async setActiveProvider(providerId: string): Promise<void> {
    const prov = getProvider(providerId);
    if (!prov) {
      vscode.window.showErrorMessage(`Unknown provider: ${providerId}`);
      return;
    }
    this.activeProviderId = providerId;
    await this.ctx.globalState.update(STORAGE.activeProvider, providerId);
    this.loadApiKeys();
    // Reset model to provider default when switching
    this.state.model = prov.defaultModel;
    this.state.controllerModel = prov.defaultModel;
    this.state.agentModel = prov.defaultModel;
    this.view?.webview.postMessage({ type: "state", state: this.state });
    this.trace(`Switched to provider: ${prov.name} (${providerId})`);
    vscode.window.showInformationMessage(`BinCode: Provider set to ${prov.name}`);
  }

  resolveWebviewView(webviewView: vscode.WebviewView): void {
    this.view = webviewView;
    webviewView.webview.options = {
      enableScripts: true,
      localResourceRoots: [vscode.Uri.joinPath(this.ctx.extensionUri, "media")],
    };
    webviewView.webview.html = this.getHtml(webviewView.webview);
    webviewView.webview.onDidReceiveMessage((m) => this.onMessage(m));
  }

  private loadApiKeys(): void {
    const prov = this.getActiveProvider();
    try {
      this.apiKeys = [];

      // 1. Try reading from Python CLI for the active provider
      const fromPy = this.readFromPython(prov);
      if (fromPy) {
        this.baseUrl = this.normalizeBaseUrl(fromPy.base_url || prov.baseUrl);
        this.apiKeys = this.normalizeKeys(fromPy.keys || []);
        if (!this.state.model && fromPy.default_model) {
          this.state.model = String(fromPy.default_model);
        }
      }

      // 2. Try reading from config/secrets files for the active provider
      if (!this.apiKeys.length) {
        const fromFiles = this.readFromFiles(prov);
        this.baseUrl = this.normalizeBaseUrl(fromFiles.baseUrl || this.baseUrl || prov.baseUrl);
        this.apiKeys = this.normalizeKeys(fromFiles.keys || []);
        if (!this.state.model && fromFiles.defaultModel) {
          this.state.model = fromFiles.defaultModel;
        }
      }

      // 3. Try VSCode configuration (generic + legacy onlysq)
      if (!this.apiKeys.length) {
        const fromVSCode = this.readFromVSCodeConfig(prov);
        if (fromVSCode.baseUrl) this.baseUrl = this.normalizeBaseUrl(fromVSCode.baseUrl);
        this.apiKeys = this.normalizeKeys(fromVSCode.keys || []);
      }

      // 4. Try globalState (legacy onlysq keys for backward compat)
      if (!this.apiKeys.length && prov.id === "onlysq") {
        const fromState = this.ctx.globalState.get<string[]>(STORAGE.onlysqKeys, []);
        this.apiKeys = this.normalizeKeys(fromState || []);
      }

      // 5. Try per-provider stored keys
      if (!this.apiKeys.length) {
        const stored = this.ctx.globalState.get<Record<string, string[]>>(STORAGE.providerKeys, {});
        const providerStored = stored?.[prov.id];
        if (providerStored?.length) {
          this.apiKeys = this.normalizeKeys(providerStored);
        }
      }

      // 6. Try environment variable
      if (!this.apiKeys.length && prov.apiKeyEnv && process.env[prov.apiKeyEnv]) {
        this.apiKeys = this.normalizeKeys([process.env[prov.apiKeyEnv]!]);
      }

      // 7. Try legacy bincode.json (onlysq only)
      if (!this.apiKeys.length && prov.id === "onlysq") {
        const legacy = this.readLegacyBincodeJson();
        if (legacy.baseUrl) this.baseUrl = this.normalizeBaseUrl(legacy.baseUrl);
        this.apiKeys = this.normalizeKeys(legacy.keys || []);
      }

      // 8. Use provider's default key if available (e.g. OnlySQ "openai")
      if (!this.apiKeys.length && prov.defaultApiKey) {
        this.apiKeys = [prov.defaultApiKey];
      }

      // 9. Providers that don't need keys (ollama, codex_cli, subscription)
      if (!prov.supportsApiKey && !this.apiKeys.length) {
        this.baseUrl = prov.baseUrl;
      }

      if (!this.state.controllerModel) this.state.controllerModel = this.state.model || prov.defaultModel;
      if (!this.state.model) this.state.model = this.state.controllerModel || prov.defaultModel;
      if (!this.state.agentModel) this.state.agentModel = this.state.controllerModel || this.state.model || prov.defaultModel;

      if (this.apiKeys.length || !prov.supportsApiKey) {
        this.syncPools();
        this.trace(`[${prov.name}] Loaded ${this.apiKeys.length} API key(s), base=${this.baseUrl}`);
      } else {
        this.keyPool = undefined;
        this.controllerPool = undefined;
        this.agentPool = undefined;
        this.trace(`[${prov.name}] No API keys found`);
      }
    } catch (e) {
      this.keyPool = undefined;
      this.controllerPool = undefined;
      this.agentPool = undefined;
      this.trace(`Key load error: ${String(e)}`);
    }
  }

  private readFromVSCodeConfig(prov: ProviderDef): { baseUrl?: string; keys: string[] } {
    const cfg = vscode.workspace.getConfiguration("bincode");
    // Generic: try bincode.providerApiKey and bincode.providerBaseUrl
    const genericKey = String(cfg.get<string>("providerApiKey", "") || "").trim();
    const genericKeys = cfg.get<string[]>("providerApiKeys", []) || [];
    const genericBase = String(cfg.get<string>("providerBaseUrl", "") || "").trim();
    let keys = this.normalizeKeys([genericKey, ...genericKeys]);
    let baseUrl = genericBase || undefined;
    // Legacy: also check onlysq-specific settings for backward compat
    if (!keys.length && prov.id === "onlysq") {
      const single = String(cfg.get<string>("onlysqApiKey", "") || "").trim();
      const many = cfg.get<string[]>("onlysqApiKeys", []) || [];
      const rawBase = String(cfg.get<string>("onlysqBaseUrl", "") || "").trim();
      keys = this.normalizeKeys([single, ...many]);
      if (!baseUrl) baseUrl = rawBase || undefined;
    }
    return { baseUrl, keys };
  }

  private readLegacyBincodeJson(): { baseUrl?: string; keys: string[] } {
    try {
      const p = path.join(os.homedir(), ".bincode", "bincode.json");
      if (!fs.existsSync(p)) return { keys: [] };
      const data = JSON.parse(fs.readFileSync(p, "utf8"));
      const onlysq = data?.onlysq || {};
      const key = typeof onlysq.apiKey === "string" ? onlysq.apiKey.trim() : "";
      const baseUrl = typeof onlysq.baseUrl === "string" ? onlysq.baseUrl.trim() : undefined;
      return { baseUrl, keys: key ? [key] : [] };
    } catch {
      return { keys: [] };
    }
  }
  private readFromPython(prov: ProviderDef): { base_url?: string; default_model?: string; keys?: string[] } | null {
    const providerId = prov.id;
    const code = [
      "import json, os, sys",
      "from bincode.config import load_config",
      "from bincode.secrets import SecretStore",
      `cfg=load_config(); p=cfg.providers.get('${providerId}'); s=SecretStore()`,
      `keys=s.get_secret_list('${providerId}:api_keys')`,
      "if not keys:",
      `  k=s.get_secret('${providerId}:api_key'); keys=[k] if k else []`,
      `print(json.dumps({'base_url':(p.base_url if p and p.base_url else '${prov.baseUrl}').rstrip('/'),'default_model':(p.default_model if p else None),'keys':keys}))`,
    ].join("\n");

    const cwdCandidates = [
      vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || process.cwd(),
      path.resolve(__dirname, ".."),
      path.resolve(__dirname, "..", ".."),
      path.resolve(__dirname, "..", "..", ".."),
      process.cwd(),
    ];

    for (const py of ["py", "python", "python3"]) {
      for (const cwd of cwdCandidates) {
        try {
          const r = spawnSync(py, ["-c", code], {
            encoding: "utf8",
            timeout: 12000,
            windowsHide: true,
            cwd,
          });
          if (r.status !== 0 || !r.stdout) continue;
          const parsed = JSON.parse(r.stdout.trim());
          if (parsed && Array.isArray(parsed.keys)) return parsed;
        } catch {
          // ignore
        }
      }
    }
    return null;
  }

  private readFromFiles(prov: ProviderDef): { baseUrl: string; defaultModel: string | null; keys: string[] } {
    const roots = [
      path.join(vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || "", ".bincode"),
      path.join(os.homedir(), ".bincode"),
    ];

    let baseUrl = this.baseUrl || prov.baseUrl;
    let defaultModel: string | null = null;
    const keys: string[] = [];
    const providerId = prov.id;

    for (const root of roots) {
      if (!root || !fs.existsSync(root)) continue;
      const cfgPath = path.join(root, "config.json");
      if (fs.existsSync(cfgPath)) {
        try {
          const cfg = JSON.parse(fs.readFileSync(cfgPath, "utf8"));
          const p = cfg?.providers?.[providerId];
          if (p?.base_url) baseUrl = this.normalizeBaseUrl(String(p.base_url));
          if (p?.default_model) defaultModel = String(p.default_model);
        } catch {
          // ignore
        }
      }

      const secPath = path.join(root, "secrets.json");
      if (fs.existsSync(secPath)) {
        try {
          const sec = JSON.parse(fs.readFileSync(secPath, "utf8"));
          const single = sec?.[`${providerId}:api_key`];
          const multi = sec?.[`${providerId}:api_keys`];
          if (typeof single === "string" && single.trim()) keys.push(single.trim());
          if (typeof multi === "string") {
            try {
              const arr = JSON.parse(multi);
              if (Array.isArray(arr)) {
                for (const k of arr) {
                  if (typeof k === "string" && k.trim()) keys.push(k.trim());
                }
              }
            } catch {
              for (const part of multi.replace(/;/g, "\n").replace(/,/g, "\n").split(/\r?\n/)) {
                const k = part.trim();
                if (k) keys.push(k);
              }
            }
          }
        } catch {
          // ignore
        }
      }
    }

    return { baseUrl, defaultModel, keys: this.normalizeKeys(keys) };
  }

  private normalizeKeys(values: string[]): string[] {
    const out: string[] = [];
    const seen = new Set<string>();
    for (const v of values || []) {
      const t = String(v || "").trim();
      if (!t || seen.has(t)) continue;
      seen.add(t);
      out.push(t);
    }
    return out;
  }

  private normalizeBaseUrl(url: string): string {
    const t = String(url || DEFAULT_BASE_URL).trim().replace(/\/+$/, "");
    return t || DEFAULT_BASE_URL;
  }

  private chatUrl(): string {
    const base = this.normalizeBaseUrl(this.baseUrl);
    if (base.toLowerCase().includes("api.onlysq.ru/ai/openai")) return `${base}/chat/completions`;
    if (base.endsWith("/v1")) return `${base}/chat/completions`;
    return `${base}/v1/chat/completions`;
  }

  private modelsUrl(): string {
    const base = this.normalizeBaseUrl(this.baseUrl);
    const marker = "/ai/openai";
    const idx = base.toLowerCase().indexOf(marker);
    if (idx !== -1) return `${base.slice(0, idx)}/ai/models`;
    if (base.endsWith("/v1")) return `${base}/models`;
    return `${base}/v1/models`;
  }

  private normalizeModelId(value: string | null | undefined): string {
    return String(value || "").trim().toLowerCase();
  }

  private getControllerModel(): string {
    return this.state.controllerModel || this.state.model || this.state.agentModel || "claude-sonnet-4-5";
  }

  private getAgentModel(): string {
    return this.state.agentModel || this.state.controllerModel || this.state.model || "claude-sonnet-4-5";
  }

  private isUnifiedModelMode(): boolean {
    return this.normalizeModelId(this.getControllerModel()) === this.normalizeModelId(this.getAgentModel());
  }

  private syncPools(): void {
    if (!this.apiKeys.length) {
      this.keyPool = undefined;
      this.controllerPool = undefined;
      this.agentPool = undefined;
      return;
    }

    const controllerRpm = Math.max(1, Number(this.state.maxRpmController || this.state.maxRpmTotal || 9));
    const agentRpm = Math.max(1, Number(this.state.maxRpmAgent || 9));

    this.controllerPool = new KeyPool(this.apiKeys, controllerRpm);
    if (this.isUnifiedModelMode()) {
      this.agentPool = this.controllerPool;
      this.state.maxRpmAgent = controllerRpm;
      this.state.maxRpmTotal = controllerRpm;
    } else {
      this.agentPool = new KeyPool(this.apiKeys, agentRpm);
      this.state.maxRpmTotal = controllerRpm;
    }

    // compatibility path used by model refresh in part3
    this.keyPool = this.controllerPool;
  }

  private getPool(kind: "controller" | "agent"): KeyPool {
    const pool = kind === "agent" ? this.agentPool : this.controllerPool;
    if (!pool) throw new Error("No API keys configured");
    return pool;
  }

  private hasRunningAgents(): boolean {
    return Array.from(this.subAgents.values()).some((a) => a.status === "running" || a.status === "idle");
  }

  private lastAssistantMessage(): string {
    for (let i = this.state.messages.length - 1; i >= 0; i--) {
      const msg = this.state.messages[i];
      if (msg?.role === "assistant" && typeof msg.content === "string" && msg.content.trim()) {
        return msg.content.trim();
      }
    }
    return "";
  }

  private isFollowUpToolChoice(text: string): boolean {
    const t = String(text || "").trim().toLowerCase();
    if (!t) return false;
    const last = this.lastAssistantMessage().toLowerCase();
    if (!last) return false;

    const userChoice = /^(1|2|3|4|5|первый|второй|третий|четвертый|давай первый|давай второй|давай третий|выбираю первый|выбираю второй|выбираю третий|второй вариант|первый вариант|так будешь изучать или нет|запускай|изучай|начинай)$/i.test(t);
    const toolOffer = /(inspect_project|read_files|read_file|list_files|grep_text|открыть .*файл|проанализир|изучу .*файл|вариант|option)/i.test(last);
    return userChoice && toolOffer;
  }

  private shouldRespondDirectly(text: string): boolean {
    const t = String(text || "").trim().toLowerCase();
    if (!t) return true;

    if (this.isFollowUpToolChoice(t)) return false;
    if (/(inspect_project|read_files|read_file|list_files|grep_text|mcp_list|mcp_call)/i.test(t)) return false;
    if (/^(hi|hello|hey|РїСЂРёРІРµС‚|Р·РґСЂР°РІСЃС‚РІСѓР№|РєР°Рє РґРµР»Р°|С‡С‚Рѕ СѓРјРµРµС€СЊ|РїРѕРјРѕС‰СЊ|help|Р°Сѓ|С‡Рѕ)/i.test(t)) return true;
    if (/[??]$/.test(t) && !/(С„Р°Р№Р»|РєРѕРґ|script|СЃРєСЂРёРїС‚|СЃРѕР·РґР°Р№|РЅР°РїРёСЃ|РёСЃРїСЂР°РІ|fix|bug|СЂРµС„Р°РєС‚РѕСЂ|run|command|РєРѕРјР°РЅРґ|РїСЂРѕРµРєС‚|Р°СЂС…РёС‚РµРєС‚|analy[sz]e|РїСЂРѕР°РЅР°Р»РёР·РёСЂСѓР№|src\/|\.py|\.ts|\.js)/i.test(t)) {
      return true;
    }

    const codeIntent = /(СЃРѕР·РґР°Р№|РЅР°РїРёС€Рё|РёСЃРїСЂР°РІ|РїРѕС„РёРєСЃ|СЂРµС„Р°РєС‚РѕСЂ|СЃРґРµР»Р°Р№|implement|create|write|fix|bug|error|traceback|РєРѕРјР°РЅРґ|run|terminal|project|file|С„Р°Р№Р»|РєРѕРґ|script|СЃРєСЂРёРїС‚|src\/|\.py|\.ts|\.js|\.json)/i;
    return !codeIntent.test(t);
  }

  private async onMessage(msg: { type: string; value?: unknown; text?: string }): Promise<void> {
    switch (msg.type) {
      case "ready":
        await this.refreshModels();
        this.syncState();
        break;
      case "send":
        if (msg.text) await this.handleUserMessage(msg.text);
        break;
      case "newChat":
        this.state.traces = [];
        this.state.subAgents = [];
        this.subAgents.clear();
        this.createNewSession();
        this.saveState();
        this.syncState();
        break;
      case "clear":
        this.state.messages = [];
        this.syncActiveSessionFromMessages();
        this.saveState();
        this.syncState();
        break;
      case "loadSession":
        if (typeof msg.value === "string") this.loadSession(msg.value);
        this.saveState();
        this.syncState();
        break;
      case "deleteSession":
        if (typeof msg.value === "string") this.deleteSession(msg.value);
        this.saveState();
        this.syncState();
        break;
      case "refresh":
        await this.refreshModels();
        break;
      case "attachFile":
        await this.attachFile();
        break;
      case "image":
        await this.attachImage();
        break;
      case "setMode":
        if (this.state.experimentalEnabled && this.state.experimentalModes) {
          this.state.mode = msg.value as Mode;
          this.state.modeLocked = false;
        }
        this.saveState();
        this.syncState();
        break;
      case "setModel":
      case "setControllerModel":
        this.state.model = msg.value as string;
        this.state.controllerModel = msg.value as string;
        if (!this.state.agentModel) this.state.agentModel = this.state.controllerModel;
        this.syncPools();
        this.saveState();
        this.syncState();
        break;
      case "setAgentModel":
        this.state.agentModel = msg.value as string;
        this.syncPools();
        this.saveState();
        this.syncState();
        break;
      case "setVisionModel":
        this.state.visionModel = msg.value as string;
        this.saveState();
        this.syncState();
        break;
      case "setReason":
        this.state.reasoning = msg.value as UIState["reasoning"];
        this.saveState();
        this.syncState();
        break;
      case "setSummary":
        this.state.summary = msg.value as UIState["summary"];
        this.saveState();
        this.syncState();
        break;
      case "setMaxRpm":
      case "setMaxRpmController":
        this.state.maxRpmTotal = Number(msg.value) || 9;
        this.state.maxRpmController = this.state.maxRpmTotal;
        if (this.isUnifiedModelMode()) this.state.maxRpmAgent = this.state.maxRpmController;
        this.syncPools();
        this.saveState();
        this.syncState();
        break;
      case "setMaxRpmAgent":
        this.state.maxRpmAgent = Number(msg.value) || 9;
        this.syncPools();
        this.saveState();
        this.syncState();
        break;
      case "setStream":
        this.state.stream = msg.value as boolean;
        this.saveState();
        this.syncState();
        break;
      case "setWebSearch":
        this.state.webSearch = msg.value as boolean;
        this.saveState();
        this.syncState();
        break;
      case "setAutoSwitch":
        this.state.autoSwitch = msg.value as boolean;
        this.saveState();
        this.syncState();
        break;
      case "setExperimentalEnabled":
        this.state.experimentalEnabled = Boolean(msg.value);
        if (!this.state.experimentalEnabled) {
          this.state.experimentalModes = false;
          this.state.experimentalMultiAgent = false;
          this.state.mode = "auto";
          this.state.modeLocked = true;
        }
        this.saveState();
        this.syncState();
        break;
      case "setExperimentalModes":
        this.state.experimentalModes = Boolean(msg.value) && this.state.experimentalEnabled;
        if (!this.state.experimentalModes) {
          this.state.mode = "auto";
          this.state.modeLocked = true;
        }
        this.saveState();
        this.syncState();
        break;
      case "setExperimentalMultiAgent":
        this.state.experimentalMultiAgent = Boolean(msg.value) && this.state.experimentalEnabled;
        if (!this.state.experimentalMultiAgent) {
          this.state.subAgents = [];
          this.subAgents.clear();
        }
        this.saveState();
        this.syncState();
        break;
      case "mcpConnect":
        await this.connectMCPServer(typeof msg.value === "string" ? msg.value : undefined);
        break;
      case "mcpDisconnect":
        await this.disconnectMCPServer(typeof msg.value === "string" ? msg.value : undefined);
        break;
      case "mcpRefresh":
        await this.refreshMCP();
        break;
      case "mcpCallTool":
        await this.callMCPTool(msg.value as Record<string, unknown>);
        break;
      case "cancelAgent":
        this.killAgent(String(msg.value || ""));
        break;
    }
  }

  private async handleUserMessage(text: string): Promise<void> {
    if (!this.controllerPool) {
      this.sendError("No API keys loaded for OnlySQ. Use command: BinCode: Set OnlySQ API Keys");
      return;
    }

    this.ensureProjectSnapshot();
    const hasPendingAttachments = !!(this.state.image || ((this.state.textAttachments || []).length > 0));
    if (!String(text || "").trim() && !hasPendingAttachments) return;

    const prepared = this.buildAttachmentPayload(text);

    if (this.state.busy) {
      if (this.hasRunningAgents() && this.shouldRespondDirectly(text) && !hasPendingAttachments) {
        this.ensureActiveSession();
        this.state.messages.push({ role: "user", content: prepared.modelText, displayContent: prepared.displayText });
        this.syncActiveSessionFromMessages();
        this.syncState();
        try {
          const quick = await this.runAskChat(prepared.modelText);
          if (!this.state.stream) {
            this.state.messages.push({ role: "assistant", content: quick || "(empty)" });
          }
        } catch (e) {
          this.sendError(`Error: ${String(e)}`);
        } finally {
          this.clearPendingAttachments();
          this.syncActiveSessionFromMessages();
          this.saveState();
          this.syncState();
        }
      } else if (this.hasRunningAgents()) {
        this.state.messages.push({
          role: "assistant",
          content: "Background agents are still running. I can answer questions, but start a new edit task after they finish.",
        });
        this.syncState();
      }
      return;
    }

    this.state.busy = true;
    this.ensureActiveSession();
    this.clearTerminalSubAgents();
    this.state.messages.push({ role: "user", content: prepared.modelText, displayContent: prepared.displayText });
    this.syncActiveSessionFromMessages();
    this.syncState();

    try {
      const webMatch = text.match(/^\/web\s+(.+)/i);
      if (webMatch && webMatch[1] && !hasPendingAttachments) {
        const result = await this.executeAction({ action: "web_search", query: webMatch[1] });
        this.state.messages.push({ role: "assistant", content: result });
        this.syncState();
        return;
      }

      const activeMode: Mode = this.state.experimentalEnabled && this.state.experimentalModes ? this.state.mode : "auto";
      const direct = !hasPendingAttachments && (activeMode === "ask" || (activeMode === "auto" && this.shouldRespondDirectly(text)));
      if (direct) {
        const answer = await this.runAskChat(prepared.modelText);
        if (!this.state.stream) {
          this.state.messages.push({ role: "assistant", content: answer || "(empty)" });
        } else if (answer && !this.state.messages[this.state.messages.length - 1]?.content?.trim()) {
          this.state.messages.push({ role: "assistant", content: answer });
        }
        this.syncState();
        return;
      }

      const useMulti = this.state.experimentalEnabled && this.state.experimentalMultiAgent && this.shouldUseMultiAgent(text) && this.apiKeys.length > 1;
      this.state.messages.push({
        role: "assistant",
        content: useMulti
          ? "Понял. Запускаю оркестратор и нужных агентов."
          : "Понял. Сейчас выполню задачу и внесу изменения в файлы проекта.",
      });
      this.syncState();
      if (useMulti) await this.runOrchestrator(prepared.modelText);
      else await this.runSingleAgent(prepared.modelText);
    } catch (e) {
      this.sendError(`Error: ${String(e)}`);
    } finally {
      this.state.busy = false;
      this.clearPendingAttachments();
      this.syncActiveSessionFromMessages();
      this.saveState();
      this.syncState();
    }
  }

  private shouldUseMultiAgent(text: string): boolean {
    return /\band\b.*\band\b|parallel|РѕРґРЅРѕРІСЂРµРјРµРЅРЅРѕ|РїР°СЂР°Р»Р»РµР»СЊРЅРѕ|РЅРµСЃРєРѕР»СЊРєРѕ|multi-agent|sub-agent|СЃСѓР±-?Р°РіРµРЅС‚|РЅРµСЃРєРѕР»СЊРєРёС… Р°РіРµРЅС‚РѕРІ|3 Р°РіРµРЅС‚Р°|С‚СЂРё Р°РіРµРЅС‚Р°/i.test(text);
  }

  private async runAskChat(task: string): Promise<string> {
    const t = String(task || "").toLowerCase();
    if (/(spawn_agent|РјСѓР»СЊС‚РёР°РіРµРЅС‚|multi-agent|sub-agent|СЃСѓР±-?Р°РіРµРЅС‚)/i.test(t)) {
      if (this.state.experimentalEnabled && this.state.experimentalMultiAgent) {
        return [
          "Р”Р°, РІ BinCode РІРєР»СЋС‡РµРЅ СЌРєСЃРїРµСЂРёРјРµРЅС‚Р°Р»СЊРЅС‹Р№ РјСѓР»СЊС‚РёР°РіРµРЅС‚РЅС‹Р№ СЂРµР¶РёРј.",
          "РљРѕРЅС‚СЂРѕР»Р»РµСЂ РјРѕР¶РµС‚ Р·Р°РїСѓСЃРєР°С‚СЊ sub-agents С‡РµСЂРµР· spawn_agent/wait_agents.",
        ].join("\n");
      }
      return [
        "РЎРµР№С‡Р°СЃ СЂР°Р±РѕС‚Р°РµС‚ СЃС‚Р°Р±РёР»СЊРЅС‹Р№ single-agent СЂРµР¶РёРј (РїРѕ СѓРјРѕР»С‡Р°РЅРёСЋ).",
        "РњСѓР»СЊС‚РёР°РіРµРЅС‚С‹ РґРѕСЃС‚СѓРїРЅС‹ РІ Settings -> Experimental Рё РѕС‚РєР»СЋС‡РµРЅС‹, С‡С‚РѕР±С‹ РЅРµ С‚СЂР°С‚РёС‚СЊ Р»РёС€РЅРёРµ Р·Р°РїСЂРѕСЃС‹.",
      ].join("\n");
    }
        const capabilityLine = this.state.experimentalEnabled && this.state.experimentalMultiAgent
      ? "- Experimental multi-agent orchestration is enabled."
      : "- Experimental multi-agent orchestration is disabled by default.";

    const system = [
      "You are BinCode controller assistant inside VS Code extension.",
      "Do not claim capabilities that are currently disabled in settings.",
      "Facts you must follow:",
      capabilityLine,
      "- In ask/direct chat mode answer naturally, no tool JSON.",
      "- Never claim that you used inspect_project, read_files, grep_text, web search, MCP, or any tool unless the tool was actually executed by the runtime.",
      "- If user asks whether a tool was used and you did not execute it, answer directly that it was not used.",
      "- If user writes Russian, answer in concise Russian.",
      "- If uncertain, ask a short clarifying question instead of inventing facts.",
    ].join("\n");

    const context = this.state.messages.slice(-12);
    const snapshot = this.ensureProjectSnapshot();
    const messages: Message[] = [
      { role: "system", content: system },
      { role: "system", content: `Workspace snapshot (minimal):\n${snapshot}` },
      ...context,
    ];
    return this.callLLMText(messages, this.state.stream);
  }
  private async runSingleAgent(task: string): Promise<void> {
    const activeMode: Mode = this.state.experimentalEnabled && this.state.experimentalModes ? this.state.mode : "auto";
    const systemPrompt = this.getSystemPrompt(activeMode);
    const contextMessages = this.state.messages.slice(-16);
    const snapshot = this.ensureProjectSnapshot();
    const messages: Message[] = [
      { role: "system", content: systemPrompt },
      { role: "system", content: `Workspace snapshot (minimal):\n${snapshot}` },
      ...contextMessages,
    ];

    for (let i = 0; i < 16; i++) {
      const response = await this.callLLM(messages, -1, "controller");
      const action = this.parseAction(response);

      if (!action) {
        this.state.messages.push({ role: "assistant", content: response || "(empty)" });
        this.syncState();
        break;
      }

      if (action.action === "final") {
        this.state.messages.push({ role: "assistant", content: action.message });
        this.syncState();
        break;
      }

      if (action.action === "spawn_agent") {
        messages.push(
          { role: "assistant", content: JSON.stringify(action) },
          {
            role: "user",
            content: "Spawn is not allowed in single-agent flow. Continue with direct tool actions and finish with final.",
          }
        );
        continue;
      }

      if (action.action === "wait_agents") {
        await this.waitAgents(action.ids);
        const summary = Array.from(this.subAgents.values()).map((a) => `${a.id} [${a.status}] ${a.progress}%`);
        messages.push(
          { role: "assistant", content: JSON.stringify(action) },
          { role: "user", content: summary.join("\n") || "No agents" }
        );
        continue;
      }

      if (action.action === "agent_status") {
        const status = Array.from(this.subAgents.values()).map((a) => `${a.id}: ${a.status} ${a.progress}%`);
        messages.push(
          { role: "assistant", content: JSON.stringify(action) },
          { role: "user", content: status.join("\n") || "No agents" }
        );
        continue;
      }

      if (action.action === "kill_agent") {
        this.killAgent(action.id);
        messages.push(
          { role: "assistant", content: JSON.stringify(action) },
          { role: "user", content: `Killed ${action.id}` }
        );
        continue;
      }

      this.trace(`-> ${action.action}`);
      const result = await this.executeActionSmart(action);
      this.trace(`<- ${this.clip(result, 120)}`);

      messages.push(
        { role: "assistant", content: JSON.stringify(action) },
        { role: "user", content: `Observation:\n${this.clip(result, 14000)}` }
      );
    }
  }

  private async runOrchestrator(task: string): Promise<void> {
    if (!(this.state.experimentalEnabled && this.state.experimentalMultiAgent)) {
      await this.runSingleAgent(task);
      return;
    }
    this.state.orchestratorActive = true;
    this.syncState();

    const prompt = this.getOrchestratorPrompt();
    const snapshot = this.ensureProjectSnapshot();
    const messages: Message[] = [
      { role: "system", content: prompt },
      { role: "system", content: `Workspace snapshot (minimal):\n${snapshot}` },
      { role: "user", content: task },
    ];

    for (let i = 0; i < 16; i++) {
      const response = await this.callLLM(messages, -1, "controller");
      const action = this.parseAction(response);

      if (!action) {
        this.state.messages.push({ role: "assistant", content: response || "(empty)" });
        break;
      }

      if (action.action === "final") {
        const results = this.collectAgentResults();
        this.state.messages.push({ role: "assistant", content: action.message + (results ? `\n\n${results}` : "") });
        break;
      }

      if (action.action === "spawn_agent") {
        const agent = await this.spawnAgent(action.id, action.mode, action.task);
        this.state.messages.push({
          role: "assistant",
          content: agent
            ? `РџРѕРЅСЏР», Р·Р°РїСѓСЃРєР°СЋ Р°РіРµРЅС‚Р° ${agent.id} (${agent.mode}) РґР»СЏ Р·Р°РґР°С‡Рё: ${agent.task}`
            : "РќРµ СѓРґР°Р»РѕСЃСЊ Р·Р°РїСѓСЃС‚РёС‚СЊ Р°РіРµРЅС‚Р°: РґРѕСЃС‚РёРіРЅСѓС‚ Р»РёРјРёС‚ РїР°СЂР°Р»Р»РµР»СЊРЅС‹С… Р°РіРµРЅС‚РѕРІ.",
        });
        this.syncState();
        messages.push(
          { role: "assistant", content: JSON.stringify(action) },
          { role: "user", content: agent ? `Spawned ${agent.id} [${agent.mode}]` : "Spawn failed (limit reached)" }
        );
        continue;
      }

      if (action.action === "wait_agents") {
        await this.waitAgents(action.ids);
        const summary = Array.from(this.subAgents.values()).map((a) => `${a.id} [${a.status}] ${a.progress}%`);
        messages.push(
          { role: "assistant", content: JSON.stringify(action) },
          { role: "user", content: summary.join("\n") || "No agents" }
        );
        continue;
      }

      if (action.action === "agent_status") {
        const status = Array.from(this.subAgents.values()).map((a) => `${a.id}: ${a.status} ${a.progress}%`);
        messages.push(
          { role: "assistant", content: JSON.stringify(action) },
          { role: "user", content: status.join("\n") || "No agents" }
        );
        continue;
      }

      const result = await this.executeActionSmart(action);
      messages.push(
        { role: "assistant", content: JSON.stringify(action) },
        { role: "user", content: `Observation:\n${this.clip(result, 14000)}` }
      );
    }

    this.state.orchestratorActive = false;
    this.syncState();
  }

  private async spawnAgent(id: string, mode: Mode, task: string): Promise<SubAgent | null> {
    if (!(this.state.experimentalEnabled && this.state.experimentalMultiAgent)) return null;
    if (this.subAgents.size >= Math.min(3, this.apiKeys.length)) return null;

    let keyIdx = -1;
    for (let i = 0; i < this.apiKeys.length; i++) {
      if (!Array.from(this.agentKeyMap.values()).includes(i)) {
        keyIdx = i;
        break;
      }
    }
    if (keyIdx === -1) return null;

    const agentId = id || `agent-${++this.agentCounter}`;
    const agent: SubAgent = { id: agentId, mode, task, status: "idle", progress: 0 };
    this.subAgents.set(agentId, agent);
    this.agentKeyMap.set(agentId, keyIdx);
    this.updateAgentsList();

    this.runSubAgent(agent).catch((e) => {
      agent.status = "error";
      agent.error = String(e);
      this.state.messages.push({
        role: "assistant",
        agentId: agent.id,
        content: `РђРіРµРЅС‚ ${agent.id} Р·Р°РІРµСЂС€РёР»СЃСЏ СЃ РѕС€РёР±РєРѕР№: ${agent.error}`
      });
      this.updateAgentsList();
    });

    return agent;
  }

  private async runSubAgent(agent: SubAgent): Promise<void> {
    agent.status = "running";
    this.updateAgentsList();

    const keyIdx = this.agentKeyMap.get(agent.id)!;
    const prompt = this.getSubAgentPrompt(agent);
    const messages: Message[] = [{ role: "system", content: prompt }, { role: "user", content: agent.task }];

    for (let i = 0; i < 12; i++) {
      agent.progress = Math.min(95, (i + 1) * 8);
      this.updateAgentsList();

      const response = await this.callLLM(messages, keyIdx, "agent");
      const action = this.parseAction(response);

      if (!action || action.action === "final") {
        agent.result = action?.action === "final" ? action.message : response;
        agent.status = "done";
        agent.progress = 100;
        this.state.messages.push({
          role: "assistant",
          agentId: agent.id,
          content: `РђРіРµРЅС‚ ${agent.id} Р·Р°РІРµСЂС€РёР» Р·Р°РґР°С‡Сѓ.`,
        });
        this.syncState();
        break;
      }

      const result = await this.executeActionSmart(action);
      messages.push(
        { role: "assistant", content: JSON.stringify(action) },
        { role: "user", content: `Observation:\n${this.clip(result, 12000)}` }
      );
    }

    this.agentKeyMap.delete(agent.id);
    this.updateAgentsList();
  }

  private killAgent(id: string): void {
    if (!id) return;
    this.subAgents.delete(id);
    this.agentKeyMap.delete(id);
    this.updateAgentsList();
    this.trace(`Killed agent ${id}`);
  }

  private async waitAgents(ids?: string[]): Promise<void> {
    const targetIds = ids && ids.length ? ids : Array.from(this.subAgents.keys());
    while (true) {
      const allDone = targetIds.every((id) => {
        const a = this.subAgents.get(id);
        return !a || a.status === "done" || a.status === "error";
      });
      if (allDone) break;
      await new Promise((r) => setTimeout(r, 250));
    }
  }

  private collectAgentResults(): string {
    return Array.from(this.subAgents.values())
      .filter((a) => a.result)
      .map((a) => `## ${a.mode.toUpperCase()} (${a.id})\n${a.result}`)
      .join("\n\n---\n\n");
  }

  private updateAgentsList(): void {
    this.state.subAgents = Array.from(this.subAgents.values());
    this.syncState();
  }

  private appendStreamDelta(delta: string): void {
    if (!delta) return;
    const last = this.state.messages[this.state.messages.length - 1];
    if (!last || last.role !== "assistant") {
      this.state.messages.push({ role: "assistant", content: delta });
    } else {
      last.content += delta;
    }
  }

  private parseChatContent(data: any): string {
    const content = data?.choices?.[0]?.message?.content;
    if (typeof content === "string") return content;
    if (Array.isArray(content)) {
      return content
        .map((x: any) => (typeof x?.text === "string" ? x.text : typeof x?.content === "string" ? x.content : ""))
        .filter(Boolean)
        .join("\n");
    }
    return "";
  }

  private resolveModel(kind: "controller" | "agent", explicit?: string): string {
    if (explicit && explicit.trim()) return explicit.trim();
    return kind === "agent" ? this.getAgentModel() : this.getControllerModel();
  }

  private async takeKey(kind: "controller" | "agent", keyIdx = -1): Promise<{ key: string; index: number }> {
    const pool = this.getPool(kind);
    if (keyIdx >= 0) return pool.takeByIndex(keyIdx);

    return pool.take((ms) => {
      const sec = Math.max(0.2, ms / 1000).toFixed(1);
      this.trace(`${kind} keypool: waiting ${sec}s`);
      this.view?.webview.postMessage({ type: "status", text: `Waiting ${kind} slot: ${sec}s` });
    });
  }

  private async callLLMText(messages: Message[], useStream: boolean): Promise<string> {
    return this.callLLMWithOptions(messages, {
      kind: "controller",
      keyIdx: -1,
      stream: !!useStream,
      model: this.getControllerModel(),
    });
  }

  private async callLLM(messages: Message[], keyIdx = -1, kind: "controller" | "agent" = "controller", model?: string): Promise<string> {
    return this.callLLMWithOptions(messages, {
      kind,
      keyIdx,
      stream: false,
      model: this.resolveModel(kind, model),
    });
  }

  private async callLLMWithOptions(
    messages: Message[],
    opts: { kind: "controller" | "agent"; keyIdx: number; stream: boolean; model: string }
  ): Promise<string> {
    const { kind, keyIdx, stream, model } = opts;
    const pool = this.getPool(kind);
    const url = this.chatUrl();
    const payload: Record<string, unknown> = {
      model,
      messages: messages.map((m) => ({ role: m.role, content: m.content })),
      stream,
      reasoning_effort: this.state.reasoning,
      reasoning_summary: this.state.summary,
      max_tokens: 2200,
    };

    let lastError: Error | null = null;

    for (let attempt = 0; attempt < 4; attempt++) {
      await this.waitForModelCooldown(kind, model);
      const wantedIdx = attempt === 0 ? keyIdx : -1;
      const { key, index } = await this.takeKey(kind, wantedIdx);

      const controller = new AbortController();
      const timeout = setTimeout(() => controller.abort(), 95000);
      try {
        const res = await fetch(url, {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` },
          body: JSON.stringify(payload),
          signal: controller.signal,
        });

        if (res.status === 429) {
          pool.mark429(index, 60);
          const retryAfterRaw = res.headers.get("retry-after") || "";
          const retryAfterSec = Math.max(0, Number.parseInt(retryAfterRaw, 10) || 0);
          const cooldownSec = this.registerModel429(kind, model, retryAfterSec);
          this.trace(`${kind} 429 on '${model}' via key #${index + 1}${cooldownSec > 0 ? `, cooling model ${cooldownSec}s` : ""}`);
          if (attempt < 3) {
            continue;
          }
          throw new Error(`Rate limited [429] on ${kind} model '${model}'`);
        }

        if (!res.ok) {
          const detail = await res.text();
          throw new Error(`API error [${res.status}] ${this.clip(detail, 600)}`);
        }

        if (!stream) {
          const data = await res.json();
          this.clearModel429(kind, model);
          return this.parseChatContent(data);
        }

        if (!res.body) {
          const data = await res.json();
          return this.parseChatContent(data);
        }

        const reader = res.body.getReader();
        const decoder = new TextDecoder("utf-8");
        let buffer = "";
        let out = "";

        while (true) {
          const { value, done } = await reader.read();
          if (done) break;
          buffer += decoder.decode(value, { stream: true });

          const lines = buffer.split(/\r?\n/);
          buffer = lines.pop() || "";

          for (const line of lines) {
            const t = line.trim();
            if (!t.startsWith("data:")) continue;
            const jsonPart = t.slice(5).trim();
            if (!jsonPart || jsonPart === "[DONE]") continue;

            try {
              const chunk = JSON.parse(jsonPart);
              const delta = chunk?.choices?.[0]?.delta?.content;
              if (typeof delta === "string" && delta) {
                out += delta;
                if (kind === "controller") {
                  this.appendStreamDelta(delta);
                  this.view?.webview.postMessage({ type: "delta", text: delta });
                }
              }
            } catch {
              // ignore malformed chunk
            }
          }
        }

        this.clearModel429(kind, model);
        return out;
      } catch (e) {
        lastError = e instanceof Error ? e : new Error(String(e));
        if (attempt >= 3) throw lastError;
      } finally {
        clearTimeout(timeout);
      }
    }

    throw lastError || new Error(`Unknown model error on ${kind} '${model}'`);
  }

  private initializeSessions(): void {
    const raw = Array.isArray(this.state.sessions) ? this.state.sessions : [];
    const nowIso = new Date().toISOString();
    this.state.sessions = raw
      .filter((s) => s && typeof s.id === "string")
      .map((s) => ({
        id: String(s.id),
        title: typeof s.title === "string" && s.title.trim() ? s.title.trim() : "Recovered Chat",
        createdAt: typeof s.createdAt === "string" && s.createdAt ? s.createdAt : nowIso,
        updatedAt: typeof s.updatedAt === "string" && s.updatedAt ? s.updatedAt : nowIso,
        messages: Array.isArray(s.messages) ? s.messages : [],
      } as ChatSession));

    if (!this.state.sessions.length && this.state.messages.length) {
      const recovered = this.createSessionFromMessages(this.state.messages, "Recovered Chat");
      this.state.sessions = [recovered];
      this.state.activeSessionId = recovered.id;
    }

    if (!this.state.activeSessionId && this.state.sessions.length) {
      const sorted = [...this.state.sessions].sort((a, b) => (a.updatedAt < b.updatedAt ? 1 : -1));
      this.state.activeSessionId = sorted[0].id;
    }

    if (this.state.activeSessionId) {
      const active = this.state.sessions.find((s) => s.id === this.state.activeSessionId);
      if (active) this.state.messages = Array.isArray(active.messages) ? [...active.messages] : [];
    }
  }

  private createSessionFromMessages(messages: Message[], title?: string): ChatSession {
    const now = new Date().toISOString();
    const id = `session-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
    return {
      id,
      title: title || this.makeSessionTitle(messages),
      createdAt: now,
      updatedAt: now,
      messages: [...messages],
    };
  }

  private makeSessionTitle(messages: Message[]): string {
    const firstUser = messages.find((m) => m.role === "user" && typeof m.content === "string" && m.content.trim());
    if (!firstUser) return "New Chat";
    const oneLine = firstUser.content.replace(/\s+/g, " ").trim();
    return oneLine.slice(0, 48) || "New Chat";
  }

  private ensureActiveSession(): void {
    if (this.state.activeSessionId) return;
    const session = this.createSessionFromMessages(this.state.messages, this.state.messages.length ? undefined : "New Chat");
    this.state.sessions = [session, ...this.state.sessions].slice(0, 200);
    this.state.activeSessionId = session.id;
  }

  private syncActiveSessionFromMessages(): void {
    this.ensureActiveSession();
    const id = this.state.activeSessionId;
    if (!id) return;

    const idx = this.state.sessions.findIndex((s) => s.id === id);
    const now = new Date().toISOString();
    const title = this.makeSessionTitle(this.state.messages);

    if (idx < 0) {
      this.state.sessions.unshift({
        id,
        title,
        createdAt: now,
        updatedAt: now,
        messages: [...this.state.messages],
      });
      this.state.sessions = this.state.sessions.slice(0, 200);
      return;
    }

    const prev = this.state.sessions[idx];
    this.state.sessions[idx] = {
      ...prev,
      title: prev.title === "New Chat" || !prev.title ? title : prev.title,
      updatedAt: now,
      messages: [...this.state.messages],
    };
  }

  private createNewSession(): void {
    this.state.messages = [];
    const session = this.createSessionFromMessages([], "New Chat");
    this.state.sessions = [session, ...this.state.sessions].slice(0, 200);
    this.state.activeSessionId = session.id;
  }

  private loadSession(id: string): void {
    const s = this.state.sessions.find((x) => x.id === id);
    if (!s) return;
    this.state.activeSessionId = s.id;
    this.state.messages = Array.isArray(s.messages) ? [...s.messages] : [];
    s.updatedAt = new Date().toISOString();
  }

  private deleteSession(id: string): void {
    const idx = this.state.sessions.findIndex((x) => x.id === id);
    if (idx < 0) return;
    const wasActive = this.state.activeSessionId === id;
    this.state.sessions.splice(idx, 1);

    if (wasActive) {
      const next = this.state.sessions[0];
      if (next) {
        this.state.activeSessionId = next.id;
        this.state.messages = [...next.messages];
      } else {
        this.createNewSession();
      }
    }
  }

  private clearTerminalSubAgents(): void {
    const keep = Array.from(this.subAgents.values()).filter((a) => a.status === "running" || a.status === "idle");
    this.subAgents.clear();
    for (const a of keep) this.subAgents.set(a.id, a);
    this.agentKeyMap.forEach((_, id) => {
      if (!this.subAgents.has(id)) this.agentKeyMap.delete(id);
    });
    this.updateAgentsList();
  }

  private ensureProjectSnapshot(force = false): string {
    const now = Date.now();
    if (!force && this.projectSnapshot && now - this.projectSnapshotAt < 120000) {
      return this.projectSnapshot;
    }

    try {
      const root = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
      if (!root) {
        this.projectSnapshot = "No workspace folder opened.";
        this.projectSnapshotAt = now;
        return this.projectSnapshot;
      }

      const skip = new Set([".git", "node_modules", "dist", "build", ".venv", "venv", "__pycache__"]);
      const entries = fs
        .readdirSync(root, { withFileTypes: true })
        .filter((e) => !e.name.startsWith(".") || e.name === ".vscode")
        .sort((a, b) => a.name.localeCompare(b.name));

      const topDirs = entries.filter((e) => e.isDirectory() && !skip.has(e.name)).slice(0, 12);
      const topFiles = entries.filter((e) => e.isFile()).slice(0, 18).map((e) => e.name);

      const dirLines: string[] = [];
      for (const d of topDirs) {
        const dirPath = path.join(root, d.name);
        let children: string[] = [];
        try {
          children = fs
            .readdirSync(dirPath, { withFileTypes: true })
            .filter((c) => !c.name.startsWith("."))
            .slice(0, 8)
            .map((c) => (c.isDirectory() ? `${c.name}/` : c.name));
        } catch {
          children = [];
        }
        dirLines.push(`- ${d.name}/ ${children.length ? `-> ${children.join(", ")}` : ""}`.trim());
      }

      const keyFiles = [
        "README.md",
        "package.json",
        "pyproject.toml",
        "requirements.txt",
        "tsconfig.json",
        "setup.py",
      ].filter((f) => fs.existsSync(path.join(root, f)));

      this.projectSnapshot = [
        `Root: ${path.basename(root)}`,
        `Top files: ${topFiles.join(", ") || "(none)"}`,
        "Top dirs:",
        ...(dirLines.length ? dirLines : ["- (none)"]),
        `Key files: ${keyFiles.join(", ") || "(none)"}`,
      ].join("\n");
      this.projectSnapshotAt = now;
      return this.projectSnapshot;
    } catch (e) {
      this.projectSnapshot = `Snapshot error: ${String(e)}`;
      this.projectSnapshotAt = now;
      return this.projectSnapshot;
    }
  }
  private buildAttachmentPayload(inputText: string): { modelText: string; displayText: string } {
    const text = String(inputText || "").trim();
    const files = Array.isArray(this.state.textAttachments) ? this.state.textAttachments : [];
    const names = files.map((f) => f.name).filter(Boolean);
    const displayBase = text || (names.length ? "Analyze attached files." : "");
    const displayText = names.length ? `${displayBase || "Analyze attached files."}\n\n[Attached files: ${names.join(", ")}]` : displayBase;

    if (!files.length) {
      return { modelText: text, displayText: displayText || text };
    }

    const fileBlocks = files
      .map((file) => [`=== ATTACHED FILE: ${file.name} ===`, String(file.content || ""), "=== END ATTACHED FILE ==="].join("\n"))
      .join("\n\n");
    const modelBase = text || "Analyze the attached files and answer based on them.";
    return {
      modelText: `${modelBase}\n\nAttached text files:\n${fileBlocks}`.trim(),
      displayText: displayText || modelBase,
    };
  }

  private clearPendingAttachments(): void {
    this.state.textAttachments = [];
    this.state.image = null;
  }

  private clip(text: string, max: number): string {
    if (!text) return "";
    return text.length > max ? `${text.slice(0, max)}\n... [truncated]` : text;
  }

  private toolCacheKey(action: AgentAction): string | null {
    switch (action.action) {
      case "list_files":
      case "read_file":
      case "read_files":
      case "inspect_project":
      case "grep_text":
      case "mcp_list":
        return JSON.stringify(action);
      default:
        return null;
    }
  }

  private invalidateToolCaches(): void {
    this.toolCache.clear();
    this.projectSnapshot = "";
    this.projectSnapshotAt = 0;
  }

  private async executeActionSmart(action: AgentAction): Promise<string> {
    const cacheKey = this.toolCacheKey(action);
    if (cacheKey) {
      const cached = this.toolCache.get(cacheKey);
      if (cached && Date.now() - cached.at < 120000) {
        this.trace(`cache hit -> ${action.action}`);
        return cached.result;
      }
    }

    const result = await this.executeAction(action);

    switch (action.action) {
      case "write_file":
      case "append_file":
      case "delete_file":
      case "make_dir":
        this.invalidateToolCaches();
        break;
      default:
        if (cacheKey) this.toolCache.set(cacheKey, { at: Date.now(), result });
        break;
    }

    return result;
  }

  private modelBucket(kind: "controller" | "agent", model: string): string {
    return `${kind}:${String(model || "").trim().toLowerCase()}`;
  }

  private async waitForModelCooldown(kind: "controller" | "agent", model: string): Promise<void> {
    const bucket = this.modelBucket(kind, model);
    const until = this.modelCooldownUntil.get(bucket) || 0;
    const waitMs = until - Date.now();
    if (waitMs > 0) {
      const sec = Math.max(0.2, waitMs / 1000).toFixed(1);
      this.trace(`${kind} model throttle for '${model}': waiting ${sec}s`);
      this.view?.webview.postMessage({ type: "status", text: `Cooling down ${kind} model: ${sec}s` });
      await new Promise((r) => setTimeout(r, waitMs));
    }
  }

  private registerModel429(kind: "controller" | "agent", model: string, retryAfterSec = 0): number {
    const bucket = this.modelBucket(kind, model);
    const now = Date.now();
    const recent = (this.model429History.get(bucket) || []).filter((t) => t > now - 20000);
    recent.push(now);
    this.model429History.set(bucket, recent);
    const adaptiveSec = recent.length >= 3 ? 60 : recent.length >= 2 ? 20 : 0;
    const cooldownSec = Math.max(retryAfterSec, adaptiveSec);
    if (cooldownSec > 0) {
      this.modelCooldownUntil.set(bucket, now + cooldownSec * 1000);
    }
    return cooldownSec;
  }

  private clearModel429(kind: "controller" | "agent", model: string): void {
    const bucket = this.modelBucket(kind, model);
    this.model429History.delete(bucket);
    this.modelCooldownUntil.delete(bucket);
  }

  // Implemented in part 3
  public getHtml: (webview: vscode.Webview) => string = () => "";
  public executeAction: (action: AgentAction) => Promise<string> = async () => "";
  public parseAction: (response: string) => AgentAction | null = () => null;
  public getSystemPrompt: (mode: Mode) => string = () => "";
  public getOrchestratorPrompt: () => string = () => "";
  public getSubAgentPrompt: (agent: SubAgent) => string = () => "";
  public refreshModels: () => Promise<void> = async () => {};
  public connectMCPServer: (name?: string) => Promise<void> = async () => {};
  public disconnectMCPServer: (name?: string) => Promise<void> = async () => {};
  public refreshMCP: () => Promise<void> = async () => {};
  public callMCPTool: (payload?: Record<string, unknown>) => Promise<void> = async () => {};
  public attachFile: () => Promise<void> = async () => {};
  public attachImage: () => Promise<void> = async () => {};
  public syncState: () => void = () => {};
  public saveState: () => void = () => {};
  public sendError: (msg: string) => void = () => {};
  public trace: (msg: string) => void = () => {};
}









































