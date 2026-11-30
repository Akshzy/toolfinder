"""Application configuration loaded from environment variables.

Credentials never live in source code; everything is read from the
environment (optionally via a .env file at the repository root).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from dotenv import load_dotenv

load_dotenv()


def _env(name: str, default: str = "") -> str:
    value = os.environ.get(name)
    return value if value is not None else default


@dataclass
class Settings:
    # Database
    database_url: str = field(default_factory=lambda: _env(
        "DATABASE_URL", "postgresql://USER@localhost:5432/evidence_research"))
    database_pool_min: int = field(default_factory=lambda: int(_env("DATABASE_POOL_MIN", "1")))
    database_pool_max: int = field(default_factory=lambda: int(_env("DATABASE_POOL_MAX", "10")))

    # Deployment/runtime settings
    cors_origins: str = field(default_factory=lambda: _env(
        "CORS_ORIGINS", "http://localhost:3000,http://127.0.0.1:3000"))
    cache_dir: str = field(default_factory=lambda: _env(
        "CACHE_DIR", "/tmp/evidence-research-cache"))

    # LLM provider abstraction. When no provider is configured the engine
    # falls back to its deterministic evidence-extraction pipeline so the
    # research workflow still works end-to-end without fabricating content.
    llm_provider: str = field(default_factory=lambda: _env(
        "LLM_PROVIDER", "none").lower())
    llm_model: str = field(default_factory=lambda: _env("LLM_MODEL", ""))
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL", ""))
    llm_max_tokens: int = field(default_factory=lambda: int(_env("LLM_MAX_TOKENS", "2048")))
    llm_context_char_limit: int = field(default_factory=lambda: int(_env("LLM_CONTEXT_CHAR_LIMIT", "24000")))
    anthropic_api_key: str = field(default_factory=lambda: _env("ANTHROPIC_API_KEY"))
    openai_api_key: str = field(default_factory=lambda: _env("OPENAI_API_KEY"))

    # GitHub connector (never hard-code credentials; optional token only)
    github_token: str = field(default_factory=lambda: _env("GITHUB_TOKEN"))
    github_api_base: str = field(default_factory=lambda: _env(
        "GITHUB_API_BASE", "https://api.github.com"))

    # Connector reliability defaults
    http_timeout_seconds: float = field(default_factory=lambda: float(_env("HTTP_TIMEOUT_SECONDS", "20")))
    max_retries: int = field(default_factory=lambda: int(_env("CONNECTOR_MAX_RETRIES", "3")))
    retry_backoff_seconds: float = field(default_factory=lambda: float(_env("CONNECTOR_RETRY_BACKOFF", "1.5")))
    max_retry_wait_seconds: float = field(default_factory=lambda: float(_env("CONNECTOR_MAX_RETRY_WAIT", "20")))
    cache_ttl_seconds: int = field(default_factory=lambda: int(_env("CONNECTOR_CACHE_TTL", "3600")))
    task_concurrency: int = field(default_factory=lambda: int(_env("TASK_CONCURRENCY", "4")))

    # Research limits
    max_web_fetches_per_search: int = field(default_factory=lambda: int(_env("MAX_WEB_FETCHES_PER_SEARCH", "3")))
    max_github_repos_per_search: int = field(default_factory=lambda: int(_env("MAX_GITHUB_REPOS_PER_SEARCH", "2")))
    max_document_chars: int = field(default_factory=lambda: int(_env("MAX_DOCUMENT_CHARS", "20000")))


_settings: Settings | None = None


def get_settings() -> Settings:
    global _settings
    if _settings is None:
        _settings = Settings()
    return _settings


def reset_settings() -> Settings:
    global _settings
    _settings = Settings()
    return _settings

