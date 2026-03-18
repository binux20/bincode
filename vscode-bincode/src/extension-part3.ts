import * as vscode from "vscode";
import * as fs from "fs";
import * as path from "path";
import { spawn } from "child_process";
import { Mode, AgentAction, SubAgent, ModelInfo, STORAGE, UIState } from "./extension-part1";
import { BinCodeProvider } from "./extension-part2";
import { createMCPManager } from "./mcp/manager";
import { createPolicyEngine } from "./policy/engine";
import { MCPServerConfig } from "./core/types";

export function extendProvider(provider: BinCodeProvider, ctx: vscode.ExtensionContext) {
  const state = (provider as unknown as { state: UIState }).state;
  const view = () => (provider as unknown as { view?: vscode.WebviewView }).view;

  const policyEngine = createPolicyEngine();
  const mcpConfigs = new Map<string, MCPServerConfig>();

  const mcpManager = createMCPManager({
    onServerStatus: () => {
      refreshMCPState(false);
      provider.syncState();
    },
    onToolsDiscovered: () => {
      refreshMCPState(false);
      provider.syncState();
    },
    onError: (name, error) => {
      provider.trace(`MCP ${name}: ${error}`);
      refreshMCPState(false);
      provider.syncState();
    },
    onLog: (line) => {
      provider.trace(`MCP ${line}`);
    },
  });

  ctx.subscriptions.push({
    dispose: () => {
      void mcpManager.disconnectAll();
    },
  });

  function workspaceRoot(): string | null {
    return vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || null;
  }

  function resolvePath(p: string): string | null {
    const root = workspaceRoot();
    if (!root) return null;
    const resolved = path.resolve(root, p || ".");
    return resolved === root || resolved.startsWith(root + path.sep) ? resolved : null;
  }

  function clip(text: string, max = 12000): string {
    if (!text) return "";
    return text.length > max ? `${text.slice(0, max)}\n... [truncated]` : text;
  }

  function shouldRequireConfirm(): boolean {
    return vscode.workspace.getConfiguration("bincode").get<boolean>("policy.requireConfirmation", true);
  }

  function parseMaybeJson(raw: string): unknown {
    try {
      return JSON.parse(raw);
    } catch {
      return null;
    }
  }

  function readJsonFile(filePath: string): unknown {
    if (!fs.existsSync(filePath)) return null;
    try {
      const text = fs.readFileSync(filePath, "utf8");
      return parseMaybeJson(text);
    } catch {
      return null;
    }
  }

  function loadMCPConfigsFromWorkspace(): Map<string, MCPServerConfig> {
    const out = new Map<string, MCPServerConfig>();
    const root = workspaceRoot();
    if (!root) return out;

    const configPath = path.join(root, ".vscode", "bincode.mcp.json");
    const raw = readJsonFile(configPath) as
      | { servers?: Record<string, MCPServerConfig> }
      | Record<string, MCPServerConfig>
      | null;
    if (!raw) return out;

    const servers = raw && typeof raw === "object" && "servers" in raw ? (raw as { servers?: Record<string, MCPServerConfig> }).servers : (raw as Record<string, MCPServerConfig>);
    if (!servers || typeof servers !== "object") return out;

    for (const [name, cfg] of Object.entries(servers)) {
      if (!cfg || typeof cfg !== "object") continue;
      out.set(name, cfg);
    }

    return out;
  }

  function loadMCPConfigsFromStorage(): Map<string, MCPServerConfig> {
    const out = new Map<string, MCPServerConfig>();
    const saved = ctx.globalState.get<Record<string, MCPServerConfig>>(STORAGE.mcpServers, {});
    for (const [name, cfg] of Object.entries(saved || {})) {
      if (!cfg || typeof cfg !== "object") continue;
      out.set(name, cfg);
    }
    return out;
  }

  function saveMCPConfigsToStorage(): void {
    const obj: Record<string, MCPServerConfig> = {};
    for (const [name, cfg] of mcpConfigs.entries()) obj[name] = cfg;
    void ctx.globalState.update(STORAGE.mcpServers, obj);
  }

  function registerMCPConfigs(configs: Map<string, MCPServerConfig>): void {
    for (const [name, cfg] of configs.entries()) {
      mcpConfigs.set(name, cfg);
      mcpManager.addServer(name, cfg);
    }
  }

  function refreshMCPState(trace = true): void {
    const statuses = mcpManager.getStatus();
    state.mcpServers = statuses.map((s) => ({
      name: s.name,
      status: s.status,
      tools: s.tools,
      error: s.error,
    }));

    state.mcpTools = mcpManager.getAllTools().map((t) => ({
      server: t.server,
      name: t.name,
      description: t.description,
    }));

    if (trace) provider.trace(`MCP: ${state.mcpServers.length} server(s), ${state.mcpTools.length} tool(s)`);
  }

  function listFiles(dir: string, limit: number): string {
    const p = resolvePath(dir || ".");
    if (!p) return "Error: invalid path";

    const files: string[] = [];
    const maxItems = Math.max(1, Math.min(limit || 120, 3000));
    const skipDirs = new Set([".git", "node_modules", ".venv", "venv", "__pycache__", ".idea", ".vscode", "dist", "build"]);

    const walk = (d: string, prefix = "") => {
      if (files.length >= maxItems) return;
      let entries: fs.Dirent[] = [];
      try {
        entries = fs.readdirSync(d, { withFileTypes: true });
      } catch {
        return;
      }

      for (const e of entries) {
        if (files.length >= maxItems) break;
        if (e.name.startsWith(".")) continue;
        if (e.isDirectory() && skipDirs.has(e.name)) continue;

        const rel = prefix ? `${prefix}/${e.name}` : e.name;
        if (e.isDirectory()) {
          files.push(rel + "/");
          walk(path.join(d, e.name), rel);
        } else {
          files.push(rel);
        }
      }
    };

    walk(p);
    return files.length ? files.join("\n") : "(empty)";
  }

  function readFile(filePath: string, limit?: number): string {
    const p = resolvePath(filePath);
    if (!p) return "Error: invalid path";
    if (!fs.existsSync(p)) return "Error: file not found";

    try {
      const stat = fs.statSync(p);
      if (stat.isDirectory()) return "Error: path is a directory";

      const buffer = fs.readFileSync(p);
      if (buffer.includes(0)) return `Binary file: ${filePath} (${buffer.length} bytes)`;

      const text = buffer.toString("utf8");
      const maxChars = Math.max(10000, Math.min(800000, (limit || 1200) * 260));
      if (text.length <= maxChars) return text;

      const lines = text.split(/\r?\n/);
      const head = lines.slice(0, 220).join("\n");
      const tail = lines.slice(Math.max(0, lines.length - 220)).join("\n");

      const signatures = lines
        .filter((ln) => /^(\s*)(class |def |function |export |async |interface |type |const |let |fn )/.test(ln))
        .slice(0, 320)
        .join("\n");

      const hotspots = lines
        .filter((ln) => /(error|exception|traceback|todo|fixme|warning|deprecated|failed)/i.test(ln))
        .slice(0, 180)
        .join("\n");

      return [
        `[SMART-READ] file=${filePath}`,
        `size=${text.length} chars, lines=${lines.length}`,
        "--- HEAD ---",
        head,
        "--- SIGNATURES ---",
        signatures || "(none)",
        "--- HOTSPOTS ---",
        hotspots || "(none)",
        "--- TAIL ---",
        tail,
        "--- END ---",
      ].join("\n");
    } catch (e) {
      return `Error: ${String(e)}`;
    }
  }


  function readFiles(paths: string[], limit?: number): string {
    const items = Array.isArray(paths) ? paths : [];
    if (!items.length) return "Error: no file paths provided";

    const unique: string[] = [];
    const seen = new Set<string>();
    for (const item of items) {
      const value = String(item || "").trim();
      if (!value || seen.has(value)) continue;
      seen.add(value);
      unique.push(value);
      if (unique.length >= 12) break;
    }

    if (!unique.length) return "Error: no valid file paths provided";

    return unique.map((item) => [`=== FILE: ${item} ===`, readFile(item, limit)].join("\n")).join("\n\n");
  }


  function inspectProject(limit?: number): string {
    const root = workspaceRoot();
    if (!root) return "Error: no workspace";

    const maxFiles = Math.max(80, Math.min(limit || 400, 2000));
    const skipDirs = new Set([".git", "node_modules", ".venv", "venv", "__pycache__", ".idea", ".vscode", "dist", "build", "coverage"]);
    const sourceExt = new Set([".py", ".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".json", ".md", ".toml", ".yaml", ".yml", ".rs", ".go", ".java", ".cs"]);
    const files: Array<{ rel: string; size: number }> = [];
    const extCount = new Map<string, number>();
    const todoHits: string[] = [];
    const signatures: string[] = [];

    const walk = (dir: string, prefix = "") => {
      if (files.length >= maxFiles) return;
      let entries: fs.Dirent[] = [];
      try {
        entries = fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name));
      } catch {
        return;
      }

      for (const entry of entries) {
        if (files.length >= maxFiles) break;
        if (entry.name.startsWith(".")) continue;
        if (entry.isDirectory() && skipDirs.has(entry.name)) continue;

        const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
        const full = path.join(dir, entry.name);

        if (entry.isDirectory()) {
          walk(full, rel);
          continue;
        }

        let stat: fs.Stats;
        try {
          stat = fs.statSync(full);
        } catch {
          continue;
        }

        files.push({ rel, size: stat.size });
        const ext = path.extname(entry.name).toLowerCase() || "(none)";
        extCount.set(ext, (extCount.get(ext) || 0) + 1);

        if (stat.size > 350000 || !sourceExt.has(ext)) continue;

        try {
          const buffer = fs.readFileSync(full);
          if (buffer.includes(0)) continue;
          const text = buffer.toString("utf8");
          const lines = text.split(/\r?\n/);

          if (todoHits.length < 80) {
            for (let i = 0; i < lines.length && todoHits.length < 80; i++) {
              if (/(TODO|FIXME|XXX|HACK|BUG)/i.test(lines[i])) {
                todoHits.push(`${rel}:${i + 1}: ${lines[i].trim()}`);
              }
            }
          }

          const interesting = /(main|app|index|server|client|bot|provider|runtime|engine|config|auth|extension)/i.test(rel);
          if (interesting && signatures.length < 120) {
            for (let i = 0; i < lines.length && signatures.length < 120; i++) {
              const ln = lines[i];
              if (/^(\s*)(class |def |function |export |async |interface |type |const |let )/.test(ln)) {
                signatures.push(`${rel}:${i + 1}: ${ln.trim()}`);
              }
            }
          }
        } catch {
          // ignore file parse issues
        }
      }
    };

    walk(root);

    const topFiles = files
      .slice()
      .sort((a, b) => b.size - a.size)
      .slice(0, 12)
      .map((f) => `- ${f.rel} (${f.size} bytes)`);

    const keyFiles = files
      .map((f) => f.rel)
      .filter((rel) => /(^|\/)(README\.md|package\.json|pyproject\.toml|requirements\.txt|tsconfig\.json|setup\.py|Cargo\.toml|go\.mod|extension\.ts|main\.(py|ts|js)|app\.(py|ts|js)|bot\.py)$/i.test(rel))
      .slice(0, 24);

    const extSummary = Array.from(extCount.entries())
      .sort((a, b) => b[1] - a[1])
      .slice(0, 12)
      .map(([ext, count]) => `${ext}: ${count}`);

    return [
      `[PROJECT-INSPECT] root=${path.basename(root)}`,
      `files_scanned=${files.length}`,
      `file_types=${extSummary.join(", ") || "(none)"}`,
      "--- KEY FILES ---",
      ...(keyFiles.length ? keyFiles.map((f) => `- ${f}`) : ["(none)"]),
      "--- LARGEST FILES ---",
      ...(topFiles.length ? topFiles : ["(none)"]),
      "--- TODO / FIXME ---",
      ...(todoHits.length ? todoHits : ["(none)"]),
      "--- SIGNATURES ---",
      ...(signatures.length ? signatures : ["(none)"]),
      "--- END ---",
    ].join("\n");
  }

  function writeFile(filePath: string, content: string): string {
    const p = resolvePath(filePath);
    if (!p) return "Error: invalid path";
    try {
      const dir = path.dirname(p);
      if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
      fs.writeFileSync(p, content ?? "", "utf8");
      return `Written ${String(content || "").length} chars to ${filePath}`;
    } catch (e) {
      return `Error: ${String(e)}`;
    }
  }

  function appendFile(filePath: string, content: string): string {
    const p = resolvePath(filePath);
    if (!p) return "Error: invalid path";
    try {
      const dir = path.dirname(p);
      if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
      fs.appendFileSync(p, content ?? "", "utf8");
      return `Appended ${String(content || "").length} chars to ${filePath}`;
    } catch (e) {
      return `Error: ${String(e)}`;
    }
  }

  function makeDir(dirPath: string): string {
    const p = resolvePath(dirPath);
    if (!p) return "Error: invalid path";
    try {
      fs.mkdirSync(p, { recursive: true });
      return `Created directory: ${dirPath}`;
    } catch (e) {
      return `Error: ${String(e)}`;
    }
  }

  function deleteFile(filePath: string): string {
    const p = resolvePath(filePath);
    if (!p) return "Error: invalid path";
    if (!fs.existsSync(p)) return "Error: file not found";

    try {
      fs.unlinkSync(p);
      return `Deleted: ${filePath}`;
    } catch (e) {
      return `Error: ${String(e)}`;
    }
  }
  function grepText(pattern: string, searchPath?: string, limit?: number): string {
    const root = workspaceRoot();
    if (!root) return "Error: no workspace";

    const targetPath = searchPath ? resolvePath(searchPath) : root;
    if (!targetPath) return "Error: invalid path";

    let regex: RegExp;
    try {
      regex = new RegExp(pattern, "i");
    } catch (e) {
      return `Error: invalid regex: ${String(e)}`;
    }

    const maxResults = Math.max(1, Math.min(limit || 120, 2000));
    const skipDirs = new Set([".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build"]);
    const results: string[] = [];

    const search = (dir: string) => {
      if (results.length >= maxResults) return;
      let entries: fs.Dirent[] = [];
      try {
        entries = fs.readdirSync(dir, { withFileTypes: true });
      } catch {
        return;
      }

      for (const e of entries) {
        if (results.length >= maxResults) break;
        if (e.name.startsWith(".")) continue;
        const fullPath = path.join(dir, e.name);

        if (e.isDirectory()) {
          if (skipDirs.has(e.name)) continue;
          search(fullPath);
          continue;
        }

        try {
          const buf = fs.readFileSync(fullPath);
          if (buf.includes(0)) continue;
          const content = buf.toString("utf8");
          const lines = content.split(/\r?\n/);
          for (let i = 0; i < lines.length && results.length < maxResults; i++) {
            if (regex.test(lines[i])) {
              results.push(`${path.relative(root, fullPath)}:${i + 1}: ${lines[i].trim().slice(0, 300)}`);
            }
          }
        } catch {
          // skip invalid files
        }
      }
    };

    search(targetPath);
    return results.length ? results.join("\n") : "(no matches)";
  }

  function runRawCommand(command: string, timeout?: number): Promise<string> {
    return new Promise((resolve) => {
      const root = workspaceRoot() || process.cwd();
      let proc: ReturnType<typeof spawn> | null = null;

      try {
        proc = spawn(command, {
          shell: true,
          cwd: root,
          timeout: Math.max(1000, timeout || 120000),
        });
      } catch (e) {
        resolve(`Error: ${String(e)}`);
        return;
      }

      let stdout = "";
      let stderr = "";

      proc.stdout?.on("data", (d: Buffer) => {
        stdout += d.toString("utf8");
      });
      proc.stderr?.on("data", (d: Buffer) => {
        stderr += d.toString("utf8");
      });

      proc.on("close", (code) => {
        if (code === 0) {
          resolve(clip(stdout || "(success)", 14000));
          return;
        }
        resolve(clip(`Exit ${code}` + "\n" + (stderr || stdout), 14000));
      });

      proc.on("error", (e: Error) => {
        resolve(`Error: ${e.message}`);
      });
    });
  }

  async function runCommand(command: string, timeout?: number): Promise<string> {
    const raw = String(command || "").trim();
    if (!raw) return "Error: empty command";

    if (/^(python|python3|py)\s*$/i.test(raw)) {
      return "Blocked: interactive Python shell is not allowed. Use `py script.py`.";
    }

    const normalized = raw.replace(/^python3(\s|$)/i, "py ").replace(/^python(\s|$)/i, "py ");
    let result = await runRawCommand(normalized, timeout);

    if (/^(py\s+)/i.test(normalized) && /not recognized|is not recognized|not found/i.test(result)) {
      const fallback = normalized.replace(/^py(\s|$)/i, "python ");
      const second = await runRawCommand(fallback, timeout);
      result = `${result}\n\n[Fallback python]\n${second}`;
    }

    return result;
  }

  async function webSearch(query: string): Promise<string> {
    try {
      const controller = new AbortController();
      const timer = setTimeout(() => controller.abort(), 20000);
      const res = await fetch(`https://api.duckduckgo.com/?q=${encodeURIComponent(query)}&format=json&no_html=1`, {
        signal: controller.signal,
      });
      clearTimeout(timer);

      if (!res.ok) return `Search error: ${res.status}`;
      const data = (await res.json()) as {
        AbstractText?: string;
        RelatedTopics?: Array<{ Text?: string }>;
      };

      const lines: string[] = [];
      if (typeof data.AbstractText === "string" && data.AbstractText.trim()) {
        lines.push(data.AbstractText.trim());
      }

      for (const item of Array.isArray(data.RelatedTopics) ? data.RelatedTopics.slice(0, 8) : []) {
        if (typeof item?.Text === "string" && item.Text.trim()) lines.push(item.Text.trim());
      }

      lines.push(`Source: https://duckduckgo.com/?q=${encodeURIComponent(query)}`);
      return lines.join("\n\n") || "No results found";
    } catch (e) {
      return `Search error: ${String(e)}`;
    }
  }

  async function approveIfNeeded(action: AgentAction): Promise<{ ok: boolean; message?: string }> {
    const verdict = policyEngine.evaluate(action as never);
    if (verdict.decision === "allow") return { ok: true };

    if (verdict.decision === "deny") {
      return { ok: false, message: `Denied by policy: ${verdict.reason || "blocked"}` };
    }

    if (!shouldRequireConfirm()) return { ok: true };

    const response = await vscode.window.showWarningMessage(
      `BinCode wants to run: ${action.action}${verdict.reason ? ` (${verdict.reason})` : ""}`,
      { modal: true },
      "Allow once",
      "Deny"
    );

    if (response !== "Allow once") {
      return { ok: false, message: "User denied action." };
    }

    return { ok: true };
  }

  provider.executeAction = async (action: AgentAction): Promise<string> => {
    const approved = await approveIfNeeded(action);
    if (!approved.ok) return approved.message || "Action denied";

    switch (action.action) {
      case "list_files":
        return listFiles(action.path || ".", action.limit || 120);
      case "read_file":
        return readFile(action.path, action.limit);
      case "read_files":
        return readFiles(action.paths, action.limit);
      case "inspect_project":
        return inspectProject(action.limit);
      case "write_file":
        return writeFile(action.path, action.content);
      case "append_file":
        return appendFile(action.path, action.content);
      case "make_dir":
        return makeDir(action.path);
      case "delete_file":
        return deleteFile(action.path);
      case "grep_text":
        return grepText(action.pattern, action.path, action.limit);
      case "run_command":
        return runCommand(action.command, action.timeout);
      case "web_search":
        if (!state.webSearch) return "Web search is disabled in settings.";
        return webSearch(action.query);
      case "mcp_list": {
        refreshMCPState(false);
        if (!state.mcpServers.length) return "No MCP servers configured.";
        const servers = action.server
          ? state.mcpServers.filter((s) => s.name === action.server)
          : state.mcpServers;
        const tools = action.server
          ? state.mcpTools.filter((t) => t.server === action.server)
          : state.mcpTools;
        return [
          "Servers:",
          ...servers.map((s) => `- ${s.name} [${s.status}] tools=${s.tools}${s.error ? ` error=${s.error}` : ""}`),
          "",
          "Tools:",
          ...tools.map((t) => `- ${t.server}.${t.name}${t.description ? `: ${t.description}` : ""}`),
        ].join("\n");
      }
      case "mcp_call": {
        try {
          const result = await mcpManager.callTool(action.server, action.method, action.params || {});
          refreshMCPState(false);
          return typeof result === "string" ? result : clip(JSON.stringify(result, null, 2), 15000);
        } catch (e) {
          return `MCP call failed: ${String(e)}`;
        }
      }
      case "set_mode":
        if (!(state.experimentalEnabled && state.experimentalModes)) return "Mode switching is available only in Experimental settings.";
        if (!state.autoSwitch) return "Auto mode switching is disabled in settings.";
        state.mode = action.mode;
        state.modeLocked = false;
        provider.saveState();
        provider.syncState();
        return `Mode set to ${action.mode}`;
      case "spawn_agent":
      case "kill_agent":
      case "wait_agents":
      case "agent_status":
        return "Orchestrator action handled by runtime.";
      case "final":
        return action.message;
      default:
        return `Unknown action: ${(action as { action: string }).action}`;
    }
  };

  provider.parseAction = (response: string): AgentAction | null => {
    const raw = String(response || "").trim();
    if (!raw) return null;

    const normalize = (value: any): AgentAction | null => {
      if (!value || typeof value !== "object") return null;
      const action = typeof value.action === "string" ? value.action.trim() : "";
      if (!action) return null;

      const params = value.params && typeof value.params === "object" ? value.params : {};
      const pick = (...keys: string[]) => {
        for (const k of keys) {
          if (value[k] !== undefined) return value[k];
          if ((params as any)[k] !== undefined) return (params as any)[k];
        }
        return undefined;
      };

      if (action === "spawn_agent") {
        const idRaw = pick("id", "name");
        const modeRaw = String(pick("mode") || "code");
        const taskRaw = pick("task", "prompt", "message", "query");
        if (typeof taskRaw !== "string" || !taskRaw.trim()) return null;
        const validModes = new Set<Mode>(["auto", "ask", "code", "architect", "vision"]);
        const mode = validModes.has(modeRaw as Mode) ? (modeRaw as Mode) : "code";
        const id = typeof idRaw === "string" && idRaw.trim() ? idRaw.trim() : `agent-${Date.now()}`;
        return { action: "spawn_agent", id, mode, task: taskRaw.trim() };
      }

      if (action === "wait_agents") {
        const idsRaw = pick("ids", "names");
        if (Array.isArray(idsRaw)) {
          const ids = idsRaw.map((x) => String(x || "").trim()).filter(Boolean);
          return ids.length ? { action: "wait_agents", ids } : { action: "wait_agents" };
        }
        return { action: "wait_agents" };
      }

      if (action === "kill_agent") {
        const idRaw = pick("id", "name");
        if (typeof idRaw !== "string" || !idRaw.trim()) return null;
        return { action: "kill_agent", id: idRaw.trim() };
      }

      if (action === "agent_status") return { action: "agent_status" };



      if (action === "inspect_project") {
        const limit = Number(pick("limit") || 0) || undefined;
        return { action: "inspect_project", limit };
      }
      if (action === "read_files") {
        const rawPaths = pick("paths", "files");
        if (!Array.isArray(rawPaths)) return null;
        const paths = rawPaths.map((item) => String(item || "").trim()).filter(Boolean).slice(0, 12);
        if (!paths.length) return null;
        const limit = Number(pick("limit") || 0) || undefined;
        return { action: "read_files", paths, limit };
      }
      if (action === "set_mode") {
        const modeRaw = String(pick("mode") || "auto");
        const validModes = new Set<Mode>(["auto", "ask", "code", "architect", "vision"]);
        if (!validModes.has(modeRaw as Mode)) return null;
        return { action: "set_mode", mode: modeRaw as Mode };
      }

      if (action === "final") {
        const msg = pick("message", "text", "result");
        if (typeof msg === "string" && msg.trim()) return { action: "final", message: msg };

        const output = pick("output", "data", "payload");
        if (typeof output === "string" && output.trim()) {
          return { action: "final", message: output };
        }

        if (output && typeof output === "object") {
          const entries = Object.entries(output as Record<string, unknown>);
          if (entries.length) {
            const rendered = entries
              .map(([key, value]) => {
                const title = key.replace(/_/g, " ");
                if (typeof value === "string") {
                  return `## ${title}\n${value}`;
                }
                return `## ${title}\n\`\`\`json\n${JSON.stringify(value, null, 2)}\n\`\`\``;
              })
              .join("\n\n");
            return { action: "final", message: clip(rendered, 18000) };
          }
        }

        return null;
      }

      return value as AgentAction;
    };

    const candidates: string[] = [raw];
    const fence = raw.match(/```(?:json)?\s*([\s\S]*?)```/i);
    if (fence?.[1]) candidates.push(fence[1].trim());

    for (const candidate of candidates) {
      try {
        const parsed = JSON.parse(candidate);
        const normalized = normalize(parsed);
        if (normalized) return normalized;
      } catch {
        // continue
      }

      for (let i = 0; i < candidate.length; i++) {
        if (candidate[i] !== "{") continue;
        for (let j = candidate.length - 1; j > i; j--) {
          if (candidate[j] !== "}") continue;
          const fragment = candidate.slice(i, j + 1);
          try {
            const parsed = JSON.parse(fragment);
            const normalized = normalize(parsed);
            if (normalized) return normalized;
          } catch {
            // continue
          }
        }
      }
    }

    return null;
  };

  provider.getSystemPrompt = (mode: Mode): string => {
    const roleByMode: Record<Mode, string> = {
      auto: "adaptive assistant",
      ask: "chat assistant",
      code: "coding agent",
      architect: "software architect",
      vision: "vision analyst",
    };

    const experimentalModes = state.experimentalEnabled && state.experimentalModes;
    const experimentalMulti = state.experimentalEnabled && state.experimentalMultiAgent;

    const baseActions = [
      '{"action":"list_files","path":".","limit":120}',
      '{"action":"read_file","path":"src/file.ts","limit":1200}',
      '{"action":"read_files","paths":["src/a.ts","src/b.ts"],"limit":1200}',
      '{"action":"inspect_project","limit":300}',
      '{"action":"write_file","path":"src/file.ts","content":"..."}',
      '{"action":"append_file","path":"src/file.ts","content":"..."}',
      '{"action":"make_dir","path":"new_folder"}',
      '{"action":"delete_file","path":"old_file.ts"}',
      '{"action":"grep_text","pattern":"TODO","path":"src","limit":120}',
      '{"action":"run_command","command":"py script.py"}',
      '{"action":"web_search","query":"..."}',
      '{"action":"mcp_list"}',
      '{"action":"mcp_call","server":"name","method":"tool","params":{}}',
      '{"action":"final","message":"..."}',
    ];

    if (experimentalModes) {
      baseActions.splice(baseActions.length - 1, 0, '{"action":"set_mode","mode":"ask|code|architect|vision|auto"}');
    }

    return `You are BinCode, a production-ready ${roleByMode[mode]} integrated into VS Code.

Primary behavior:
- For repository analysis in an unfamiliar repo, start with inspect_project before drilling into files.
- Then use list_files + grep_text + read_files only for the specific areas that matter.
- If the workspace snapshot already answers the user, return final instead of burning more requests.
- After 2-4 useful tool calls, synthesize findings instead of looping for marginal details.
- Default to reliable single-agent execution.
- Keep API usage efficient; avoid unnecessary calls.
- If user asks a normal question, respond with final message directly.
- If user asks to modify code/files, use file/command tools and complete the task.
- Return exactly ONE JSON action object per turn.

Feature flags:
- Experimental modes enabled: ${experimentalModes ? "yes" : "no"}
- Experimental multi-agent enabled: ${experimentalMulti ? "yes" : "no"}

Strict rules:
- Never output markdown outside JSON.
- Never invent tool results.
- In single-agent flow, do not use spawn_agent/wait_agents/kill_agent/agent_status.
- If blocked, return final with clear reason and next step.

Allowed actions:
${baseActions.map((a) => `- ${a}`).join("\n")}

Mode hints:
- ask: explain and answer clearly.
- code: implement and validate code changes.
- architect: analyze structure and provide technical plan.
- vision: process image context if available.
- auto: choose best strategy for quality/safety.

Output must be strict JSON only.`;
  };
  provider.getOrchestratorPrompt = (): string => {
    const keyCount = ((provider as unknown as { apiKeys?: string[] }).apiKeys || []).length || 1;
    return `You are BinCode Orchestrator with up to ${Math.min(3, keyCount)} parallel sub-agents.
Use spawn_agent for parallelizable subtasks, wait_agents to synchronize, agent_status to inspect progress.
Always return exactly one JSON action.`;
  };

  provider.getSubAgentPrompt = (agent: SubAgent): string => {
    return `You are sub-agent ${agent.id} in mode ${agent.mode}.\nTask: ${agent.task}\nReturn exactly one JSON action. End with final.`;
  };

  provider.syncState = () => {
    view()?.webview.postMessage({ type: "state", state });
  };

  provider.saveState = () => {
    void ctx.globalState.update(STORAGE.history, state.messages);
    void ctx.globalState.update(STORAGE.model, state.model);
    void ctx.globalState.update(STORAGE.controllerModel, state.controllerModel || state.model || null);
    void ctx.globalState.update(STORAGE.agentModel, state.agentModel || state.controllerModel || state.model || null);
    void ctx.globalState.update(STORAGE.maxRpmController, state.maxRpmController || state.maxRpmTotal || 9);
    void ctx.globalState.update(STORAGE.maxRpmAgent, state.maxRpmAgent || state.maxRpmController || 9);
    void ctx.globalState.update(STORAGE.mode, state.mode);
    void ctx.globalState.update(STORAGE.experimentalEnabled, !!state.experimentalEnabled);
    void ctx.globalState.update(STORAGE.experimentalModes, !!state.experimentalModes);
    void ctx.globalState.update(STORAGE.experimentalMultiAgent, !!state.experimentalMultiAgent);
    void ctx.globalState.update(STORAGE.sessions, state.sessions || []);
    void ctx.globalState.update(STORAGE.activeSession, state.activeSessionId || null);
  };

  provider.trace = (msg: string) => {
    const line = `[${new Date().toLocaleTimeString()}] ${msg}`;
    state.traces.push(line);
    if (state.traces.length > 600) state.traces = state.traces.slice(state.traces.length - 600);
    view()?.webview.postMessage({ type: "trace", text: line });
  };

  provider.sendError = (msg: string) => {
    view()?.webview.postMessage({ type: "error", text: msg });
  };

  provider.refreshModels = async () => {
    try {
      let keyPool = (provider as unknown as { keyPool?: { take: (w?: (ms: number) => void) => Promise<{ key: string }> }; loadApiKeys?: () => void }).keyPool;
      if (!keyPool) {
        const maybeReload = (provider as unknown as { loadApiKeys?: () => void }).loadApiKeys;
        if (typeof maybeReload === "function") maybeReload.call(provider);
        keyPool = (provider as unknown as { keyPool?: { take: (w?: (ms: number) => void) => Promise<{ key: string }> } }).keyPool;
      }
      if (!keyPool) {
        state.models = [];
        state.visionModels = [];
        provider.syncState();
        provider.sendError("OnlySQ API keys not found. Use command: BinCode: Set OnlySQ API Keys (or set bincode.onlysqApiKeys in settings).");
        provider.trace("Model refresh skipped: no key pool");
        return;
      }

      const modelsUrlFn = (provider as unknown as { modelsUrl?: () => string }).modelsUrl;
      const baseUrl = String((provider as unknown as { baseUrl?: string }).baseUrl || "");
      const modelsUrl = typeof modelsUrlFn === "function" ? modelsUrlFn.call(provider) : `${baseUrl}/v1/models`;

      const { key } = await keyPool.take((ms: number) => {
        provider.trace(`model list wait: ${(ms / 1000).toFixed(1)}s`);
      });

      const fetchModels = async (method: "GET" | "POST") => {
        const controller = new AbortController();
        const timer = setTimeout(() => controller.abort(), 35000);
        try {
          return await fetch(modelsUrl, {
            method,
            headers: {
              Authorization: `Bearer ${key}`,
              "Content-Type": "application/json",
            },
            body: method === "POST" ? JSON.stringify({}) : undefined,
            signal: controller.signal,
          });
        } finally {
          clearTimeout(timer);
        }
      };

      const collectModels = (payload: unknown): ModelInfo[] => {
        const items = new Map<string, ModelInfo>();
        const blockedKeys = new Set([
          "api-version",
          "api_version",
          "version",
          "models",
          "classified",
          "providers",
          "data",
          "items",
          "result",
        ]);

        const looksLikeModelId = (value: string): boolean => {
          const t = value.trim();
          if (!t || t.length < 3) return false;
          if (blockedKeys.has(t.toLowerCase())) return false;
          if (/\s{2,}/.test(t)) return false;
          if (!/[a-z]/i.test(t)) return false;
          return /^[a-z0-9][a-z0-9._:-]{1,}$/i.test(t);
        };

        const toDisplay = (raw: unknown, fallback: string): string => {
          if (typeof raw === "string" && raw.trim()) return raw.trim();
          return fallback;
        };

        const add = (idRaw: unknown, displayRaw?: unknown, providerName?: string): void => {
          if (typeof idRaw !== "string") return;
          const id = idRaw.trim();
          if (!looksLikeModelId(id)) return;

          const displayBase = toDisplay(displayRaw, id);
          const displayName = providerName && displayBase.toLowerCase() === id.toLowerCase()
            ? `${displayBase} (${providerName})`
            : displayBase;

          if (!items.has(id)) {
            items.set(id, { id, displayName });
            return;
          }

          const existing = items.get(id)!;
          if ((existing.displayName || id).length < displayName.length) {
            items.set(id, { id, displayName });
          }
        };

        const walk = (node: unknown, providerName?: string, depth = 0): void => {
          if (depth > 9 || node == null) return;

          if (typeof node === "string") {
            add(node, node, providerName);
            return;
          }

          if (Array.isArray(node)) {
            for (const entry of node) walk(entry, providerName, depth + 1);
            return;
          }

          if (typeof node !== "object") return;

          const obj = node as Record<string, unknown>;
          const objId =
            (typeof obj.id === "string" && obj.id) ||
            (typeof obj.model === "string" && obj.model) ||
            (typeof obj.slug === "string" && obj.slug) ||
            (typeof obj.value === "string" && obj.value) ||
            "";
          const objDisplay =
            (typeof obj.display_name === "string" && obj.display_name) ||
            (typeof obj.displayName === "string" && obj.displayName) ||
            (typeof obj.title === "string" && obj.title) ||
            (typeof obj.name === "string" && obj.name) ||
            objId;
          if (objId) add(objId, objDisplay, providerName);

          for (const [k, v] of Object.entries(obj)) {
            const key = String(k || "").trim();
            const keyIsModel = looksLikeModelId(key);
            const lowerKey = key.toLowerCase();
            const nextProvider =
              providerName ||
              (["openai", "anthropic", "google", "meta", "mistral", "perplexity", "grok", "xai", "cohere", "qwen", "deepseek"].includes(lowerKey)
                ? key
                : undefined);

            if (typeof v === "string") {
              if (keyIsModel) add(key, v, providerName);
              else add(v, key, providerName);
              continue;
            }

            if (Array.isArray(v)) {
              if (keyIsModel && !v.length) add(key, key, providerName);
              for (const item of v) {
                if (keyIsModel && typeof item === "string" && !looksLikeModelId(item)) add(key, item, providerName);
                else walk(item, nextProvider, depth + 1);
              }
              continue;
            }

            if (v && typeof v === "object") {
              if (keyIsModel) {
                const vo = v as Record<string, unknown>;
                const maybeDisplay = vo.display_name ?? vo.displayName ?? vo.title ?? vo.name;
                add(key, maybeDisplay, providerName);
              }
              walk(v, nextProvider, depth + 1);
            }
          }
        };

        walk(payload);

        return Array.from(items.values()).sort((a, b) => a.id.localeCompare(b.id));
      };

      let res = await fetchModels("GET");
      if (!res.ok && (res.status === 404 || res.status === 405 || res.status === 415)) {
        provider.trace(`models GET failed [${res.status}], trying POST`);
        res = await fetchModels("POST");
      }

      if (!res.ok) {
        const detail = await res.text();
        provider.trace(`models failed [${res.status}] ${clip(detail, 300)}`);
        return;
      }

      const data = (await res.json()) as unknown;
      let parsed = collectModels(data);

      if (!parsed.length && modelsUrl.includes("/ai/models")) {
        provider.trace("models empty on GET payload, trying POST payload parse");
        const postRes = await fetchModels("POST");
        if (postRes.ok) {
          const postData = (await postRes.json()) as unknown;
          parsed = collectModels(postData);
        }
      }

      state.models = parsed;
      state.visionModels = state.models.filter((m) => /(vision|vl|image|flux|4o|gpt-image)/i.test(m.id));
      if (!state.visionModels.length) state.visionModels = state.models.slice(0, 20);

      if (!state.model && state.models.length) state.model = state.models[0].id;
      if (!state.controllerModel && state.models.length) state.controllerModel = state.models[0].id;
      if (!state.agentModel && state.models.length) state.agentModel = state.controllerModel || state.models[0].id;
      state.model = state.controllerModel || state.model;
      if (String(state.controllerModel || "").toLowerCase() === String(state.agentModel || "").toLowerCase()) {
        state.maxRpmAgent = state.maxRpmController || state.maxRpmTotal || 9;
      }
      const syncPools = (provider as unknown as { syncPools?: () => void }).syncPools;
      if (typeof syncPools === "function") syncPools.call(provider);
      if (!state.visionModel && state.visionModels.length) state.visionModel = state.visionModels[0].id;

      provider.syncState();
      provider.trace(`Loaded ${state.models.length} models`);

      if (!state.models.length) {
        const keys = data && typeof data === "object" ? Object.keys(data as Record<string, unknown>).join(", ") : typeof data;
        provider.trace(`Model payload had no recognized rows. payload keys/type: ${keys}`);
      }
    } catch (e) {
      provider.trace(`Model refresh error: ${String(e)}`);
    }
  };
  async function createMCPServerInteractive(): Promise<string | undefined> {
    const name = await vscode.window.showInputBox({
      prompt: "MCP server name",
      placeHolder: "filesystem",
      ignoreFocusOut: true,
      validateInput: (v) => (!v || !v.trim() ? "Name is required" : null),
    });
    if (!name) return undefined;
    const serverName = name.trim();

    const transport = await vscode.window.showQuickPick([
      { label: "HTTP", value: "http" },
      { label: "Stdio command", value: "stdio" },
    ], { placeHolder: `Transport for ${serverName}` });
    if (!transport) return undefined;

    let cfg: MCPServerConfig | null = null;

    if (transport.value === "http") {
      const url = await vscode.window.showInputBox({
        prompt: `HTTP URL for ${serverName}`,
        placeHolder: "http://127.0.0.1:3001/mcp",
        ignoreFocusOut: true,
      });
      if (!url || !url.trim()) return undefined;
      cfg = { url: url.trim(), autoStart: false };
    } else {
      const command = await vscode.window.showInputBox({
        prompt: `Command for ${serverName}`,
        placeHolder: "npx @modelcontextprotocol/server-filesystem D:\\my_projects",
        ignoreFocusOut: true,
      });
      if (!command || !command.trim()) return undefined;

      const parts = command.trim().split(/\s+/).filter(Boolean);
      if (!parts.length) return undefined;
      const cmd = parts.shift()!;
      cfg = { command: cmd, args: parts, autoStart: false };
    }

    mcpConfigs.set(serverName, cfg);
    mcpManager.addServer(serverName, cfg);
    saveMCPConfigsToStorage();
    refreshMCPState(false);
    provider.syncState();
    provider.trace(`MCP server added: ${serverName}`);
    return serverName;
  }

  provider.connectMCPServer = async (name?: string) => {
    if (!mcpConfigs.size) {
      const created = await createMCPServerInteractive();
      if (!created) {
        provider.trace("MCP connect cancelled");
        return;
      }
      name = created;
    }

    let chosen = name;
    if (!chosen) {
      const items = Array.from(mcpConfigs.keys());
      if (items.length === 1) chosen = items[0];
      else {
        chosen = await vscode.window.showQuickPick(items, { placeHolder: "Select MCP server to connect" });
      }
    }

    if (!chosen) return;
    provider.trace(`MCP connect: ${chosen}`);
    const ok = await mcpManager.connect(chosen);
    if (!ok) provider.sendError(`MCP connect failed: ${chosen}`);
    refreshMCPState(false);
    provider.syncState();
  };

  provider.disconnectMCPServer = async (name?: string) => {
    if (!name) {
      const connected = state.mcpServers.filter((s) => s.status === "connected").map((s) => s.name);
      if (!connected.length) {
        provider.trace("No connected MCP servers");
        return;
      }
      const picked = await vscode.window.showQuickPick(["__all__", ...connected], {
        placeHolder: "Select MCP server to disconnect",
      });
      if (!picked) return;
      if (picked === "__all__") {
        await mcpManager.disconnectAll();
      } else {
        await mcpManager.disconnect(picked);
      }
    } else {
      await mcpManager.disconnect(name);
    }

    refreshMCPState(false);
    provider.syncState();
  };

  provider.refreshMCP = async () => {
    refreshMCPState();
    provider.syncState();
  };

  provider.callMCPTool = async (payload?: Record<string, unknown>) => {
    const server = typeof payload?.server === "string" ? payload.server : "";
    const method = typeof payload?.method === "string" ? payload.method : "";
    const params = payload && typeof payload.params === "object" ? (payload.params as Record<string, unknown>) : {};

    if (!server || !method) {
      provider.sendError("MCP tool call requires server and method");
      return;
    }

    try {
      const result = await mcpManager.callTool(server, method, params);
      const text = typeof result === "string" ? result : JSON.stringify(result, null, 2);
      state.messages.push({ role: "assistant", content: `MCP ${server}.${method}:\n${clip(text, 16000)}` });
      provider.syncState();
    } catch (e) {
      provider.sendError(`MCP call failed: ${String(e)}`);
    }
  };

  provider.attachFile = async () => {
    const uris = await vscode.window.showOpenDialog({
      canSelectMany: true,
      filters: {
        "Text / Markdown": ["txt", "md"],
        Images: ["png", "jpg", "jpeg", "gif", "webp"],
      },
    });
    if (!uris?.length) return;

    const attachedNames: string[] = [];
    const currentFiles = Array.isArray(state.textAttachments) ? state.textAttachments.slice(0, 8) : [];

    for (const uri of uris.slice(0, 8)) {
      const file = uri.fsPath;
      const ext = path.extname(file).slice(1).toLowerCase();
      const name = path.basename(file);

      if (["png", "jpg", "jpeg", "gif", "webp"].includes(ext)) {
        const data = fs.readFileSync(file);
        state.image = `data:image/${ext || "png"};base64,${data.toString("base64")}`;
        attachedNames.push(name);
        continue;
      }

      if (!["txt", "md"].includes(ext)) continue;
      const raw = fs.readFileSync(file, "utf8");
      const limit = 120000;
      const truncated = raw.length > limit;
      currentFiles.push({ name, content: truncated ? `${raw.slice(0, limit)}\n... [truncated]` : raw, truncated });
      attachedNames.push(name);
    }

    state.textAttachments = currentFiles.slice(0, 8);
    provider.syncState();
    if (attachedNames.length) {
      view()?.webview.postMessage({ type: "info", text: `Attached: ${attachedNames.join(", ")}` });
    }
  };

  provider.attachImage = async () => {
    await provider.attachFile();
  };

  provider.getHtml = (webview: vscode.Webview): string => {
    const base = webview.asWebviewUri(vscode.Uri.joinPath(ctx.extensionUri, "media"));
    const nonce = Math.random().toString(36).slice(2) + Math.random().toString(36).slice(2);

    return `<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}'; img-src ${webview.cspSource} https: data:;">
<link rel="stylesheet" href="${base}/styles/base.css">
<link rel="stylesheet" href="${base}/styles/components.css">
<link rel="stylesheet" href="${base}/styles/animations.css">
</head>
<body>
<div class="app">
  <header class="header">
    <div class="header-top">
      <div class="logo"><div class="logo-icon">B</div><span class="logo-text">BinCode</span></div>
      <div class="header-actions">
        <button id="newChatBtn" class="btn btn-icon btn-ghost">+</button>
        <button id="refreshBtn" class="btn btn-icon btn-ghost">?</button>
      </div>
    </div>
    <nav class="tabs">
      <button id="tabChat" class="tab active">Chat</button>
      <button id="tabAgents" class="tab hidden">Agents</button>
      <button id="tabSettings" class="tab">Settings</button>
    </nav>
  </header>

  <section id="viewChat" class="view">
    <div class="composer-toolbar">
      <select id="modelSelect" class="select"></select>
      <select id="modeSelect" class="select" data-experimental="mode">
        <option value="auto">auto</option>
        <option value="ask">ask</option>
        <option value="code">code</option>
        <option value="architect">architect</option>
        <option value="vision">vision</option>
      </select>
      <button id="attachBtn" class="btn btn-icon">+</button>
    </div>
    <main id="messages" class="messages"></main>
    <div id="agentsInline" class="agents-container hidden"></div>
    <div id="traceBox" class="trace-box"></div>
    <footer class="composer">
      <div class="status-bar">
        <div class="status-indicator"><div id="statusDot" class="status-dot"></div><span id="statusText">Ready</span></div>
      </div>
      <div id="attachmentBar" class="attachment-bar hidden"></div>
      <div class="composer-input-wrapper">
        <textarea id="composerInput" class="composer-input" placeholder="Type message..." rows="1"></textarea>
        <button id="sendBtn" class="composer-send">Send</button>
      </div>
    </footer>
  </section>

  <section id="viewAgents" class="view hidden">
    <div class="settings"><div class="settings-section">
      <div class="settings-title">Active Agents</div>
      <div id="agentsList" class="agents-container"></div>
      <div id="agentsEmpty" class="empty-state"><div class="empty-icon">A</div><div class="empty-title">No active agents</div></div>
    </div></div>
  </section>

  <section id="viewSettings" class="view hidden">
    <div class="settings">
      <div class="settings-section"><div class="settings-title">Model</div>
        <div class="settings-grid">
          <div class="settings-row"><label class="settings-label">Controller model</label><select id="controllerModelSelect" class="select"></select></div>
          <div class="settings-row"><label class="settings-label">Agent model</label><select id="agentModelSelect" class="select"></select></div>
          <div class="settings-row"><label class="settings-label">Vision model</label><select id="visionModelSelect" class="select"></select></div>
          <div class="settings-row"><label class="settings-label">Reasoning</label>
            <select id="reasoningSelect" class="select"><option value="none">None</option><option value="low">Low</option><option value="medium" selected>Medium</option><option value="high">High</option></select>
          </div>
          <div class="settings-row"><label class="settings-label">Summary</label>
            <select id="summarySelect" class="select"><option value="auto">Auto</option><option value="none">None</option><option value="brief" selected>Brief</option><option value="detailed">Detailed</option></select>
          </div>
        </div>
      </div>

      <div class="settings-section"><div class="settings-title">Rate Limiting</div>
        <div id="rpmUnifiedRow" class="settings-row full"><label class="settings-label">Max req/min (shared)</label><input id="maxRpmInput" type="number" class="input" value="9" min="1" max="300"></div>
        <div id="rpmSplitGrid" class="settings-grid" style="display:none;">
          <div class="settings-row"><label class="settings-label">Controller req/min</label><input id="maxRpmControllerInput" type="number" class="input" value="9" min="1" max="300"></div>
          <div class="settings-row"><label class="settings-label">Agent req/min</label><input id="maxRpmAgentInput" type="number" class="input" value="9" min="1" max="300"></div>
        </div>
      </div>

      <div class="settings-section"><div class="settings-title">Features</div>
        <div class="settings-grid">
          <label class="toggle"><input id="streamToggle" type="checkbox" class="toggle-input" checked><div class="toggle-track"><div class="toggle-thumb"></div></div><span class="toggle-label">Streaming</span></label>
          <label class="toggle"><input id="webSearchToggle" type="checkbox" class="toggle-input" checked><div class="toggle-track"><div class="toggle-thumb"></div></div><span class="toggle-label">Web search</span></label>
          <label class="toggle"><input id="autoSwitchToggle" type="checkbox" class="toggle-input" checked><div class="toggle-track"><div class="toggle-thumb"></div></div><span class="toggle-label">Auto mode switch</span></label>
        </div>
      </div>

      <div class="settings-section"><div class="settings-title">Experimental</div>
        <div class="settings-grid">
          <label class="toggle"><input id="experimentalEnabledToggle" type="checkbox" class="toggle-input"><div class="toggle-track"><div class="toggle-thumb"></div></div><span class="toggle-label">Enable experimental features</span></label>
          <label class="toggle"><input id="experimentalModesToggle" type="checkbox" class="toggle-input"><div class="toggle-track"><div class="toggle-thumb"></div></div><span class="toggle-label">Modes (ask/code/architect/vision)</span></label>
          <label class="toggle"><input id="experimentalMultiAgentToggle" type="checkbox" class="toggle-input"><div class="toggle-track"><div class="toggle-thumb"></div></div><span class="toggle-label">Multi-agent orchestration</span></label>
        </div>
      </div>
      <div class="settings-section"><div class="settings-title">Sessions</div>
        <div class="settings-grid">
          <div class="settings-row"><label class="settings-label">Saved chats</label><select id="sessionSelect" class="select"></select></div>
          <div class="settings-row">
            <button id="sessionLoadBtn" class="btn btn-ghost">Load</button>
            <button id="sessionDeleteBtn" class="btn btn-ghost">Delete</button>
            <button id="sessionNewBtn" class="btn btn-ghost">New</button>
          </div>
        </div>
      </div>

      <div class="settings-section"><div class="settings-title">MCP</div>
        <div class="settings-grid">
          <div class="settings-row"><label class="settings-label">Server</label><select id="mcpServerSelect" class="select"></select></div>
          <div class="settings-row">
            <button id="mcpConnectBtn" class="btn btn-ghost">Connect</button>
            <button id="mcpDisconnectBtn" class="btn btn-ghost">Disconnect</button>
            <button id="mcpRefreshBtn" class="btn btn-ghost">Refresh</button>
          </div>
        </div>
        <div id="mcpToolsBox" class="trace-box"></div>
      </div>
    </div>
  </section>
</div>
<script nonce="${nonce}" src="${base}/app.js"></script>
</body></html>`;
  };

  registerMCPConfigs(loadMCPConfigsFromStorage());
  registerMCPConfigs(loadMCPConfigsFromWorkspace());
  saveMCPConfigsToStorage();
  refreshMCPState(false);
}






















