from __future__ import annotations

import json
import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field


class OAuthToken(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "Bearer"
    expires_at: float | None = None
    scope: str | None = None


class OAuthConfig(BaseModel):
    client_id: str
    client_secret: str | None = None
    auth_url: str
    token_url: str
    scopes: list[str] = Field(default_factory=list)
    redirect_uri: str = "http://127.0.0.1:8765/callback"
    extra_auth_params: dict[str, str] = Field(default_factory=dict)
    token: OAuthToken | None = None


class ProviderConfig(BaseModel):
    kind: Literal["openai_compatible", "openai", "anthropic", "gemini", "codex_cli"] | None = None
    base_url: str | None = None
    default_model: str | None = None
    api_key_env: str | None = None
    api_key_header: str | None = "Authorization"
    api_key_prefix: str | None = "Bearer "
    default_api_key: str | None = None
    supports_api_key: bool = True
    supports_oauth: bool = False
    oauth: OAuthConfig | None = None
    extra_headers: dict[str, str] = Field(default_factory=dict)


class AgentConfig(BaseModel):
    project_dir: str | None = None
    max_steps: int = 12
    auto_web_search: bool = True
    show_intermediate_steps: bool = False
    show_diff_preview: bool = True
    chat_stream: bool = True
    code_stream: bool = False
    reasoning_effort: Literal["none", "low", "medium", "high"] | None = None
    reasoning_summary: Literal["auto", "none", "brief", "detailed"] | None = None


class AppConfig(BaseModel):
    default_provider: str = "openrouter"
    providers: dict[str, ProviderConfig] = Field(default_factory=dict)
    agent: AgentConfig = Field(default_factory=AgentConfig)


def _is_writable_dir(path: Path) -> bool:
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / ".bincode_write_probe"
        with probe.open("w", encoding="utf-8") as handle:
            handle.write("ok\n")
        return True
    except OSError:
        return False


@lru_cache(maxsize=1)
def config_dir() -> Path:
    base = os.getenv("BINCODE_HOME")
    if base:
        base_dir = Path(base).expanduser()
        if _is_writable_dir(base_dir):
            return base_dir

    home_dir = Path.home() / ".bincode"
    if _is_writable_dir(home_dir):
        return home_dir

    local_dir = Path.cwd() / ".bincode"
    if _is_writable_dir(local_dir):
        return local_dir
    raise PermissionError("No writable config directory found. Set BINCODE_HOME to a writable path.")


def config_path() -> Path:
    return config_dir() / "config.json"


def load_config() -> AppConfig:
    path = config_path()
    if not path.exists():
        cfg = AppConfig()
        save_config(cfg)
        return cfg
    with path.open("r", encoding="utf-8") as handle:
        raw = json.load(handle)
    return AppConfig.model_validate(raw)


def save_config(config: AppConfig) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = config.model_dump(mode="json")
    with path.open("w", encoding="utf-8") as handle:
        json.dump(payload, handle, indent=2, ensure_ascii=False)
