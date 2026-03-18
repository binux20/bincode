from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class CommandDecision:
    level: str
    reason: str


class CommandPolicy:
    SAFE_PREFIXES = (
        "rg",
        "rg --files",
        "fd",
        "findstr",
        "git status",
        "git diff",
        "git log",
        "git show",
        "git branch",
        "git rev-parse",
        "ls",
        "dir",
        "Get-ChildItem",
        "Get-Content",
        "Select-String",
        "where",
        "which",
        "cat",
        "type",
        "echo",
        "python ",
        "py ",
        "python -m pytest",
        "py -m pytest",
        "pytest",
        "npm test",
        "npm run test",
        "npm run lint",
        "npm run build",
        "npm run typecheck",
        "pnpm test",
        "pnpm run test",
        "pnpm run lint",
        "yarn test",
        "go test",
        "cargo check",
        "uv run pytest",
        "cargo test",
        "ruff check",
        "mypy",
        "flake8",
    )

    BLOCKED_TOKENS = (
        "rm -rf /",
        "rm -rf c:\\",
        "format ",
        "shutdown",
        "reboot",
        "stop-computer",
        "restart-computer",
        "mkfs",
        "dd if=",
        "del /f /q c:\\",
        "Remove-Item -Recurse -Force C:\\",
        "diskpart",
        "bcdedit",
        "cipher /w",
    )

    CONFIRM_TOKENS = (
        "rm ",
        "rmdir",
        "del ",
        "erase ",
        "remove-item",
        "copy-item",
        "move-item",
        "rename-item",
        "git reset",
        "git clean",
        "git checkout --",
        "git restore",
        "git push",
        "git commit",
        "git merge",
        "git rebase",
        "git cherry-pick",
        "npm publish",
        "pip install",
        "chmod ",
        "chown ",
        "reg delete",
        "sc delete",
        "stop-service",
        "drop database",
        "truncate table",
        "pip uninstall",
        ">",
        ">>",
        "| out-file",
    )

    @classmethod
    def classify(cls, command: str) -> CommandDecision:
        cmd = command.strip()
        if not cmd:
            return CommandDecision(level="blocked", reason="empty command")

        lower = cmd.lower()
        for token in cls.BLOCKED_TOKENS:
            if token.lower() in lower:
                return CommandDecision(level="blocked", reason=f"blocked token: {token}")

        for prefix in cls.SAFE_PREFIXES:
            if lower.startswith(prefix.lower()):
                return CommandDecision(level="safe", reason=f"safe prefix: {prefix}")

        for token in cls.CONFIRM_TOKENS:
            if token.lower() in lower:
                return CommandDecision(level="confirm", reason=f"risky token: {token}")

        return CommandDecision(level="safe", reason="default safe")
