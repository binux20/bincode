from __future__ import annotations

import os
import random
import shlex
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

import typer
from prompt_toolkit import PromptSession
from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
from prompt_toolkit.completion import WordCompleter
from prompt_toolkit.history import InMemoryHistory
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.shortcuts import input_dialog, radiolist_dialog, yes_no_dialog
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from bincode.agent.engine import AgentEngine, AgentStep
from bincode.agent.session import AgentSession, SessionStep, SessionStore, SessionTurn
from bincode.auth.oauth import OAuthManager
from bincode.config import OAuthConfig, ProviderConfig, config_dir, load_config, save_config
from bincode.providers.base import ProviderError
from bincode.providers.registry import resolve_providers
from bincode.runtime import BincodeRuntime
from bincode.secrets import SecretStore


UNICODE_BANNER = r"""
в•”в•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•—
в•‘                                                           в•‘
в•‘   в–€в–€в–€в–€в–€в–€в•— в–€в–€в•—в–€в–€в–€в•—   в–€в–€в•— в–€в–€в–€в–€в–€в–€в•— в–€в–€в–€в–€в–€в–€в•— в–€в–€в–€в–€в–€в–€в•— в–€в–€в–€в–€в–€в–€в–€в•—  в•‘
в•‘   в–€в–€в•”в•ђв•ђв–€в–€в•—в–€в–€в•‘в–€в–€в–€в–€в•—  в–€в–€в•‘в–€в–€в•”в•ђв•ђв•ђв•ђв•ќв–€в–€в•”в•ђв•ђв•ђв–€в–€в•—в–€в–€в•”в•ђв•ђв–€в–€в•—в–€в–€в•”в•ђв•ђв•ђв•ђв•ќ  в•‘
в•‘   в–€в–€в–€в–€в–€в–€в•”в•ќв–€в–€в•‘в–€в–€в•”в–€в–€в•— в–€в–€в•‘в–€в–€в•‘     в–€в–€в•‘   в–€в–€в•‘в–€в–€в•‘  в–€в–€в•‘в–€в–€в–€в–€в–€в•—    в•‘
в•‘   в–€в–€в•”в•ђв•ђв–€в–€в•—в–€в–€в•‘в–€в–€в•‘в•љв–€в–€в•—в–€в–€в•‘в–€в–€в•‘     в–€в–€в•‘   в–€в–€в•‘в–€в–€в•‘  в–€в–€в•‘в–€в–€в•”в•ђв•ђв•ќ    в•‘
в•‘   в–€в–€в–€в–€в–€в–€в•”в•ќв–€в–€в•‘в–€в–€в•‘ в•љв–€в–€в–€в–€в•‘в•љв–€в–€в–€в–€в–€в–€в•—в•љв–€в–€в–€в–€в–€в–€в•”в•ќв–€в–€в–€в–€в–€в–€в•”в•ќв–€в–€в–€в–€в–€в–€в–€в•—  в•‘
в•‘   в•љв•ђв•ђв•ђв•ђв•ђв•ќ в•љв•ђв•ќв•љв•ђв•ќ  в•љв•ђв•ђв•ђв•ќ в•љв•ђв•ђв•ђв•ђв•ђв•ќ в•љв•ђв•ђв•ђв•ђв•ђв•ќ в•љв•ђв•ђв•ђв•ђв•ђв•ќ в•љв•ђв•ђв•ђв•ђв•ђв•ђв•ќ  в•‘
в•‘                          v2.0.0                            в•‘
в•‘           Multi-API AI CLI with OAuth Support             в•‘
в•‘                                                           в•‘
в•љв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ђв•ќ
""".strip("\n")

ASCII_BANNER = r"""
+-----------------------------------------------------------+
|                                                           |
|   BINCODE v2.0.0                                          |
|   Multi-API AI CLI with OAuth Support                     |
|                                                           |
+-----------------------------------------------------------+
""".strip("\n")

ACTIVITY_PHRASES = [
    "Compiling confidence and a couple of bugs along the way.",
    "Brewing coffee and reading the stack trace.",
    "Looking for the semicolon that broke everything.",
    "Checking if the linter is still upset.",
    "Negotiating peace with the dependencies.",
    "Writing code like the deadline is tomorrow.",
    "Catching a bug with a net and putting it in tests.",
    "Paving the road from idea to working code.",
    "Aligning imports with reality.",
    "Tightening the logic so it doesn't creak.",
    "Downloading cat photos (mission critical!).",
    "Making sure return didn't escape the function.",
    "Convincing the API to respond on the first try.",
    "Polishing code to a state of 'almost perfect'.",
    "Loading patience... 100% done.",
    "Trying to reconcile the bug with common sense.",
    "Organizing the task into files and folders.",
    "Fixing code so it won't wake production at night.",
    "Pretending it was a feature, not a bug.",
    "Cross-referencing logs — they're usually honest.",
    "Untangling spaghetti code with a fork and knife.",
    "Writing tests so we can sleep peacefully.",
    "Variables named, conscience clear.",
    "Hunting for that one if-statement ruining everything.",
    "Preparing a refactoring without extra drama.",
    "Explaining to the code what we expect from it.",
    "Stress-testing edge cases for durability.",
    "Leveling up the script to battle-ready status.",
    "Spinning the dev loop until it feels right.",
    "Making sure it works outside the author's machine.",
    "Assembling a working solution — no magic, no pain.",
]

class AgentInteractiveUI:
    def __init__(self, runtime: BincodeRuntime, console: Console | None = None) -> None:
        self.runtime = runtime
        self.console = console or Console(soft_wrap=True)
        self.history = InMemoryHistory()
        self.store = SessionStore()

        cfg = runtime.config
        self.provider = cfg.default_provider
        self.model: str | None = None
        self.project_dir = Path(cfg.agent.project_dir or Path.cwd()).expanduser().resolve()
        self.max_steps = cfg.agent.max_steps
        self.auto_web_search = cfg.agent.auto_web_search
        self.show_intermediate_steps = cfg.agent.show_intermediate_steps
        self.show_diff_preview = cfg.agent.show_diff_preview
        self.chat_stream = cfg.agent.chat_stream
        self.code_stream = False
        self.reasoning_effort = cfg.agent.reasoning_effort
        self.reasoning_summary = cfg.agent.reasoning_summary
        self._chat_messages: list[dict[str, str]] = []

        self.session = AgentSession(
            session_id=self.store.make_session_id(),
            provider=self.provider,
            model=self.model,
            project_dir=str(self.project_dir),
            max_steps=self.max_steps,
            auto_web_search=self.auto_web_search,
            show_intermediate_steps=self.show_intermediate_steps,
            show_diff_preview=self.show_diff_preview,
            chat_stream=self.chat_stream,
            code_stream=False,
            reasoning_effort=self.reasoning_effort,
            reasoning_summary=self.reasoning_summary,
            turns=[],
        )
        self._prompt_session: PromptSession[str] | None = None
        self._status = None
        self._status_stop_event: threading.Event | None = None
        self._status_paused = False

    def open_new_window(self) -> None:
        if sys.platform == "win32":
            creationflags = 0
            if hasattr(subprocess, "DETACHED_PROCESS"):
                creationflags |= subprocess.DETACHED_PROCESS  # type: ignore[attr-defined]
            if hasattr(subprocess, "CREATE_NEW_PROCESS_GROUP"):
                creationflags |= subprocess.CREATE_NEW_PROCESS_GROUP  # type: ignore[attr-defined]
            subprocess.Popen(
                ["cmd", "/c", "start", "", "cmd", "/k", "python -m bincode agent ui"],
                shell=False,
                creationflags=creationflags,
            )
        elif sys.platform == "darwin":
            subprocess.Popen(
                ["open", "-a", "Terminal", "python3", "-m", "bincode", "agent", "ui"],
            )
        else:
            # Linux: try common terminal emulators
            for term in ("x-terminal-emulator", "gnome-terminal", "xterm"):
                try:
                    subprocess.Popen([term, "-e", "python3 -m bincode agent ui"])
                    break
                except FileNotFoundError:
                    continue
            else:
                self.console.print("[yellow]Could not detect terminal emulator. Run manually:[/yellow]")
                self.console.print("  python3 -m bincode agent ui")
                return
        self.console.print("Opened new terminal window with BinCode UI.")

    def run(self) -> None:
        if self._prompt_session is None:
            self._prompt_session = self._build_prompt_session()

        self._render_banner()
        self._print_help()

        while True:
            try:
                raw = self._prompt_session.prompt("BinCode > ")
            except (EOFError, KeyboardInterrupt):
                self.console.print("\nExiting BinCode UI.")
                break

            text = raw.strip()
            if text == "__OPEN_MENU__":
                if not self._open_quick_menu():
                    break
                continue
            if not text:
                continue
            if text.startswith("/"):
                if not self._handle_command(text):
                    break
                continue
            try:
                self._run_task(text)
            except Exception as exc:
                # Keep UI alive even if a task raises unexpectedly.
                self.console.print(f"[bold red]BinCode:[/bold red] Unexpected error: {exc}")

    def _initial_wizard(self) -> None:
        choice = self._select_from_values(
            title="BinCode Session",
            text="Choose how to start:",
            values=[
                ("continue", "Continue with current settings"),
                ("provider", "Pick provider and model"),
                ("load", "Load previous session"),
                ("new", "Start a new session"),
            ],
            default="continue",
        )
        if choice == "provider":
            self._choose_provider()
            self._choose_model()
        elif choice == "load":
            self._load_session_interactive()
        elif choice == "new":
            self._new_session()

    def _build_prompt_session(self) -> PromptSession[str]:
        kb = KeyBindings()

        @kb.add("f2")
        def _(event) -> None:
            event.app.exit(result="__OPEN_MENU__")

        completer = WordCompleter(
            [
                "/help",
                "/menu",
                "/redraw",
                "/settings",
                "/auth",
                "/auth set-key",
                "/auth set-keys",
                "/auth clear-key",
                "/auth oauth-login",
                "/auth codex-login",
                "/auth status",
                "/provider",
                "/model",
                "/project",
                "/max",
                "/web on",
                "/web off",
                "/stream on",
                "/stream off",
                "/reasoning",
                "/reasoning medium",
                "/summary",
                "/summary brief",
                "/say",
                "/view",
                "/view steps on",
                "/view steps off",
                "/view diff on",
                "/view diff off",
                "/history",
                "/sessions",
                "/load",
                "/save",
                "/new",
                "/exit",
            ],
            ignore_case=True,
            sentence=True,
        )

        return PromptSession(
            history=self.history,
            completer=completer,
            complete_while_typing=True,
            auto_suggest=AutoSuggestFromHistory(),
            key_bindings=kb,
        )

    def _open_quick_menu(self) -> bool:
        choice = self._select_from_values(
            title="BinCode Menu",
            text="Choose action:",
            values=[
                ("run", "Run task"),
                ("provider", "Pick provider"),
                ("model", "Pick model"),
                ("auth", "Auth setup/login"),
                ("project", "Set project folder"),
                ("stream", "Toggle chat stream"),
                ("say", "Quick chat message"),
                ("settings", "Show settings"),
                ("sessions", "Load session"),
                ("history", "Show history"),
                ("redraw", "Redraw screen"),
                ("exit", "Exit UI"),
            ],
            default="run",
        )

        if choice == "run":
            task = self._ask_input(title="Run Task", text="Enter task:")
            if task:
                self._run_task(task)
            return True
        if choice == "provider":
            self._choose_provider()
            return True
        if choice == "model":
            self._choose_model()
            return True
        if choice == "auth":
            self._open_auth_menu()
            return True
        if choice == "project":
            self._set_project(None)
            return True
        if choice == "stream":
            self._set_stream(None)
            return True
        if choice == "say":
            self._send_chat_message(None)
            return True
        if choice == "settings":
            self._show_settings()
            return True
        if choice == "sessions":
            self._load_session_interactive()
            return True
        if choice == "history":
            self._show_history()
            return True
        if choice == "redraw":
            self.console.clear()
            self._render_banner()
            self._show_settings()
            return True
        if choice == "exit":
            self.console.print("Bye.")
            return False
        return True

    def _print_help(self) -> None:
        self.console.print(
            Panel(
                "Type a task directly to run the agent.\n"
                "Slash commands:\n"
                "/help, /menu, /redraw, /settings, /auth, /provider, /model, /project, /max, /web, /stream, /reasoning, /summary, /say, /view, /history\n"
                "/sessions, /load, /save, /new, /exit\n"
                "Hotkeys: [F2] quick menu, [Up/Down] prompt history",
                title="Help",
                border_style="green",
            )
        )

    def _handle_command(self, raw: str) -> bool:
        parts = shlex.split(raw)
        cmd = parts[0].rstrip("/").lower()
        args = parts[1:]

        if cmd == "/help":
            self._print_help()
            return True
        if cmd == "/menu":
            return self._open_quick_menu()
        if cmd == "/redraw":
            self.console.clear()
            self._render_banner()
            self._show_settings()
            return True
        if cmd == "/exit":
            self.console.print("Bye.")
            return False
        if cmd == "/settings":
            self._show_settings()
            return True
        if cmd == "/auth":
            self._handle_auth_command(args)
            return True
        if cmd == "/provider":
            self._choose_provider()
            return True
        if cmd == "/model":
            needle = args[0] if args else None
            self._choose_model(filter_text=needle)
            return True
        if cmd == "/project":
            value = args[0] if args else None
            self._set_project(value)
            return True
        if cmd == "/max":
            self._set_max_steps(args[0] if args else None)
            return True
        if cmd == "/web":
            self._set_web(args[0] if args else None)
            return True
        if cmd == "/stream":
            self._set_stream(args[0] if args else None)
            return True
        if cmd == "/reasoning":
            self._set_reasoning(args[0] if args else None)
            return True
        if cmd == "/summary":
            self._set_reasoning_summary(args[0] if args else None)
            return True
        if cmd == "/say":
            self._send_chat_message(" ".join(args) if args else None)
            return True
        if cmd == "/view":
            self._set_view(args)
            return True
        if cmd == "/history":
            self._show_history()
            return True
        if cmd == "/sessions":
            self._show_sessions()
            return True
        if cmd == "/load":
            session_id = args[0] if args else None
            if session_id:
                self._load_session(session_id)
            else:
                self._load_session_interactive()
            return True
        if cmd == "/save":
            session_id = args[0] if args else None
            self._save_session(session_id=session_id)
            return True
        if cmd == "/new":
            self._new_session()
            return True

        self.console.print(f"Unknown command: {cmd}. Use /help.")
        return True

    def _run_task(self, task: str) -> None:
        self.console.print(f"[bold cyan]You:[/bold cyan] {task}")
        stop_event = threading.Event()
        status = self.console.status(f"[cyan]{self._next_activity_phrase()}[/cyan]", spinner="dots")
        self._status = status
        self._status_stop_event = stop_event
        self._status_paused = False
        status.start()

        def pulse() -> None:
            while not stop_event.wait(2.0):
                if self._status_paused:
                    continue
                try:
                    status.update(f"[cyan]{self._next_activity_phrase()}[/cyan]")
                except Exception:
                    return

        pulse_thread = threading.Thread(target=pulse, daemon=True)
        pulse_thread.start()
        stream_has_output = False

        def on_step(step: AgentStep) -> None:
            nonlocal stream_has_output
            try:
                status.stop()
            except Exception:
                pass
            if stream_has_output:
                try:
                    sys.stdout.write("\n")
                    sys.stdout.flush()
                except Exception:
                    pass
                stream_has_output = False
            self._on_step(step)
            if not stop_event.is_set():
                try:
                    status.start()
                except Exception:
                    pass

        def on_model_thinking(state: str, elapsed: float | None) -> None:
            if self.chat_stream:
                return
            if state == "start":
                self.console.print("[dim]BinCode: model thinking...[/dim]")
                return
            if state == "end" and elapsed is not None:
                self.console.print(f"[dim]BinCode: thought for {elapsed:.1f}s[/dim]")

        effective_max_steps = self.max_steps

        try:
            engine = AgentEngine(
                runtime=self.runtime,
                provider=self.provider,
                model=self.model,
                project_dir=str(self.project_dir),
                max_steps=effective_max_steps,
                auto_web_search=self.auto_web_search,
                approve_risky_command=self._approve_risky_command,
                reasoning_effort=self.reasoning_effort,
                reasoning_summary=self.reasoning_summary,
            )
            result = engine.run(
                task=task,
                on_step=on_step,
                history=self._history_pairs(),
                on_model_stream=None,
                on_model_thinking=on_model_thinking,
            )
        except (ProviderError, RuntimeError) as exc:
            stop_event.set()
            try:
                status.stop()
            except Exception:
                pass
            self.console.print(f"[bold red]BinCode:[/bold red] {self._format_run_error(exc)}")
            return
        except Exception as exc:
            stop_event.set()
            try:
                status.stop()
            except Exception:
                pass
            self.console.print(f"[bold red]BinCode:[/bold red] {self._format_run_error(exc)}")
            return
        finally:
            stop_event.set()
            pulse_thread.join(timeout=0.1)
            try:
                status.stop()
            except Exception:
                pass
            if stream_has_output:
                try:
                    sys.stdout.write("\n")
                    sys.stdout.flush()
                except Exception:
                    pass
            self._status = None
            self._status_stop_event = None
            self._status_paused = False

        self.console.print(f"[bold green]BinCode:[/bold green] {result.final_message}")
        if result.final_message.strip().lower().startswith("max steps reached"):
            self.console.print(
                "[yellow]BinCode:[/yellow] Current limit reached. "
                "Use `/max 20` (or higher) and send `продолжай`."
            )

        session_steps = [
            SessionStep(
                index=s.index,
                action=s.action,
                detail=s.detail,
                observation=s.observation,
                meta=s.meta,
            )
            for s in result.steps
        ]
        self.session.turns.append(SessionTurn(task=task, result=result.final_message, steps=session_steps))
        self._save_session()

    @staticmethod
    def _next_activity_phrase() -> str:
        return random.choice(ACTIVITY_PHRASES)

    def _history_pairs(self, limit: int = 24) -> list[tuple[str, str]]:
        items = [(turn.task, turn.result) for turn in self.session.turns if turn.task or turn.result]
        return items[-max(1, limit):]

    @staticmethod
    def _format_run_error(exc: Exception) -> str:
        text = str(exc).strip() or exc.__class__.__name__
        low = text.lower()
        if "[429]" in text or "rate limit" in low:
            return f"{text}\nHint: provider rate limit reached. Wait 20-60s and retry, or switch model/provider."
        if "[401]" in text or "authentication" in low:
            return f"{text}\nHint: check API key/OAuth token for the selected provider."
        if "[403]" in text:
            return f"{text}\nHint: access denied for this key/model. Try another model or refresh auth."
        if "network error" in low or "winerror 10061" in low:
            return f"{text}\nHint: provider endpoint refused the connection. Check internet/VPN/firewall and base_url."
        return text

    def _on_step(self, step: AgentStep) -> None:
        if step.action == "invalid":
            if self.show_intermediate_steps:
                obs = (step.observation or "").lower()
                if "too early" in obs and "final action" in obs:
                    self.console.print("[yellow]BinCode:[/yellow] Model tried to finish early, continuing with recovery...")
                else:
                    self.console.print("[yellow]BinCode:[/yellow] Model returned non-action format, retrying...")
            return

        if step.action == "write_file":
            path = step.meta.get("path") if step.meta else "file"
            self.console.print(f"[yellow]BinCode:[/yellow] Updated [bold]{path}[/bold]")
            if self.show_diff_preview and step.meta and "diff" in step.meta:
                self._render_diff_preview(step.meta["diff"], path=path)
            return

        if step.action == "run_command":
            if not self.show_intermediate_steps:
                return
            cmd = step.meta.get("command") if step.meta else None
            code = step.meta.get("exit_code") if step.meta else None
            label = f"Command done (exit {code})" if code is not None else "Command done"
            if cmd:
                self.console.print(f"[yellow]BinCode:[/yellow] {label}: `{cmd}`")
            else:
                self.console.print(f"[yellow]BinCode:[/yellow] {label}")
            brief = self._shorten_text(step.observation, max_lines=10, max_chars=700)
            if brief:
                self.console.print(Panel(brief, title="Command Output", border_style="blue"))
            return

        if step.action == "web_search":
            if not self.show_intermediate_steps:
                return
            self.console.print("[yellow]BinCode:[/yellow] Web search completed.")
            brief = self._shorten_text(step.observation, max_lines=8, max_chars=800)
            if brief:
                self.console.print(Panel(brief, title="Search", border_style="blue"))
            return

        if step.action == "final":
            return

        # Keep background actions minimal.
        if step.action in {"read_file", "list_files"}:
            return

        if self.show_intermediate_steps:
            self.console.print(f"[yellow]BinCode:[/yellow] Step {step.index}: {step.action}")

    def _show_settings(self) -> None:
        table = Table(title="BinCode Settings")
        table.add_column("Key", style="cyan")
        table.add_column("Value")
        table.add_row("provider", self.provider)
        table.add_row("model", self.model or "(provider default)")
        table.add_row("project_dir", str(self.project_dir))
        table.add_row("max_steps", str(self.max_steps))
        table.add_row("auto_web_search", str(self.auto_web_search))
        table.add_row("chat_stream", str(self.chat_stream))
        table.add_row("code_stream", "disabled")
        table.add_row("reasoning_effort", self.reasoning_effort or "(default)")
        table.add_row("reasoning_summary", self.reasoning_summary or "(default)")
        table.add_row("show_intermediate_steps", str(self.show_intermediate_steps))
        table.add_row("show_diff_preview", str(self.show_diff_preview))
        table.add_row("session_id", self.session.session_id)
        self.console.print(table)

    def _choose_provider(self) -> None:
        providers = self.runtime.list_providers()
        values = [(name, f"{name} ({item.kind})") for name, item in sorted(providers.items())]
        if not values:
            self.console.print("No providers configured.")
            return
        picked = self._select_from_values(
            title="Provider",
            text="Choose provider:",
            values=values,
            default=self.provider if self.provider in dict(values) else values[0][0],
        )
        if picked:
            self.provider = picked
            self.model = None
            self._chat_messages = []
            self._persist_ui_settings()
            self.console.print(f"Provider set to: {picked}")

    def _choose_model(self, filter_text: str | None = None) -> None:
        try:
            selected, models, default_model = self.runtime.list_models(provider_name=self.provider)
        except Exception as exc:
            self.console.print(f"Could not load models: {exc}")
            return

        if filter_text:
            needle = filter_text.lower()
            models = [m for m in models if needle in m.model_id.lower() or needle in (m.display_name or "").lower()]

        if len(models) > 150:
            query = self._ask_input(title="Model Filter", text="Too many models. Enter filter:")
            if query:
                needle = query.lower()
                models = [m for m in models if needle in m.model_id.lower() or needle in (m.display_name or "").lower()]

        if not models:
            self.console.print("No models available for selection.")
            return

        values = []
        for m in models[:250]:
            label = f"{m.model_id}"
            if m.display_name and m.display_name != m.model_id:
                label += f" ({m.display_name})"
            values.append((m.model_id, label))

        default = self.model or default_model
        picked = self._select_from_values(
            title=f"Model ({selected})",
            text="Choose model:",
            values=values,
            default=default if default in dict(values) else values[0][0],
        )
        if picked:
            self.model = picked
            self._chat_messages = []
            self.runtime.set_default_model(self.provider, picked)
            self._persist_ui_settings()
            self.console.print(f"Model set to: {picked}")

    def _set_project(self, value: str | None) -> None:
        target = value
        if not target:
            target = self._ask_input(title="Project Folder", text="Enter project folder path:")
        if not target:
            return
        path = Path(target).expanduser().resolve()
        if not path.exists() or not path.is_dir():
            self.console.print(f"Invalid project folder: {path}")
            return
        self.project_dir = path
        self._persist_ui_settings()
        self.console.print(f"Project folder set: {path}")

    def _set_max_steps(self, value: str | None) -> None:
        text = value or self._ask_input(title="Max Steps", text="Enter max agent steps:")
        if not text:
            return
        try:
            val = int(text)
        except ValueError:
            self.console.print("Invalid number.")
            return
        self.max_steps = max(1, val)
        self._persist_ui_settings()
        self.console.print(f"max_steps={self.max_steps}")

    def _set_web(self, value: str | None) -> None:
        if value is None:
            enabled = self._ask_yes_no(title="Web Search", text="Enable web search for agent?")
            self.auto_web_search = bool(enabled)
        else:
            low = value.lower()
            if low in {"on", "true", "1", "yes"}:
                self.auto_web_search = True
            elif low in {"off", "false", "0", "no"}:
                self.auto_web_search = False
            else:
                self.console.print("Use /web on|off")
                return
        self._persist_ui_settings()
        self.console.print(f"auto_web_search={self.auto_web_search}")

    def _set_stream(self, value: str | None) -> None:
        if value is None:
            enabled = self._ask_yes_no(title="Chat Streaming", text="Enable chat streaming in UI?")
            self.chat_stream = bool(enabled)
        else:
            low = value.lower()
            if low in {"on", "true", "1", "yes"}:
                self.chat_stream = True
            elif low in {"off", "false", "0", "no"}:
                self.chat_stream = False
            else:
                self.console.print("Use /stream on|off")
                return
        self._persist_ui_settings()
        self.console.print(f"chat_stream={self.chat_stream}")

    def _set_reasoning(self, value: str | None) -> None:
        allowed = {"none", "low", "medium", "high"}
        if value is None:
            self.console.print(f"reasoning_effort={self.reasoning_effort or 'default'} (use /reasoning none|low|medium|high)")
            return
        low = value.lower()
        if low not in allowed:
            self.console.print("Use /reasoning none|low|medium|high")
            return
        self.reasoning_effort = low
        self._chat_messages = []
        self._persist_ui_settings()
        self.console.print(f"reasoning_effort={self.reasoning_effort}")

    def _set_reasoning_summary(self, value: str | None) -> None:
        allowed = {"auto", "none", "brief", "detailed"}
        if value is None:
            self.console.print(
                f"reasoning_summary={self.reasoning_summary or 'default'} "
                "(use /summary auto|none|brief|detailed)"
            )
            return
        low = value.lower()
        if low not in allowed:
            self.console.print("Use /summary auto|none|brief|detailed")
            return
        self.reasoning_summary = low
        self._chat_messages = []
        self._persist_ui_settings()
        self.console.print(f"reasoning_summary={self.reasoning_summary}")

    def _chat_system_prompt(self) -> str:
        return "You are Bincode, a pragmatic coding assistant."

    def _send_chat_message(self, text: str | None) -> None:
        message = (text or "").strip()
        if not message:
            message = (self._ask_input(title="Chat", text="Enter message:") or "").strip()
        if not message:
            return
        self.console.print(f"[bold cyan]You:[/bold cyan] {message}")

        if not self._chat_messages:
            self._chat_messages = [{"role": "system", "content": self._chat_system_prompt()}]
        self._chat_messages.append({"role": "user", "content": message})

        try:
            if self.chat_stream:
                chunks = self.runtime.chat_messages_stream(
                    messages=self._chat_messages,
                    provider_name=self.provider,
                    model=self.model,
                    temperature=0.2,
                    max_tokens=None,
                    reasoning_effort=self.reasoning_effort,
                    reasoning_summary=self.reasoning_summary,
                )
                parts: list[str] = []
                for chunk in chunks:
                    if not chunk:
                        continue
                    parts.append(chunk)
                    sys.stdout.write(chunk)
                    sys.stdout.flush()
                sys.stdout.write("\n")
                sys.stdout.flush()
                answer = "".join(parts).strip()
            else:
                started = time.perf_counter()
                self.console.print("[dim]BinCode: model thinking...[/dim]")
                answer = self.runtime.chat_messages(
                    messages=self._chat_messages,
                    provider_name=self.provider,
                    model=self.model,
                    temperature=0.2,
                    max_tokens=None,
                    reasoning_effort=self.reasoning_effort,
                    reasoning_summary=self.reasoning_summary,
                ).strip()
                elapsed = time.perf_counter() - started
                self.console.print(f"[dim]BinCode: thought for {elapsed:.1f}s[/dim]")
                self.console.print(f"[bold green]BinCode:[/bold green] {answer}")
        except Exception as exc:
            self._chat_messages.pop()
            self.console.print(f"[bold red]BinCode:[/bold red] {self._format_run_error(exc)}")
            return

        self._chat_messages.append({"role": "assistant", "content": answer})
        if len(self._chat_messages) > 26:
            # Keep system + last 25 entries.
            self._chat_messages = [self._chat_messages[0]] + self._chat_messages[-25:]

    def _set_view(self, args: list[str]) -> None:
        if not args:
            self.console.print(
                "Use /view steps on|off or /view diff on|off "
                f"(current: steps={self.show_intermediate_steps}, diff={self.show_diff_preview})"
            )
            return
        if len(args) != 2:
            self.console.print("Use /view steps on|off or /view diff on|off")
            return
        target = args[0].lower()
        state = args[1].lower()
        if state not in {"on", "off"}:
            self.console.print("Use /view steps on|off or /view diff on|off")
            return
        enabled = state == "on"
        if target == "steps":
            self.show_intermediate_steps = enabled
            self._persist_ui_settings()
            self.console.print(f"show_intermediate_steps={self.show_intermediate_steps}")
            return
        if target == "diff":
            self.show_diff_preview = enabled
            self._persist_ui_settings()
            self.console.print(f"show_diff_preview={self.show_diff_preview}")
            return
        self.console.print("Use /view steps on|off or /view diff on|off")

    def _handle_auth_command(self, args: list[str]) -> None:
        if not args:
            self._open_auth_menu()
            return
        sub = args[0].lower()
        provider = args[1] if len(args) > 1 else None
        if sub in {"menu", "open"}:
            self._open_auth_menu()
            return
        if sub in {"set-key", "set_api_key", "key-set"}:
            self._auth_set_api_key(provider)
            return
        if sub in {"set-keys", "set_keys", "keys-set"}:
            self._auth_set_api_keys(provider)
            return
        if sub in {"clear-key", "clear_api_key", "key-clear"}:
            self._auth_clear_api_key(provider)
            return
        if sub in {"oauth-login", "oauth"}:
            self._auth_oauth_login(provider)
            return
        if sub in {"codex-login", "codex"}:
            self._auth_codex_login()
            return
        if sub in {"status", "show"}:
            self._auth_status()
            return
        self.console.print(
            "Auth commands: /auth, /auth set-key [provider], /auth set-keys [provider], /auth clear-key [provider], "
            "/auth oauth-login [provider], /auth codex-login, /auth status"
        )

    def _open_auth_menu(self) -> None:
        choice = self._select_from_values(
            title="Auth",
            text="Choose auth action:",
            values=[
                ("set_key", "Set API key"),
                ("set_keys", "Set API key pool"),
                ("clear_key", "Clear API key"),
                ("oauth_login", "OAuth login"),
                ("codex_login", "Codex login"),
                ("status", "Show auth status"),
                ("back", "Back"),
            ],
            default="set_key",
        )
        if choice == "set_key":
            self._auth_set_api_key(None)
            return
        if choice == "set_keys":
            self._auth_set_api_keys(None)
            return
        if choice == "clear_key":
            self._auth_clear_api_key(None)
            return
        if choice == "oauth_login":
            self._auth_oauth_login(None)
            return
        if choice == "codex_login":
            self._auth_codex_login()
            return
        if choice == "status":
            self._auth_status()
            return

    def _pick_provider(
        self,
        *,
        title: str,
        text: str,
        predicate,
        default: str | None = None,
    ) -> str | None:
        providers = self.runtime.list_providers()
        values: list[tuple[str, str]] = []
        for name, item in sorted(providers.items()):
            try:
                allowed = bool(predicate(item))
            except Exception:
                allowed = False
            if not allowed:
                continue
            label = f"{name} ({item.kind})"
            values.append((name, label))
        if not values:
            return None
        picked = self._select_from_values(
            title=title,
            text=text,
            values=values,
            default=default if default in dict(values) else values[0][0],
        )
        return picked

    def _auth_set_api_key(self, provider_name: str | None) -> None:
        providers = self.runtime.list_providers()
        target = provider_name
        if not target:
            target = self._pick_provider(
                title="Set API Key",
                text="Choose provider:",
                predicate=lambda item: item.supports_api_key,
                default=self.provider,
            )
            if not target:
                self.console.print("No providers with API-key auth.")
                return
        conf = providers.get(target)
        if not conf:
            self.console.print(f"Provider not found: {target}")
            return
        if not conf.supports_api_key:
            self.console.print(f"Provider '{target}' does not use API keys.")
            return
        value = typer.prompt(f"API key for '{target}'", hide_input=True)
        if not value.strip():
            self.console.print("Empty API key. Canceled.")
            return
        SecretStore().set_secret(f"{target}:api_key", value.strip())
        SecretStore().delete_secret(f"{target}:api_keys")
        self.console.print(f"API key saved for '{target}'.")

    def _auth_set_api_keys(self, provider_name: str | None) -> None:
        providers = self.runtime.list_providers()
        target = provider_name
        if not target:
            target = self._pick_provider(
                title="Set API Key Pool",
                text="Choose provider:",
                predicate=lambda item: item.supports_api_key,
                default=self.provider,
            )
            if not target:
                self.console.print("No providers with API-key auth.")
                return
        conf = providers.get(target)
        if not conf:
            self.console.print(f"Provider not found: {target}")
            return
        if not conf.supports_api_key:
            self.console.print(f"Provider '{target}' does not use API keys.")
            return

        values: list[str] = []
        self.console.print("Enter up to 3 API keys. Leave empty to finish.")
        for idx in range(1, 4):
            value = typer.prompt(f"API key #{idx}", hide_input=True, default="", show_default=False)
            text = value.strip()
            if not text:
                break
            if text not in values:
                values.append(text)
        if not values:
            self.console.print("No keys entered. Canceled.")
            return

        store = SecretStore()
        store.set_secret_list(f"{target}:api_keys", values)
        store.set_secret(f"{target}:api_key", values[0])
        self.console.print(f"Saved {len(values)} API keys for '{target}'.")

    def _auth_clear_api_key(self, provider_name: str | None) -> None:
        providers = self.runtime.list_providers()
        target = provider_name
        if not target:
            target = self._pick_provider(
                title="Clear API Key",
                text="Choose provider:",
                predicate=lambda item: item.supports_api_key,
                default=self.provider,
            )
            if not target:
                self.console.print("No providers with API-key auth.")
                return
        conf = providers.get(target)
        if not conf:
            self.console.print(f"Provider not found: {target}")
            return
        if not conf.supports_api_key:
            self.console.print(f"Provider '{target}' does not use API keys.")
            return
        SecretStore().delete_secret(f"{target}:api_key")
        SecretStore().delete_secret(f"{target}:api_keys")
        self.console.print(f"API key cleared for '{target}'.")

    def _auth_oauth_login(self, provider_name: str | None) -> None:
        providers = self.runtime.list_providers()
        target = provider_name
        if not target:
            target = self._pick_provider(
                title="OAuth Login",
                text="Choose provider:",
                predicate=lambda item: item.supports_oauth,
                default=self.provider,
            )
            if not target:
                self.console.print("No providers with OAuth support.")
                return
        conf = providers.get(target)
        if not conf:
            self.console.print(f"Provider not found: {target}")
            return
        if not conf.supports_oauth:
            self.console.print(f"Provider '{target}' does not support OAuth.")
            return

        cfg = load_config()
        if target not in cfg.providers:
            cfg.providers[target] = ProviderConfig()
        prov_cfg = cfg.providers[target]
        prov_cfg.supports_oauth = True

        if not prov_cfg.oauth:
            if target in {"gemini", "gemini-subscription"}:
                client_id = self._ask_input(title="OAuth", text="Google OAuth client_id:")
                if not client_id:
                    self.console.print("OAuth canceled.")
                    return
                client_secret = self._ask_input(title="OAuth", text="Google OAuth client_secret (optional):") or None
                redirect_uri = (
                    self._ask_input(title="OAuth", text="Redirect URI (default: http://127.0.0.1:8765/callback):")
                    or "http://127.0.0.1:8765/callback"
                )
                prov_cfg.oauth = OAuthConfig(
                    client_id=client_id.strip(),
                    client_secret=client_secret.strip() if isinstance(client_secret, str) and client_secret.strip() else None,
                    auth_url="https://accounts.google.com/o/oauth2/v2/auth",
                    token_url="https://oauth2.googleapis.com/token",
                    scopes=["https://www.googleapis.com/auth/generative-language"],
                    redirect_uri=redirect_uri.strip(),
                    extra_auth_params={"access_type": "offline", "prompt": "consent"},
                )
                save_config(cfg)
                self.console.print(f"OAuth preset configured for '{target}'.")
            else:
                client_id = self._ask_input(title="OAuth", text="OAuth client_id:")
                if not client_id:
                    self.console.print("OAuth canceled.")
                    return
                client_secret = self._ask_input(title="OAuth", text="OAuth client_secret (optional):") or None
                auth_url = self._ask_input(title="OAuth", text="Authorization URL:")
                token_url = self._ask_input(title="OAuth", text="Token URL:")
                if not auth_url or not token_url:
                    self.console.print("OAuth canceled: auth_url/token_url required.")
                    return
                scopes_raw = self._ask_input(
                    title="OAuth",
                    text="Scopes (space separated, optional):",
                )
                scopes = [item for item in (scopes_raw or "").split() if item]
                redirect_uri = (
                    self._ask_input(title="OAuth", text="Redirect URI (default: http://127.0.0.1:8765/callback):")
                    or "http://127.0.0.1:8765/callback"
                )
                prov_cfg.oauth = OAuthConfig(
                    client_id=client_id.strip(),
                    client_secret=client_secret.strip() if isinstance(client_secret, str) and client_secret.strip() else None,
                    auth_url=auth_url.strip(),
                    token_url=token_url.strip(),
                    scopes=scopes,
                    redirect_uri=redirect_uri.strip(),
                )
                save_config(cfg)
                self.console.print(f"OAuth configured for '{target}'.")

        manager = OAuthManager()
        open_browser = self._ask_yes_no(title="OAuth Login", text="Open browser automatically?")
        try:
            token = manager.authorize(prov_cfg.oauth, timeout=300, open_browser=bool(open_browser))
        except Exception as exc:
            self.console.print(f"OAuth login failed: {exc}")
            return
        prov_cfg.oauth.token = token
        prov_cfg.supports_oauth = True
        save_config(cfg)
        self.runtime = BincodeRuntime()
        self.console.print(f"OAuth token stored for '{target}'.")

    def _auth_codex_login(self) -> None:
        env = dict(os.environ)
        if not env.get("CODEX_HOME"):
            codex_home = config_dir() / "codex"
            codex_home.mkdir(parents=True, exist_ok=True)
            env["CODEX_HOME"] = str(codex_home)
        shell_cmd = ["cmd", "/c", "codex", "login"] if sys.platform == "win32" else ["codex", "login"]
        try:
            completed = subprocess.run(shell_cmd, check=False, env=env)
        except FileNotFoundError:
            self.console.print("Codex CLI not found. Install Codex CLI first.")
            return
        if completed.returncode != 0:
            self.console.print(f"Codex login failed (exit {completed.returncode}).")
            return
        self.console.print("Codex login completed.")

    def _auth_status(self) -> None:
        cfg = load_config()
        providers = resolve_providers(cfg)
        store = SecretStore()
        table = Table(title="Auth Status")
        table.add_column("Provider", style="cyan")
        table.add_column("Kind")
        table.add_column("API Key")
        table.add_column("OAuth")
        table.add_column("Current")
        for name, item in sorted(providers.items()):
            pool_size = len(store.get_secret_list(f"{name}:api_keys"))
            if pool_size > 1:
                key_state = f"pool:{pool_size}"
            elif bool(store.get_secret(f"{name}:api_key")):
                key_state = "yes"
            else:
                key_state = "fallback" if item.default_api_key else "no"
            oauth_state = "no"
            provider_cfg = cfg.providers.get(name)
            if provider_cfg and provider_cfg.oauth and provider_cfg.oauth.token and provider_cfg.oauth.token.access_token:
                oauth_state = "yes"
            marker = "*" if name == self.provider else ""
            table.add_row(name, item.kind, key_state, oauth_state, marker)
        self.console.print(table)

    def _approve_risky_command(self, command: str, reason: str) -> bool:
        text = f"Risky command detected ({reason}):\n\n{command}\n\nRun?"
        status = self._status
        stop_event = self._status_stop_event
        self._status_paused = True
        if status is not None:
            try:
                status.stop()
            except Exception:
                pass
        try:
            return self._ask_yes_no(title="Command Approval", text=text)
        finally:
            if status is not None and (stop_event is None or not stop_event.is_set()):
                try:
                    status.start()
                except Exception:
                    pass
            self._status_paused = False

    def _show_history(self) -> None:
        if not self.session.turns:
            self.console.print("No turns in current session.")
            return
        total = len(self.session.turns)
        start = max(0, total - 12)
        turns = self.session.turns[start:]
        if start > 0:
            self.console.print(f"Showing last {len(turns)} turns out of {total}.")
        for idx, turn in enumerate(turns, start=start + 1):
            self.console.rule(f"Turn {idx}")
            user_text = self._shorten_text(turn.task, max_lines=8, max_chars=1000)
            assistant_text = self._shorten_text(turn.result, max_lines=12, max_chars=1600)
            self.console.print(f"[bold cyan]You:[/bold cyan] {user_text}")
            self.console.print(f"[bold green]BinCode:[/bold green] {assistant_text}")

    def _show_sessions(self) -> None:
        ids = self.store.list_sessions()
        if not ids:
            self.console.print("No saved sessions.")
            return
        table = Table(title="Saved Sessions")
        table.add_column("#", style="cyan", justify="right")
        table.add_column("Session ID")
        table.add_column("Turns", justify="right")
        table.add_column("Updated")
        table.add_column("Last Task")
        for idx, sid in enumerate(ids, start=1):
            turns_count = "-"
            updated = "-"
            last_task = "-"
            try:
                s = self.store.load(sid)
                turns_count = str(len(s.turns))
                updated = s.updated_at.split("T")[0] if s.updated_at else "-"
                if s.turns:
                    last_task = s.turns[-1].task.replace("\n", " ")
                    if len(last_task) > 48:
                        last_task = last_task[:48] + "..."
            except Exception:
                pass
            table.add_row(str(idx), sid, turns_count, updated, last_task)
        self.console.print(table)

    def _load_session_interactive(self) -> None:
        ids = self.store.list_sessions()
        if not ids:
            self.console.print("No saved sessions.")
            return
        values = [(sid, sid) for sid in ids]
        picked = self._select_from_values(title="Load Session", text="Choose a session:", values=values)
        if picked:
            self._load_session(picked)

    def _load_session(self, session_id: str) -> None:
        try:
            loaded = self.store.load(session_id)
        except FileNotFoundError:
            self.console.print(f"Session not found: {session_id}")
            return
        self.session = loaded
        self._chat_messages = []
        if loaded.provider:
            self.provider = loaded.provider
        self.model = loaded.model
        if loaded.project_dir:
            self.project_dir = Path(loaded.project_dir).expanduser().resolve()
        self.max_steps = loaded.max_steps
        self.auto_web_search = loaded.auto_web_search
        self.chat_stream = loaded.chat_stream
        self.code_stream = False
        self.reasoning_effort = loaded.reasoning_effort
        self.reasoning_summary = loaded.reasoning_summary
        self.show_intermediate_steps = loaded.show_intermediate_steps
        self.show_diff_preview = loaded.show_diff_preview
        for turn in loaded.turns:
            if turn.task:
                self.history.append_string(turn.task)
        self.console.print(f"Loaded session: {session_id} ({len(loaded.turns)} turns)")

    def _save_session(self, session_id: str | None = None) -> None:
        if session_id:
            self.session.session_id = session_id
        self.session.provider = self.provider
        self.session.model = self.model
        self.session.project_dir = str(self.project_dir)
        self.session.max_steps = self.max_steps
        self.session.auto_web_search = self.auto_web_search
        self.session.chat_stream = self.chat_stream
        self.session.code_stream = False
        self.session.reasoning_effort = self.reasoning_effort
        self.session.reasoning_summary = self.reasoning_summary
        self.session.show_intermediate_steps = self.show_intermediate_steps
        self.session.show_diff_preview = self.show_diff_preview
        path = self.store.save(self.session)
        self.console.print(f"Session saved: {path.name}")

    def _new_session(self) -> None:
        self.session = AgentSession(
            session_id=self.store.make_session_id(),
            provider=self.provider,
            model=self.model,
            project_dir=str(self.project_dir),
            max_steps=self.max_steps,
            auto_web_search=self.auto_web_search,
            chat_stream=self.chat_stream,
            code_stream=False,
            reasoning_effort=self.reasoning_effort,
            reasoning_summary=self.reasoning_summary,
            show_intermediate_steps=self.show_intermediate_steps,
            show_diff_preview=self.show_diff_preview,
            turns=[],
        )
        self._chat_messages = []
        self.console.print(f"Started new session: {self.session.session_id}")

    def _persist_ui_settings(self) -> None:
        cfg = load_config()
        cfg.default_provider = self.provider
        cfg.agent.project_dir = str(self.project_dir)
        cfg.agent.max_steps = self.max_steps
        cfg.agent.auto_web_search = self.auto_web_search
        cfg.agent.chat_stream = self.chat_stream
        cfg.agent.code_stream = False
        cfg.agent.reasoning_effort = self.reasoning_effort
        cfg.agent.reasoning_summary = self.reasoning_summary
        cfg.agent.show_intermediate_steps = self.show_intermediate_steps
        cfg.agent.show_diff_preview = self.show_diff_preview
        save_config(cfg)

    def _render_banner(self) -> None:
        width = shutil.get_terminal_size(fallback=(120, 40)).columns
        if width < 88:
            banner_text = ASCII_BANNER
        else:
            banner_text = self._select_banner_for_console()
        self.console.print(Panel(banner_text, border_style="bright_cyan", title="BinCode"))

    def _select_banner_for_console(self) -> str:
        # Keep startup stable across Windows code pages and terminals.
        return ASCII_BANNER

    def _render_diff_preview(self, diff_text: str, path: str, max_lines: int = 6, max_chars: int = 520) -> None:
        lines = [line for line in diff_text.splitlines() if line.strip()]
        headers = [line for line in lines if line.startswith(("---", "+++", "@@"))][:3]
        changes = [
            line
            for line in lines
            if (line.startswith("+") and not line.startswith("+++"))
            or (line.startswith("-") and not line.startswith("---"))
        ]
        add_count = sum(1 for line in changes if line.startswith("+"))
        del_count = sum(1 for line in changes if line.startswith("-"))
        snippet = headers + changes[:max_lines]
        if len(changes) > max_lines:
            snippet.append(f"... [diff preview truncated: {max_lines}/{len(changes)} changed lines]")
        preview = "\n".join(snippet)
        if len(preview) > max_chars:
            preview = preview[:max_chars] + "\n... [diff preview truncated by chars]"
        if add_count or del_count:
            preview = f"# changes: +{add_count} / -{del_count}\n" + preview
        syntax = Syntax(preview, "diff", theme="ansi_dark", line_numbers=False)
        title = f"Diff Preview: {path}"
        self.console.print(Panel(syntax, title=title, border_style="yellow"))

    @staticmethod
    def _shorten_text(text: str, max_lines: int, max_chars: int) -> str:
        if not text:
            return ""
        lines = text.splitlines()
        if len(lines) > max_lines:
            lines = lines[:max_lines] + ["... [truncated]"]
        out = "\n".join(lines)
        if len(out) > max_chars:
            out = out[:max_chars] + "\n... [truncated]"
        return out

    def _can_render_unicode(self, text: str) -> bool:
        encoding = self.console.encoding or "utf-8"
        try:
            text.encode(encoding)
            return True
        except UnicodeEncodeError:
            return False

    @staticmethod
    def _looks_like_mojibake(text: str) -> bool:
        markers = ("в•", "в–", "Рџ", "Рљ", "СЃ", "С‚")
        return any(token in text for token in markers)

    def _select_from_values(
        self,
        title: str,
        text: str,
        values: list[tuple[str, str]],
        default: str | None = None,
    ) -> str | None:
        if not values:
            return None
        try:
            return radiolist_dialog(title=title, text=text, values=values, default=default).run()
        except Exception:
            self.console.print(f"{title}: {text}")
            for idx, (_, label) in enumerate(values, start=1):
                self.console.print(f"{idx}. {label}")
            selected = typer.prompt("Select number", type=int)
            if 1 <= selected <= len(values):
                return values[selected - 1][0]
            return None

    def _ask_input(self, title: str, text: str) -> str | None:
        try:
            return input_dialog(title=title, text=text).run()
        except Exception:
            return typer.prompt(text, default="")

    def _ask_yes_no(self, title: str, text: str) -> bool:
        try:
            return bool(yes_no_dialog(title=title, text=text).run())
        except Exception:
            return typer.confirm(text, default=False)

