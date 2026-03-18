from bincode.providers.openai_compatible import OpenAICompatibleProvider


def test_onlysq_mapping_uses_slug_as_model_id():
    provider = OpenAICompatibleProvider(base_url="https://api.onlysq.ru/ai/openai", access_token="x")
    payload = {
        "api-version": "4.2.1",
        "claude-sonnet-4-5": {"name": "Claude Sonnet 4 5"},
        "gpt-4o-mini": {"name": "Gpt 4O Mini"},
    }

    models = provider._parse_models_payload(payload)
    ids = [m.model_id for m in models]

    assert "claude-sonnet-4-5" in ids
    assert "gpt-4o-mini" in ids
    assert "4.2.1" not in ids


def test_onlysq_prefers_slug_over_name_when_owner_hint_present():
    provider = OpenAICompatibleProvider(base_url="https://api.onlysq.ru/ai/openai", access_token="x")
    payload = {"gpt-4o-mini": {"name": "Gpt 4O Mini"}}

    models = provider._parse_models_payload(payload)
    assert len(models) == 1
    assert models[0].model_id == "gpt-4o-mini"
    assert models[0].display_name == "Gpt 4O Mini"
