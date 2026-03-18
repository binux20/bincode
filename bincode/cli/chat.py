"""Chat commands — root callback, chat REPL, single-shot chat."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import typer

from bincode.agent.ui import AgentInteractiveUI
from bincode.cli._helpers import console, consume_stream
from bincode.providers.base import ProviderError
from bincode.runtime import BincodeRuntime


def _effective_system_prompt(system: str | None, code_stream: bool) -> str | None:
    if not code_stream:
        return system
    suffix = (
        "Code-stream mode: when user asks for code, print working code directly as you generate it. "
        "Avoid long prefaces."
    )
    if system and system.strip():
        return f"{system}\n{suffix}"
    return suffix


def _trim_chat_history(messages: list[dict[str, str]], keep_turns: int) -> list[dict[str, str]]:
    if keep_turns <= 0:
        return messages[:1] if messages and messages[0].get("role") == "system" else []

    system_prefix: list[dict[str, str]] = []
    rest = messages
    if messages and messages[0].get("role") == "system":
        system_prefix = [messages[0]]
        rest = messages[1:]

    max_items = keep_turns * 2
    if len(rest) <= max_items:
        return system_prefix + rest
    return system_prefix + rest[-max_items:]


def _chat_repl(
    runtime: BincodeRuntime,
    *,
    provider: str | None,
    model: str | None,
    system: str | None,
    temperature: float | None,
    max_tokens: int | None,
    stream: bool,
    stream_delay_ms: int,
    code_stream: bool,
    reasoning_effort: str | None,
    reasoning_summary: str | None,
    history_turns: int,
) -> None:
    active_model = model
    active_reasoning = reasoning_effort
    active_summary = reasoning_summary
    messages: list[dict[str, str]] = []
    active_system = _effective_system_prompt(system, code_stream=code_stream)
    if active_system:
        messages.append({"role": "system", "content": active_system})

    typer.echo(
        f"Chat REPL started. provider={provider or runtime.config.default_provider}, "
        f"model={active_model or '(provider default)'}, reasoning={active_reasoning or 'default'}"
    )
    typer.echo("Commands: /help, /model <id>, /reasoning <none|low|medium|high>, /summary <auto|none|brief|detailed>, /clear, /exit")

    while True:
        try:
            prompt = typer.prompt("You", prompt_suffix=" > ")
        except (KeyboardInterrupt, EOFError):
            typer.echo("\nExit.")
            break

        text = prompt.strip()
        if not text:
            continue
        if text.startswith("/"):
            parts = text.split(maxsplit=1)
            cmd = parts[0].lower()
            arg = parts[1].strip() if len(parts) > 1 else ""

            if cmd in {"/exit", "/quit"}:
                typer.echo("Bye.")
                break
            if cmd == "/help":
                typer.echo("Commands: /help, /model <id>, /reasoning <none|low|medium|high>, /summary <auto|none|brief|detailed>, /clear, /exit")
                continue
            if cmd == "/clear":
                messages = [{"role": "system", "content": active_system}] if active_system else []
                typer.echo("Context cleared.")
                continue
            if cmd == "/model":
                if not arg:
                    typer.echo(f"Current model: {active_model or '(provider default)'}")
                else:
                    active_model = arg
                    typer.echo(f"Model set: {active_model}")
                continue
            if cmd == "/reasoning":
                if not arg:
                    typer.echo(f"Current reasoning: {active_reasoning or 'default'}")
                elif arg.lower() in {"none", "low", "medium", "high"}:
                    active_reasoning = arg.lower()
                    typer.echo(f"Reasoning effort set: {active_reasoning}")
                else:
                    typer.echo("Use: /reasoning none|low|medium|high")
                continue
            if cmd == "/summary":
                if not arg:
                    typer.echo(f"Current reasoning summary: {active_summary or 'default'}")
                elif arg.lower() in {"auto", "none", "brief", "detailed"}:
                    active_summary = arg.lower()
                    typer.echo(f"Reasoning summary set: {active_summary}")
                else:
                    typer.echo("Use: /summary auto|none|brief|detailed")
                continue

            typer.echo("Unknown slash command. Use /help.")
            continue

        messages.append({"role": "user", "content": text})
        try:
            if stream:
                answer = consume_stream(
                    runtime.chat_messages_stream(
                        messages=messages,
                        provider_name=provider,
                        model=active_model,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        reasoning_effort=active_reasoning,
                        reasoning_summary=active_summary,
                    ),
                    delay_ms=stream_delay_ms,
                )
            else:
                answer = runtime.chat_messages(
                    messages=messages,
                    provider_name=provider,
                    model=active_model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    reasoning_effort=active_reasoning,
                    reasoning_summary=active_summary,
                )
                typer.echo(answer)
        except ProviderError as exc:
            messages.pop()
            typer.echo(f"Error: {exc}")
            continue

        messages.append({"role": "assistant", "content": answer})
        messages = _trim_chat_history(messages, keep_turns=history_turns)


def register_root_and_chat(app: typer.Typer) -> None:
    """Register the root callback and chat command on *app*."""

    @app.callback(invoke_without_command=True)
    def root_callback(ctx: typer.Context) -> None:
        if ctx.invoked_subcommand is not None:
            return
        runtime = BincodeRuntime()
        runtime.config.agent.project_dir = str(Path.cwd().resolve())
        ui = AgentInteractiveUI(runtime=runtime, console=console)
        ui.run()

    @app.command()
    def chat(
        prompt: Annotated[str | None, typer.Argument(help="Prompt text (omit with --repl)")] = None,
        provider: Annotated[str | None, typer.Option(help="Provider name")] = None,
        model: Annotated[str | None, typer.Option(help="Model override")] = None,
        system: Annotated[
            str | None,
            typer.Option(help="System prompt"),
        ] = "You are Bincode, a pragmatic coding assistant.",
        temperature: Annotated[float | None, typer.Option(help="Sampling temperature")] = None,
        max_tokens: Annotated[int | None, typer.Option(help="Max output tokens")] = None,
        repl: Annotated[bool, typer.Option(help="Start interactive chat session with memory")] = False,
        stream: Annotated[bool, typer.Option(help="Print answer in streaming mode")] = True,
        stream_delay_ms: Annotated[int, typer.Option(help="Delay between streamed chunks in milliseconds")] = 0,
        code_stream: Annotated[bool, typer.Option(help="Code-first live stream mode")] = False,
        history_turns: Annotated[int, typer.Option(help="Conversation memory size (turns) in REPL mode")] = 10,
        reasoning_effort: Annotated[
            Literal["none", "low", "medium", "high"] | None,
            typer.Option(help="Reasoning mode (Codex-style)"),
        ] = None,
        reasoning_summary: Annotated[
            Literal["auto", "none", "brief", "detailed"] | None,
            typer.Option(help="Reasoning summary mode"),
        ] = None,
    ) -> None:
        runtime = BincodeRuntime()
        if repl:
            _chat_repl(
                runtime,
                provider=provider,
                model=model,
                system=system,
                temperature=temperature,
                max_tokens=max_tokens,
                stream=stream,
                stream_delay_ms=stream_delay_ms,
                code_stream=code_stream,
                reasoning_effort=reasoning_effort,
                reasoning_summary=reasoning_summary,
                history_turns=max(1, history_turns),
            )
            return

        if not prompt:
            typer.echo("Error: prompt is required unless --repl is used.")
            raise typer.Exit(code=1)

        effective_system = _effective_system_prompt(system, code_stream=code_stream)
        try:
            if stream:
                consume_stream(
                    runtime.chat_stream(
                        prompt=prompt,
                        provider_name=provider,
                        model=model,
                        system_prompt=effective_system,
                        temperature=temperature,
                        max_tokens=max_tokens,
                        reasoning_effort=reasoning_effort,
                        reasoning_summary=reasoning_summary,
                    ),
                    delay_ms=stream_delay_ms,
                )
            else:
                answer = runtime.chat(
                    prompt=prompt,
                    provider_name=provider,
                    model=model,
                    system_prompt=effective_system,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    reasoning_effort=reasoning_effort,
                    reasoning_summary=reasoning_summary,
                )
                typer.echo(answer)
        except ProviderError as exc:
            typer.echo(f"Error: {exc}")
            raise typer.Exit(code=1) from exc

    @app.command()
    def init() -> None:
        """Create config.json with defaults (home or local fallback path)."""
        from bincode.config import load_config, save_config
        cfg = load_config()
        save_config(cfg)
        typer.echo("Config initialized.")
