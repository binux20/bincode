"""Configuration commands."""
from __future__ import annotations

from typing import Annotated

import typer

from bincode.config import load_config, save_config
from bincode.providers.registry import resolve_providers

config_app = typer.Typer(help="Configuration commands.")


@config_app.command("set-default-provider")
def config_set_default_provider(provider: Annotated[str, typer.Argument(help="Provider name")]) -> None:
    """Set the default provider."""
    cfg = load_config()
    providers = resolve_providers(cfg)
    if provider not in providers:
        typer.echo(f"Provider '{provider}' not found.")
        raise typer.Exit(code=1)
    cfg.default_provider = provider
    save_config(cfg)
    typer.echo(f"Default provider set to '{provider}'.")
