from __future__ import annotations

from dataclasses import dataclass, field

from bincode.config import AppConfig, ProviderConfig


@dataclass(slots=True)
class ResolvedProviderConfig:
    name: str
    kind: str
    base_url: str
    default_model: str
    api_key_env: str | None = None
    api_key_header: str = "Authorization"
    api_key_prefix: str = "Bearer "
    default_api_key: str | None = None
    supports_api_key: bool = True
    supports_oauth: bool = False
    oauth: dict | None = None
    extra_headers: dict[str, str] = field(default_factory=dict)


PRESET_PROVIDERS: dict[str, ProviderConfig] = {
    "openai": ProviderConfig(
        kind="openai",
        base_url="https://api.openai.com",
        default_model="gpt-4o-mini",
        api_key_env="OPENAI_API_KEY",
    ),
    # Uses locally installed Codex CLI credentials (`cmd /c codex login`) instead of API key.
    "chatgpt-cli": ProviderConfig(
        kind="codex_cli",
        base_url="codex://local",
        default_model="gpt-5",
        supports_api_key=False,
        supports_oauth=False,
    ),
    "anthropic": ProviderConfig(
        kind="anthropic",
        base_url="https://api.anthropic.com/v1",
        default_model="claude-3-5-sonnet-latest",
        api_key_env="ANTHROPIC_API_KEY",
    ),
    "gemini": ProviderConfig(
        kind="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        default_model="gemini-2.0-flash",
        api_key_env="GOOGLE_API_KEY",
        supports_oauth=True,
    ),
    "gemini-subscription": ProviderConfig(
        kind="gemini",
        base_url="https://generativelanguage.googleapis.com/v1beta",
        default_model="gemini-2.0-flash",
        supports_api_key=False,
        supports_oauth=True,
    ),
    "mistral": ProviderConfig(
        kind="openai_compatible",
        base_url="https://api.mistral.ai",
        default_model="mistral-small-latest",
        api_key_env="MISTRAL_API_KEY",
    ),
    "groq": ProviderConfig(
        kind="openai_compatible",
        base_url="https://api.groq.com/openai",
        default_model="llama-3.3-70b-versatile",
        api_key_env="GROQ_API_KEY",
    ),
    "openrouter": ProviderConfig(
        kind="openai_compatible",
        base_url="https://openrouter.ai/api",
        default_model="openai/gpt-4o-mini",
        api_key_env="OPENROUTER_API_KEY",
    ),
    "together": ProviderConfig(
        kind="openai_compatible",
        base_url="https://api.together.xyz",
        default_model="meta-llama/Llama-3.3-70B-Instruct-Turbo",
        api_key_env="TOGETHER_API_KEY",
    ),
    "fireworks": ProviderConfig(
        kind="openai_compatible",
        base_url="https://api.fireworks.ai/inference",
        default_model="accounts/fireworks/models/deepseek-r1",
        api_key_env="FIREWORKS_API_KEY",
    ),
    "deepseek": ProviderConfig(
        kind="openai_compatible",
        base_url="https://api.deepseek.com",
        default_model="deepseek-chat",
        api_key_env="DEEPSEEK_API_KEY",
    ),
    "xai": ProviderConfig(
        kind="openai_compatible",
        base_url="https://api.x.ai",
        default_model="grok-2-latest",
        api_key_env="XAI_API_KEY",
    ),
    "perplexity": ProviderConfig(
        kind="openai_compatible",
        base_url="https://api.perplexity.ai",
        default_model="sonar",
        api_key_env="PERPLEXITY_API_KEY",
    ),
    # Subscription providers use a user-managed local bridge (for example OpenClaw).
    "chatgpt-subscription": ProviderConfig(
        kind="openai_compatible",
        base_url="http://127.0.0.1:3030/v1",
        default_model="gpt-4o-mini",
        supports_api_key=False,
    ),
    "perplexity-subscription": ProviderConfig(
        kind="openai_compatible",
        base_url="http://127.0.0.1:3030/v1",
        default_model="sonar",
        supports_api_key=False,
    ),
    "ollama": ProviderConfig(
        kind="openai_compatible",
        base_url="http://127.0.0.1:11434",
        default_model="qwen2.5-coder:7b",
        supports_api_key=False,
        api_key_header="Authorization",
        api_key_prefix="Bearer ",
    ),
    # According to OnlySQ docs, this endpoint is OpenAI-compatible and can use key "openai" for quick start.
    "onlysq": ProviderConfig(
        kind="openai_compatible",
        base_url="https://api.onlysq.ru/ai/openai",
        default_model="gpt-4o-mini",
        api_key_env="ONLYSQ_API_KEY",
        default_api_key="openai",
    ),
}


def _merge_provider(base: ProviderConfig, override: ProviderConfig) -> ProviderConfig:
    base_data = base.model_dump()
    override_data = override.model_dump(exclude_unset=True)
    base_data.update({k: v for k, v in override_data.items() if v is not None})
    return ProviderConfig.model_validate(base_data)


def resolve_providers(config: AppConfig) -> dict[str, ResolvedProviderConfig]:
    merged: dict[str, ProviderConfig] = dict(PRESET_PROVIDERS)
    for provider_name, override in config.providers.items():
        if provider_name in merged:
            merged[provider_name] = _merge_provider(merged[provider_name], override)
        else:
            merged[provider_name] = override

    resolved: dict[str, ResolvedProviderConfig] = {}
    for name, item in merged.items():
        if not item.kind or not item.base_url or not item.default_model:
            continue
        oauth_data = item.oauth.model_dump(mode="json") if item.oauth else None
        resolved[name] = ResolvedProviderConfig(
            name=name,
            kind=item.kind,
            base_url=item.base_url,
            default_model=item.default_model,
            api_key_env=item.api_key_env,
            api_key_header=item.api_key_header or "Authorization",
            api_key_prefix=item.api_key_prefix or "",
            default_api_key=item.default_api_key,
            supports_api_key=item.supports_api_key,
            supports_oauth=item.supports_oauth,
            oauth=oauth_data,
            extra_headers=dict(item.extra_headers),
        )
    return resolved
