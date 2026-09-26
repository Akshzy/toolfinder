"""Configurable LLM provider abstraction.

The system is never hard-coded around a single model provider.  Providers are
selected through configuration (LLM_PROVIDER).  When no provider is
configured, `get_provider()` returns None and the pipeline uses its
deterministic, extraction-based paths so the research workflow still runs
end-to-end without fabricating evidence.
"""
from __future__ import annotations

import abc
import time
from dataclasses import dataclass, field

import httpx

from backend.app.config import Settings


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    provider: str = ""


class LLMError(Exception):
    pass


class LLMProvider(abc.ABC):
    name: str = "base"

    @abc.abstractmethod
    async def complete(self, system: str, user: str, max_tokens: int | None = None) -> LLMResponse:
        ...


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, settings: Settings):
        if not settings.anthropic_api_key:
            raise LLMError("ANTHROPIC_API_KEY is not configured")
        self.api_key = settings.anthropic_api_key
        self.model = settings.llm_model or "claude-sonnet-4-5"
        self.max_tokens = settings.llm_max_tokens
        self.context_char_limit = settings.llm_context_char_limit

    async def complete(self, system: str, user: str, max_tokens: int | None = None) -> LLMResponse:
        started = time.monotonic()
        payload = {
            "model": self.model,
            "max_tokens": max_tokens or self.max_tokens,
            "system": system,
            "messages": [{"role": "user", "content": user[: self.context_char_limit]}],
        }
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                "https://api.anthropic.com/v1/messages",
                headers={
                    "x-api-key": self.api_key,
                    "anthropic-version": "2023-06-01",
                    "content-type": "application/json",
                },
                json=payload,
            )
        if resp.status_code != 200:
            raise LLMError(f"anthropic error {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        usage = data.get("usage", {}) or {}
        return LLMResponse(
            text="".join(block.get("text", "") for block in data.get("content", [])),
            model=data.get("model", self.model),
            input_tokens=usage.get("input_tokens", 0),
            output_tokens=usage.get("output_tokens", 0),
            latency_ms=int((time.monotonic() - started) * 1000),
            provider=self.name,
        )


class OpenAIProvider(LLMProvider):
    name = "openai"

    def __init__(self, settings: Settings):
        if not settings.openai_api_key:
            raise LLMError("OPENAI_API_KEY is not configured")
        self.api_key = settings.openai_api_key
        self.model = settings.llm_model or "gpt-4o-mini"
        self.max_tokens = settings.llm_max_tokens
        self.context_char_limit = settings.llm_context_char_limit

    async def complete(self, system: str, user: str, max_tokens: int | None = None) -> LLMResponse:
        started = time.monotonic()
        payload = {
            "model": self.model,
            "max_tokens": max_tokens or self.max_tokens,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user[: self.context_char_limit]},
            ],
        }
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": f"Bearer {self.api_key}",
                         "content-type": "application/json"},
                json=payload,
            )
        if resp.status_code != 200:
            raise LLMError(f"openai error {resp.status_code}: {resp.text[:300]}")
        data = resp.json()
        usage = data.get("usage", {}) or {}
        return LLMResponse(
            text=(data.get("choices") or [{}])[0].get("message", {}).get("content", ""),
            model=data.get("model", self.model),
            input_tokens=usage.get("prompt_tokens", 0),
            output_tokens=usage.get("completion_tokens", 0),
            latency_ms=int((time.monotonic() - started) * 1000),
            provider=self.name,
        )


def get_provider(settings: Settings) -> LLMProvider | None:
    """Return the configured provider, or None when the deterministic
    pipeline should be used.  Never raises."""
    try:
        if settings.llm_provider == "anthropic":
            return AnthropicProvider(settings)
        if settings.llm_provider == "openai":
            return OpenAIProvider(settings)
    except LLMError:
        return None
    return None
