from __future__ import annotations

from bincode.providers.openai_compatible import OpenAICompatibleProvider


class OpenAIProvider(OpenAICompatibleProvider):
    """OpenAI currently uses chat-completions compatible semantics."""

