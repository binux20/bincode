import * as vscode from "vscode";
import { BinCodeProvider } from "./extension-part2";
import { extendProvider } from "./extension-part3";
import { STORAGE, PROVIDERS } from "./extension-part1";

function normalizeKeys(raw: string): string[] {
  const parts = String(raw || "")
    .replace(/;/g, "\n")
    .replace(/,/g, "\n")
    .split(/\r?\n/)
    .map((x) => x.trim())
    .filter(Boolean);
  return Array.from(new Set(parts));
}

export function activate(context: vscode.ExtensionContext) {
  const provider = new BinCodeProvider(context);
  extendProvider(provider, context);

  context.subscriptions.push(
    vscode.window.registerWebviewViewProvider(BinCodeProvider.viewId, provider, {
      webviewOptions: { retainContextWhenHidden: true },
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.openChat", async () => {
      await vscode.commands.executeCommand("workbench.view.extension.bincode");
      await vscode.commands.executeCommand("bincode.chatView.focus");
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.newChat", () => {
      const state = (provider as unknown as { state: { messages: unknown[]; traces: string[]; subAgents: unknown[]; busy: boolean } }).state;
      state.messages = [];
      state.traces = [];
      state.subAgents = [];
      state.busy = false;
      provider.saveState();
      provider.syncState();
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.clearChat", () => {
      const state = (provider as unknown as { state: { messages: unknown[]; busy: boolean } }).state;
      state.messages = [];
      state.busy = false;
      provider.saveState();
      provider.syncState();
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.refreshModels", async () => {
      await provider.refreshModels();
      provider.syncState();
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.pickModel", async () => {
      const state = (provider as unknown as { state: { models: Array<{ id: string; displayName?: string }>; model: string | null } }).state;
      const options = (state.models || []).map((m) => ({ label: m.displayName || m.id, description: m.id, value: m.id }));
      if (!options.length) {
        vscode.window.showWarningMessage("BinCode: model list is empty. Run refresh first.");
        return;
      }

      const picked = await vscode.window.showQuickPick(options, { placeHolder: "Select BinCode model" });
      if (!picked) return;
      state.model = picked.value;
      provider.saveState();
      provider.syncState();
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.setOnlysqKeys", async () => {
      const current = context.globalState.get<string[]>(STORAGE.onlysqKeys, []);
      const value = await vscode.window.showInputBox({
        prompt: "Paste OnlySQ API keys (comma/newline separated)",
        placeHolder: "sq-xxxx, sq-yyyy",
        value: (current || []).join(", "),
        ignoreFocusOut: true,
      });
      if (value === undefined) return;
      const keys = normalizeKeys(value);
      await context.globalState.update(STORAGE.onlysqKeys, keys);
      const anyProvider = provider as unknown as { loadApiKeys?: () => void };
      if (typeof anyProvider.loadApiKeys === "function") anyProvider.loadApiKeys();
      await provider.refreshModels();
      provider.syncState();
      vscode.window.showInformationMessage(`BinCode: saved ${keys.length} OnlySQ key(s).`);
    })
  );

  // --- Pick Provider ---
  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.pickProvider", async () => {
      const items = PROVIDERS.map((p) => ({
        label: p.name,
        description: p.id + (p.supportsApiKey ? "" : " (no key required)"),
        detail: `${p.kind} — ${p.baseUrl}`,
        providerId: p.id,
      }));

      const picked = await vscode.window.showQuickPick(items, {
        placeHolder: "Select AI Provider",
        matchOnDescription: true,
        matchOnDetail: true,
      });
      if (!picked) return;

      await provider.setActiveProvider(picked.providerId);
      await provider.refreshModels();
      provider.syncState();
    })
  );

  // --- Set API Key for Active Provider ---
  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.setApiKey", async () => {
      const prov = provider.getActiveProvider();
      if (!prov.supportsApiKey) {
        vscode.window.showInformationMessage(`${prov.name} does not use API keys.`);
        return;
      }

      const stored = context.globalState.get<Record<string, string[]>>(STORAGE.providerKeys, {}) || {};
      const current = stored[prov.id] || [];

      const value = await vscode.window.showInputBox({
        prompt: `Paste ${prov.name} API key(s) (comma/newline separated)`,
        placeHolder: prov.apiKeyEnv ? `e.g. from ${prov.apiKeyEnv}` : "key-xxxx",
        value: current.join(", "),
        ignoreFocusOut: true,
      });
      if (value === undefined) return;

      const keys = normalizeKeys(value);
      stored[prov.id] = keys;
      await context.globalState.update(STORAGE.providerKeys, stored);

      const anyProvider = provider as unknown as { loadApiKeys?: () => void };
      if (typeof anyProvider.loadApiKeys === "function") anyProvider.loadApiKeys();
      await provider.refreshModels();
      provider.syncState();
      vscode.window.showInformationMessage(`BinCode: saved ${keys.length} ${prov.name} key(s).`);
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.toggleMode", async () => {
      const modes = ["auto", "ask", "code", "architect", "vision"] as const;
      const state = (provider as unknown as { state: { mode: string; experimentalEnabled?: boolean; experimentalModes?: boolean } }).state;
      if (!(state.experimentalEnabled && state.experimentalModes)) {
        vscode.window.showInformationMessage("BinCode: mode switching is in Settings -> Experimental.");
        return;
      }
      const idx = Math.max(0, modes.indexOf(state.mode as (typeof modes)[number]));
      state.mode = modes[(idx + 1) % modes.length];
      provider.saveState();
      provider.syncState();
      vscode.window.showInformationMessage(`BinCode mode: ${state.mode}`);
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.showAgents", () => {
      const state = (provider as unknown as { state: { subAgents: Array<{ id: string; mode: string; status: string; progress: number }>; experimentalEnabled?: boolean; experimentalMultiAgent?: boolean } }).state;
      if (!(state.experimentalEnabled && state.experimentalMultiAgent)) {
        vscode.window.showInformationMessage("BinCode: agents are disabled (Settings -> Experimental).");
        return;
      }
      const rows = state.subAgents || [];
      if (!rows.length) {
        vscode.window.showInformationMessage("BinCode: no active agents");
        return;
      }

      const text = rows
        .map((a) => `${a.id} [${a.mode}] ${a.status} ${Math.round(Number(a.progress || 0))}%`)
        .join("\n");
      void vscode.window.showInformationMessage(text, { modal: true });
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("bincode.connectMCP", async () => {
      await provider.connectMCPServer();
    })
  );

  console.log("BinCode v2 activated");
}

export function deactivate() {
  console.log("BinCode deactivated");
}


