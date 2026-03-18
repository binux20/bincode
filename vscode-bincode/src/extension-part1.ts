import * as vscode from "vscode";
import * as fs from "fs";
import * as os from "os";
import * as path from "path";
import { spawn } from "child_process";

export type Mode = "auto" | "ask" | "code" | "architect" | "vision";
export type Role = "system" | "user" | "assistant";

export interface Message {
  role: Role;
  content: string;
  displayContent?: string;
  agentId?: string;
}

export interface ModelInfo {
  id: string;
  displayName?: string;
}

export interface MCPServerInfo {
  name: string;
  status: "disconnected" | "connecting" | "connected" | "error";
  tools: number;
  error?: string;
}

export interface MCPToolInfo {
  server: string;
  name: string;
  description?: string;
}

export interface SubAgent {
  id: string;
  mode: Mode;
  task: string;
  status: "idle" | "running" | "done" | "error";
  progress: number;
  result?: string;
  error?: string;
}

export interface TextAttachment {
  name: string;
  content: string;
  truncated?: boolean;
}

export interface ChatSession {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  messages: Message[];
}

export type AgentAction =
  | { action: "list_files"; path?: string; limit?: number }
  | { action: "read_file"; path: string; limit?: number }
  | { action: "read_files"; paths: string[]; limit?: number }
  | { action: "inspect_project"; limit?: number }
  | { action: "write_file"; path: string; content: string }
  | { action: "append_file"; path: string; content: string }
  | { action: "make_dir"; path: string }
  | { action: "delete_file"; path: string }
  | { action: "grep_text"; pattern: string; path?: string; limit?: number }
  | { action: "run_command"; command: string; timeout?: number }
  | { action: "web_search"; query: string; limit?: number }
  | { action: "mcp_list"; server?: string }
  | { action: "mcp_call"; server: string; method: string; params?: Record<string, unknown> }
  | { action: "spawn_agent"; id: string; mode: Mode; task: string }
  | { action: "kill_agent"; id: string }
  | { action: "wait_agents"; ids?: string[] }
  | { action: "agent_status" }
  | { action: "set_mode"; mode: Mode }
  | { action: "final"; message: string };

export interface UIState {
  messages: Message[];
  models: ModelInfo[];
  visionModels: ModelInfo[];
  mcpServers: MCPServerInfo[];
  mcpTools: MCPToolInfo[];
  sessions: ChatSession[];
  activeSessionId: string | null;

  // legacy/current model selector in top bar (controller alias)
  model: string | null;
  controllerModel: string | null;
  agentModel: string | null;
  visionModel: string | null;

  mode: Mode;
  modeLocked: boolean;
  stream: boolean;
  reasoning: "none" | "low" | "medium" | "high";
  summary: "auto" | "none" | "brief" | "detailed";

  // legacy + new split limits
  maxRpmTotal: number;
  maxRpmController: number;
  maxRpmAgent: number;

  webSearch: boolean;
  autoSwitch: boolean;
  busy: boolean;
  image: string | null;
  textAttachments: TextAttachment[];
  traces: string[];
  subAgents: SubAgent[];
  orchestratorActive: boolean;
  experimentalEnabled: boolean;
  experimentalModes: boolean;
  experimentalMultiAgent: boolean;
}

export { DEFAULT_PROVIDER_ID, getProvider, PROVIDERS } from "./core/providers";
export type { ProviderDef } from "./core/providers";

/** @deprecated Use getProvider(id).baseUrl instead. Kept for backward compat. */
export const DEFAULT_BASE_URL = "https://api.onlysq.ru/ai/openai";

export const STORAGE = {
  history: "bincode.v2.history",
  model: "bincode.v2.model",
  controllerModel: "bincode.v2.controllerModel",
  agentModel: "bincode.v2.agentModel",
  mode: "bincode.v2.mode",
  sessions: "bincode.v2.sessions",
  activeSession: "bincode.v2.activeSession",
  maxRpmController: "bincode.v2.maxRpmController",
  maxRpmAgent: "bincode.v2.maxRpmAgent",
  mcpServers: "bincode.v2.mcp.servers",
  onlysqKeys: "bincode.v2.onlysq.keys",
  activeProvider: "bincode.v2.activeProvider",
  providerKeys: "bincode.v2.provider.keys",
  experimentalEnabled: "bincode.v2.experimental.enabled",
  experimentalModes: "bincode.v2.experimental.modes",
  experimentalMultiAgent: "bincode.v2.experimental.multiAgent",
};

export class KeyPool {
  private used = new Map<number, number[]>();
  private cooldown = new Map<number, number>();

  constructor(private keys: string[], private maxRpm = 9) {
    keys.forEach((_, i) => this.used.set(i, []));
  }

  setMaxRpm(rpm: number): void {
    this.maxRpm = Math.max(1, Math.floor(rpm || 1));
  }

  private perKeyLimit(): number {
    return Math.max(1, Math.floor(this.maxRpm / Math.max(1, this.keys.length)));
  }

  private slots(idx: number): number {
    const now = Date.now();
    const arr = (this.used.get(idx) || []).filter((t) => t > now - 60000);
    this.used.set(idx, arr);
    if ((this.cooldown.get(idx) || 0) > now) return 0;
    return Math.max(0, this.perKeyLimit() - arr.length);
  }

  mark429(idx: number, sec = 60): void {
    this.cooldown.set(idx, Date.now() + sec * 1000);
  }

  async take(onWait?: (ms: number) => void): Promise<{ key: string; index: number }> {
    if (!this.keys.length) throw new Error("No API keys");

    let bestIdx = 0;
    let bestSlots = 0;
    for (let i = 0; i < this.keys.length; i++) {
      const s = this.slots(i);
      if (s > bestSlots) {
        bestSlots = s;
        bestIdx = i;
      }
    }

    if (bestSlots > 0) {
      this.used.get(bestIdx)!.push(Date.now());
      return { key: this.keys[bestIdx], index: bestIdx };
    }

    const now = Date.now();
    let soonest = Infinity;
    for (let i = 0; i < this.keys.length; i++) {
      const arr = this.used.get(i) || [];
      const cd = this.cooldown.get(i) || 0;
      const oldest = arr.length ? arr[0] + 60000 : now;
      soonest = Math.min(soonest, Math.max(cd, oldest));
    }

    const waitMs = Math.max(0, soonest - now);
    if (waitMs > 0) {
      onWait?.(waitMs);
      await new Promise((r) => setTimeout(r, waitMs));
    }

    return this.take(onWait);
  }

  async takeByIndex(idx: number): Promise<{ key: string; index: number }> {
    if (idx < 0 || idx >= this.keys.length) throw new Error("Invalid key index");

    const s = this.slots(idx);
    if (s > 0) {
      this.used.get(idx)!.push(Date.now());
      return { key: this.keys[idx], index: idx };
    }

    const now = Date.now();
    const arr = this.used.get(idx) || [];
    const cd = this.cooldown.get(idx) || 0;
    const oldest = arr.length ? arr[0] + 60000 : now;
    const waitMs = Math.max(0, Math.max(cd, oldest) - now);

    if (waitMs > 0) await new Promise((r) => setTimeout(r, waitMs));
    this.used.get(idx)!.push(Date.now());
    return { key: this.keys[idx], index: idx };
  }
}


