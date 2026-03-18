"""Model discovery and selection commands."""
from __future__ import annotations

from typing import Annotated

import typer
from rich.table import Table

from bincode.cli._helpers import console
from bincode.cli.providers_cmd import _render_models
from bincode.providers.base import ProviderError
from bincode.runtime import BincodeRuntime

models_app = typer.Typer(help="Model discovery and selection commands.")


@models_app.command("list")
def models_list(
    provider: Annotated[str | None, typer.Option(help="Provider name")] = None,
    all_providers: Annotated[bool, typer.Option("--all-providers", help="List models for every provider")] = False,
    contains: Annotated[str | None, typer.Option(help="Filter models containing this text")] = None,
    limit: Annotated[int | None, typer.Option(help="Limit number of items")] = None,
) -> None:
    """List available models for a provider."""
    runtime = BincodeRuntime()
    if all_providers and provider:
        typer.echo("Use either --provider or --all-providers, not both.")
        raise typer.Exit(code=1)

    def filter_models(items):
        out = items
        if contains:
            term = contains.lower()
            out = [m for m in out if term in m.model_id.lower() or term in (m.display_name or "").lower()]
        if limit is not None and limit >= 0:
            out = out[:limit]
        return out

    if all_providers:
        provider_names = sorted(runtime.list_providers())
        has_any_success = False
        for idx, name in enumerate(provider_names):
            if idx:
                typer.echo("")
            try:
                selected, models, default_model = runtime.list_models(provider_name=name)
            except ProviderError as exc:
                typer.echo(f"Provider: {name}")
                typer.echo(f"Error: {exc}")
                continue
            models = filter_models(models)
            _render_models(selected, models, default_model)
            has_any_success = True
        if not has_any_success:
            raise typer.Exit(code=1)
        return

    try:
        selected, models, default_model = runtime.list_models(provider_name=provider)
    except ProviderError as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc
    models = filter_models(models)
    _render_models(selected, models, default_model)


@models_app.command("set")
def models_set(
    model: Annotated[str, typer.Argument(help="Model id")],
    provider: Annotated[str | None, typer.Option(help="Provider name")] = None,
) -> None:
    """Set the default model for a provider."""
    runtime = BincodeRuntime()
    try:
        selected, _ = runtime.resolve_provider(provider_name=provider)
        runtime.set_default_model(selected, model)
    except ProviderError as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc
    typer.echo(f"Default model for '{selected}' set to '{model}'.")


@models_app.command("pick")
def models_pick(
    provider: Annotated[str | None, typer.Option(help="Provider name")] = None,
    contains: Annotated[str | None, typer.Option(help="Filter models containing this text")] = None,
    limit: Annotated[int, typer.Option(help="Show first N items")] = 30,
) -> None:
    """Interactively pick a model from the list."""
    runtime = BincodeRuntime()
    try:
        selected, models, default_model = runtime.list_models(provider_name=provider)
    except ProviderError as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if contains:
        term = contains.lower()
        models = [m for m in models if term in m.model_id.lower() or term in (m.display_name or "").lower()]
    if limit >= 0:
        models = models[:limit]

    if not models:
        typer.echo(f"No models found for '{selected}'.")
        raise typer.Exit(code=1)

    table = Table(title=f"Pick Model: {selected}", show_lines=False)
    table.add_column("#", style="cyan", justify="right")
    table.add_column("Default", justify="center")
    table.add_column("Model ID", style="magenta")
    table.add_column("Display Name")
    for index, item in enumerate(models, start=1):
        marker = "*" if item.model_id == default_model else " "
        title = item.display_name or ""
        table.add_row(str(index), marker, item.model_id, title)
    console.print(table)

    choice = typer.prompt("Select model number", type=int)
    if choice < 1 or choice > len(models):
        typer.echo("Invalid selection.")
        raise typer.Exit(code=1)

    picked = models[choice - 1].model_id
    runtime.set_default_model(selected, picked)
    typer.echo(f"Default model for '{selected}' set to '{picked}'.")
