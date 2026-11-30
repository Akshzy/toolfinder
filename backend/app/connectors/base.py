"""Connector base class: retry policies, rate limiting, caching, timeouts.

All external access goes through connectors.  Connectors are read-only by
default; external write actions are not implemented and would require
explicit authorization.
"""
from __future__ import annotations

import abc
import asyncio
import random
import time
from typing import Any

import httpx

from backend.app.config import Settings

DEFAULT_USER_AGENT = "evidence-research-engine/0.1 (+research connector; read-only)"


class ConnectorError(Exception):
    """Permanent failure (e.g. resource not found). Not retried."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class RateLimitError(Exception):
    """Rate limit exhausted after retries."""

    def __init__(self, message: str, retry_after: float | None = None):
        super().__init__(message)
        self.retry_after = retry_after


class TransientError(Exception):
    """Temporary failure (network, 5xx). Retried with backoff."""


class _TokenBucket:
    """Simple async token bucket for per-connector rate limiting."""

    def __init__(self, rate_per_sec: float, burst: int = 1):
        self.rate = rate_per_sec
        self.burst = burst
        self.tokens = float(burst)
        self.updated = time.monotonic()
        self.lock = asyncio.Lock()

    async def acquire(self) -> None:
        async with self.lock:
            while True:
                now = time.monotonic()
                self.tokens = min(self.burst, self.tokens + (now - self.updated) * self.rate)
                self.updated = now
                if self.tokens >= 1:
                    self.tokens -= 1
                    return
                await asyncio.sleep(max(0.05, (1 - self.tokens) / self.rate))


class Connector(abc.ABC):
    name = "base"
    # per-connector rate limit (requests per second)
    rate_per_sec: float = 2.0

    def __init__(self, settings: Settings):
        self.settings = settings
        self.timeout = settings.http_timeout_seconds
        self.max_retries = settings.max_retries
        self.backoff = settings.retry_backoff_seconds
        self.max_retry_wait = settings.max_retry_wait_seconds
        self.cache_ttl = settings.cache_ttl_seconds
        self._cache: dict[str, tuple[float, Any]] = {}
        self._bucket = _TokenBucket(self.rate_per_sec)
        self.calls = 0
        self.retries = 0
        self.errors = 0

    # -- cache -------------------------------------------------------------
    def _disk_path(self, key: str):
        import hashlib, os
        cache_dir = os.path.join(self.settings.cache_dir, self.name)
        os.makedirs(cache_dir, exist_ok=True)
        return os.path.join(cache_dir, hashlib.sha1(key.encode("utf-8")).hexdigest())

    def _disk_get(self, key: str) -> Any | None:
        """Persistent cache (survives process restarts) — protects the
        rate-limited upstream APIs from repeated identical requests."""
        import json as _json, os
        path = self._disk_path(key)
        try:
            if not os.path.exists(path):
                return None
            import time as _time
            if _time.time() - os.path.getmtime(path) > self.cache_ttl:
                return None
            with open(path, encoding="utf-8") as fh:
                envelope = _json.load(fh)
            from httpx import Response, Headers
            resp = Response(status_code=envelope["status"],
                            headers=Headers(envelope.get("headers") or {}),
                            content=envelope.get("content", ""))
            return resp
        except Exception:  # noqa: BLE001
            return None

    def _disk_put(self, key: str, resp: httpx.Response) -> None:
        import json as _json
        try:
            envelope = {
                "status": resp.status_code,
                "headers": dict(resp.headers),
                "content": resp.text,
            }
            with open(self._disk_path(key), "w", encoding="utf-8") as fh:
                _json.dump(envelope, fh, ensure_ascii=False)
        except Exception:  # noqa: BLE001
            pass

    def _cache_get(self, key: str) -> Any | None:
        hit = self._cache.get(key)
        if hit and (time.monotonic() - hit[0]) < self.cache_ttl:
            return hit[1]
        if hit:
            self._cache.pop(key, None)
        disk = self._disk_get(key)
        if disk is not None:
            self._cache[key] = (time.monotonic(), disk)
            return disk
        return None

    def _cache_put(self, key: str, value: Any) -> None:
        self._cache[key] = (time.monotonic(), value)
        try:
            self._disk_put(key, value)
        except Exception:  # noqa: BLE001
            pass

    # -- HTTP with retry/backoff/rate-limit --------------------------------
    async def request(
        self,
        method: str,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        params: dict[str, Any] | None = None,
        cache_key: str | None = None,
    ) -> httpx.Response:
        """Perform an HTTP request with caching, rate limiting, exponential
        backoff on transient failures and Retry-After handling on 429/403."""
        if cache_key:
            cached = self._cache_get(cache_key)
            if cached is not None:
                return cached  # type: ignore[return-value]
        attempt = 0
        last_error: Exception | None = None
        while attempt <= self.max_retries:
            await self._bucket.acquire()
            self.calls += 1
            attempt += 1
            try:
                async with httpx.AsyncClient(
                    timeout=self.timeout, follow_redirects=True
                ) as client:
                    resp = await client.request(
                        method, url,
                        headers={"User-Agent": DEFAULT_USER_AGENT, **(headers or {})},
                        params=params,
                    )
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                self.retries += 1
                last_error = TransientError(f"network error: {exc}")
                await self._sleep_backoff(attempt)
                continue
            if resp.status_code in (429,) or (
                resp.status_code == 403 and "rate limit" in resp.text.lower()
            ):
                retry_after = None
                raw = resp.headers.get("retry-after")
                if raw and raw.isdigit():
                    retry_after = float(raw)
                wait = min(retry_after if retry_after else self.backoff * (2 ** attempt),
                           self.max_retry_wait)
                self.retries += 1
                last_error = RateLimitError(
                    f"{self.name} rate limited (HTTP {resp.status_code})", retry_after)
                await asyncio.sleep(wait)
                continue
            if resp.status_code in (404, 410):
                self.errors += 1
                raise ConnectorError(f"{self.name}: resource not found: {url}", status=404)
            if resp.status_code >= 500:
                self.retries += 1
                last_error = TransientError(f"server error {resp.status_code}")
                await self._sleep_backoff(attempt)
                continue
            if resp.status_code >= 400:
                self.errors += 1
                raise ConnectorError(
                    f"{self.name}: HTTP {resp.status_code} for {url}: {resp.text[:200]}",
                    status=resp.status_code,
                )
            if cache_key and self._cacheable(resp):
                self._cache_put(cache_key, resp)
            return resp
        self.errors += 1
        if isinstance(last_error, RateLimitError):
            raise last_error
        raise ConnectorError(
            f"{self.name}: failed after {attempt} attempts: {last_error}")

    async def _sleep_backoff(self, attempt: int) -> None:
        wait = min(self.backoff * (2 ** (attempt - 1)) * (1 + random.random() * 0.3),
                   self.max_retry_wait)
        await asyncio.sleep(wait)

    def _cacheable(self, resp: httpx.Response) -> bool:
        """Whether a successful response may be cached. Connectors override
        to avoid caching bot-challenge/throttling pages."""
        return True

    async def get_json(self, url: str, **kwargs: Any) -> Any:
        resp = await self.request("GET", url, **kwargs)
        try:
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            raise ConnectorError(f"{self.name}: invalid JSON from {url}: {exc}") from exc

    async def get_text(self, url: str, **kwargs: Any) -> str:
        resp = await self.request("GET", url, **kwargs)
        return resp.text

