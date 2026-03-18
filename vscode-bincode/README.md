# BinCode VS Code Extension (OnlySQ)

This extension adds a BinCode chat panel in VS Code and reuses your existing `onlysq` keys from the BinCode CLI setup.

## Features

- Chat panel in VS Code sidebar (`BinCode > Chat`)
- Tabs: `Chat`, `Sessions`, `Settings`
- New chat + saved session history (open/delete previous chats)
- Live trace console in chat (agent steps, sandbox command logs, model trace)
- Request limiter based on total `max requests/min` across API keys (per-key tracking + nearest-slot wait)
- Modes: `auto`, `ask`, `code`, `architect`, `vision`
- Model list from live OnlySQ API (`/models`)
- Streaming responses (enabled by default for chat)
- Reasoning settings (`none/low/medium/high`) and summary mode
- Settings panel in UI (stream, auto-switch, web-search, steps, vision model)
- Settings panel in UI (stream, auto-switch, web-search, max requests/min, vision model)
- Vision sub-agent with local memory DB (`vision-memory.json`)
- Agent actions in `code/architect` modes:
  - list files
  - read file
  - write file (with user confirmation)
  - append file / create directory / grep text
  - run command (with user confirmation)
  - web search
  - mode switch request (`set_mode`) with user confirmation
- Chat history persisted between VS Code restarts
- Automatic key import from BinCode CLI (`SecretStore`), including multiple keys
- Built-in key pool limiter: `3 req/min` per key

## How key import works

The extension tries this first:

1. `py -c ...` or `python -c ...` to read BinCode config and secrets through:
   - `bincode.config.load_config()`
   - `bincode.secrets.SecretStore()`

Fallback if Python bridge is unavailable:

- Reads `.bincode/config.json` and `.bincode/secrets.json` from workspace and user home.

## Run in dev mode

1. Open folder `vscode-bincode` in VS Code.
2. Install deps:
   - `npm install`
3. Build:
   - `npm run compile`
4. Press `F5` to launch Extension Development Host.
5. In host window run command:
   - `BinCode: Open Chat`

## Prerequisites

- BinCode CLI configured with onlysq key(s), for example:
  - `py -m bincode auth set-api-keys onlysq --value "sq-key1,sq-key2,sq-key3"`
