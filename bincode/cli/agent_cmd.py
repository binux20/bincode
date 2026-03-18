"""Agent commands — run, configure, UI, set-project."""
from __future__ import annotations

from pathlib import Path
from typing import Annotated, Literal

import typer
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from bincode.agent.engine import AgentEngine, AgentStep
from bincode.agent.ui import AgentInteractiveUI
from bincode.cli._helpers import console
from bincode.config import load_config, save_config
from bincode.providers.base import ProviderError
from bincode.runtime import BincodeRuntime

agent_app = typer.Typer(help="Autonomous coding agent commands.")


def _resolve_project_dir(runtime: BincodeRuntime, override_project: str | None) -> Path:
    if override_project:
        project = Path(override_project).expanduser()
    elif runtime.config.agent.project_dir:
        project = Path(runtime.config.agent.project_dir).expanduser()
    else:
        project = Path.cwd()
    return project.resolve()


def _render_agent_step(step: AgentStep) -> None:
    console.print(Panel(step.detail, title=f"Step {step.index}: {step.action}", border_style="cyan"))
    console.print(Panel(step.observation, title="Observation", border_style="green"))
    if step.meta and "diff" in step.meta:
        syntax = Syntax(step.meta["diff"], "diff", theme="ansi_dark", line_numbers=False)
        console.print(Panel(syntax, title=f"Diff: {step.meta.get('path', '-')}", border_style="yellow"))


@agent_app.command("set-project")
def agent_set_project(
    project: Annotated[str, typer.Argument(help="Project folder path")] = ".",
) -> None:
    """Set the active project directory for the agent."""
    path = Path(project).expanduser().resolve()
    if not path.exists() or not path.is_dir():
        typer.echo(f"Project folder not found: {path}")
        raise typer.Exit(code=1)
    cfg = load_config()
    cfg.agent.project_dir = str(path)
    save_config(cfg)
    console.print(Panel(f"Agent project set to:\n{path}", title="Bincode Agent", border_style="green"))


@agent_app.command("show")
def agent_show() -> None:
    """Show current agent settings."""
    cfg = load_config()
    project = cfg.agent.project_dir or str(Path.cwd())
    table = Table(title="Agent Settings")
    table.add_column("Setting", style="cyan")
    table.add_column("Value")
    table.add_row("project_dir", project)
    table.add_row("max_steps", str(cfg.agent.max_steps))
    table.add_row("auto_web_search", str(cfg.agent.auto_web_search))
    table.add_row("chat_stream", str(cfg.agent.chat_stream))
    table.add_row("code_stream", str(cfg.agent.code_stream))
    table.add_row("reasoning_effort", str(cfg.agent.reasoning_effort or "(default)"))
    table.add_row("reasoning_summary", str(cfg.agent.reasoning_summary or "(default)"))
    table.add_row("show_intermediate_steps", str(cfg.agent.show_intermediate_steps))
    table.add_row("show_diff_preview", str(cfg.agent.show_diff_preview))
    console.print(table)


@agent_app.command("run")
def agent_run(
    task: Annotated[str, typer.Argument(help="Agent task prompt")],
    provider: Annotated[str | None, typer.Option(help="Provider name")] = None,
    model: Annotated[str | None, typer.Option(help="Model override")] = None,
    project: Annotated[str | None, typer.Option(help="Project folder path")] = None,
    max_steps: Annotated[int | None, typer.Option(help="Maximum agent steps")] = None,
    web_search: Annotated[bool | None, typer.Option(help="Allow web search")] = None,
    auto_approve_risky: Annotated[
        bool,
        typer.Option("--auto-approve-risky", help="Run risky commands without asking"),
    ] = False,
) -> None:
    """Run the agent on a one-shot task."""
    runtime = BincodeRuntime()
    project_dir = _resolve_project_dir(runtime, project)
    steps_limit = max_steps if max_steps and max_steps > 0 else runtime.config.agent.max_steps
    allow_web = runtime.config.agent.auto_web_search if web_search is None else web_search

    def approve(command: str, reason: str) -> bool:
        if auto_approve_risky:
            console.print(f"[yellow]Auto-approved risky command:[/yellow] {command}\nReason: {reason}")
            return True
        return typer.confirm(f"Risky command detected ({reason}):\n{command}\nRun it?", default=False)

    engine = AgentEngine(
        runtime=runtime,
        provider=provider,
        model=model,
        project_dir=str(project_dir),
        max_steps=steps_limit,
        auto_web_search=allow_web,
        approve_risky_command=approve,
        reasoning_effort=runtime.config.agent.reasoning_effort,
        reasoning_summary=runtime.config.agent.reasoning_summary,
    )

    console.print(
        Panel(
            f"Project: {project_dir}\nProvider: {provider or runtime.config.default_provider}\n"
            f"Model: {model or '(provider default)'}\nMax steps: {steps_limit}\nWeb search: {allow_web}",
            title="Agent Run",
            border_style="magenta",
        )
    )

    try:
        result = engine.run(task=task, on_step=_render_agent_step)
    except ProviderError as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc
    except RuntimeError as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc
    console.print(Panel(result.final_message, title="Agent Result", border_style="green"))


@agent_app.command("configure")
def agent_configure(
    max_steps: Annotated[int | None, typer.Option(help="Default max steps")] = None,
    auto_web_search: Annotated[bool | None, typer.Option(help="Default web search policy")] = None,
    chat_stream: Annotated[bool | None, typer.Option(help="Default chat streaming in UI")] = None,
    code_stream: Annotated[bool | None, typer.Option(help="Default code-stream mode in UI chat")] = None,
    reasoning_effort: Annotated[
        Literal["none", "low", "medium", "high"] | None,
        typer.Option(help="Default reasoning effort for UI/agent calls"),
    ] = None,
    reasoning_summary: Annotated[
        Literal["auto", "none", "brief", "detailed"] | None,
        typer.Option(help="Default reasoning summary mode for UI/agent calls"),
    ] = None,
    show_intermediate_steps: Annotated[bool | None, typer.Option(help="Show intermediate model/tool steps in interactive UI")] = None,
    show_diff_preview: Annotated[bool | None, typer.Option(help="Show diff preview after write_file actions")] = None,
) -> None:
    """Update agent configuration settings."""
    cfg = load_config()
    if max_steps is not None:
        cfg.agent.max_steps = max(1, max_steps)
    if auto_web_search is not None:
        cfg.agent.auto_web_search = auto_web_search
    if chat_stream is not None:
        cfg.agent.chat_stream = chat_stream
    if code_stream is not None:
        cfg.agent.code_stream = code_stream
    if reasoning_effort is not None:
        cfg.agent.reasoning_effort = reasoning_effort
    if reasoning_summary is not None:
        cfg.agent.reasoning_summary = reasoning_summary
    if show_intermediate_steps is not None:
        cfg.agent.show_intermediate_steps = show_intermediate_steps
    if show_diff_preview is not None:
        cfg.agent.show_diff_preview = show_diff_preview
    save_config(cfg)
    agent_show()


@agent_app.command("ui")
def agent_ui(
    new_window: Annotated[bool, typer.Option("--new-window", help="Open UI in a separate terminal window")] = False,
) -> None:
    """Launch the interactive agent UI."""
    runtime = BincodeRuntime()
    ui = AgentInteractiveUI(runtime=runtime, console=console)
    if new_window:
        ui.open_new_window()
        return
    ui.run()


@agent_app.command("repl")
def agent_repl() -> None:
    """Launch the interactive agent REPL (alias for agent ui)."""
    runtime = BincodeRuntime()
    ui = AgentInteractiveUI(runtime=runtime, console=console)
    ui.run()
