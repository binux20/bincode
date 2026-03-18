/* в•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђ
   BinCode v2.0 вЂ” MCP Manager
   Model Context Protocol server management
   в•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђ */

import { spawn, ChildProcess } from "child_process";
import { MCPServerConfig, MCPTool, MCPResource } from "../core/types";

export interface MCPConnection {
  name: string;
  config: MCPServerConfig;
  status: "disconnected" | "connecting" | "connected" | "error";
  process?: ChildProcess;
  tools: MCPTool[];
  resources: MCPResource[];
  error?: string;
  messageId: number;
  pendingRequests: Map<number, {
    resolve: (value: unknown) => void;
    reject: (error: Error) => void;
  }>;
  buffer: string;
}

export interface MCPManagerConfig {
  onServerStatus?: (name: string, status: MCPConnection["status"]) => void;
  onToolsDiscovered?: (name: string, tools: MCPTool[]) => void;
  onError?: (name: string, error: string) => void;
  onLog?: (message: string) => void;
}

export class MCPManager {
  private connections: Map<string, MCPConnection> = new Map();
  private config: MCPManagerConfig;

  constructor(config?: MCPManagerConfig) {
    this.config = config || {};
  }

  // в”Ђв”Ђв”Ђ Connection Management в”Ђв”Ђв”Ђ

  /**
   * Add a server configuration
   */
  addServer(name: string, serverConfig: MCPServerConfig): void {
    if (this.connections.has(name)) {
      this.log(`Server "${name}" already exists, updating config`);
    }

    this.connections.set(name, {
      name,
      config: serverConfig,
      status: "disconnected",
      tools: [],
      resources: [],
      messageId: 0,
      pendingRequests: new Map(),
      buffer: "",
    });
  }

  /**
   * Connect to a server
   */
  async connect(name: string): Promise<boolean> {
    const conn = this.connections.get(name);
    if (!conn) {
      this.error(name, `Server "${name}" not found`);
      return false;
    }

    if (conn.status === "connected") {
      return true;
    }

    conn.status = "connecting";
    this.config.onServerStatus?.(name, "connecting");

    try {
      if (conn.config.url) {
        // HTTP transport
        await this.connectHTTP(conn);
      } else if (conn.config.command) {
        // Stdio transport
        await this.connectStdio(conn);
      } else {
        throw new Error("No command or URL specified for server");
      }

      conn.status = "connected";
      this.config.onServerStatus?.(name, "connected");
      this.log(`Connected to "${name}"`);

      // Discover tools
      await this.discoverTools(name);

      return true;
    } catch (e) {
      const error = e instanceof Error ? e.message : String(e);
      conn.status = "error";
      conn.error = error;
      this.config.onServerStatus?.(name, "error");
      this.error(name, error);
      return false;
    }
  }

  /**
   * Disconnect from a server
   */
  async disconnect(name: string): Promise<void> {
    const conn = this.connections.get(name);
    if (!conn) return;

    if (conn.process) {
      conn.process.kill();
      conn.process = undefined;
    }

    conn.status = "disconnected";
    conn.tools = [];
    conn.resources = [];
    conn.pendingRequests.clear();
    conn.buffer = "";

    this.config.onServerStatus?.(name, "disconnected");
    this.log(`Disconnected from "${name}"`);
  }

  /**
   * Disconnect all servers
   */
  async disconnectAll(): Promise<void> {
    for (const name of this.connections.keys()) {
      await this.disconnect(name);
    }
  }

  // в”Ђв”Ђв”Ђ Stdio Transport в”Ђв”Ђв”Ђ

  private async connectStdio(conn: MCPConnection): Promise<void> {
    return new Promise((resolve, reject) => {
      const { command, args, env } = conn.config;
      if (!command) {
        reject(new Error("No command specified"));
        return;
      }

      // Merge environment
      const processEnv = { ...process.env, ...env };
      
      // Expand environment variables in env values
      for (const [key, value] of Object.entries(processEnv)) {
        if (value && value.startsWith("${") && value.endsWith("}")) {
          const envVar = value.slice(2, -1);
          processEnv[key] = process.env[envVar] || "";
        }
      }

      const proc = spawn(command, args || [], {
        env: processEnv,
        stdio: ["pipe", "pipe", "pipe"],
      });

      conn.process = proc;

      // Handle stdout (MCP messages)
      proc.stdout?.on("data", (data: Buffer) => {
        this.handleStdioData(conn, data.toString());
      });

      // Handle stderr (logs)
      proc.stderr?.on("data", (data: Buffer) => {
        this.log(`[${conn.name}] ${data.toString().trim()}`);
      });

      // Handle process exit
      proc.on("exit", (code) => {
        if (conn.status === "connected") {
          conn.status = "disconnected";
          this.config.onServerStatus?.(conn.name, "disconnected");
          this.log(`Server "${conn.name}" exited with code ${code}`);
        }
      });

      proc.on("error", (err) => {
        reject(err);
      });

      // Send initialize request
      setTimeout(async () => {
        try {
          await this.sendRequest(conn, "initialize", {
            protocolVersion: "2024-11-05",
            capabilities: {
              tools: {},
              resources: {},
            },
            clientInfo: {
              name: "bincode",
              version: "2.0.0",
            },
          });
          resolve();
        } catch (e) {
          reject(e);
        }
      }, 100);
    });
  }

  private handleStdioData(conn: MCPConnection, data: string): void {
    conn.buffer += data;

    // Process complete JSON-RPC messages
    const lines = conn.buffer.split("\n");
    conn.buffer = lines.pop() || "";

    for (const line of lines) {
      if (!line.trim()) continue;
      try {
        const message = JSON.parse(line);
        this.handleMessage(conn, message);
      } catch {
        this.log(`[${conn.name}] Invalid JSON: ${line.slice(0, 100)}`);
      }
    }
  }

  private handleMessage(conn: MCPConnection, message: Record<string, unknown>): void {
    // Handle response
    if (typeof message.id === "number") {
      const pending = conn.pendingRequests.get(message.id);
      if (pending) {
        conn.pendingRequests.delete(message.id);
        if (message.error) {
          pending.reject(new Error(String((message.error as Record<string, unknown>).message || message.error)));
        } else {
          pending.resolve(message.result);
        }
      }
    }

    // Handle notification
    if (message.method && !message.id) {
      this.log(`[${conn.name}] Notification: ${message.method}`);
    }
  }

  private async sendRequest(conn: MCPConnection, method: string, params?: Record<string, unknown>): Promise<unknown> {
    return new Promise((resolve, reject) => {
      if (!conn.process?.stdin?.writable) {
        reject(new Error("Process stdin not available"));
        return;
      }

      const id = ++conn.messageId;
      const request = {
        jsonrpc: "2.0",
        id,
        method,
        params,
      };

      conn.pendingRequests.set(id, { resolve, reject });

      // Set timeout
      setTimeout(() => {
        if (conn.pendingRequests.has(id)) {
          conn.pendingRequests.delete(id);
          reject(new Error(`Request timeout: ${method}`));
        }
      }, 30000);

      conn.process.stdin.write(JSON.stringify(request) + "\n");
    });
  }

  // в”Ђв”Ђв”Ђ HTTP Transport в”Ђв”Ђв”Ђ

  private async connectHTTP(conn: MCPConnection): Promise<void> {
    // Simple HTTP health check
    const response = await fetch(conn.config.url!, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json, text/event-stream" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 1,
        method: "initialize",
        params: {
          protocolVersion: "2024-11-05",
          capabilities: {},
          clientInfo: { name: "bincode", version: "2.0.0" },
        },
      }),
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }
  }

  private async sendHTTPRequest(conn: MCPConnection, method: string, params?: Record<string, unknown>): Promise<unknown> {
    const response = await fetch(conn.config.url!, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Accept": "application/json, text/event-stream" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: ++conn.messageId,
        method,
        params,
      }),
    });

    if (!response.ok) {
      throw new Error(`HTTP ${response.status}: ${response.statusText}`);
    }

    const result = await response.json() as Record<string, unknown>;
    if (result.error) {
      throw new Error(String((result.error as Record<string, unknown>).message || result.error));
    }

    return result.result;
  }

  // в”Ђв”Ђв”Ђ Tool Discovery в”Ђв”Ђв”Ђ

  private async discoverTools(name: string): Promise<void> {
    const conn = this.connections.get(name);
    if (!conn || conn.status !== "connected") return;

    try {
      const result = await this.request(name, "tools/list", {}) as { tools?: Array<{ name: string; description?: string; inputSchema?: Record<string, unknown> }> };
      
      if (result && Array.isArray(result.tools)) {
        conn.tools = result.tools.map((t) => ({
          name: t.name,
          description: t.description,
          inputSchema: t.inputSchema,
          server: name,
        }));
        this.config.onToolsDiscovered?.(name, conn.tools);
        this.log(`Discovered ${conn.tools.length} tools from "${name}"`);
      }
    } catch (e) {
      this.log(`Failed to discover tools from "${name}": ${e}`);
    }
  }

  // в”Ђв”Ђв”Ђ Public API в”Ђв”Ђв”Ђ

  /**
   * Send a request to a server
   */
  async request(name: string, method: string, params?: Record<string, unknown>): Promise<unknown> {
    const conn = this.connections.get(name);
    if (!conn) {
      throw new Error(`Server "${name}" not found`);
    }

    if (conn.status !== "connected") {
      throw new Error(`Server "${name}" is not connected`);
    }

    if (conn.config.url) {
      return this.sendHTTPRequest(conn, method, params);
    } else {
      return this.sendRequest(conn, method, params);
    }
  }

  /**
   * Call a tool on a server
   */
  async callTool(server: string, tool: string, args?: Record<string, unknown>): Promise<unknown> {
    return this.request(server, "tools/call", {
      name: tool,
      arguments: args || {},
    });
  }

  /**
   * Get all tools from all connected servers
   */
  getAllTools(): MCPTool[] {
    const tools: MCPTool[] = [];
    for (const conn of this.connections.values()) {
      tools.push(...conn.tools);
    }
    return tools;
  }

  /**
   * Get tools from a specific server
   */
  getServerTools(name: string): MCPTool[] {
    return this.connections.get(name)?.tools || [];
  }

  /**
   * Get all server statuses
   */
  getStatus(): Array<{ name: string; status: MCPConnection["status"]; tools: number; error?: string }> {
    return Array.from(this.connections.values()).map((conn) => ({
      name: conn.name,
      status: conn.status,
      tools: conn.tools.length,
      error: conn.error,
    }));
  }

  /**
   * Check if a server is connected
   */
  isConnected(name: string): boolean {
    return this.connections.get(name)?.status === "connected";
  }

  // в”Ђв”Ђв”Ђ Helpers в”Ђв”Ђв”Ђ

  private log(message: string): void {
    this.config.onLog?.(message);
  }

  private error(name: string, message: string): void {
    this.config.onError?.(name, message);
  }
}

// в”Ђв”Ђв”Ђ Factory в”Ђв”Ђв”Ђ
export function createMCPManager(config?: MCPManagerConfig): MCPManager {
  return new MCPManager(config);
}
