"""Shared test fixtures: ensures PostgreSQL is running (starts it when
needed) and provides an async API client bound to the FastAPI app."""
from __future__ import annotations

import os
import socket
import subprocess
import time

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from backend.app.main import app


def _port_open(port: int = 5432, host: str = "127.0.0.1") -> bool:
    s = socket.socket()
    s.settimeout(2)
    try:
        s.connect((host, port))
        return True
    except Exception:  # noqa: BLE001
        return False
    finally:
        s.close()


def ensure_postgres() -> None:
    """Start PostgreSQL if it is not already accepting connections."""
    if _port_open():
        return
    pg_ctl = os.path.join("pgsql", "pgsql", "bin", "pg_ctl.exe")
    if not os.path.exists(pg_ctl):
        raise RuntimeError(f"pg_ctl not found at {pg_ctl}")
    subprocess.run(
        [pg_ctl, "-D", "pgsql_data", "-l", "server.log", "start"],
        timeout=90, capture_output=True)
    for _ in range(30):
        if _port_open():
            return
        time.sleep(1)
    raise RuntimeError("PostgreSQL could not be started")


def ensure_database() -> None:
    """Ensure the evidence_research database exists with UTF8 encoding."""
    import psycopg
    conninfo = "postgresql://USER@localhost:5432/postgres"
    with psycopg.connect(conninfo, autocommit=True) as conn:
        row = conn.execute(
            "SELECT 1 FROM pg_database WHERE datname='evidence_research'").fetchone()
        if not row:
            conn.execute(
                "CREATE DATABASE evidence_research ENCODING 'UTF8' "
                "TEMPLATE template0 OWNER \"USER\"")


@pytest.fixture(scope="session", autouse=True)
def _postgres():
    ensure_postgres()
    ensure_database()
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
