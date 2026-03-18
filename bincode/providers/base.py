from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator


@dataclass(slots=True)
class ProviderResult:
    content: str
    raw: dict[str, Any]


@dataclass(slots=True)
class ProviderModel:
    model_id: str
    display_name: str | None = None
    owned_by: str | None = None
    raw: dict[str, Any] | None = None


class ProviderError(RuntimeError):
    pass


class Provider:
    def chat(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> ProviderResult:
        raise NotImplementedError

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        model: str,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> Iterator[str]:
        result = self.chat(
            messages=messages,
            model=model,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            reasoning_summary=reasoning_summary,
        )
        if result.content:
            yield result.content

    def list_models(self) -> list[ProviderModel]:
        raise NotImplementedError
