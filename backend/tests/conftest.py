"""Shared fixtures for unit and PostgreSQL-backed end-to-end tests."""
from __future__ import annotations

import time

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app


@pytest.fixture(scope="session")
def _postgres():
    """Wait for the DATABASE_URL supplied by the developer or CI."""
    import psycopg
    from backend.app.config import get_settings

    deadline = time.monotonic() + 30
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            with psycopg.connect(get_settings().database_url, connect_timeout=3) as conn:
                conn.execute("SELECT 1")
            break
        except Exception as exc:  # noqa: BLE001
            last_error = exc
            time.sleep(1)
    else:
        raise RuntimeError("PostgreSQL is not available at DATABASE_URL") from last_error
    yield


@pytest.fixture
async def client():
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def wait_for_run(client: AsyncClient, run_id: str, timeout: float = 240) -> dict:
    """Poll the run until it reaches a terminal status."""
    deadline = time.monotonic() + timeout
    terminal = {"completed", "partial", "failed"}
    last = None
    while time.monotonic() < deadline:
        resp = await client.get(f"/api/runs/{run_id}")
        assert resp.status_code == 200, f"GET /api/runs failed: {resp.status_code} {resp.text[:200]}"
        data = resp.json()
        last = data
        if data["run"]["status"] in terminal:
            return data
        await _sleep(1.0)
    raise AssertionError(f"run {run_id} did not finish in {timeout}s (last={last and last['run']['status']})")


async def _sleep(seconds: float) -> None:
    import asyncio
    await asyncio.sleep(seconds)

