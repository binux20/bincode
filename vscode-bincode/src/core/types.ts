/* в•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђ
   BinCode v2.0 вЂ” Core Types
   в•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђ */

// в”Ђв”Ђв”Ђ Modes в”Ђв”Ђв”Ђ
export type Mode = "auto" | "ask" | "code" | "architect" | "vision";

// в”Ђв”Ђв”Ђ Messages в”Ђв”Ђв”Ђ
export type Role = "system" | "user" | "assistant";

export interface Message {
  role: Role;
  content: string;
  displayContent?: string;
  timestamp?: number;
  agentId?: string;  // Which agent produced this
}

// в”Ђв”Ђв”Ђ Models в”Ђв”Ђв”Ђ
export interface ModelInfo {
  id: string;
  displayName?: string;
  provider?: string;
  maxTokens?: number;
  supportsVision?: boolean;
  supportsStreaming?: boolean;
}

export interface TextAttachment {
  name: string;
  content: string;
  truncated?: boolean;
}

// в”Ђв”Ђв”Ђ Sessions в”Ђв”Ђв”Ђ
export interface ChatSession {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  messages: Message[];
  mode: Mode;
  model?: string;
}

// в”Ђв”Ђв”Ђ Agent Actions в”Ђв”Ђв”Ђ
export type AgentAction =
  // File operations
  | { action: "list_files"; path?: string; limit?: number }
  | { action: "read_file"; path: string; limit?: number }
  | { action: "read_files"; paths: string[]; limit?: number }
  | { action: "inspect_project"; limit?: number }
  | { action: "write_file"; path: string; content: string }
  | { action: "append_file"; path: string; content: string }
  | { action: "make_dir"; path: string }
  | { action: "delete_file"; path: string }
  | { action: "grep_text"; pattern: string; path?: string; limit?: number }
  
  // Commands
  | { action: "run_command"; command: string; background?: boolean; timeout?: number }
  
  // Search
  | { action: "web_search"; query: string; limit?: number }
  
  // MCP
  | { action: "mcp_call"; server: string; method: string; params?: Record<string, unknown> }
  | { action: "mcp_list"; server?: string }
  
  // Multi-agent
  | { action: "spawn_agent"; id: string; mode: Mode; task: string }
  | { action: "kill_agent"; id: string }
  | { action: "wait_agents"; ids?: string[] }
  | { action: "agent_status" }
  
  // Mode
  | { action: "set_mode"; mode: Mode }
  
  // Completion
  | { action: "final"; message: string; summary?: string };

// в”Ђв”Ђв”Ђ Sub-Agent в”Ђв”Ђв”Ђ
export type SubAgentStatus = "idle" | "running" | "done" | "error" | "waiting";

export interface SubAgent {
  id: string;
  mode: Mode;
  task: string;
  status: SubAgentStatus;
  keyIndex: number;        // Which API key this agent uses
  progress: number;        // 0-100
  result?: string;
  error?: string;
  history: Message[];
  createdAt: number;
  updatedAt: number;
}

// в”Ђв”Ђв”Ђ Orchestrator State в”Ђв”Ђв”Ђ
export interface OrchestratorState {
  mainTask: string;
  subAgents: Map<string, SubAgent>;
  maxAgents: number;       // Default: 3
  activeKeys: Set<number>; // Which keys are in use
  results: Map<string, string>;
  startedAt: number;
  completedAt?: number;
}

// в”Ђв”Ђв”Ђ Key Pool в”Ђв”Ђв”Ђ
export interface KeyState {
  key: string;
  index: number;
  usageTimestamps: number[];
  cooldownUntil: number;
  totalRequests: number;
  errors: number;
}

// в”Ђв”Ђв”Ђ MCP Types в”Ђв”Ђв”Ђ
export interface MCPServerConfig {
  command?: string;
  args?: string[];
  env?: Record<string, string>;
  url?: string;            // For HTTP transport
  autoStart?: boolean;
}

export interface MCPTool {
  name: string;
  description?: string;
  inputSchema?: Record<string, unknown>;
  server: string;
}

export interface MCPResource {
  uri: string;
  name?: string;
  mimeType?: string;
  server: string;
}

// в”Ђв”Ђв”Ђ Policy Types в”Ђв”Ђв”Ђ
export interface PolicyFiles {
  allowRead: string[];     // Glob patterns
  denyRead: string[];
  allowWrite: string[];
  denyWrite: string[];
  requireConfirm: string[];
}

export interface PolicyCommands {
  allow: string[];         // Command patterns
  deny: string[];
  requireConfirm: string[];
  timeout: number;         // ms
  allowBackground: boolean;
}

export interface PolicyNetwork {
  allowDomains: string[];
  denyDomains: string[];
}

export interface PolicyMCP {
  allowServers: string[];
  denyServers: string[];
  denyTools: string[];
}

export interface PolicyAgents {
  maxConcurrent: number;
  allowModes: Mode[];
  autoSpawn: boolean;      // Can agent spawn sub-agents without confirmation
  requireApproval: boolean;
}

export interface Policy {
  files: PolicyFiles;
  commands: PolicyCommands;
  network: PolicyNetwork;
  mcp: PolicyMCP;
  agents: PolicyAgents;
}

// в”Ђв”Ђв”Ђ UI State в”Ђв”Ђв”Ђ
export interface UIState {
  messages: Message[];
  models: ModelInfo[];
  visionModels: ModelInfo[];
  sessions: ChatSession[];
  activeSessionId: string | null;
  
  // Current settings
  model: string | null;
  visionModel: string | null;
  mode: Mode;
  stream: boolean;
  reasoning: "none" | "low" | "medium" | "high";
  summary: "auto" | "none" | "brief" | "detailed";
  maxRpmTotal: number;
  webSearch: boolean;
  autoSwitch: boolean;
  
  // Status
  busy: boolean;
  image: string | null;    // Base64 attached image
  textAttachments: TextAttachment[];
  traces: string[];
  
  // Multi-agent
  subAgents: SubAgent[];
  orchestratorActive: boolean;
}

// в”Ђв”Ђв”Ђ API Response в”Ђв”Ђв”Ђ
export interface APIResponse {
  ok: boolean;
  content?: string;
  error?: string;
  usage?: {
    promptTokens: number;
    completionTokens: number;
    totalTokens: number;
  };
}

// в”Ђв”Ђв”Ђ Events в”Ђв”Ђв”Ђ
export type UIEventType =
  | "ready"
  | "send"
  | "newChat"
  | "clear"
  | "refresh"
  | "image"
  | "setMode"
  | "setModel"
  | "setVisionModel"
  | "setStream"
  | "setReason"
  | "setSummary"
  | "setMaxRpm"
  | "setWebSearch"
  | "setAutoSwitch"
  | "loadSession"
  | "deleteSession"
  | "cancelAgent"
  | "approveAction";

export interface UIEvent {
  type: UIEventType;
  value?: unknown;
  text?: string;
}

// в”Ђв”Ђв”Ђ Config в”Ђв”Ђв”Ђ
export interface BinCodeConfig {
  onlysq: {
    baseUrl: string;
    defaultModel: string | null;
    keys: string[];
  };
  mcp?: {
    servers: Record<string, MCPServerConfig>;
  };
  policy?: Partial<Policy>;
  ui?: {
    theme: "dark" | "light" | "auto";
    fontSize: number;
    showTraces: boolean;
  };
}
