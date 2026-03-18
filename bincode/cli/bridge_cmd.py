"""Bridge server commands."""
from __future__ import annotations

from typing import Annotated
from urllib.parse import urlparse

import httpx
import typer
from rich.panel import Panel

from bincode.bridge import BridgeConfig, OpenAICompatBridgeServer
from bincode.cli._helpers import console
from bincode.providers.base import ProviderError
from bincode.runtime import BincodeRuntime

bridge_app = typer.Typer(help="Local OpenAI-compatible bridge server.")


def _provider_points_to_bridge(base_url: str, host: str, port: int) -> bool:
    parsed = urlparse(base_url)
    if not parsed.scheme or not parsed.netloc:
        return False
    target_host = (parsed.hostname or "").lower()
    target_port = parsed.port
    if target_port is None:
        target_port = 443 if parsed.scheme == "https" else 80
    normalized_host = host.lower()
    host_match = target_host in {normalized_host, "localhost"} and normalized_host in {"127.0.0.1", "localhost"}
    if not host_match:
        return False
    return target_port == port


@bridge_app.command("run")
def bridge_run(
    source_provider: Annotated[
        str | None,
        typer.Option(help="Upstream provider used by this local bridge (default: current default provider)"),
    ] = None,
    host: Annotated[str, typer.Option(help="Listen host")] = "127.0.0.1",
    port: Annotated[int, typer.Option(help="Listen port")] = 3210,
    model: Annotated[str | None, typer.Option(help="Force model for all bridge chat calls")] = None,
    token: Annotated[str | None, typer.Option(help="Optional bridge bearer token for /v1/* endpoints")] = None,
) -> None:
    """Start the local OpenAI-compatible bridge server."""
    runtime = BincodeRuntime()
    try:
        selected, conf = runtime.resolve_provider(source_provider)
    except ProviderError as exc:
        typer.echo(f"Error: {exc}")
        raise typer.Exit(code=1) from exc

    if _provider_points_to_bridge(conf.base_url, host=host, port=port):
        typer.echo(
            f"Error: source provider '{selected}' points to this same bridge ({host}:{port}), which would recurse.\n"
            "Important: '*-subscription' providers are bridge targets for clients, not upstream sources.\n"
            "Choose a real upstream provider, for example:\n"
            "  bincode bridge run --source-provider openai --port 3210\n"
            "  bincode bridge run --source-provider onlysq --port 3210\n"
            "  bincode bridge run --source-provider gemini-subscription --port 3210"
        )
        raise typer.Exit(code=1)

    config = BridgeConfig(
        source_provider=selected,
        host=host,
        port=port,
        default_model=model,
        bearer_token=token,
    )
    server = OpenAICompatBridgeServer(runtime=runtime, config=config)
    auth_label = "enabled" if token else "disabled"
    console.print(
        Panel(
            f"Bridge URL: http://{host}:{port}/v1\n"
            f"Health: http://{host}:{port}/health\n"
            f"Upstream provider: {selected}\n"
            f"Default model override: {model or '(none)'}\n"
            f"Bearer token: {auth_label}\n\n"
            "Press Ctrl+C to stop.",
            title="BinCode Bridge",
            border_style="cyan",
        )
    )
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        typer.echo("\nBridge stopped.")


@bridge_app.command("check")
def bridge_check(
    url: Annotated[str, typer.Option(help="Bridge health URL")] = "http://127.0.0.1:3210/health",
) -> None:
    """Check if the bridge server is running."""
    try:
        response = httpx.get(url, timeout=10)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        typer.echo(f"Bridge check failed: {exc}")
        raise typer.Exit(code=1) from exc
    payload = response.text
    try:
        payload = response.json()
    except Exception:
        pass
    typer.echo(f"Bridge is up: {payload}")
