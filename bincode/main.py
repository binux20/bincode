"""Bincode CLI — multi-provider AI runtime with OAuth2 and API-key auth.

This module is the thin entry point. All subcommands are defined in
``bincode.cli.*`` modules and registered here.
"""
from __future__ import annotations

import typer

from bincode.cli.agent_cmd import agent_app
from bincode.cli.auth_cmd import auth_app
from bincode.cli.bridge_cmd import bridge_app
from bincode.cli.chat import register_root_and_chat
from bincode.cli.config_cmd import config_app
from bincode.cli.models_cmd import models_app
from bincode.cli.providers_cmd import providers_app

app = typer.Typer(
    help="Bincode: multi-provider AI runtime with OAuth2 and API-key auth.",
    no_args_is_help=False,
)

# Register sub-apps
app.add_typer(providers_app, name="providers")
app.add_typer(auth_app, name="auth")
app.add_typer(config_app, name="config")
app.add_typer(models_app, name="models")
app.add_typer(agent_app, name="agent")
app.add_typer(bridge_app, name="bridge")

# Register root callback (bare `bincode`) and `bincode chat` command
register_root_and_chat(app)


def main() -> None:
    app()


if __name__ == "__main__":
    main()
