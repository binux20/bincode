"""Authentication commands — API keys, OAuth, subscription setup."""
from __future__ import annotations

import os
import subprocess
import sys
import webbrowser
from typing import Annotated

import httpx
import typer

from bincode.auth.oauth import OAuthManager
from bincode.config import OAuthConfig, ProviderConfig, config_dir, load_config, save_config
from bincode.providers.registry import resolve_providers
from bincode.secrets import SecretStore

auth_app = typer.Typer(help="Authentication commands.")


def _normalize_api_keys(values: list[str], max_items: int = 3) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for value in values:
        text = (value or "").strip()
        if not text or text in seen:
            continue
        out.append(text)
        seen.add(text)
        if len(out) >= max_items:
            break
    return out


def _configure_google_oauth(
    cfg,
    target_provider: str,
    client_id: str,
    client_secret: str | None,
    redirect_uri: str,
) -> None:
    if target_provider not in cfg.providers:
        cfg.providers[target_provider] = ProviderConfig()
    prov = cfg.providers[target_provider]
    prov.supports_oauth = True
    prov.oauth = OAuthConfig(
        client_id=client_id,
        client_secret=client_secret,
        auth_url="https://accounts.google.com/o/oauth2/v2/auth",
        token_url="https://oauth2.googleapis.com/token",
        scopes=["https://www.googleapis.com/auth/generative-language"],
        redirect_uri=redirect_uri,
        extra_auth_params={"access_type": "offline", "prompt": "consent"},
    )


@auth_app.command("set-api-key")
def auth_set_api_key(
    provider: Annotated[str, typer.Argument(help="Provider name")],
    value: Annotated[str | None, typer.Option(help="API key value (if omitted, prompt securely)")] = None,
) -> None:
    """Store an API key for a provider."""
    cfg = load_config()
    providers = resolve_providers(cfg)
    if provider not in providers:
        typer.echo(f"Provider '{provider}' not found.")
        raise typer.Exit(code=1)

    if not value:
        value = typer.prompt("API key", hide_input=True)

    store = SecretStore()
    store.set_secret(f"{provider}:api_key", value)
    store.delete_secret(f"{provider}:api_keys")
    typer.echo(f"API key saved for '{provider}'.")


@auth_app.command("set-api-keys")
def auth_set_api_keys(
    provider: Annotated[str, typer.Argument(help="Provider name")],
    values: Annotated[list[str] | None, typer.Option("--value", "-v", help="API key value (repeatable, max 3)")] = None,
) -> None:
    """Store multiple API keys for a provider (for rate-limit rotation)."""
    cfg = load_config()
    providers = resolve_providers(cfg)
    if provider not in providers:
        typer.echo(f"Provider '{provider}' not found.")
        raise typer.Exit(code=1)

    collected = list(values or [])
    if not collected:
        typer.echo("Enter up to 3 API keys. Leave empty to stop.")
        for idx in range(1, 4):
            entered = typer.prompt(f"API key #{idx}", default="", hide_input=True, show_default=False)
            if not entered.strip():
                break
            collected.append(entered)

    normalized = _normalize_api_keys(collected, max_items=3)
    if not normalized:
        typer.echo("No API keys provided.")
        raise typer.Exit(code=1)

    store = SecretStore()
    store.set_secret_list(f"{provider}:api_keys", normalized)
    store.set_secret(f"{provider}:api_key", normalized[0])
    typer.echo(f"Saved {len(normalized)} API keys for '{provider}'.")


@auth_app.command("list-api-keys")
def auth_list_api_keys(
    provider: Annotated[str, typer.Argument(help="Provider name")],
) -> None:
    """Show stored API keys for a provider (masked)."""
    cfg = load_config()
    providers = resolve_providers(cfg)
    if provider not in providers:
        typer.echo(f"Provider '{provider}' not found.")
        raise typer.Exit(code=1)
    keys = SecretStore().get_secret_list(f"{provider}:api_keys")
    if not keys:
        single = SecretStore().get_secret(f"{provider}:api_key")
        if not single:
            typer.echo(f"No API keys saved for '{provider}'.")
            return
        keys = [single]
    typer.echo(f"Provider: {provider}")
    for idx, key in enumerate(keys, start=1):
        masked = key[:5] + "..." + key[-4:] if len(key) > 12 else "*" * len(key)
        typer.echo(f"  {idx}. {masked}")


@auth_app.command("clear-api-key")
def auth_clear_api_key(
    provider: Annotated[str, typer.Argument(help="Provider name")],
) -> None:
    """Remove stored API key(s) for a provider."""
    cfg = load_config()
    providers = resolve_providers(cfg)
    if provider not in providers:
        typer.echo(f"Provider '{provider}' not found.")
        raise typer.Exit(code=1)

    store = SecretStore()
    store.delete_secret(f"{provider}:api_key")
    store.delete_secret(f"{provider}:api_keys")
    typer.echo(f"API key cleared for '{provider}'.")


@auth_app.command("codex-login")
def auth_codex_login() -> None:
    """Login to local Codex CLI account session (used by provider chatgpt-cli)."""
    env = dict(os.environ)
    if not env.get("CODEX_HOME"):
        codex_home = config_dir() / "codex"
        codex_home.mkdir(parents=True, exist_ok=True)
        env["CODEX_HOME"] = str(codex_home)
    shell_cmd = ["cmd", "/c", "codex", "login"] if sys.platform == "win32" else ["codex", "login"]
    try:
        completed = subprocess.run(shell_cmd, check=False, env=env)
    except FileNotFoundError as exc:
        typer.echo("Codex CLI not found. Install Codex CLI first.")
        raise typer.Exit(code=1) from exc
    if completed.returncode != 0:
        typer.echo(f"Codex login failed with exit code {completed.returncode}.")
        raise typer.Exit(code=1)
    typer.echo("Codex login completed.")


@auth_app.command("oauth-configure")
def auth_oauth_configure(
    provider: Annotated[str, typer.Argument(help="Provider name")],
    client_id: Annotated[str, typer.Option(help="OAuth client_id")],
    auth_url: Annotated[str, typer.Option(help="Authorization endpoint")],
    token_url: Annotated[str, typer.Option(help="Token endpoint")],
    scopes: Annotated[list[str] | None, typer.Option("--scope", help="OAuth scopes (repeatable)")] = None,
    client_secret: Annotated[str | None, typer.Option(help="OAuth client_secret")] = None,
    redirect_uri: Annotated[
        str,
        typer.Option(help="Redirect URI bound to local callback server"),
    ] = "http://127.0.0.1:8765/callback",
) -> None:
    """Manually configure OAuth for a provider."""
    cfg = load_config()
    if provider not in cfg.providers:
        cfg.providers[provider] = ProviderConfig()
    prov = cfg.providers[provider]
    prov.supports_oauth = True
    prov.oauth = OAuthConfig(
        client_id=client_id,
        client_secret=client_secret,
        auth_url=auth_url,
        token_url=token_url,
        scopes=scopes or [],
        redirect_uri=redirect_uri,
    )
    save_config(cfg)
    typer.echo(f"OAuth configured for '{provider}'.")


@auth_app.command("oauth-preset")
def auth_oauth_preset(
    provider: Annotated[str, typer.Argument(help="Provider preset name (e.g. gemini)")],
    client_id: Annotated[str, typer.Option(help="OAuth client_id")],
    client_secret: Annotated[str | None, typer.Option(help="OAuth client_secret")] = None,
    redirect_uri: Annotated[
        str,
        typer.Option(help="Redirect URI bound to local callback server"),
    ] = "http://127.0.0.1:8765/callback",
) -> None:
    """Configure OAuth using a preset (currently: gemini)."""
    preset = provider.strip().lower()
    if preset in {"gemini", "google"}:
        auth_url = "https://accounts.google.com/o/oauth2/v2/auth"
        token_url = "https://oauth2.googleapis.com/token"
        scopes = ["https://www.googleapis.com/auth/generative-language"]
        target_provider = "gemini"
    else:
        typer.echo(f"Unknown oauth preset: {provider}. Supported: gemini")
        raise typer.Exit(code=1)

    cfg = load_config()
    if target_provider not in cfg.providers:
        cfg.providers[target_provider] = ProviderConfig()
    prov = cfg.providers[target_provider]
    prov.supports_oauth = True
    prov.oauth = OAuthConfig(
        client_id=client_id,
        client_secret=client_secret,
        auth_url=auth_url,
        token_url=token_url,
        scopes=scopes,
        redirect_uri=redirect_uri,
    )
    save_config(cfg)
    typer.echo(f"OAuth preset configured for '{target_provider}'.")


@auth_app.command("oauth-login")
def auth_oauth_login(
    provider: Annotated[str, typer.Argument(help="Provider name")],
    open_browser: Annotated[bool, typer.Option(help="Open browser automatically")] = True,
    timeout: Annotated[int, typer.Option(help="Authorization timeout in seconds")] = 300,
) -> None:
    """Perform OAuth login flow for a provider."""
    cfg = load_config()
    providers = resolve_providers(cfg)
    if provider not in providers:
        typer.echo(f"Provider '{provider}' not found.")
        raise typer.Exit(code=1)
    if provider not in cfg.providers or not cfg.providers[provider].oauth:
        typer.echo(
            f"No OAuth config for '{provider}'. Run:\n"
            f"bincode auth oauth-configure {provider} --client-id ... --auth-url ... --token-url ..."
        )
        raise typer.Exit(code=1)

    manager = OAuthManager()
    oauth_conf = cfg.providers[provider].oauth
    token = manager.authorize(oauth_conf, timeout=timeout, open_browser=open_browser)
    oauth_conf.token = token
    cfg.providers[provider].supports_oauth = True
    save_config(cfg)
    typer.echo(f"OAuth token stored for '{provider}'.")


@auth_app.command("subscription-setup")
def auth_subscription_setup(
    provider: Annotated[
        str,
        typer.Argument(help="Subscription provider preset: gemini | chatgpt | perplexity"),
    ],
    bridge_url: Annotated[str | None, typer.Option(help="Bridge base URL for chatgpt/perplexity subscription providers")] = None,
    model: Annotated[str | None, typer.Option(help="Default model for the subscription provider")] = None,
    set_default: Annotated[bool, typer.Option(help="Set as default provider")] = False,
) -> None:
    """Configure a subscription-based provider."""
    choice = provider.strip().lower()
    cfg = load_config()

    if choice in {"gemini", "google"}:
        target = "gemini-subscription"
        if target not in cfg.providers:
            cfg.providers[target] = ProviderConfig(
                kind="gemini",
                base_url="https://generativelanguage.googleapis.com/v1beta",
                default_model=model or "gemini-2.0-flash",
                supports_api_key=False,
                supports_oauth=True,
            )
        else:
            cfg.providers[target].kind = "gemini"
            cfg.providers[target].base_url = "https://generativelanguage.googleapis.com/v1beta"
            cfg.providers[target].default_model = model or cfg.providers[target].default_model or "gemini-2.0-flash"
            cfg.providers[target].supports_api_key = False
            cfg.providers[target].supports_oauth = True
        if set_default:
            cfg.default_provider = target
        save_config(cfg)
        typer.echo("Configured provider 'gemini-subscription'.")
        typer.echo("Next step: bincode auth subscription-login gemini-subscription --client-id <GOOGLE_CLIENT_ID>")
        return

    if choice in {"chatgpt", "openai", "perplexity"}:
        target = "chatgpt-subscription" if choice in {"chatgpt", "openai"} else "perplexity-subscription"
        default_model = "gpt-4o-mini" if target == "chatgpt-subscription" else "sonar"
        final_url = (bridge_url or "http://127.0.0.1:3030/v1").rstrip("/")
        cfg.providers[target] = ProviderConfig(
            kind="openai_compatible",
            base_url=final_url,
            default_model=model or default_model,
            supports_api_key=False,
            supports_oauth=False,
        )
        if set_default:
            cfg.default_provider = target
        save_config(cfg)
        built_in_hint = (
            "  bincode auth codex-login\n"
            "  bincode bridge run --source-provider chatgpt-cli --port 3210\n"
            if target == "chatgpt-subscription"
            else "  bincode bridge run --source-provider gemini-subscription --port 3210\n"
        )
        typer.echo(f"Configured provider '{target}' with bridge URL: {final_url}")
        typer.echo(
            "This mode uses a local bridge endpoint (embedded BinCode bridge or external bridge). "
            "If nothing is running on this URL, start bridge first and then log in in bridge UI.\n"
            "Built-in example:\n"
            f"{built_in_hint}"
            f"Then run: bincode chat --provider {target} \"Hello\""
        )
        return

    typer.echo("Unknown subscription provider. Supported: gemini, chatgpt, perplexity")
    raise typer.Exit(code=1)


@auth_app.command("subscription-login")
def auth_subscription_login(
    provider: Annotated[
        str,
        typer.Argument(help="Subscription provider: gemini-subscription | chatgpt-subscription | perplexity-subscription"),
    ],
    client_id: Annotated[str | None, typer.Option(help="Google OAuth client_id for gemini-subscription")] = None,
    client_secret: Annotated[str | None, typer.Option(help="Google OAuth client_secret")] = None,
    redirect_uri: Annotated[str, typer.Option(help="OAuth redirect URI")] = "http://127.0.0.1:8765/callback",
    open_browser: Annotated[bool, typer.Option(help="Open browser automatically")] = True,
    timeout: Annotated[int, typer.Option(help="OAuth timeout in seconds")] = 300,
    login_url: Annotated[str | None, typer.Option(help="Optional bridge login URL for chatgpt/perplexity subscription modes")] = None,
) -> None:
    """Perform login for subscription-based providers."""
    target = provider.strip().lower()
    cfg = load_config()
    providers = resolve_providers(cfg)
    if target not in providers:
        typer.echo(f"Provider '{provider}' not found. Run: bincode auth subscription-setup {provider}")
        raise typer.Exit(code=1)

    if target == "gemini-subscription":
        cid = client_id
        if not cid and target in cfg.providers and cfg.providers[target].oauth:
            cid = cfg.providers[target].oauth.client_id
        if not cid:
            cid = typer.prompt("Google OAuth client_id")
        secret_value = client_secret
        if secret_value is None and target in cfg.providers and cfg.providers[target].oauth:
            secret_value = cfg.providers[target].oauth.client_secret
        _configure_google_oauth(cfg, target_provider=target, client_id=cid, client_secret=secret_value, redirect_uri=redirect_uri)
        manager = OAuthManager()
        oauth_conf = cfg.providers[target].oauth
        token = manager.authorize(oauth_conf, timeout=timeout, open_browser=open_browser)
        oauth_conf.token = token
        cfg.providers[target].supports_oauth = True
        save_config(cfg)
        typer.echo("Gemini subscription OAuth session saved.")
        return

    if target in {"chatgpt-subscription", "perplexity-subscription"}:
        base_url = providers[target].base_url.rstrip("/")
        fallback_login = base_url.rsplit("/v1", 1)[0] if base_url.endswith("/v1") else base_url
        open_url = login_url or fallback_login
        health_payload: dict | None = None
        try:
            health = f"{fallback_login}/health"
            probe = httpx.get(health, timeout=3)
            probe.raise_for_status()
            if probe.headers.get("content-type", "").startswith("application/json"):
                data = probe.json()
                if isinstance(data, dict):
                    health_payload = data
        except Exception:
            if target == "chatgpt-subscription":
                hint = (
                    "Built-in ChatGPT example without API key:\n"
                    "  bincode auth codex-login\n"
                    "  bincode bridge run --source-provider chatgpt-cli --port 3210"
                )
            else:
                hint = (
                    "Built-in bridge example:\n"
                    "  bincode bridge run --source-provider gemini-subscription --port 3210"
                )
            typer.echo(
                f"Bridge is not reachable at {fallback_login}.\n"
                "Start bridge first or run external bridge on this URL.\n"
                f"{hint}"
            )
            raise typer.Exit(code=1)
        if health_payload and "source_provider" in health_payload:
            upstream = str(health_payload.get("source_provider", "-"))
            typer.echo(f"BinCode built-in bridge detected (upstream: {upstream}). No separate web login is required.")
            typer.echo("Run:")
            typer.echo(f"  bincode models list --provider {target}")
            typer.echo(f"  bincode chat --provider {target} \"Hello\"")
            return
        opened = False
        if open_browser:
            try:
                webbrowser.open(open_url, new=2)
                opened = True
            except Exception:
                pass
        if opened:
            typer.echo(f"Opened bridge login URL: {open_url}")
        else:
            typer.echo(f"Bridge login URL: {open_url}")
            typer.echo("Open it manually in browser if it did not open automatically.")
        typer.echo("Complete login in bridge UI, then test:")
        typer.echo(f"  bincode models list --provider {target}")
        typer.echo(f"  bincode chat --provider {target} \"Hello\"")
        return

    typer.echo(
        f"Subscription login is not implemented for '{target}'. "
        "Supported: gemini-subscription, chatgpt-subscription, perplexity-subscription."
    )
    raise typer.Exit(code=1)
