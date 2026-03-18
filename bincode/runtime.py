from __future__ import annotations

import os
import threading
import time
from collections import deque
from typing import Iterator

from dotenv import load_dotenv

from bincode.auth.oauth import OAuthManager
from bincode.config import AppConfig, OAuthConfig, OAuthToken, ProviderConfig, load_config, save_config
from bincode.providers.anthropic import AnthropicProvider
from bincode.providers.base import Provider, ProviderError, ProviderModel
from bincode.providers.codex_cli import CodexCLIProvider
from bincode.providers.google_gemini import GeminiProvider
from bincode.providers.openai_compatible import OpenAICompatibleProvider
from bincode.providers.openai_native import OpenAIProvider
from bincode.providers.registry import ResolvedProviderConfig, resolve_providers
from bincode.secrets import SecretStore


class _RateLimitedKeyPool:
    def __init__(self, per_key_limit: int, window_seconds: float) -> None:
        self.per_key_limit = max(1, per_key_limit)
        # Keep slight buffer to avoid edge 429 on exact minute boundaries.
        self.window_seconds = max(1.0, window_seconds)
        self._lock = threading.Lock()
        self._keys: tuple[str, ...] = ()
        self._usage: dict[str, deque[float]] = {}
        self._cooldown_until: dict[str, float] = {}
        self._next_index = 0

    def configure(self, keys: list[str]) -> None:
        normalized: list[str] = []
        seen: set[str] = set()
        for key in keys:
            text = key.strip()
            if not text or text in seen:
                continue
            normalized.append(text)
            seen.add(text)
        snapshot = tuple(normalized)
        with self._lock:
            if snapshot == self._keys:
                return
            self._keys = snapshot
            self._usage = {key: self._usage.get(key, deque()) for key in snapshot}
            self._cooldown_until = {key: self._cooldown_until.get(key, 0.0) for key in snapshot}
            self._next_index = 0

    def acquire(self) -> str:
        while True:
            with self._lock:
                if not self._keys:
                    raise ProviderError("No API keys configured in the pool.")
                now = time.monotonic()
                wait_for = self._cleanup_and_pick(now)
                if wait_for == -1:
                    return self._take_slot(now)
                if wait_for <= 0:
                    continue
            time.sleep(wait_for)

    def _cleanup_and_pick(self, now: float) -> float:
        wait_candidates: list[float] = []
        for key in self._keys:
            cooldown_until = self._cooldown_until.get(key, 0.0)
            if now < cooldown_until:
                wait_candidates.append(max(0.05, cooldown_until - now))
                continue
            q = self._usage.setdefault(key, deque())
            while q and now - q[0] >= self.window_seconds:
                q.popleft()
            if len(q) < self.per_key_limit:
                return -1
            wait_candidates.append(max(0.05, self.window_seconds - (now - q[0])))
        return min(wait_candidates) if wait_candidates else 0.1

    def _take_slot(self, now: float) -> str:
        n = len(self._keys)
        for offset in range(n):
            idx = (self._next_index + offset) % n
            key = self._keys[idx]
            q = self._usage.setdefault(key, deque())
            if len(q) < self.per_key_limit:
                q.append(now)
                self._next_index = (idx + 1) % n
                return key
        return self._keys[0]

    def mark_rate_limited(self, key: str, cooldown_seconds: float) -> None:
        with self._lock:
            if key not in self._keys:
                return
            until = time.monotonic() + max(1.0, cooldown_seconds)
            prev = self._cooldown_until.get(key, 0.0)
            self._cooldown_until[key] = until if until > prev else prev


class BincodeRuntime:
    def __init__(self, app_config: AppConfig | None = None) -> None:
        load_dotenv()
        self.config = app_config or load_config()
        self.secret_store = SecretStore()
        self.oauth_manager = OAuthManager()
        self._key_pools: dict[str, _RateLimitedKeyPool] = {}
        self._last_api_key_by_provider: dict[str, str] = {}

    def list_providers(self) -> dict[str, ResolvedProviderConfig]:
        return resolve_providers(self.config)

    def resolve_provider(self, provider_name: str | None = None) -> tuple[str, ResolvedProviderConfig]:
        providers = self.list_providers()
        selected = provider_name or self.config.default_provider
        if selected not in providers:
            supported = ", ".join(sorted(providers))
            raise ProviderError(f"Provider '{selected}' is not configured. Available: {supported}")
        return selected, providers[selected]

    def chat(
        self,
        prompt: str,
        provider_name: str | None = None,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> str:
        selected, conf = self.resolve_provider(provider_name)
        chosen_model = model or conf.default_model

        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        return self._chat_with_retries(
            provider_name=selected,
            conf=conf,
            messages=messages,
            model=chosen_model,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            reasoning_summary=reasoning_summary,
        )

    def chat_stream(
        self,
        prompt: str,
        provider_name: str | None = None,
        model: str | None = None,
        system_prompt: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> Iterator[str]:
        selected, conf = self.resolve_provider(provider_name)
        chosen_model = model or conf.default_model

        messages: list[dict[str, str]] = []
        if system_prompt:
            messages.append({"role": "system", "content": system_prompt})
        messages.append({"role": "user", "content": prompt})
        yield from self._chat_stream_with_retries(
            provider_name=selected,
            conf=conf,
            messages=messages,
            model=chosen_model,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            reasoning_summary=reasoning_summary,
        )

    def chat_messages(
        self,
        messages: list[dict[str, str]],
        provider_name: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> str:
        selected, conf = self.resolve_provider(provider_name)
        chosen_model = model or conf.default_model
        return self._chat_with_retries(
            provider_name=selected,
            conf=conf,
            messages=messages,
            model=chosen_model,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            reasoning_summary=reasoning_summary,
        )

    def chat_messages_stream(
        self,
        messages: list[dict[str, str]],
        provider_name: str | None = None,
        model: str | None = None,
        temperature: float | None = None,
        max_tokens: int | None = None,
        reasoning_effort: str | None = None,
        reasoning_summary: str | None = None,
    ) -> Iterator[str]:
        selected, conf = self.resolve_provider(provider_name)
        chosen_model = model or conf.default_model
        yield from self._chat_stream_with_retries(
            provider_name=selected,
            conf=conf,
            messages=messages,
            model=chosen_model,
            temperature=temperature,
            max_tokens=max_tokens,
            reasoning_effort=reasoning_effort,
            reasoning_summary=reasoning_summary,
        )

    def _chat_with_retries(
        self,
        *,
        provider_name: str,
        conf: ResolvedProviderConfig,
        messages: list[dict[str, str]],
        model: str | None,
        temperature: float | None,
        max_tokens: int | None,
        reasoning_effort: str | None,
        reasoning_summary: str | None,
    ) -> str:
        attempts = self._max_chat_attempts(provider_name=provider_name, conf=conf)
        for attempt in range(1, attempts + 1):
            provider = self._build_provider(provider_name, conf)
            try:
                result = provider.chat(
                    messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    reasoning_effort=reasoning_effort,
                    reasoning_summary=reasoning_summary,
                )
                return result.content
            except ProviderError as exc:
                if self._should_retry_rate_limit(provider_name, exc) and attempt < attempts:
                    self._mark_current_key_rate_limited(provider_name, cooldown_seconds=60.0)
                    continue
                raise
        raise ProviderError("Max retry attempts reached.")

    def _chat_stream_with_retries(
        self,
        *,
        provider_name: str,
        conf: ResolvedProviderConfig,
        messages: list[dict[str, str]],
        model: str | None,
        temperature: float | None,
        max_tokens: int | None,
        reasoning_effort: str | None,
        reasoning_summary: str | None,
    ) -> Iterator[str]:
        attempts = self._max_chat_attempts(provider_name=provider_name, conf=conf)
        for attempt in range(1, attempts + 1):
            provider = self._build_provider(provider_name, conf)
            produced = False
            try:
                for chunk in provider.chat_stream(
                    messages,
                    model=model,
                    temperature=temperature,
                    max_tokens=max_tokens,
                    reasoning_effort=reasoning_effort,
                    reasoning_summary=reasoning_summary,
                ):
                    produced = True
                    yield chunk
                return
            except ProviderError as exc:
                if (not produced) and self._should_retry_rate_limit(provider_name, exc) and attempt < attempts:
                    self._mark_current_key_rate_limited(provider_name, cooldown_seconds=60.0)
                    continue
                raise
        raise ProviderError("Max retry attempts reached.")

    def list_models(self, provider_name: str | None = None) -> tuple[str, list[ProviderModel], str]:
        selected, conf = self.resolve_provider(provider_name)
        provider = self._build_provider(selected, conf)
        models = provider.list_models()
        return selected, models, conf.default_model

    def set_default_model(self, provider_name: str, model: str) -> None:
        selected, conf = self.resolve_provider(provider_name)
        current = self.config.providers.get(selected)
        if current is None:
            self.config.providers[selected] = ProviderConfig(
                kind=conf.kind,
                base_url=conf.base_url,
                default_model=model,
                api_key_env=conf.api_key_env,
                api_key_header=conf.api_key_header,
                api_key_prefix=conf.api_key_prefix,
                supports_api_key=conf.supports_api_key,
                supports_oauth=conf.supports_oauth,
                extra_headers=conf.extra_headers,
            )
        else:
            current.default_model = model
        save_config(self.config)

    def _build_provider(self, provider_name: str, conf: ResolvedProviderConfig) -> Provider:
        oauth_token = self._get_oauth_access_token(provider_name, conf)
        api_key = oauth_token or self._get_api_key(provider_name, conf)

        if conf.kind == "openai_compatible":
            if conf.supports_api_key and not api_key:
                raise ProviderError(self._missing_auth_message(provider_name, conf))
            return OpenAICompatibleProvider(
                base_url=conf.base_url,
                access_token=api_key,
                api_key_header=conf.api_key_header,
                api_key_prefix=conf.api_key_prefix,
                extra_headers=conf.extra_headers,
            )

        if conf.kind == "openai":
            if not api_key:
                raise ProviderError(self._missing_auth_message(provider_name, conf))
            return OpenAIProvider(
                base_url=conf.base_url,
                access_token=api_key,
                api_key_header=conf.api_key_header,
                api_key_prefix=conf.api_key_prefix,
                extra_headers=conf.extra_headers,
            )

        if conf.kind == "anthropic":
            if not api_key:
                raise ProviderError(self._missing_auth_message(provider_name, conf))
            return AnthropicProvider(base_url=conf.base_url, api_key=api_key, extra_headers=conf.extra_headers)

        if conf.kind == "gemini":
            if not oauth_token and not api_key:
                raise ProviderError(self._missing_auth_message(provider_name, conf))
            return GeminiProvider(
                base_url=conf.base_url,
                api_key=None if oauth_token else api_key,
                access_token=oauth_token,
                extra_headers=conf.extra_headers,
            )

        if conf.kind == "codex_cli":
            return CodexCLIProvider(default_model=conf.default_model)

        raise ProviderError(f"Unsupported provider kind '{conf.kind}' for '{provider_name}'")

    def _get_api_key(self, provider_name: str, conf: ResolvedProviderConfig) -> str | None:
        if not conf.supports_api_key:
            return None
        if provider_name == "onlysq":
            return self._get_onlysq_api_key(conf)
        key = self._get_single_api_key(provider_name=provider_name, conf=conf)
        if key:
            self._last_api_key_by_provider[provider_name] = key
        return key

    def _get_single_api_key(self, provider_name: str, conf: ResolvedProviderConfig) -> str | None:
        from_store = self.secret_store.get_secret(f"{provider_name}:api_key")
        if from_store:
            return from_store
        if conf.api_key_env:
            from_env = os.getenv(conf.api_key_env)
            if from_env:
                return from_env
        if conf.default_api_key:
            return conf.default_api_key
        return None

    def _get_onlysq_api_key(self, conf: ResolvedProviderConfig) -> str | None:
        keys = self._resolve_onlysq_keys(conf)
        if not keys:
            return None
        pool = self._get_onlysq_pool(keys)
        selected_key = pool.acquire()
        self._last_api_key_by_provider["onlysq"] = selected_key
        return selected_key

    def _resolve_onlysq_keys(self, conf: ResolvedProviderConfig) -> list[str]:
        keys = self.secret_store.get_secret_list("onlysq:api_keys")
        if keys:
            return keys
        single = self.secret_store.get_secret("onlysq:api_key")
        if single:
            return [single]
        if conf.api_key_env:
            from_env = os.getenv(conf.api_key_env)
            if from_env:
                return [from_env]
        if conf.default_api_key:
            return [conf.default_api_key]
        return []

    def _get_onlysq_pool(self, keys: list[str]) -> _RateLimitedKeyPool:
        pool = self._key_pools.get("onlysq")
        if pool is None:
            # 3 req/min per key is typical for OnlySQ tiers.
            pool = _RateLimitedKeyPool(per_key_limit=3, window_seconds=60.5)
            self._key_pools["onlysq"] = pool
        pool.configure(keys)
        return pool

    def _max_chat_attempts(self, *, provider_name: str, conf: ResolvedProviderConfig) -> int:
        if provider_name != "onlysq":
            return 1
        key_count = len(self._resolve_onlysq_keys(conf))
        return max(1, key_count + 2)

    @staticmethod
    def _should_retry_rate_limit(provider_name: str, exc: ProviderError) -> bool:
        if provider_name != "onlysq":
            return False
        text = str(exc).lower()
        return "[429]" in text or "rate limit" in text or "too many requests" in text

    def _mark_current_key_rate_limited(self, provider_name: str, cooldown_seconds: float) -> None:
        if provider_name != "onlysq":
            return
        key = self._last_api_key_by_provider.get(provider_name)
        if not key:
            return
        pool = self._key_pools.get(provider_name)
        if pool is None:
            return
        pool.mark_rate_limited(key, cooldown_seconds=cooldown_seconds)

    def _get_oauth_access_token(self, provider_name: str, conf: ResolvedProviderConfig) -> str | None:
        if not conf.supports_oauth or not conf.oauth:
            return None

        oauth_conf = OAuthConfig.model_validate(conf.oauth)
        token = oauth_conf.token
        if not token:
            return None

        if self._token_expired(token) and token.refresh_token:
            refreshed = self.oauth_manager.refresh(oauth_conf, token.refresh_token)
            self._persist_oauth_token(provider_name, refreshed)
            return refreshed.access_token
        return token.access_token

    @staticmethod
    def _token_expired(token: OAuthToken, grace_seconds: int = 60) -> bool:
        if token.expires_at is None:
            return False
        return time.time() + grace_seconds >= token.expires_at

    def _persist_oauth_token(self, provider_name: str, token: OAuthToken) -> None:
        if provider_name not in self.config.providers:
            self.config.providers[provider_name] = self._provider_overlay(provider_name)
        cfg = self.config.providers[provider_name]
        if not cfg.oauth:
            return
        cfg.oauth.token = token
        save_config(self.config)

    def _provider_overlay(self, provider_name: str):
        all_items = resolve_providers(self.config)
        existing = all_items.get(provider_name)
        if not existing:
            raise ProviderError(f"Provider '{provider_name}' not found.")

        return ProviderConfig(
            kind=existing.kind, base_url=existing.base_url, default_model=existing.default_model, supports_oauth=True
        )

    @staticmethod
    def _missing_auth_message(provider_name: str, conf: ResolvedProviderConfig) -> str:
        oauth_hint = (
            f"run: bincode auth subscription-login {provider_name} "
            f"(or py -m bincode auth subscription-login {provider_name})"
        )
        if conf.supports_oauth and not conf.supports_api_key:
            return f"Missing auth for provider '{provider_name}'. Use OAuth: {oauth_hint}"

        env_hint = conf.api_key_env or "PROVIDER_API_KEY"
        api_hint = (
            f"set env {env_hint} or run: bincode auth set-api-key {provider_name} "
            f"(or py -m bincode auth set-api-key {provider_name})"
        )
        if conf.supports_oauth:
            return f"Missing auth for provider '{provider_name}'. Use OAuth ({oauth_hint}) or API key ({api_hint})."
        return f"Missing auth for provider '{provider_name}'. {api_hint}"
