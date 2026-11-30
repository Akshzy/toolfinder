"""Async PostgreSQL access layer (psycopg3 + pool) and schema management.

Stores: users, research runs, tasks, sources, documents, entities, claims,
evidence, relationships, research state, verification results and the
timeline (flight recorder).
"""
from __future__ import annotations

import asyncio
import datetime
import uuid
from decimal import Decimal
from typing import Any

import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import AsyncConnectionPool

from backend.app.config import get_settings

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT NOT NULL DEFAULT 'anonymous',
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS research_runs (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID REFERENCES users(id),
  question TEXT NOT NULL,
  goal TEXT,
  status TEXT NOT NULL DEFAULT 'planning',
  progress JSONB NOT NULL DEFAULT '{}'::jsonb,
  briefing JSONB,
  error TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS tasks (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  title TEXT NOT NULL,
  detail JSONB NOT NULL DEFAULT '{}'::jsonb,
  status TEXT NOT NULL DEFAULT 'pending',
  result JSONB,
  error TEXT,
  attempts INTEGER NOT NULL DEFAULT 0,
  max_attempts INTEGER NOT NULL DEFAULT 3,
  depends_on TEXT[] NOT NULL DEFAULT '{}',
  seq INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  started_at TIMESTAMPTZ,
  finished_at TIMESTAMPTZ,
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sources (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  kind TEXT NOT NULL,
  url TEXT,
  title TEXT,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  reliability NUMERIC NOT NULL DEFAULT 0.5,
  fetched_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS documents (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  source_id UUID NOT NULL REFERENCES sources(id) ON DELETE CASCADE,
  content TEXT NOT NULL,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  embedding REAL[],
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS entities (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  canonical_name TEXT NOT NULL,
  type TEXT,
  aliases TEXT[] NOT NULL DEFAULT '{}',
  ambiguous BOOLEAN NOT NULL DEFAULT false,
  ambiguity_note TEXT,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  mention_count INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS claims (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  text TEXT NOT NULL,
  kind TEXT NOT NULL DEFAULT 'fact',
  source_id UUID REFERENCES sources(id),
  document_id UUID REFERENCES documents(id),
  quote TEXT,
  topic TEXT,
  section TEXT,
  fingerprint TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (run_id, fingerprint)
);

CREATE TABLE IF NOT EXISTS evidence (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  claim_id UUID REFERENCES claims(id) ON DELETE CASCADE,
  source_id UUID REFERENCES sources(id),
  document_id UUID REFERENCES documents(id),
  kind TEXT NOT NULL DEFAULT 'support',
  quote TEXT NOT NULL,
  strength NUMERIC NOT NULL DEFAULT 0.5,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS relationships (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  subject_type TEXT NOT NULL,
  subject_id UUID NOT NULL,
  predicate TEXT NOT NULL,
  object_type TEXT NOT NULL,
  object_id UUID NOT NULL,
  confidence NUMERIC NOT NULL DEFAULT 0.5,
  metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  UNIQUE (run_id, subject_id, predicate, object_id)
);

CREATE TABLE IF NOT EXISTS verification_results (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  claim_id UUID NOT NULL REFERENCES claims(id) ON DELETE CASCADE,
  verdict TEXT NOT NULL,
  confidence NUMERIC NOT NULL DEFAULT 0.5,
  supporting_evidence UUID[] NOT NULL DEFAULT '{}',
  contradicting_evidence UUID[] NOT NULL DEFAULT '{}',
  rationale TEXT,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS research_state (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  stage TEXT NOT NULL,
  state JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS timeline_events (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  run_id UUID NOT NULL REFERENCES research_runs(id) ON DELETE CASCADE,
  task_id UUID REFERENCES tasks(id) ON DELETE SET NULL,
  kind TEXT NOT NULL,
  message TEXT NOT NULL,
  data JSONB NOT NULL DEFAULT '{}'::jsonb,
  latency_ms INTEGER,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_tasks_run ON tasks(run_id);
CREATE INDEX IF NOT EXISTS idx_sources_run ON sources(run_id);
CREATE INDEX IF NOT EXISTS idx_documents_run ON documents(run_id);
CREATE INDEX IF NOT EXISTS idx_documents_source ON documents(source_id);
CREATE INDEX IF NOT EXISTS idx_entities_run ON entities(run_id);
CREATE INDEX IF NOT EXISTS idx_claims_run ON claims(run_id);
CREATE INDEX IF NOT EXISTS idx_evidence_run ON evidence(run_id);
CREATE INDEX IF NOT EXISTS idx_evidence_claim ON evidence(claim_id);
CREATE INDEX IF NOT EXISTS idx_relationships_run ON relationships(run_id);
CREATE INDEX IF NOT EXISTS idx_verification_run ON verification_results(run_id);
CREATE INDEX IF NOT EXISTS idx_timeline_run ON timeline_events(run_id);

-- forward migrations for pre-existing databases
ALTER TABLE claims ADD COLUMN IF NOT EXISTS section TEXT;
ALTER TABLE entities ADD COLUMN IF NOT EXISTS ambiguity_note TEXT;
ALTER TABLE sources ADD COLUMN IF NOT EXISTS reliability NUMERIC NOT NULL DEFAULT 0.5;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS embedding REAL[];
"""

_pool: AsyncConnectionPool | None = None
_pool_lock = asyncio.Lock()


async def get_pool() -> AsyncConnectionPool:
    """Lazily create and open the connection pool; ensures schema exists."""
    global _pool
    async with _pool_lock:
        if _pool is None or _pool.closed:
            settings = get_settings()
            conninfo = settings.database_url
            if "client_encoding" not in conninfo:
                # force UTF-8 so psycopg's JSON loader always receives valid
                # UTF-8 bytes (Windows servers default to WIN1252 clients)
                sep = "&" if "?" in conninfo else "?"
                conninfo = f"{conninfo}{sep}client_encoding=utf8"
            _pool = AsyncConnectionPool(
                conninfo,
                min_size=settings.database_pool_min,
                max_size=settings.database_pool_max,
                open=True,
                kwargs={"autocommit": True},
            )
            await _pool.wait()
            async with _pool.connection() as conn:
                await conn.execute(SCHEMA)
                # default anonymous user
                await conn.execute(
                    "INSERT INTO users (name) SELECT 'anonymous' "
                    "WHERE NOT EXISTS (SELECT 1 FROM users)")
        return _pool


async def close_pool() -> None:
    global _pool
    async with _pool_lock:
        if _pool is not None:
            await _pool.close()
            _pool = None


def J(value: Any) -> Jsonb:
    """Wrap a Python object for a JSONB column (JSON-safe: UUID, datetime,
    Decimal converted automatically)."""
    return Jsonb(_json_safe(value))


def _json_safe(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (datetime.datetime, datetime.date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


async def fetch_all(sql: str, params: tuple | list = ()) -> list[dict[str, Any]]:
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(sql, params)
            if cur.description is None:
                return []
            columns = [d.name for d in cur.description]
            rows = await cur.fetchall()
            return [dict(zip(columns, row)) for row in rows]


async def fetch_one(sql: str, params: tuple | list = ()) -> dict[str, Any] | None:
    rows = await fetch_all(sql, params)
    return rows[0] if rows else None


async def execute(sql: str, params: tuple | list = ()) -> str | None:
    """Execute a statement; returns the first column of a RETURNING row."""
    pool = await get_pool()
    async with pool.connection() as conn:
        async with conn.cursor() as cur:
            await cur.execute(sql, params)
            if cur.description is not None and cur.rowcount:
                row = await cur.fetchone()
                return row[0] if row else None
            return None

