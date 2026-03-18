from __future__ import annotations

from typing import Any

import httpx

from bincode.providers.base import Provider, ProviderError, ProviderModel, ProviderResult


class AnthropicProvider(Provider):
    def __init__(self, base_url: str, api_key: str, extra_headers: dict[str, str] | None = None) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.extra_headers = extra_headers or {}

    def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> ProviderResult:
        _ = (reasoning_effort, reasoning_summary)
        system_chunks = [m["content"] for m in messages if m.get("role") == "system"]
        clean_messages = [m for m in messages if m.get("role") in {"user", "assistant"}]

        payload: dict[str, Any] = {
            "model": model,
            "messages": clean_messages,
            "max_tokens": max_tokens or 1024,
        }
        if system_chunks:
            payload["system"] = "\n".join(system_chunks)
        if temperature is not None:
            payload["temperature"] = temperature

        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            **self.extra_headers,
        }
        url = f"{self.base_url}/messages"

        try:
            response = httpx.post(url, json=payload, headers=headers, timeout=90)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ProviderError(f"Anthropic API error [{exc.response.status_code}] {exc.response.text}") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Network error: {exc}") from exc

        data = response.json()
        content_blocks = data.get("content", [])
        text = []
        if isinstance(content_blocks, list):
            for block in content_blocks:
                if isinstance(block, dict) and block.get("type") == "text":
                    val = block.get("text")
                    if isinstance(val, str):
                        text.append(val)
        return ProviderResult(content="\n".join(text).strip(), raw=data)

    def list_models(self) -> list[ProviderModel]:
        headers = {
            "Content-Type": "application/json",
            "x-api-key": self.api_key,
            "anthropic-version": "2023-06-01",
            **self.extra_headers,
        }
        url = f"{self.base_url}/models"
        try:
            response = httpx.get(url, headers=headers, timeout=60)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ProviderError(f"Anthropic models error [{exc.response.status_code}] {exc.response.text}") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Network error: {exc}") from exc

        data = response.json()
        items = data.get("data", [])
        if not isinstance(items, list):
            raise ProviderError("Invalid Anthropic models response format")

        models: list[ProviderModel] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            model_id = item.get("id")
            if not isinstance(model_id, str) or not model_id:
                continue
            display_name = item.get("display_name")
            models.append(
                ProviderModel(
                    model_id=model_id,
                    display_name=display_name if isinstance(display_name, str) else None,
                    owned_by="anthropic",
                    raw=item,
                )
            )
        models.sort(key=lambda x: x.model_id.lower())
        return models
