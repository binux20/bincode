# 🧠 BinCode

[![CI](https://github.com/binux20/bincode/actions/workflows/ci.yml/badge.svg)](https://github.com/binux20/bincode/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![VS Code Extension](https://img.shields.io/badge/VS%20Code-Extension-007acc.svg)](vscode-bincode/)

**Multi-provider AI coding assistant** with autonomous agent mode, VS Code extension, and OpenAI-compatible bridge server.

> BinCode lets you use **17 AI providers** through a single CLI and VS Code UI — with key pooling, rate limiting, OAuth2 support, and an autonomous agent that can read/write files, run commands, and search the web.

---

## ✨ Features

| Feature | Description |
|---------|-------------|
| 🔌 **17 AI Providers** | OpenAI, Anthropic, Gemini, Mistral, Groq, OpenRouter, Together, Fireworks, DeepSeek, xAI, Perplexity, Ollama, OnlySQ, and subscription/bridge modes |
| 🤖 **Autonomous Agent** | File edits, shell commands, web search, diff previews, session persistence |
| 🧩 **VS Code Extension** | Chat panel with provider switching, model picker, multi-agent orchestration |
| 🌉 **Bridge Server** | Local OpenAI-compatible proxy for any provider (`/v1/chat/completions`) |
| 🔐 **Secure Auth** | API keys via system keyring, OAuth2 PKCE with token refresh |
| ⚡ **Smart Rate Limiting** | Key pool rotation, per-key cooldown, 429 backoff |
| 🧪 **Tested** | 24/24 tests passing, CI on Ubuntu + Windows, Python 3.11–3.13 |

## 🏗️ Architecture

```
┌─────────────────────────────────────────────────┐
│                   User Interface                │
│  ┌──────────┐  ┌────────────┐  ┌─────────────┐ │
│  │ CLI Chat │  │ Agent UI   │  │ VS Code Ext │ │
│  └────┬─────┘  └─────┬──────┘  └──────┬──────┘ │
│       │              │                │         │
│  ┌────▼──────────────▼────────────────▼──────┐  │
│  │           BincodeRuntime                  │  │
│  │  ┌─────────┐ ┌──────────┐ ┌───────────┐  │  │
│  │  │ KeyPool │ │ Provider │ │ SecretStore│  │  │
│  │  │ + Rate  │ │ Registry │ │ + Keyring  │  │  │
│  │  │ Limiter │ │ (17 defs)│ │           │  │  │
│  │  └─────────┘ └──────────┘ └───────────┘  │  │
│  └───────────────────┬───────────────────────┘  │
│                      │                          │
│  ┌───────────────────▼───────────────────────┐  │
│  │         Provider Implementations          │  │
│  │  OpenAI │ Anthropic │ Gemini │ CodexCLI   │  │
│  │  OpenAI-Compatible (Groq, Mistral, etc.)  │  │
│  └───────────────────┬───────────────────────┘  │
│                      │                          │
│  ┌───────────────────▼───────────────────────┐  │
│  │         Bridge Server (optional)          │  │
│  │  /v1/models  │  /v1/chat/completions      │  │
│  └───────────────────────────────────────────┘  │
└─────────────────────────────────────────────────┘
```

## 📦 Project Structure

```
bincodex/
├── bincode/                 # Python CLI package
│   ├── cli/                 # 8 CLI command modules (chat, auth, models, agent, bridge, ...)
│   ├── agent/               # Autonomous agent engine, UI, command policies
│   ├── auth/                # OAuth2 PKCE flow
│   ├── bridge/              # Local OpenAI-compatible bridge server
│   ├── providers/           # Pluggable provider implementations
│   │   ├── openai_compatible.py   # Works with 10+ providers
│   │   ├── anthropic.py
│   │   ├── google_gemini.py
│   │   └── codex_cli.py
│   ├── runtime.py           # Core runtime: key pooling, rate limiting, retries
│   ├── config.py            # Pydantic config models
│   └── secrets.py           # Keyring + fallback secret storage
├── vscode-bincode/          # VS Code extension
│   └── src/
│       ├── core/providers.ts    # 17-provider TypeScript registry
│       ├── extension.ts         # Commands: pickProvider, setApiKey, pickModel, ...
│       └── extension-part*.ts   # Chat provider, key loading, agent orchestration
├── tests/                   # 24 unit tests
├── .github/workflows/ci.yml # CI: pytest + tsc
└── pyproject.toml
```

## 🚀 Quick Start

### Install

```bash
git clone https://github.com/user/bincodex.git
cd bincodex
pip install -e .
```

### Basic Usage

```bash
# Initialize config
bincode init

# List available providers
bincode providers list

# Set API key
bincode auth set-api-key openrouter

# Chat with any provider
bincode chat --provider openai --model gpt-4o-mini "Explain async/await"

# Stream output
bincode chat --provider anthropic --stream "Write a Python web scraper"

# Interactive REPL
bincode chat --provider gemini --repl --stream
```

### Agent Mode

```bash
# Set project directory
bincode agent set-project /path/to/project

# Launch interactive agent UI
bincode agent ui

# Run autonomous task
bincode agent run "Add unit tests for the auth module" --provider openai
```

The agent can:
- 📂 List, read, and write files
- 🖥️ Execute shell commands (with safety policies)
- 🌐 Search the web
- 📊 Show diff previews for edits
- 💾 Auto-save sessions

### Bridge Server

Expose any provider as an OpenAI-compatible API:

```bash
bincode bridge run --source-provider gemini --port 3210
# → http://127.0.0.1:3210/v1/chat/completions
```

### VS Code Extension

1. Open `vscode-bincode/` in VS Code
2. Press `F5` to launch Extension Development Host
3. Use the BinCode sidebar panel
4. `Ctrl+Shift+P` → **BinCode: Switch Provider** to select from 17 providers

## 🔐 Authentication

| Method | Providers |
|--------|-----------|
| API Key | OpenAI, Anthropic, Mistral, Groq, OpenRouter, Together, Fireworks, DeepSeek, xAI, Perplexity, OnlySQ |
| OAuth2 PKCE | Gemini (Google) |
| No auth | Ollama (local), ChatGPT CLI |
| Bridge | ChatGPT/Perplexity subscription via local proxy |

```bash
# API key (stored in system keyring)
bincode auth set-api-key openai

# OAuth2 login
bincode auth oauth-login gemini

# ChatGPT subscription (no API key needed)
bincode auth codex-login
bincode bridge run --source-provider chatgpt-cli
```

## 🧬 Experimental Features

> These features are available in the VS Code extension and can be enabled in Settings → Experimental.

### Multi-Agent Orchestration

BinCode supports a **multi-agent architecture** where an Orchestrator decomposes complex tasks into parallel sub-agents:

```
┌─────────────────────────────────────┐
│          Orchestrator               │
│  Analyzes task → creates plan →     │
│  spawns sub-agents → merges results │
└──────┬──────┬──────┬───────────────┘
       │      │      │
  ┌────▼┐ ┌──▼───┐ ┌▼─────┐
  │Agent│ │Agent │ │Agent │
  │ #1  │ │ #2   │ │ #3   │
  │code │ │tests │ │docs  │
  └─────┘ └──────┘ └──────┘
```

- Each sub-agent runs independently with its own context
- Sub-agents can use all agent tools (file ops, commands, web search)
- Orchestrator tracks progress and merges results
- Enable via: `Ctrl+Shift+P` → **BinCode: Show Active Agents**

### AI Modes

Switch between specialized response modes depending on the task:

| Mode | Description |
|------|-------------|
| 🤖 **Auto** | Automatically picks the best mode based on your prompt |
| 💻 **Code** | Focused on writing, editing, and debugging code |
| 🏗️ **Architect** | High-level design, architecture decisions, system planning |
| 👁️ **Vision** | Analyzes images and screenshots (requires vision-capable model) |
| ❓ **Ask** | Conversational Q&A — explanations and advice without code changes |

Toggle modes via: `Ctrl+Shift+P` → **BinCode: Toggle Mode**

## 🧪 Testing

```bash
pip install pytest
python -m pytest tests/ -v
# 24 passed ✓
```

## 🤝 Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md) for setup instructions, coding guidelines, and how to add new providers.

## 📄 License

[MIT](LICENSE) © BinCode Contributors
