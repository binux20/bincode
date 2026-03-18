from __future__ import annotations

from typing import Any

import httpx

from bincode.providers.base import Provider, ProviderError, ProviderModel, ProviderResult


class GeminiProvider(Provider):
    def __init__(
        self,
        base_url: str,
        api_key: str | None = None,
        access_token: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.access_token = access_token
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
        contents = [self._to_gemini_message(m) for m in messages if m.get("role") in {"user", "assistant"}]

        payload: dict[str, Any] = {"contents": contents}
        if system_chunks:
            payload["systemInstruction"] = {"parts": [{"text": "\n".join(system_chunks)}]}

        generation_cfg: dict[str, Any] = {}
        if temperature is not None:
            generation_cfg["temperature"] = temperature
        if max_tokens is not None:
            generation_cfg["maxOutputTokens"] = max_tokens
        if generation_cfg:
            payload["generationConfig"] = generation_cfg

        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
            url = f"{self.base_url}/models/{model}:generateContent"
        else:
            if not self.api_key:
                raise ProviderError("Gemini API key is missing.")
            url = f"{self.base_url}/models/{model}:generateContent?key={self.api_key}"

        try:
            response = httpx.post(url, json=payload, headers=headers, timeout=90)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ProviderError(f"Gemini API error [{exc.response.status_code}] {exc.response.text}") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Network error: {exc}") from exc

        data = response.json()
        text = self._extract_text(data)
        return ProviderResult(content=text, raw=data)

    def list_models(self) -> list[ProviderModel]:
        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self.access_token:
            headers["Authorization"] = f"Bearer {self.access_token}"
            url = f"{self.base_url}/models"
        else:
            if not self.api_key:
                raise ProviderError("Gemini API key is missing.")
            url = f"{self.base_url}/models?key={self.api_key}"

        try:
            response = httpx.get(url, headers=headers, timeout=60)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            raise ProviderError(f"Gemini models error [{exc.response.status_code}] {exc.response.text}") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Network error: {exc}") from exc

        data = response.json()
        items = data.get("models", [])
        if not isinstance(items, list):
            raise ProviderError("Invalid Gemini models response format")

        models: list[ProviderModel] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            name = item.get("name")
            if not isinstance(name, str) or not name:
                continue

            methods = item.get("supportedGenerationMethods")
            if isinstance(methods, list) and methods and "generateContent" not in methods:
                continue

            model_id = name.removeprefix("models/")
            display_name = item.get("displayName")
            models.append(
                ProviderModel(
                    model_id=model_id,
                    display_name=display_name if isinstance(display_name, str) else None,
                    owned_by="google",
                    raw=item,
                )
            )
        models.sort(key=lambda x: x.model_id.lower())
        return models

    @staticmethod
    def _to_gemini_message(message: dict[str, str]) -> dict[str, Any]:
        role = message.get("role", "user")
        if role == "assistant":
            g_role = "model"
        else:
            g_role = "user"
        return {"role": g_role, "parts": [{"text": message.get("content", "")}]}

    @staticmethod
    def _extract_text(data: dict[str, Any]) -> str:
        candidates = data.get("candidates")
        if not isinstance(candidates, list) or not candidates:
            raise ProviderError("Invalid Gemini response: missing candidates")
        content = candidates[0].get("content", {})
        parts = content.get("parts", [])
        if not isinstance(parts, list):
            return ""
        text_parts = [part.get("text", "") for part in parts if isinstance(part, dict)]
        return "\n".join([t for t in text_parts if t]).strip()
