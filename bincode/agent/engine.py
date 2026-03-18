from __future__ import annotations

import ast
import difflib
import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Literal

from pydantic import BaseModel, Field

from bincode.agent.policy import CommandPolicy
from bincode.agent.web_search import WebSearchError, WebSearcher
from bincode.runtime import BincodeRuntime


class AgentAction(BaseModel):
    action: Literal["list_files", "read_file", "write_file", "run_command", "web_search", "final"]
    path: str | None = None
    pattern: str | None = None
    content: str | None = None
    command: str | None = None
    query: str | None = None
    message: str | None = None
    limit: int | None = None


@dataclass(slots=True)
class AgentStep:
    index: int
    action: str
    detail: str
    observation: str
    meta: dict[str, str] | None = None


@dataclass(slots=True)
class AgentRunResult:
    final_message: str
    steps: list[AgentStep] = field(default_factory=list)


class AgentEngine:
    def __init__(
        self,
        runtime: BincodeRuntime,
        provider: str | None,
        model: str | None,
        project_dir: str,
        max_steps: int = 12,
        auto_web_search: bool = True,
        approve_risky_command: Callable[[str, str], bool] | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> None:
        self.runtime = runtime
        self.provider = provider
        self.model = model
        self.max_steps = max(1, max_steps)
        self.auto_web_search = auto_web_search
        self.approve_risky_command = approve_risky_command
        self.reasoning_effort = reasoning_effort
        self.reasoning_summary = reasoning_summary
        self.web = WebSearcher()

        root = Path(project_dir).expanduser().resolve()
        if not root.exists() or not root.is_dir():
            raise RuntimeError(f"Project dir does not exist: {root}")
        self.project_root = root

    def run(
        self,
        task: str,
        on_step: Callable[[AgentStep], None] | None = None,
        history: list[tuple[str, str]] | None = None,
        on_model_stream: Callable[[str], None] | None = None,
        on_model_thinking: Callable[[str, float | None], None] | None = None,
    ) -> AgentRunResult:
        system_prompt = self._system_prompt()
        conversation: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]

        if history:
            # Keep short continuity from previous turns in the same session.
            for user_text, assistant_text in history[-12:]:
                if user_text:
                    trimmed_user = self._clip_text(user_text, max_chars=1200)
                    conversation.append({"role": "user", "content": f"Previous user message:\n{trimmed_user}"})
                if assistant_text:
                    trimmed_assistant = self._clip_text(assistant_text, max_chars=1800)
                    conversation.append(
                        {"role": "assistant", "content": f"Previous assistant answer:\n{trimmed_assistant}"}
                    )

        conversation.append(
            {
                "role": "user",
                "content": (
                    f"Task: {task}\n"
                    f"Project root: {self.project_root}\n"
                    f"Initial files:\n{self._list_files(pattern='*', limit=120)}"
                ),
            }
        )
        steps: list[AgentStep] = []

        for step_idx in range(1, self.max_steps + 1):
            try:
                raw = self._model_reply(
                    conversation=conversation,
                    on_model_stream=on_model_stream,
                    on_model_thinking=on_model_thinking,
                )
            except Exception as exc:
                msg = f"Model error: {exc}"
                step = AgentStep(index=step_idx, action="error", detail="{}", observation=msg, meta=None)
                steps.append(step)
                if on_step:
                    on_step(step)
                return AgentRunResult(final_message=msg, steps=steps)

            action = self._parse_action(raw)
            if action is None:
                fallback = self._fallback_action_for_invalid(task=task, prior_steps=steps, raw=raw)
                if fallback is not None:
                    detail = json.dumps(fallback.model_dump(exclude_none=True), ensure_ascii=False)
                    if fallback.action == "final":
                        final_msg = fallback.message or "Done."
                        step = AgentStep(
                            index=step_idx,
                            action="final",
                            detail=detail,
                            observation=final_msg,
                            meta=None,
                        )
                        steps.append(step)
                        if on_step:
                            on_step(step)
                        return AgentRunResult(final_message=final_msg, steps=steps)
                    observation, meta = self._execute_action(fallback)
                    step = AgentStep(
                        index=step_idx,
                        action=fallback.action,
                        detail=detail,
                        observation=observation,
                        meta=meta,
                    )
                    steps.append(step)
                    if on_step:
                        on_step(step)
                    conversation.append({"role": "assistant", "content": detail})
                    conversation.append({"role": "user", "content": f"Observation:\n{observation}\nContinue."})
                    continue

                observation = (
                    "Invalid response format. Return a single JSON object with keys: "
                    "action, path/pattern/content/command/query/message/limit."
                )
                conversation.append({"role": "assistant", "content": raw})
                conversation.append({"role": "user", "content": f"Observation:\n{observation}"})
                steps.append(
                    AgentStep(index=step_idx, action="invalid", detail=raw[:2000], observation=observation, meta=None)
                )
                if on_step:
                    on_step(steps[-1])
                continue

            detail = json.dumps(action.model_dump(exclude_none=True), ensure_ascii=False)
            if action.action == "final":
                final_msg = action.message or action.content or "Done."
                if self._should_reject_final(task=task, final_message=final_msg, prior_steps=steps):
                    recovery = self._fallback_action_after_early_final(task=task, prior_steps=steps)
                    if recovery is not None:
                        recovery_detail = json.dumps(recovery.model_dump(exclude_none=True), ensure_ascii=False)
                        recovery_observation, recovery_meta = self._execute_action(recovery)
                        recovery_step = AgentStep(
                            index=step_idx,
                            action=recovery.action,
                            detail=recovery_detail,
                            observation=recovery_observation,
                            meta=recovery_meta,
                        )
                        steps.append(recovery_step)
                        if on_step:
                            on_step(recovery_step)
                        conversation.append({"role": "assistant", "content": recovery_detail})
                        conversation.append(
                            {"role": "user", "content": f"Observation:\n{recovery_observation}\nContinue."}
                        )
                        continue

                    if self._task_requires_write(task) and not self._has_write_step(steps):
                        observation = (
                            "Final action is too early for this task. "
                            "You must write or modify at least one file first using write_file, then return final."
                        )
                    else:
                        observation = (
                            "Final action is too early for this task. "
                            "You must execute at least one concrete action first "
                            "(list_files/read_file/write_file/run_command/web_search), then return final."
                        )
                    conversation.append({"role": "assistant", "content": detail})
                    conversation.append({"role": "user", "content": f"Observation:\n{observation}\nContinue."})
                    step = AgentStep(
                        index=step_idx,
                        action="invalid",
                        detail=detail,
                        observation=observation,
                        meta=None,
                    )
                    steps.append(step)
                    if on_step:
                        on_step(step)
                    continue
                step = AgentStep(index=step_idx, action="final", detail=detail, observation=final_msg, meta=None)
                steps.append(step)
                if on_step:
                    on_step(step)
                return AgentRunResult(final_message=final_msg, steps=steps)

            observation, meta = self._execute_action(action)
            step = AgentStep(index=step_idx, action=action.action, detail=detail, observation=observation, meta=meta)
            steps.append(step)
            if on_step:
                on_step(step)

            conversation.append({"role": "assistant", "content": detail})
            conversation.append({"role": "user", "content": f"Observation:\n{observation}\nContinue."})

        final = "Max steps reached before final action."
        return AgentRunResult(final_message=final, steps=steps)

    def _model_reply(
        self,
        *,
        conversation: list[dict[str, str]],
        on_model_stream: Callable[[str], None] | None,
        on_model_thinking: Callable[[str, float | None], None] | None,
    ) -> str:
        started = time.perf_counter()
        if on_model_thinking:
            on_model_thinking("start", None)
        if on_model_stream is None:
            out = self.runtime.chat_messages(
                messages=conversation,
                provider_name=self.provider,
                model=self.model,
                temperature=0.1,
                max_tokens=2200,
                reasoning_effort=self.reasoning_effort,
                reasoning_summary=self.reasoning_summary,
            )
            if on_model_thinking:
                on_model_thinking("end", time.perf_counter() - started)
            return out
        parts: list[str] = []
        for chunk in self.runtime.chat_messages_stream(
            messages=conversation,
            provider_name=self.provider,
            model=self.model,
            temperature=0.1,
            max_tokens=2200,
            reasoning_effort=self.reasoning_effort,
            reasoning_summary=self.reasoning_summary,
        ):
            if not chunk:
                continue
            parts.append(chunk)
            on_model_stream(chunk)
        if on_model_thinking:
            on_model_thinking("end", time.perf_counter() - started)
        return "".join(parts)

    def _system_prompt(self) -> str:
        web_rule = (
            "You may use web_search when info may be outdated or uncertain."
            if self.auto_web_search
            else "Do not use web_search."
        )
        return (
            "You are Bincode autonomous coding agent.\n"
            "You can execute exactly one action per turn and must respond with JSON only.\n"
            "Allowed actions:\n"
            '- {"action":"list_files","pattern":"*.py","limit":120}\n'
            '- {"action":"read_file","path":"src/main.py"}\n'
            '- {"action":"write_file","path":"src/main.py","content":"full file text"}\n'
            '- {"action":"run_command","command":"pytest -q"}\n'
            '- {"action":"web_search","query":"latest gemini oauth api"}\n'
            '- {"action":"final","message":"what was done"}\n'
            "Rules:\n"
            "- Prefer reading files before writing.\n"
            "- Use relative paths under project root only.\n"
            "- For write_file, return full target file content.\n"
            f"- {web_rule}\n"
            "- End with final action when task is complete."
        )

    def _parse_action(self, text: str) -> AgentAction | None:
        raw = text.strip()
        if not raw:
            return None

        candidates: list[str] = []

        # 1) Raw response
        candidates.append(raw)

        # 2) Markdown code-fence body
        if raw.startswith("```"):
            lines = [line for line in raw.splitlines() if not line.strip().startswith("```")]
            fence_body = "\n".join(lines).strip()
            if fence_body:
                candidates.append(fence_body)

        # 3) <tools>...</tools> payloads (some models output this format)
        for match in re.findall(r"<tools>\s*(.*?)\s*</tools>", raw, flags=re.IGNORECASE | re.DOTALL):
            payload = match.strip()
            if payload:
                candidates.append(payload)

        # 4) Try to decode any candidate as JSON object/list
        for cand in candidates:
            action = self._parse_action_from_json_text(cand)
            if action is not None:
                return action

        # 5) Parse common tagged outputs from non-JSON models.
        tagged = self._parse_action_from_tagged_text(raw)
        if tagged is not None:
            return tagged

        return None

    def _parse_action_from_tagged_text(self, text: str) -> AgentAction | None:
        body = (text or "").strip()
        if not body:
            return None

        file_write = re.search(r"<file_write\b([^>]*)>(.*?)</file_write>", body, flags=re.IGNORECASE | re.DOTALL)
        if file_write:
            attrs = file_write.group(1) or ""
            content = file_write.group(2) or ""
            file_match = re.search(r'\bfile\s*=\s*"([^"]+)"', attrs, flags=re.IGNORECASE)
            if file_match is None:
                file_match = re.search(r'\bpath\s*=\s*"([^"]+)"', attrs, flags=re.IGNORECASE)
            if file_match:
                path = file_match.group(1).strip()
                append_match = re.search(r'\bappend\s*=\s*"?true"?', attrs, flags=re.IGNORECASE)
                if append_match:
                    try:
                        existing = self._read_file(path)
                    except Exception:
                        existing = ""
                    if existing and not existing.startswith("Error:"):
                        content = existing + content
                return AgentAction(action="write_file", path=path, content=content.strip("\n"))

        run_cmd = re.search(r"<run_command\b([^>]*)>(.*?)</run_command>", body, flags=re.IGNORECASE | re.DOTALL)
        if run_cmd:
            attrs = run_cmd.group(1) or ""
            cmd_match = re.search(r'\bcommand\s*=\s*"([^"]+)"', attrs, flags=re.IGNORECASE)
            cmd = (cmd_match.group(1).strip() if cmd_match else run_cmd.group(2).strip())
            if cmd:
                return AgentAction(action="run_command", command=cmd)

        final_match = re.search(r"<final\b[^>]*>(.*?)</final>", body, flags=re.IGNORECASE | re.DOTALL)
        if final_match:
            message = final_match.group(1).strip()
            if message:
                return AgentAction(action="final", message=message)
        return None

    def _parse_action_from_json_text(self, text: str) -> AgentAction | None:
        # direct parse
        try:
            obj = json.loads(text)
            parsed = self._coerce_action_obj(obj)
            if parsed is not None:
                return parsed
        except json.JSONDecodeError:
            pass

        # Some models return python-like dicts with single quotes.
        try:
            obj = ast.literal_eval(text)
            parsed = self._coerce_action_obj(obj)
            if parsed is not None:
                return parsed
        except Exception:
            pass

        # scan for first valid JSON object/array inside mixed text
        decoder = json.JSONDecoder()
        starts = [idx for idx, ch in enumerate(text) if ch in "{["]
        for idx in starts:
            try:
                obj, _ = decoder.raw_decode(text[idx:])
            except json.JSONDecodeError:
                continue
            parsed = self._coerce_action_obj(obj)
            if parsed is not None:
                return parsed

        # Last fallback: scan mixed text for python-like dict/list.
        for idx in starts:
            try:
                obj = ast.literal_eval(text[idx:])
            except Exception:
                continue
            parsed = self._coerce_action_obj(obj)
            if parsed is not None:
                return parsed
        return None

    @staticmethod
    def _coerce_action_obj(obj: object) -> AgentAction | None:
        # object case
        if isinstance(obj, dict):
            try:
                return AgentAction.model_validate(obj)
            except Exception:
                return None

        # list case: take first valid action object
        if isinstance(obj, list):
            for item in obj:
                if isinstance(item, dict):
                    try:
                        return AgentAction.model_validate(item)
                    except Exception:
                        continue
        return None

    def _execute_action(self, action: AgentAction) -> tuple[str, dict[str, str] | None]:
        if action.action == "list_files":
            return self._list_files(pattern=action.pattern or "*", limit=action.limit or 120), None
        if action.action == "read_file":
            if not action.path:
                return "Error: path is required", None
            return self._read_file(action.path), None
        if action.action == "write_file":
            if not action.path:
                return "Error: path is required", None
            if action.content is None:
                return "Error: content is required", None
            return self._write_file(action.path, action.content)
        if action.action == "run_command":
            if not action.command:
                return "Error: command is required", None
            return self._run_command(action.command)
        if action.action == "web_search":
            if not action.query:
                return "Error: query is required", None
            if not self.auto_web_search:
                return "Web search disabled by configuration.", None
            return self._web_search(action.query, limit=action.limit or 5), None
        return "Error: unsupported action", None

    def _list_files(self, pattern: str, limit: int = 120) -> str:
        skip_dirs = {".git", "__pycache__", ".bincode", ".venv", "node_modules"}
        items: list[str] = []
        for path in self.project_root.rglob(pattern):
            if any(part in skip_dirs for part in path.parts):
                continue
            if path.is_file():
                rel = path.relative_to(self.project_root).as_posix()
                items.append(rel)
                if len(items) >= max(1, limit):
                    break
        if not items:
            return f"No files for pattern: {pattern}"
        return "\n".join(items)

    def _read_file(self, path: str) -> str:
        full = self._safe_path(path)
        if not full.exists():
            return f"Error: file not found: {path}"
        if full.is_dir():
            return f"Error: path is a directory: {path}"
        content = full.read_text(encoding="utf-8", errors="replace")
        if len(content) > 120_000:
            content = content[:120_000] + "\n... [truncated]"
        return content

    def _write_file(self, path: str, content: str) -> tuple[str, dict[str, str] | None]:
        full = self._safe_path(path)
        old_content = ""
        if full.exists() and full.is_file():
            old_content = full.read_text(encoding="utf-8", errors="replace")

        full.parent.mkdir(parents=True, exist_ok=True)
        full.write_text(content, encoding="utf-8")
        rel = full.relative_to(self.project_root).as_posix()
        diff_text = self._make_diff(path=rel, old_text=old_content, new_text=content)
        meta = {"path": rel, "diff": diff_text}
        return f"Wrote file: {rel} ({len(content)} chars)", meta

    def _run_command(self, command: str) -> tuple[str, dict[str, str] | None]:
        prepared_command = self._normalize_python_launcher(command)
        decision = CommandPolicy.classify(prepared_command)
        if decision.level == "blocked":
            return f"Command blocked: {decision.reason}", {"command": prepared_command}
        if decision.level == "confirm":
            if not self.approve_risky_command:
                return f"Risky command requires approval: {decision.reason}", {"command": prepared_command}
            allowed = self.approve_risky_command(prepared_command, decision.reason)
            if not allowed:
                return f"User denied risky command: {prepared_command}", {"command": prepared_command}

        try:
            completed = self._exec_subprocess(prepared_command)
            used_command = prepared_command

            # Windows fallback: if `python` launcher is missing, retry as `py ...`.
            if completed.returncode != 0 and self._should_retry_with_py(prepared_command, completed):
                fallback_command = re.sub(
                    r"^\s*python(?:3)?\b", "py", prepared_command, count=1, flags=re.IGNORECASE
                ).strip()
                fallback = self._exec_subprocess(fallback_command)
                completed = fallback
                used_command = fallback_command
        except Exception as exc:
            return f"Command failed to start: {exc}", {"command": prepared_command}

        stdout = (completed.stdout or "").strip()
        stderr = (completed.stderr or "").strip()
        output = (
            f"exit_code={completed.returncode}\n"
            f"stdout:\n{stdout}\n\n"
            f"stderr:\n{stderr}"
        )
        if len(output) > 6000:
            output = output[:6000] + "\n... [truncated]"
        meta = {"command": used_command, "exit_code": str(completed.returncode)}
        return output, meta

    @staticmethod
    def _normalize_python_launcher(command: str) -> str:
        text = command.strip()
        if re.match(r"^\s*python(?:3)?\b", text, flags=re.IGNORECASE):
            return re.sub(r"^\s*python(?:3)?\b", "py", text, count=1, flags=re.IGNORECASE).strip()
        return command

    def _web_search(self, query: str, limit: int = 5) -> str:
        try:
            results = self.web.search(query=query, limit=limit)
        except WebSearchError as exc:
            return f"Search error: {exc}"
        if not results:
            return "No web results."
        lines = []
        for idx, item in enumerate(results, start=1):
            snippet = f" - {item.snippet}" if item.snippet else ""
            lines.append(f"{idx}. {item.title} ({item.url}){snippet}")
        return "\n".join(lines)

    def _exec_subprocess(self, command: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            command,
            shell=True,
            cwd=str(self.project_root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=120,
        )

    @staticmethod
    def _should_retry_with_py(command: str, completed: subprocess.CompletedProcess[str]) -> bool:
        if not re.match(r"^\s*python(?:3)?\b", command, flags=re.IGNORECASE):
            return False
        error_text = f"{completed.stdout}\n{completed.stderr}".lower()
        indicators = [
            "not recognized",
            "is not recognized",
            "no such file",
            "not found",
            "cannot find",
        ]
        return any(token in error_text for token in indicators)

    @staticmethod
    def _make_diff(path: str, old_text: str, new_text: str) -> str:
        old_lines = old_text.splitlines()
        new_lines = new_text.splitlines()
        diff = list(
            difflib.unified_diff(
                old_lines,
                new_lines,
                fromfile=f"{path} (before)",
                tofile=f"{path} (after)",
                lineterm="",
            )
        )
        if not diff:
            return "No textual changes."
        if len(diff) > 500:
            original = len(diff)
            diff = diff[:500]
            diff.append(f"... [diff truncated: 500/{original} lines]")
        text = "\n".join(diff)
        if len(text) > 8000:
            text = text[:8000] + "\n... [diff truncated by chars]"
        return text

    @staticmethod
    def _clip_text(text: str, max_chars: int) -> str:
        if len(text) <= max_chars:
            return text
        return text[:max_chars] + "\n... [truncated]"

    @staticmethod
    def _task_requires_concrete_actions(task: str) -> bool:
        keywords = (
            "\u0441\u0434\u0435\u043b\u0430\u0439",
            "\u0441\u043e\u0437\u0434\u0430\u0439",
            "\u043d\u0430\u043f\u0438\u0448\u0438",
            "\u0441\u043a\u0440\u0438\u043f\u0442",
            "\u043a\u043e\u0434",
            "\u043f\u0440\u043e\u0435\u043a\u0442",
            "\u0438\u0441\u043f\u0440\u0430\u0432",
            "\u0434\u043e\u0431\u0430\u0432",
            "\u0443\u0434\u0430\u043b\u0438",
            "\u043a\u0430\u043b\u044c\u043a\u0443\u043b\u044f\u0442\u043e\u0440",
            "\u0441\u0430\u0439\u0442",
            "\u0441\u0433\u0435\u043d\u0435\u0440",
            "\u043f\u0440\u043e\u0434\u043e\u043b\u0436\u0430\u0439",
            "\u043f\u0440\u043e\u0434\u043e\u043b\u0436\u0438",
            "\u0434\u0430\u043b\u044c\u0448\u0435",
            "create",
            "build",
            "write",
            "generate",
            "implement",
            "script",
            "code",
            "project",
            "fix",
            "refactor",
            "website",
            "continue",
            "go on",
        )
        return AgentEngine._task_contains_any_keyword(task, keywords)

    @staticmethod
    def _task_requires_write(task: str) -> bool:
        keywords = (
            "\u0441\u0434\u0435\u043b\u0430\u0439",
            "\u0441\u043e\u0437\u0434\u0430\u0439",
            "\u043d\u0430\u043f\u0438\u0448\u0438",
            "\u0441\u043a\u0440\u0438\u043f\u0442",
            "\u043a\u043e\u0434",
            "\u043f\u0440\u043e\u0435\u043a\u0442",
            "\u0438\u0441\u043f\u0440\u0430\u0432",
            "\u0434\u043e\u0431\u0430\u0432",
            "\u0443\u0434\u0430\u043b\u0438",
            "\u043a\u0430\u043b\u044c\u043a\u0443\u043b\u044f\u0442\u043e\u0440",
            "\u0441\u0430\u0439\u0442",
            "\u0441\u0433\u0435\u043d\u0435\u0440",
            "\u043f\u0440\u043e\u0434\u043e\u043b\u0436\u0430\u0439",
            "\u043f\u0440\u043e\u0434\u043e\u043b\u0436\u0438",
            "\u0434\u0430\u043b\u044c\u0448\u0435",
            "create",
            "build",
            "write",
            "generate",
            "implement",
            "script",
            "code",
            "project",
            "fix",
            "refactor",
            "calculator",
            "website",
            "app",
            "continue",
            "go on",
        )
        return AgentEngine._task_contains_any_keyword(task, keywords)

    @staticmethod
    def _task_contains_any_keyword(task: str, keywords: tuple[str, ...]) -> bool:
        variants = AgentEngine._task_text_variants(task)
        return any(any(token in text for token in keywords) for text in variants)

    @staticmethod
    def _task_text_variants(task: str) -> set[str]:
        raw = task or ""
        variants = {raw.lower()}
        for source_encoding in ("cp1251", "cp866", "latin1"):
            try:
                repaired = raw.encode(source_encoding, errors="ignore").decode("utf-8", errors="ignore").lower()
            except Exception:
                continue
            if repaired:
                variants.add(repaired)
        return variants

    @staticmethod
    def _has_concrete_step(prior_steps: list[AgentStep]) -> bool:
        concrete = {"list_files", "read_file", "write_file", "run_command", "web_search"}
        return any(step.action in concrete for step in prior_steps)

    @staticmethod
    def _has_write_step(prior_steps: list[AgentStep]) -> bool:
        return any(step.action == "write_file" for step in prior_steps)

    def _should_reject_final(self, task: str, final_message: str, prior_steps: list[AgentStep]) -> bool:
        if self._task_requires_write(task) and not self._has_write_step(prior_steps):
            return True
        if self._task_requires_concrete_actions(task) and not self._has_concrete_step(prior_steps):
            return True
        msg = (final_message or "").strip().lower()
        if not prior_steps and msg in {
            "done",
            "done.",
            "ok",
            "ok.",
            "\u0433\u043e\u0442\u043e\u0432\u043e",
            "\u0433\u043e\u0442\u043e\u0432\u043e.",
            "\u0441\u0434\u0435\u043b\u0430\u043d\u043e",
            "\u0432\u044b\u043f\u043e\u043b\u043d\u0435\u043d\u043e",
        }:
            return True
        return False

    def _fallback_action_for_invalid(self, task: str, prior_steps: list[AgentStep], raw: str) -> AgentAction | None:
        # Recovery path for providers/models that sometimes ignore JSON instructions.
        if not self._task_requires_concrete_actions(task):
            message = self._extract_plain_message(raw)
            if message:
                return AgentAction(action="final", message=message)
            return None

        if not self._has_concrete_step(prior_steps):
            return AgentAction(action="list_files", pattern="*", limit=120)

        if self._task_requires_write(task) and not self._has_write_step(prior_steps) and self._observed_empty_project(prior_steps):
            path = self._bootstrap_file_path(task)
            content = self._bootstrap_file_content(task)
            return AgentAction(action="write_file", path=path, content=content)
        return None

    def _fallback_action_after_early_final(self, task: str, prior_steps: list[AgentStep]) -> AgentAction | None:
        if self._task_requires_concrete_actions(task) and not self._has_concrete_step(prior_steps):
            return AgentAction(action="list_files", pattern="*", limit=120)
        if self._task_requires_write(task) and not self._has_write_step(prior_steps):
            candidate = self._pick_read_candidate_from_steps(prior_steps)
            if candidate:
                return AgentAction(action="read_file", path=candidate)
            if self._observed_empty_project(prior_steps):
                path = self._bootstrap_file_path(task)
                content = self._bootstrap_file_content(task)
                return AgentAction(action="write_file", path=path, content=content)
            return AgentAction(action="list_files", pattern="*.py", limit=80)
        return None

    @staticmethod
    def _extract_plain_message(raw: str, max_chars: int = 4000) -> str:
        text = (raw or "").strip()
        if not text:
            return ""
        lines = [line for line in text.splitlines() if not line.strip().startswith("```")]
        cleaned = "\n".join(lines).strip()
        if len(cleaned) > max_chars:
            cleaned = cleaned[:max_chars].rstrip() + "\n... [truncated]"
        return cleaned

    @staticmethod
    def _pick_read_candidate_from_steps(prior_steps: list[AgentStep]) -> str | None:
        for step in reversed(prior_steps):
            if step.action != "list_files":
                continue
            for line in step.observation.splitlines():
                item = line.strip().replace("\\", "/")
                if not item or item.startswith("No files"):
                    continue
                if item.endswith((".py", ".js", ".ts", ".md", ".txt")):
                    return item
                if "/" in item:
                    return item
        return None

    @staticmethod
    def _observed_empty_project(prior_steps: list[AgentStep]) -> bool:
        for step in reversed(prior_steps):
            if step.action == "list_files" and "No files for pattern" in step.observation:
                return True
        return False

    def _bootstrap_file_path(self, task: str) -> str:
        variants = self._task_text_variants(task)
        calculator_tokens = ("\u043a\u0430\u043b\u044c\u043a\u0443\u043b\u044f\u0442\u043e\u0440", "calculator")
        if any(any(token in text for token in calculator_tokens) for text in variants):
            return "calculator.py"
        return "main.py"

    def _bootstrap_file_content(self, task: str) -> str:
        variants = self._task_text_variants(task)
        calculator_tokens = ("\u043a\u0430\u043b\u044c\u043a\u0443\u043b\u044f\u0442\u043e\u0440", "calculator")
        if any(any(token in text for token in calculator_tokens) for text in variants):
            return (
                "def calculate(a: float, b: float, op: str) -> float:\n"
                "    if op == '+':\n"
                "        return a + b\n"
                "    if op == '-':\n"
                "        return a - b\n"
                "    if op == '*':\n"
                "        return a * b\n"
                "    if op == '/':\n"
                "        if b == 0:\n"
                "            raise ZeroDivisionError('division by zero')\n"
                "        return a / b\n"
                "    raise ValueError(f'unsupported operator: {op}')\n"
                "\n"
                "\n"
                "if __name__ == '__main__':\n"
                "    left = float(input('First number: '))\n"
                "    operator = input('Operator (+ - * /): ').strip()\n"
                "    right = float(input('Second number: '))\n"
                "    print('Result:', calculate(left, right, operator))\n"
            )
        return (
            "def main() -> None:\n"
            "    print('Hello from BinCode project bootstrap')\n"
            "\n"
            "\n"
            "if __name__ == '__main__':\n"
            "    main()\n"
        )

    def _safe_path(self, rel_path: str) -> Path:
        target = (self.project_root / rel_path).resolve()
        try:
            target.relative_to(self.project_root)
        except ValueError as exc:
            raise RuntimeError(f"Path escapes project root: {rel_path}") from exc
        return target
