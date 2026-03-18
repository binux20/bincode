"""Provider management commands."""
from __future__ import annotations

from typing import Annotated

import typer
from rich.table import Table

from bincode.cli._helpers import console
from bincode.config import load_config
from bincode.providers.registry import resolve_providers

providers_app = typer.Typer(help="Provider management commands.")


def _render_models(selected: str, models, default_model: str) -> None:
    """Render a table of models for a given provider."""
    if not models:
        typer.echo(f"No models found for '{selected}'.")
        return
    table = Table(title=f"Models: {selected}", show_lines=False)
    table.add_column("#", style="cyan", justify="right")
    table.add_column("Default", justify="center")
    table.add_column("Model ID", style="magenta")
    table.add_column("Display Name")
    table.add_column("Owner", style="green")
    for index, item in enumerate(models, start=1):
        marker = "*" if item.model_id == default_model else " "
        owner = item.owned_by or "-"
        title = item.display_name or ""
        table.add_row(str(index), marker, item.model_id, title, owner)
    console.print(table)


@providers_app.command("list")
def providers_list() -> None:
    """List all available providers."""
    cfg = load_config()
    providers = resolve_providers(cfg)
    default_name = cfg.default_provider
    table = Table(title="Providers", show_lines=False)
    table.add_column("Provider", style="magenta")
    table.add_column("Kind", style="cyan")
    table.add_column("Default Model")
    table.add_column("Auth", style="green")
    for name in sorted(providers):
        item = providers[name]
        flags = []
        if name == default_name:
            flags.append("default")
        if name.endswith("-subscription"):
            flags.append("subscription")
        if item.supports_oauth:
            flags.append("oauth")
        if item.supports_api_key:
            flags.append("api-key")
        flags_text = ", ".join(flags) if flags else "-"
        table.add_row(name, item.kind, item.default_model, flags_text)
    console.print(table)


@providers_app.command("show")
def providers_show(name: Annotated[str, typer.Argument(help="Provider name")]) -> None:
    """Show details for a specific provider."""
    cfg = load_config()
    providers = resolve_providers(cfg)
    if name not in providers:
        typer.echo(f"Provider '{name}' not found.")
        raise typer.Exit(code=1)
    item = providers[name]
    typer.echo(f"name: {item.name}")
    typer.echo(f"kind: {item.kind}")
    typer.echo(f"base_url: {item.base_url}")
    typer.echo(f"default_model: {item.default_model}")
    typer.echo(f"api_key_env: {item.api_key_env}")
    typer.echo(f"supports_api_key: {item.supports_api_key}")
    typer.echo(f"supports_oauth: {item.supports_oauth}")
