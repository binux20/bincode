/* ═══════════════════════════════════════════════════════════════
   BinCode v2.0 — Multi-Agent Orchestrator
   ═══════════════════════════════════════════════════════════════ */

import {
  Mode,
  Message,
  SubAgent,
  SubAgentStatus,
  OrchestratorState,
  AgentAction,
} from "./types";

export interface OrchestratorConfig {
  maxAgents: number;           // Max concurrent sub-agents (default: 3)
  apiKeys: string[];           // Available API keys
  maxRpmPerKey: number;        // Requests per minute per key
  onAgentUpdate: (agent: SubAgent) => void;
  onAgentComplete: (agent: SubAgent) => void;
  onAgentError: (agent: SubAgent, error: string) => void;
  onTrace: (message: string) => void;
  executeAction: (action: AgentAction, agentId: string) => Promise<string>;
  callLLM: (messages: Message[], mode: Mode, keyIndex: number) => Promise<string>;
}

export class Orchestrator {
  private state: OrchestratorState;
  private config: OrchestratorConfig;
  private agentCounter = 0;

  constructor(config: OrchestratorConfig) {
    this.config = config;
    this.state = {
      mainTask: "",
      subAgents: new Map(),
      maxAgents: Math.min(config.maxAgents, config.apiKeys.length),
      activeKeys: new Set(),
      results: new Map(),
      startedAt: Date.now(),
    };
  }

  // ─── Public API ───

  /**
   * Start orchestration for a main task
   */
  async start(task: string): Promise<void> {
    this.state.mainTask = task;
    this.state.startedAt = Date.now();
    this.config.onTrace(`🎯 Orchestrator started: ${task.slice(0, 100)}...`);
  }

  /**
   * Spawn a new sub-agent
   */
  async spawnAgent(mode: Mode, task: string, id?: string): Promise<SubAgent | null> {
    // Check limits
    if (this.state.subAgents.size >= this.state.maxAgents) {
      this.config.onTrace(`⚠️ Cannot spawn agent: max ${this.state.maxAgents} reached`);
      return null;
    }

    // Find available key
    const keyIndex = this.findAvailableKey();
    if (keyIndex === -1) {
      this.config.onTrace(`⚠️ Cannot spawn agent: no available API keys`);
      return null;
    }

    // Create agent
    const agentId = id || `agent-${++this.agentCounter}`;
    const agent: SubAgent = {
      id: agentId,
      mode,
      task,
      status: "idle",
      keyIndex,
      progress: 0,
      history: [],
      createdAt: Date.now(),
      updatedAt: Date.now(),
    };

    this.state.subAgents.set(agentId, agent);
    this.state.activeKeys.add(keyIndex);

    this.config.onTrace(`🤖 Spawned ${agentId} [${mode}] using key #${keyIndex + 1}`);
    this.config.onAgentUpdate(agent);

    return agent;
  }

  /**
   * Run a sub-agent's task
   */
  async runAgent(agentId: string): Promise<string | null> {
    const agent = this.state.subAgents.get(agentId);
    if (!agent) {
      this.config.onTrace(`❌ Agent ${agentId} not found`);
      return null;
    }

    agent.status = "running";
    agent.updatedAt = Date.now();
    this.config.onAgentUpdate(agent);

    try {
      // Build system message for this agent's mode
      const systemMessage = this.buildSystemMessage(agent);
      agent.history = [
        { role: "system", content: systemMessage },
        { role: "user", content: agent.task },
      ];

      // Agent loop - keep going until "final" action
      let iterations = 0;
      const maxIterations = 10;

      while (iterations < maxIterations) {
        iterations++;
        agent.progress = Math.min(90, (iterations / maxIterations) * 100);
        agent.updatedAt = Date.now();
        this.config.onAgentUpdate(agent);

        // Call LLM
        const response = await this.config.callLLM(
          agent.history,
          agent.mode,
          agent.keyIndex
        );

        // Parse action from response
        const action = this.parseAction(response);
        if (!action) {
          // No valid action, treat as final message
          agent.result = response;
          break;
        }

        // Log the action
        this.config.onTrace(`  ${agentId}: ${action.action}`);

        // Handle final action
        if (action.action === "final") {
          agent.result = action.message;
          break;
        }

        // Handle spawn_agent (recursive)
        if (action.action === "spawn_agent") {
          const subAgent = await this.spawnAgent(
            action.mode,
            action.task,
            action.id
          );
          if (subAgent) {
            // Run in background, don't await
            this.runAgent(subAgent.id).catch((e) => {
              this.config.onTrace(`❌ Sub-agent error: ${e}`);
            });
          }
          agent.history.push(
            { role: "assistant", content: response },
            { role: "user", content: `Spawned agent: ${subAgent?.id || "failed"}` }
          );
          continue;
        }

        // Execute the action
        const result = await this.config.executeAction(action, agentId);

        // Add to history
        agent.history.push(
          { role: "assistant", content: response },
          { role: "user", content: `Observation:\n${result}` }
        );
      }

      // Mark complete
      agent.status = "done";
      agent.progress = 100;
      agent.updatedAt = Date.now();
      this.state.results.set(agentId, agent.result || "");
      this.config.onAgentComplete(agent);
      this.config.onTrace(`✅ ${agentId} completed`);

      return agent.result || null;

    } catch (error) {
      agent.status = "error";
      agent.error = String(error);
      agent.updatedAt = Date.now();
      this.config.onAgentError(agent, agent.error);
      this.config.onTrace(`❌ ${agentId} error: ${agent.error}`);
      return null;

    } finally {
      // Release the key
      this.state.activeKeys.delete(agent.keyIndex);
    }
  }

  /**
   * Spawn and run agent in one call
   */
  async spawnAndRun(mode: Mode, task: string): Promise<string | null> {
    const agent = await this.spawnAgent(mode, task);
    if (!agent) return null;
    return this.runAgent(agent.id);
  }

  /**
   * Run multiple agents in parallel
   */
  async runParallel(
    tasks: Array<{ mode: Mode; task: string }>
  ): Promise<Map<string, string | null>> {
    const results = new Map<string, string | null>();

    // Spawn all agents first
    const agents: SubAgent[] = [];
    for (const t of tasks) {
      const agent = await this.spawnAgent(t.mode, t.task);
      if (agent) agents.push(agent);
    }

    // Run all in parallel
    const promises = agents.map(async (agent) => {
      const result = await this.runAgent(agent.id);
      results.set(agent.id, result);
    });

    await Promise.all(promises);
    return results;
  }

  /**
   * Kill a sub-agent
   */
  killAgent(agentId: string): boolean {
    const agent = this.state.subAgents.get(agentId);
    if (!agent) return false;

    this.state.activeKeys.delete(agent.keyIndex);
    this.state.subAgents.delete(agentId);
    this.config.onTrace(`🛑 Killed ${agentId}`);
    return true;
  }

  /**
   * Wait for specific agents to complete
   */
  async waitForAgents(ids?: string[]): Promise<Map<string, string | null>> {
    const targetIds = ids || Array.from(this.state.subAgents.keys());
    const results = new Map<string, string | null>();

    // Poll until all are done
    while (true) {
      let allDone = true;
      for (const id of targetIds) {
        const agent = this.state.subAgents.get(id);
        if (agent && agent.status === "running") {
          allDone = false;
        } else if (agent) {
          results.set(id, agent.result || null);
        }
      }
      if (allDone) break;
      await this.sleep(100);
    }

    return results;
  }

  /**
   * Get current status of all agents
   */
  getStatus(): {
    active: number;
    completed: number;
    agents: SubAgent[];
  } {
    const agents = Array.from(this.state.subAgents.values());
    return {
      active: agents.filter((a) => a.status === "running").length,
      completed: agents.filter((a) => a.status === "done").length,
      agents,
    };
  }

  /**
   * Collect all results
   */
  collectResults(): string {
    const results: string[] = [];
    for (const [id, result] of this.state.results) {
      const agent = this.state.subAgents.get(id);
      if (agent && result) {
        results.push(`## ${agent.mode.toUpperCase()} Agent (${id})\n${result}`);
      }
    }
    return results.join("\n\n---\n\n");
  }

  // ─── Private Methods ───

  private findAvailableKey(): number {
    for (let i = 0; i < this.config.apiKeys.length; i++) {
      if (!this.state.activeKeys.has(i)) {
        return i;
      }
    }
    return -1;
  }

  private buildSystemMessage(agent: SubAgent): string {
    const modePrompts: Record<Mode, string> = {
      auto: `You are a versatile AI assistant. Analyze the task and choose the best approach.`,
      ask: `You are a helpful assistant. Answer questions clearly and concisely.`,
      code: `You are a code-focused agent. Your goal is to implement working code changes with minimal risk.
Prioritize: read existing code → understand patterns → make targeted changes → verify.`,
      architect: `You are an architecture agent. Your goal is to plan structure, design APIs, and propose improvements.
Focus on: patterns, scalability, maintainability, and clear documentation.`,
      vision: `You are a vision analysis agent. Extract information from images: UI elements, text, errors, code.`,
    };

    return `${modePrompts[agent.mode]}

You are Sub-Agent "${agent.id}" in a multi-agent system.
You have your own API key and can work independently.

Available actions (respond with JSON):
- {"action":"list_files","path":".","limit":50}
- {"action":"read_file","path":"file.ts"}
- {"action":"write_file","path":"file.ts","content":"..."}
- {"action":"grep_text","pattern":"TODO"}
- {"action":"run_command","command":"npm test"}
- {"action":"web_search","query":"how to..."}
- {"action":"spawn_agent","id":"helper","mode":"code","task":"fix bug in..."}
- {"action":"final","message":"Done! Here's what I did..."}

Always end with "final" when your task is complete.
Respond with exactly one JSON action per message.`;
  }

  private parseAction(response: string): AgentAction | null {
    try {
      // Try to find JSON in the response
      const jsonMatch = response.match(/\{[\s\S]*?"action"\s*:\s*"[^"]+"[\s\S]*?\}/);
      if (!jsonMatch) return null;

      const parsed = JSON.parse(jsonMatch[0]);
      if (typeof parsed.action === "string") {
        return parsed as AgentAction;
      }
      return null;
    } catch {
      return null;
    }
  }

  private sleep(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }
}

// ─── Factory ───
export function createOrchestrator(
  config: Partial<OrchestratorConfig> & {
    apiKeys: string[];
    callLLM: OrchestratorConfig["callLLM"];
    executeAction: OrchestratorConfig["executeAction"];
  }
): Orchestrator {
  return new Orchestrator({
    maxAgents: config.maxAgents || 3,
    apiKeys: config.apiKeys,
    maxRpmPerKey: config.maxRpmPerKey || 3,
    onAgentUpdate: config.onAgentUpdate || (() => {}),
    onAgentComplete: config.onAgentComplete || (() => {}),
    onAgentError: config.onAgentError || (() => {}),
    onTrace: config.onTrace || console.log,
    executeAction: config.executeAction,
    callLLM: config.callLLM,
  });
}
