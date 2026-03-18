/* в•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђ
   BinCode v2.0 вЂ” Policy Engine
   Security rules evaluation for agent actions
   в•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђ */

import {
  Policy,
  PolicyFiles,
  PolicyCommands,
  PolicyNetwork,
  PolicyMCP,
  PolicyAgents,
  AgentAction,
  Mode,
} from "../core/types";

export type PolicyDecision = "allow" | "deny" | "confirm";

export interface PolicyResult {
  decision: PolicyDecision;
  reason?: string;
  rule?: string;
}

// в”Ђв”Ђв”Ђ Default Policy в”Ђв”Ђв”Ђ
export const DEFAULT_POLICY: Policy = {
  files: {
    allowRead: ["**/*"],
    denyRead: [
      "**/.env",
      "**/.env.*",
      "**/secrets/**",
      "**/*.pem",
      "**/*.key",
      "**/id_rsa*",
      "**/.ssh/**",
    ],
    allowWrite: ["**/*"],
    denyWrite: [
      "**/node_modules/**",
      "**/.git/objects/**",
      "**/dist/**",
      "**/build/**",
      "**/*.lock",
    ],
    requireConfirm: [
      "**/*.ts",
      "**/*.tsx",
      "**/*.js",
      "**/*.jsx",
      "**/*.py",
      "**/*.go",
      "**/*.rs",
      "**/package.json",
      "**/tsconfig.json",
      "**/*.yaml",
      "**/*.yml",
    ],
  },
  commands: {
    allow: [
      "ls *",
      "cat *",
      "head *",
      "tail *",
      "grep *",
      "find *",
      "echo *",
      "pwd",
      "whoami",
      "date",
      "npm test*",
      "npm run *",
      "npm install*",
      "npx *",
      "node *",
      "python *",
      "python3 *",
      "pip install*",
      "git status*",
      "git diff*",
      "git log*",
      "git branch*",
      "git show*",
      "cargo *",
      "go *",
      "make *",
      "tsc *",
      "eslint *",
      "prettier *",
    ],
    deny: [
      "rm -rf /*",
      "rm -rf ~/*",
      "rm -rf .",
      "sudo *",
      "chmod 777 *",
      "curl * | bash",
      "wget * | bash",
      "eval *",
      "> /dev/*",
      "mkfs*",
      "dd if=*",
      ":(){:|:&};:",
      "shutdown*",
      "reboot*",
      "init *",
    ],
    requireConfirm: [
      "git push*",
      "git commit*",
      "git checkout*",
      "git reset*",
      "git rebase*",
      "npm publish*",
      "rm *",
      "mv *",
      "cp *",
    ],
    timeout: 30000,
    allowBackground: false,
  },
  network: {
    allowDomains: ["*"],
    denyDomains: [
      "*.malware.*",
      "*.phishing.*",
      "localhost:*",
      "127.0.0.1:*",
      "0.0.0.0:*",
    ],
  },
  mcp: {
    allowServers: ["*"],
    denyServers: [],
    denyTools: ["shell_exec", "eval", "execute_code"],
  },
  agents: {
    maxConcurrent: 3,
    allowModes: ["auto", "ask", "code", "architect", "vision"],
    autoSpawn: true,
    requireApproval: false,
  },
};

// в”Ђв”Ђв”Ђ Policy Engine в”Ђв”Ђв”Ђ
export class PolicyEngine {
  private policy: Policy;

  constructor(policy?: Partial<Policy>) {
    this.policy = this.mergePolicy(DEFAULT_POLICY, policy);
  }

  // в”Ђв”Ђв”Ђ Public API в”Ђв”Ђв”Ђ

  /**
   * Evaluate an agent action against policy
   */
  evaluate(action: AgentAction): PolicyResult {
    switch (action.action) {
      case "read_file":
        return this.evaluateFileRead(action.path);

      case "read_files":
        for (const item of action.paths) {
          const result = this.evaluateFileRead(item);
          if (result.decision !== "allow") return result;
        }
        return { decision: "allow" };


      case "inspect_project":
        return { decision: "allow" };
      case "write_file":
      case "append_file":
        return this.evaluateFileWrite(action.path);

      case "delete_file":
        return this.evaluateFileDelete(action.path);

      case "make_dir":
      case "list_files":
        return { decision: "allow" };

      case "grep_text":
        return this.evaluateGrep(action.pattern, action.path);

      case "run_command":
        return this.evaluateCommand(action.command, action.background);

      case "web_search":
        return { decision: "allow" };

      case "mcp_call":
        return this.evaluateMCPCall(action.server, action.method);

      case "mcp_list":
        return { decision: "allow" };

      case "spawn_agent":
        return this.evaluateSpawnAgent(action.mode, action.id);

      case "kill_agent":
      case "wait_agents":
      case "agent_status":
        return { decision: "allow" };

      case "set_mode":
        return this.evaluateSetMode(action.mode);

      case "final":
        return { decision: "allow" };

      default:
        return { decision: "deny", reason: "Unknown action" };
    }
  }

  /**
   * Update policy
   */
  updatePolicy(partial: Partial<Policy>): void {
    this.policy = this.mergePolicy(this.policy, partial);
  }

  /**
   * Get current policy
   */
  getPolicy(): Policy {
    return { ...this.policy };
  }

  // в”Ђв”Ђв”Ђ Evaluators в”Ђв”Ђв”Ђ

  private evaluateFileRead(path: string): PolicyResult {
    const p = this.policy.files;

    // Check deny first
    if (this.matchesAny(path, p.denyRead)) {
      return {
        decision: "deny",
        reason: `File matches deny pattern`,
        rule: "files.denyRead",
      };
    }

    // Check allow
    if (!this.matchesAny(path, p.allowRead)) {
      return {
        decision: "deny",
        reason: `File not in allowed paths`,
        rule: "files.allowRead",
      };
    }

    return { decision: "allow" };
  }

  private evaluateFileWrite(path: string): PolicyResult {
    const p = this.policy.files;

    // Check deny first
    if (this.matchesAny(path, p.denyWrite)) {
      return {
        decision: "deny",
        reason: `File matches deny pattern`,
        rule: "files.denyWrite",
      };
    }

    // Check allow
    if (!this.matchesAny(path, p.allowWrite)) {
      return {
        decision: "deny",
        reason: `File not in allowed paths`,
        rule: "files.allowWrite",
      };
    }

    // Check confirm
    if (this.matchesAny(path, p.requireConfirm)) {
      return {
        decision: "confirm",
        reason: `File requires confirmation`,
        rule: "files.requireConfirm",
      };
    }

    return { decision: "allow" };
  }

  private evaluateFileDelete(path: string): PolicyResult {
    // Deletes always require confirmation
    return {
      decision: "confirm",
      reason: `File deletion requires confirmation`,
      rule: "files.delete",
    };
  }

  private evaluateGrep(pattern: string, path?: string): PolicyResult {
    // Check if path is allowed for reading
    if (path) {
      const pathResult = this.evaluateFileRead(path);
      if (pathResult.decision === "deny") {
        return pathResult;
      }
    }

    // Check for dangerous patterns
    const dangerousPatterns = ["password", "secret", "token", "api_key", "private_key"];
    const lowerPattern = pattern.toLowerCase();
    
    if (dangerousPatterns.some((d) => lowerPattern.includes(d))) {
      return {
        decision: "confirm",
        reason: `Search pattern may expose sensitive data`,
        rule: "grep.sensitive",
      };
    }

    return { decision: "allow" };
  }

  private evaluateCommand(command: string, background?: boolean): PolicyResult {
    const p = this.policy.commands;
    const cmd = command.trim();

    // Check deny first (these are dangerous)
    if (this.matchesAnyCommand(cmd, p.deny)) {
      return {
        decision: "deny",
        reason: `Command matches dangerous pattern`,
        rule: "commands.deny",
      };
    }

    // Check background
    if (background && !p.allowBackground) {
      return {
        decision: "deny",
        reason: `Background commands not allowed`,
        rule: "commands.allowBackground",
      };
    }

    // Check require confirm
    if (this.matchesAnyCommand(cmd, p.requireConfirm)) {
      return {
        decision: "confirm",
        reason: `Command requires confirmation`,
        rule: "commands.requireConfirm",
      };
    }

    // Check allow
    if (this.matchesAnyCommand(cmd, p.allow)) {
      return { decision: "allow" };
    }

    // Default: require confirmation for unknown commands
    return {
      decision: "confirm",
      reason: `Unknown command requires confirmation`,
      rule: "commands.unknown",
    };
  }

  private evaluateMCPCall(server: string, method: string): PolicyResult {
    const p = this.policy.mcp;

    // Check denied servers
    if (this.matchesAny(server, p.denyServers)) {
      return {
        decision: "deny",
        reason: `MCP server is denied`,
        rule: "mcp.denyServers",
      };
    }

    // Check allowed servers
    if (!this.matchesAny(server, p.allowServers)) {
      return {
        decision: "deny",
        reason: `MCP server not allowed`,
        rule: "mcp.allowServers",
      };
    }

    // Check denied tools
    if (p.denyTools.some((t) => method.toLowerCase().includes(t.toLowerCase()))) {
      return {
        decision: "deny",
        reason: `MCP tool is denied`,
        rule: "mcp.denyTools",
      };
    }

    return { decision: "allow" };
  }

  private evaluateSpawnAgent(mode: Mode, id: string): PolicyResult {
    const p = this.policy.agents;

    // Check allowed modes
    if (!p.allowModes.includes(mode)) {
      return {
        decision: "deny",
        reason: `Mode "${mode}" not allowed for sub-agents`,
        rule: "agents.allowModes",
      };
    }

    // Check if approval required
    if (p.requireApproval) {
      return {
        decision: "confirm",
        reason: `Spawning agent requires approval`,
        rule: "agents.requireApproval",
      };
    }

    // Auto-spawn allowed
    if (p.autoSpawn) {
      return { decision: "allow" };
    }

    return {
      decision: "confirm",
      reason: `Confirm agent spawn`,
      rule: "agents.autoSpawn",
    };
  }

  private evaluateSetMode(mode: Mode): PolicyResult {
    const p = this.policy.agents;

    if (!p.allowModes.includes(mode)) {
      return {
        decision: "deny",
        reason: `Mode "${mode}" not allowed`,
        rule: "agents.allowModes",
      };
    }

    return { decision: "allow" };
  }

  // в”Ђв”Ђв”Ђ Helpers в”Ђв”Ђв”Ђ

  /**
   * Simple glob matching
   */
  private matchesAny(value: string, patterns: string[]): boolean {
    return patterns.some((pattern) => this.globMatch(value, pattern));
  }

  private matchesAnyCommand(command: string, patterns: string[]): boolean {
    const cmd = command.toLowerCase();
    return patterns.some((pattern) => {
      const p = pattern.toLowerCase();
      // Simple wildcard matching
      if (p.endsWith("*")) {
        return cmd.startsWith(p.slice(0, -1));
      }
      if (p.startsWith("*")) {
        return cmd.endsWith(p.slice(1));
      }
      if (p.includes("*")) {
        const parts = p.split("*");
        let pos = 0;
        for (const part of parts) {
          if (!part) continue;
          const idx = cmd.indexOf(part, pos);
          if (idx === -1) return false;
          pos = idx + part.length;
        }
        return true;
      }
      return cmd === p || cmd.startsWith(p + " ");
    });
  }

  private globMatch(value: string, pattern: string): boolean {
    // Handle ** (match any path)
    if (pattern === "**/*" || pattern === "*") {
      return true;
    }

    // Convert glob to regex
    const regexPattern = pattern
      .replace(/[.+^${}()|[\]\\]/g, "\\$&")  // Escape special chars
      .replace(/\*\*/g, "{{DOUBLESTAR}}")       // Placeholder for **
      .replace(/\*/g, "[^/]*")                  // * matches non-slash
      .replace(/\?/g, "[^/]")                   // ? matches single char
      .replace(/{{DOUBLESTAR}}/g, ".*");        // ** matches anything

    const regex = new RegExp(`^${regexPattern}$`, "i");
    return regex.test(value);
  }

  private mergePolicy(base: Policy, override?: Partial<Policy>): Policy {
    if (!override) return base;

    return {
      files: { ...base.files, ...override.files },
      commands: { ...base.commands, ...override.commands },
      network: { ...base.network, ...override.network },
      mcp: { ...base.mcp, ...override.mcp },
      agents: { ...base.agents, ...override.agents },
    };
  }
}

// в”Ђв”Ђв”Ђ Factory в”Ђв”Ђв”Ђ
export function createPolicyEngine(policy?: Partial<Policy>): PolicyEngine {
  return new PolicyEngine(policy);
}
