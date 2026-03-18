from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path

from bincode.config import config_dir
from bincode.providers.base import Provider, ProviderError, ProviderModel, ProviderResult


class CodexCLIProvider(Provider):
    def __init__(self, default_model: str | None = None, work_dir: str | None = None) -> None:
        self.default_model = default_model
        self.work_dir = Path(work_dir or os.getcwd()).resolve()

    def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> ProviderResult:
        _ = (temperature, max_tokens)
        chosen_model = model or self.default_model
        agent_mode = self._is_agent_action_mode(messages)
        prompt = self._format_messages(messages, agent_mode=agent_mode)
        output_path = self._tmp_output_path()
        schema_path: Path | None = None

        if agent_mode:
            schema_path = self._tmp_schema_path()
            self._write_agent_schema(schema_path)

        cmd = self._build_cmd(
            prompt=prompt,
            output_path=output_path,
            work_dir=self.work_dir,
            model=chosen_model,
            reasoning_effort=reasoning_effort,
            reasoning_summary=reasoning_summary,
            schema_path=schema_path,
        )

        try:
            completed = self._run_cmd(cmd)
        except FileNotFoundError as exc:
            raise ProviderError(
                "Codex CLI is not installed. Install it and run `cmd /c codex login` first."
            ) from exc
        except Exception as exc:
            raise ProviderError(f"Failed to start Codex CLI: {exc}") from exc

        stdout = (completed.stdout or "").strip()
        stderr = (completed.stderr or "").strip()
        if completed.returncode != 0 and schema_path and self._is_schema_flag_unsupported(stderr or stdout):
            # Older codex builds may not support --output-schema; retry once without it.
            fallback_cmd = self._build_cmd(
                prompt=prompt,
                output_path=output_path,
                work_dir=self.work_dir,
                model=chosen_model,
                reasoning_effort=reasoning_effort,
                reasoning_summary=reasoning_summary,
                schema_path=None,
            )
            completed = self._run_cmd(fallback_cmd)
            stdout = (completed.stdout or "").strip()
            stderr = (completed.stderr or "").strip()

        raw = {"stdout": stdout, "stderr": stderr, "exit_code": completed.returncode}

        content = ""
        try:
            if output_path.exists():
                content = output_path.read_text(encoding="utf-8", errors="replace").strip()
        finally:
            try:
                if output_path.exists():
                    output_path.unlink()
            except OSError:
                pass
            try:
                if schema_path and schema_path.exists():
                    schema_path.unlink()
            except OSError:
                pass

        if completed.returncode != 0:
            detail = self._compact_error(stderr or stdout or f"exit_code={completed.returncode}")
            low = detail.lower()
            if "login" in low or "authentication" in low or "credentials" in low:
                detail += "\nHint: run `cmd /c codex login` and complete browser auth."
            if "api.openai.com" in low and "network error" in low:
                detail += "\nHint: Codex CLI cannot reach OpenAI endpoint. Check network/VPN/firewall."
            raise ProviderError(f"Codex CLI error [{completed.returncode}] {detail}")

        if not content:
            content = stdout
        if not content:
            raise ProviderError("Codex CLI returned empty response.")

        return ProviderResult(content=content, raw=raw)

    def list_models(self) -> list[ProviderModel]:
        model = self.default_model or "gpt-5"
        return [ProviderModel(model_id=model, display_name="Codex CLI model", owned_by="openai")]

    @staticmethod
    def _tmp_output_path() -> Path:
        fd, temp = tempfile.mkstemp(prefix="bincode-codex-", suffix=".txt")
        os.close(fd)
        return Path(temp)

    @staticmethod
    def _tmp_schema_path() -> Path:
        fd, temp = tempfile.mkstemp(prefix="bincode-codex-schema-", suffix=".json")
        os.close(fd)
        return Path(temp)

    @staticmethod
    def _format_messages(messages: list[dict[str, str]], agent_mode: bool = False) -> str:
        if agent_mode:
            lines = [
                "You are connected via BinCode to Codex CLI backend.",
                "Return exactly one JSON object for the next action.",
                "No markdown, no prose, no code fences.",
                "",
            ]
        else:
            lines = [
                "You are connected via BinCode to Codex CLI backend.",
                "Return only the assistant answer for the final user message.",
                "",
            ]

        for message in messages:
            role = str(message.get("role", "user")).upper()
            content = str(message.get("content", ""))
            lines.append(f"{role}:\n{content}\n")
        lines.append("ASSISTANT:")
        return "\n".join(lines).strip()

    @staticmethod
    def _is_agent_action_mode(messages: list[dict[str, str]]) -> bool:
        for message in messages:
            if str(message.get("role", "")).lower() != "system":
                continue
            text = str(message.get("content", "")).lower()
            if "must respond with json only" in text and "allowed actions" in text:
                return True
        return False

    @staticmethod
    def _build_cmd(
        *,
        prompt: str,
        output_path: Path,
        work_dir: Path,
        model: str | None,
        reasoning_effort: str | None,
        reasoning_summary: str | None,
        schema_path: Path | None,
    ) -> list[str]:
        cmd = [
            "cmd",
            "/c",
            "codex",
            "exec",
            "--skip-git-repo-check",
            "--color",
            "never",
            "-C",
            str(work_dir),
            "--output-last-message",
            str(output_path),
        ]
        if schema_path:
            cmd.extend(["--output-schema", str(schema_path)])
        if model:
            cmd.extend(["-m", model])
        if reasoning_effort:
            cmd.extend(["-c", f'model_reasoning_effort="{reasoning_effort}"'])
        if reasoning_summary:
            cmd.extend(["-c", f'model_reasoning_summary="{reasoning_summary}"'])
        cmd.append(prompt)
        return cmd

    def _run_cmd(self, cmd: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            env=self._build_env(),
        )

    @classmethod
    def _write_agent_schema(cls, schema_path: Path) -> None:
        schema = {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["list_files", "read_file", "write_file", "run_command", "web_search", "final"],
                },
                "path": {"type": ["string", "null"]},
                "pattern": {"type": ["string", "null"]},
                "content": {"type": ["string", "null"]},
                "command": {"type": ["string", "null"]},
                "query": {"type": ["string", "null"]},
                "message": {"type": ["string", "null"]},
                "limit": {"type": ["integer", "null"]},
            },
            # Codex response_format validator expects every property to be listed in required.
            # Optional semantic is represented via nullable types above.
            "required": ["action", "path", "pattern", "content", "command", "query", "message", "limit"],
        }
        schema_path.write_text(json.dumps(schema, ensure_ascii=True), encoding="utf-8")

    @staticmethod
    def _is_schema_flag_unsupported(text: str) -> bool:
        low = text.lower()
        return "--output-schema" in low and (
            "unexpected argument" in low
            or "found argument '--output-schema'" in low
            or "unrecognized option" in low
            or "unknown option" in low
        )

    @staticmethod
    def _build_env() -> dict[str, str]:
        env = dict(os.environ)
        if not env.get("CODEX_HOME"):
            codex_home = config_dir() / "codex"
            codex_home.mkdir(parents=True, exist_ok=True)
            env["CODEX_HOME"] = str(codex_home)
        return env

    @staticmethod
    def _compact_error(text: str, max_lines: int = 18, max_chars: int = 2200) -> str:
        lines = [line for line in text.splitlines() if line.strip()]
        if len(lines) > max_lines:
            lines = lines[:max_lines] + ["... [truncated]"]
        out = "\n".join(lines)
        if len(out) > max_chars:
            out = out[:max_chars] + "\n... [truncated]"
        return out
