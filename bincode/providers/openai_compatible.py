from __future__ import annotations

import json
import re
import time
from typing import Any, Iterator
from urllib.parse import urlparse

import httpx

from bincode.providers.base import Provider, ProviderError, ProviderModel, ProviderResult


class OpenAICompatibleProvider(Provider):
    def __init__(
        self,
        base_url: str,
        access_token: str | None,
        api_key_header: str = "Authorization",
        api_key_prefix: str = "Bearer ",
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.access_token = access_token
        self.api_key_header = api_key_header
        self.api_key_prefix = api_key_prefix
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
        payload: dict[str, Any] = {"model": model, "messages": messages}
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        if reasoning_summary:
            payload["reasoning_summary"] = reasoning_summary

        headers = self._build_headers()
        url = self._chat_url()
        try:
            response = self._post_with_retry(url, json=payload, headers=headers, timeout=90)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if self._should_use_onlysq_chat_fallback(exc.response.status_code):
                return self._chat_onlysq_fallback(payload, headers)
            detail = exc.response.text
            raise ProviderError(self._format_http_error("API request failed", exc.response.status_code, detail)) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Network error: {exc}") from exc

        data = response.json()
        content = self._extract_content(data)
        return ProviderResult(content=content, raw=data)

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> Iterator[str]:
        payload: dict[str, Any] = {"model": model, "messages": messages, "stream": True}
        if temperature is not None:
            payload["temperature"] = temperature
        if max_tokens is not None:
            payload["max_tokens"] = max_tokens
        if reasoning_effort:
            payload["reasoning_effort"] = reasoning_effort
        if reasoning_summary:
            payload["reasoning_summary"] = reasoning_summary

        headers = self._build_headers()
        headers["Accept"] = "text/event-stream"
        url = self._chat_url()
        try:
            with httpx.stream("POST", url, json=payload, headers=headers, timeout=90) as response:
                if response.status_code >= 400:
                    detail = response.read().decode("utf-8", errors="replace")
                    raise ProviderError(self._format_http_error("API request failed", response.status_code, detail))
                for line in response.iter_lines():
                    if not line:
                        continue
                    if isinstance(line, bytes):
                        line = line.decode("utf-8", errors="replace")
                    text = line.strip()
                    if not text.startswith("data:"):
                        continue
                    data_part = text[5:].strip()
                    if not data_part or data_part == "[DONE]":
                        continue
                    try:
                        data = json.loads(data_part)
                    except json.JSONDecodeError:
                        continue
                    chunk = self._extract_stream_chunk(data)
                    if chunk:
                        yield chunk
        except httpx.HTTPError as exc:
            raise ProviderError(f"Network error: {exc}") from exc

    def list_models(self) -> list[ProviderModel]:
        headers = self._build_headers()
        url = self._models_url()
        try:
            response = self._get_with_retry(url, headers=headers, timeout=60)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            if self._should_use_onlysq_models_fallback(exc.response.status_code):
                return self._list_models_onlysq(headers)
            detail = exc.response.text
            raise ProviderError(self._format_http_error("Model list request failed", exc.response.status_code, detail)) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Network error: {exc}") from exc

        data = response.json()
        return self._parse_models_payload(data)

    @staticmethod
    def _extract_content(data: dict[str, Any]) -> str:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            raise ProviderError("Invalid response format: missing choices")
        message = choices[0].get("message", {})
        content = message.get("content", "")
        if isinstance(content, str):
            return content
        if isinstance(content, list):
            text_parts: list[str] = []
            for item in content:
                if isinstance(item, dict):
                    txt = item.get("text")
                    if isinstance(txt, str):
                        text_parts.append(txt)
            return "\n".join(text_parts).strip()
        return str(content)

    @staticmethod
    def _extract_stream_chunk(data: dict[str, Any]) -> str:
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices:
            return ""
        first = choices[0]
        if not isinstance(first, dict):
            return ""
        delta = first.get("delta", {})
        if isinstance(delta, dict):
            content = delta.get("content")
            if isinstance(content, str):
                return content
            if isinstance(content, list):
                text_parts: list[str] = []
                for item in content:
                    if isinstance(item, dict):
                        txt = item.get("text") or item.get("content")
                        if isinstance(txt, str):
                            text_parts.append(txt)
                return "".join(text_parts)
            reasoning = delta.get("reasoning_content")
            if isinstance(reasoning, str):
                return reasoning
        message = first.get("message", {})
        if isinstance(message, dict):
            content = message.get("content")
            if isinstance(content, str):
                return content
        return ""

    def _build_headers(self) -> dict[str, str]:
        headers = {"Content-Type": "application/json", **self.extra_headers}
        if self.access_token:
            auth_value = f"{self.api_key_prefix}{self.access_token}" if self.api_key_prefix else self.access_token
            headers[self.api_key_header] = auth_value
        return headers

    def _chat_url(self) -> str:
        if self._is_onlysq():
            # OnlySQ works on /chat/completions (without /v1).
            return f"{self.base_url}/chat/completions"
        return f"{self.base_url}/v1/chat/completions"

    def _models_url(self) -> str:
        if self._is_onlysq():
            # OnlySQ model catalog is served at /ai/models.
            return self._onlysq_models_url()
        return f"{self.base_url}/v1/models"

    def _should_use_onlysq_chat_fallback(self, status_code: int) -> bool:
        # Main URL for OnlySQ already points to /chat/completions.
        # Repeating the same request as a "fallback" only duplicates traffic.
        return False

    def _chat_onlysq_fallback(self, payload: dict[str, Any], headers: dict[str, str]) -> ProviderResult:
        url = f"{self.base_url}/chat/completions"
        try:
            response = self._post_with_retry(url, json=payload, headers=headers, timeout=90)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text
            raise ProviderError(self._format_http_error("API request failed", exc.response.status_code, detail)) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Network error: {exc}") from exc
        data = response.json()
        content = self._extract_content(data)
        return ProviderResult(content=content, raw=data)

    def _should_use_onlysq_models_fallback(self, status_code: int) -> bool:
        # Main URL for OnlySQ models is already /ai/models.
        # Repeating the same request as a "fallback" only duplicates traffic.
        return False

    def _list_models_onlysq(self, headers: dict[str, str]) -> list[ProviderModel]:
        url = self._onlysq_models_url()
        try:
            response = self._get_with_retry(url, headers=headers, timeout=60)
            response.raise_for_status()
        except httpx.HTTPStatusError as exc:
            detail = exc.response.text
            raise ProviderError(self._format_http_error("OnlySQ model list request failed", exc.response.status_code, detail)) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Network error: {exc}") from exc
        return self._parse_models_payload(response.json())

    def _parse_models_payload(self, payload: Any) -> list[ProviderModel]:
        seen: set[str] = set()
        result: list[ProviderModel] = []
        for model in self._extract_models(payload, owner_hint=None):
            key = model.model_id.lower()
            if key in seen:
                continue
            seen.add(key)
            result.append(model)
        result.sort(key=lambda x: x.model_id.lower())
        return result

    def _extract_models(self, payload: Any, owner_hint: str | None) -> list[ProviderModel]:
        models: list[ProviderModel] = []
        if isinstance(payload, str):
            text = payload.strip()
            if not text:
                return models
            if owner_hint and self._is_ignored_meta_key(owner_hint):
                return models
            if owner_hint and self._is_probable_model_key(owner_hint):
                if self._is_probable_model_key(text):
                    models.append(ProviderModel(model_id=text, owned_by=owner_hint))
                    return models
                display = text if text != owner_hint else None
                models.append(ProviderModel(model_id=owner_hint, display_name=display))
                return models
            models.append(ProviderModel(model_id=text, owned_by=owner_hint))
            return models

        if isinstance(payload, list):
            for item in payload:
                models.extend(self._extract_models(item, owner_hint))
            return models

        if not isinstance(payload, dict):
            return models

        model_id = self._extract_model_id(payload)
        if not model_id and owner_hint and self._is_probable_model_key(owner_hint) and self._looks_like_model_meta(payload):
            model_id = owner_hint
        if not model_id and not owner_hint:
            name_value = payload.get("name")
            if isinstance(name_value, str):
                name_text = name_value.strip()
                if name_text:
                    model_id = name_text

        if model_id:
            owner = self._extract_owner(payload)
            if not owner and owner_hint and owner_hint != model_id and not self._is_ignored_meta_key(owner_hint):
                owner = owner_hint
            models.append(
                ProviderModel(
                    model_id=model_id,
                    display_name=self._extract_display_name(payload, model_id),
                    owned_by=owner,
                    raw=payload,
                )
            )
            return models

        for key, value in payload.items():
            next_owner = owner_hint
            if isinstance(key, str) and key not in {"data", "models", "items", "result", "results"}:
                next_owner = key
            if isinstance(value, (list, dict, str)):
                models.extend(self._extract_models(value, next_owner))
        return models

    @staticmethod
    def _extract_model_id(item: dict[str, Any]) -> str | None:
        for key in ("id", "model", "slug"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    @staticmethod
    def _extract_display_name(item: dict[str, Any], model_id: str) -> str | None:
        for key in ("display_name", "displayName", "title", "name"):
            value = item.get(key)
            if isinstance(value, str):
                text = value.strip()
                if text and text != model_id:
                    return text
        return None

    @staticmethod
    def _extract_owner(item: dict[str, Any]) -> str | None:
        for key in ("owned_by", "provider", "vendor", "company", "owner"):
            value = item.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
        return None

    @staticmethod
    def _looks_like_model_meta(item: dict[str, Any]) -> bool:
        meta_keys = {
            "name",
            "display_name",
            "displayName",
            "description",
            "context",
            "max_tokens",
            "input_price",
            "output_price",
            "vision",
            "tools",
            "category",
            "owner",
            "provider",
        }
        return any(k in item for k in meta_keys)

    @staticmethod
    def _is_ignored_meta_key(key: str) -> bool:
        return key.lower() in {
            "api-version",
            "version",
            "updated_at",
            "updated",
            "timestamp",
            "status",
            "message",
            "ok",
            "success",
        }

    @classmethod
    def _is_probable_model_key(cls, key: str) -> bool:
        key = key.strip()
        if not key or cls._is_ignored_meta_key(key):
            return False
        if key in {"data", "models", "items", "result", "results"}:
            return False
        return bool(re.fullmatch(r"[a-z0-9][a-z0-9._:-]*", key, flags=re.IGNORECASE))

    def _onlysq_models_url(self) -> str:
        marker = "/ai/openai"
        idx = self.base_url.lower().find(marker)
        if idx != -1:
            return f"{self.base_url[:idx]}/ai/models"
        parsed = urlparse(self.base_url)
        return f"{parsed.scheme}://{parsed.netloc}/ai/models"

    def _is_onlysq(self) -> bool:
        return "api.onlysq.ru/ai/openai" in self.base_url.lower()

    def _post_with_retry(self, url: str, *, json: dict[str, Any], headers: dict[str, str], timeout: int) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                return httpx.post(url, json=json, headers=headers, timeout=timeout)
            except httpx.HTTPError as exc:
                last_exc = exc
                if not self._is_retryable_network_error(exc) or attempt >= 3:
                    raise
                time.sleep(0.6 * attempt)
        if last_exc:
            raise last_exc
        raise RuntimeError("unreachable")

    def _get_with_retry(self, url: str, *, headers: dict[str, str], timeout: int) -> httpx.Response:
        last_exc: Exception | None = None
        for attempt in range(1, 4):
            try:
                return httpx.get(url, headers=headers, timeout=timeout)
            except httpx.HTTPError as exc:
                last_exc = exc
                if not self._is_retryable_network_error(exc) or attempt >= 3:
                    raise
                time.sleep(0.6 * attempt)
        if last_exc:
            raise last_exc
        raise RuntimeError("unreachable")

    @staticmethod
    def _is_retryable_network_error(exc: Exception) -> bool:
        text = str(exc).lower()
        return any(
            token in text
            for token in (
                "unexpected eof",
                "connection reset",
                "connection aborted",
                "temporarily unavailable",
                "timed out",
                "timeout",
                "tlsv1",
                "ssl",
            )
        )

    def _format_http_error(self, prefix: str, status_code: int, detail: str) -> str:
        text = f"{prefix} [{status_code}] {detail}"
        if self._is_onlysq() and status_code == 401 and "Incorrect API key provided" in detail:
            text += (
                "\nHint: set a valid OnlySQ key from https://my.onlysq.ru "
                "or clear it to use fallback key 'openai': "
                "py -m bincode auth clear-api-key onlysq"
            )
        if self._is_onlysq() and status_code == 403 and "OpenAI key is disabled" in detail:
            text += (
                "\nHint: set your personal OnlySQ key: "
                "py -m bincode auth set-api-key onlysq"
            )
        if status_code == 429:
            text += (
                "\nHint: rate limit reached. Wait and retry, reduce request frequency, "
                "or switch to another model/provider."
            )
        return text




