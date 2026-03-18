# Contributing to BinCode

Thank you for your interest in contributing! This guide will help you get started.

## Getting Started

### Prerequisites

- Python 3.11+
- Node.js 18+ (for the VS Code extension)
- Git

### Setup

```bash
# Clone the repository
git clone https://github.com/your-username/bincodex.git
cd bincodex

# Install the Python CLI in development mode
pip install -e ".[dev]"

# Install VS Code extension dependencies
cd vscode-bincode
npm install
```

## Project Structure

```
bincodex/
├── bincode/               # Python CLI package
│   ├── cli/               # CLI command modules
│   ├── agent/             # Agent engine, UI, policies
│   ├── auth/              # OAuth support
│   ├── bridge/            # Local bridge server
│   └── providers/         # AI provider implementations
├── vscode-bincode/        # VS Code extension
│   └── src/
│       ├── core/          # Provider registry, types, prompts
│       ├── extension.ts   # Entry point
│       └── extension-part*.ts  # Provider logic
├── tests/                 # Python unit tests
└── pyproject.toml         # Build configuration
```

## Development Workflow

### Python CLI

```bash
# Run the CLI
py -m bincode --help

# Run tests
py -m pytest tests/ -v

# Type checking (optional)
py -m mypy bincode/
```

### VS Code Extension

```bash
cd vscode-bincode
npm run compile    # Build
npm run watch      # Dev mode with auto-rebuild
```

Press `F5` in VS Code to launch the Extension Development Host.

## Making Changes

1. **Fork** the repository and create a feature branch.
2. **Write tests** for new functionality.
3. **Follow existing code style** — the project uses standard Python and TypeScript conventions.
4. **Keep commits focused** — one logical change per commit.
5. **Update docs** if you add/change public APIs.

## Pull Request Guidelines

- Describe **what** changed and **why**.
- Reference any related issues.
- Ensure all tests pass (`py -m pytest tests/ -v`).
- Keep PRs small and focused.

## Adding a New Provider

1. Add the provider config to `bincode/providers/registry.py` in `PRESET_PROVIDERS`.
2. Mirror it in `vscode-bincode/src/core/providers.ts` in the `PROVIDERS` array.
3. If the provider uses a non-standard API, create a new provider class in `bincode/providers/`.

## Reporting Bugs

Open a GitHub issue with:
- Steps to reproduce
- Expected vs actual behavior
- Python/Node versions and OS

## Code of Conduct

Be respectful and constructive. We follow the [Contributor Covenant](https://www.contributor-covenant.org/).

## License

By contributing, you agree that your contributions will be licensed under the [MIT License](LICENSE).
