from bincode.config import AppConfig, ProviderConfig
from bincode.providers.registry import resolve_providers


def test_onlysq_preset_exists():
    cfg = AppConfig()
    providers = resolve_providers(cfg)
    assert "onlysq" in providers
    assert providers["onlysq"].base_url == "https://api.onlysq.ru/ai/openai"


def test_user_override_provider_model():
    cfg = AppConfig(
        providers={
            "openrouter": ProviderConfig(default_model="anthropic/claude-3.5-sonnet"),
        }
    )
    providers = resolve_providers(cfg)
    assert providers["openrouter"].default_model == "anthropic/claude-3.5-sonnet"


def test_subscription_presets_exist():
    cfg = AppConfig()
    providers = resolve_providers(cfg)

    assert "gemini-subscription" in providers
    assert providers["gemini-subscription"].kind == "gemini"
    assert providers["gemini-subscription"].supports_oauth is True
    assert providers["gemini-subscription"].supports_api_key is False

    assert "chatgpt-subscription" in providers
    assert providers["chatgpt-subscription"].kind == "openai_compatible"
    assert providers["chatgpt-subscription"].supports_api_key is False

    assert "perplexity-subscription" in providers
    assert providers["perplexity-subscription"].kind == "openai_compatible"
    assert providers["perplexity-subscription"].supports_api_key is False

    assert "chatgpt-cli" in providers
    assert providers["chatgpt-cli"].kind == "codex_cli"
    assert providers["chatgpt-cli"].supports_api_key is False
