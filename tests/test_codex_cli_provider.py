from __future__ import annotations

import subprocess
from pathlib import Path

from bincode.providers.codex_cli import CodexCLIProvider


def test_codex_cli_agent_mode_uses_output_schema(tmp_path: Path, monkeypatch):
    provider = CodexCLIProvider(default_model="gpt-5", work_dir=str(tmp_path))
    seen: dict[str, list[str]] = {}

    def fake_run(cmd, capture_output, text, timeout, env, **kwargs):
        _ = (capture_output, text, timeout, env)
        seen["cmd"] = list(cmd)
        out_idx = cmd.index("--output-last-message") + 1
        Path(cmd[out_idx]).write_text('{"action":"final","message":"ok"}', encoding="utf-8")
        if "--output-schema" in cmd:
            schema_idx = cmd.index("--output-schema") + 1
            assert Path(cmd[schema_idx]).exists()
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = provider.chat(
        messages=[
            {"role": "system", "content": "must respond with JSON only\nAllowed actions"},
            {"role": "user", "content": "do work"},
        ],
        model="gpt-5",
    )

    assert result.content == '{"action":"final","message":"ok"}'
    assert "--output-schema" in seen["cmd"]


def test_codex_cli_regular_chat_does_not_use_output_schema(tmp_path: Path, monkeypatch):
    provider = CodexCLIProvider(default_model="gpt-5", work_dir=str(tmp_path))
    seen: dict[str, list[str]] = {}

    def fake_run(cmd, capture_output, text, timeout, env, **kwargs):
        _ = (capture_output, text, timeout, env)
        seen["cmd"] = list(cmd)
        out_idx = cmd.index("--output-last-message") + 1
        Path(cmd[out_idx]).write_text("hello", encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = provider.chat(
        messages=[
            {"role": "system", "content": "You are a helpful assistant."},
            {"role": "user", "content": "hello"},
        ],
        model="gpt-5",
    )

    assert result.content == "hello"
    assert "--output-schema" not in seen["cmd"]


def test_codex_cli_fallback_without_output_schema_on_old_cli(tmp_path: Path, monkeypatch):
    provider = CodexCLIProvider(default_model="gpt-5", work_dir=str(tmp_path))
    calls: list[list[str]] = []

    def fake_run(cmd, capture_output, text, timeout, env, **kwargs):
        _ = (capture_output, text, timeout, env)
        calls.append(list(cmd))
        out_idx = cmd.index("--output-last-message") + 1
        out_path = Path(cmd[out_idx])
        if "--output-schema" in cmd:
            if out_path.exists():
                out_path.unlink()
            return subprocess.CompletedProcess(cmd, 2, stdout="", stderr="unexpected argument '--output-schema'")
        out_path.write_text('{"action":"final","message":"ok"}', encoding="utf-8")
        return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

    monkeypatch.setattr(subprocess, "run", fake_run)

    result = provider.chat(
        messages=[
            {"role": "system", "content": "must respond with JSON only\nAllowed actions"},
            {"role": "user", "content": "do work"},
        ],
        model="gpt-5",
    )

    assert result.content == '{"action":"final","message":"ok"}'
    assert len(calls) == 2
    assert "--output-schema" in calls[0]
    assert "--output-schema" not in calls[1]
