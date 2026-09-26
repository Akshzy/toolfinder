# Evidence-Driven AI Research Engine

A production-quality web application that accepts a natural-language research request and
autonomously investigates it across multiple sources (GitHub, Web), verifies the collected
evidence, and produces a traceable research briefing.

**Retrieved evidence — not the LLM's prior knowledge — is the source of truth.**

```
User Request
    ↓
Research Planning ──── deterministic planner (LLM optional, configurable)
    ↓
Task Graph ─────────── independent tasks execute in parallel
    ↓
GitHub / Web ───────── official GitHub API + web search/fetch connectors
    ↓
Evidence Collection ── normalized, deduplicated, ranked (hybrid retrieval)
    ↓
Context Engineering ── task-specific context with provenance
    ↓
Entity Resolution ──── clear matches merged; ambiguous entities never merged
    ↓
Claim Extraction ───── claim-level provenance (exact quote, source, document)
    ↓
Evidence Graph ─────── entity/claim/evidence/source relationships in PostgreSQL
    ↓
Claim Verification ─── supporting + contradictory evidence, verdicts
    ↓
AI Synthesis ───────── cited briefing from VERIFIED context only
```

## Repository layout

```
backend/            FastAPI + PostgreSQL engine (Python 3.14)
  app/
    config.py       environment-based configuration (no credentials in code)
    db.py           async psycopg3 pool, schema, migrations
    llm.py          LLM provider abstraction (anthropic/openai/none)
    embedding.py    deterministic hashing embeddings + cosine similarity
    connectors/     base (retry/rate-limit/cache) + GitHub + Web
    pipeline/       planner, context engine, entity resolution,
                    claim extraction, verification, synthesis
    orchestrator.py task graph execution, resume/retry, timeline (flight recorder)
    main.py         FastAPI routes
  tests/            unit tests + 7 end-to-end scenarios + persistence test
frontend/           Next.js 16 + TypeScript + Tailwind 4 UI
  src/app/          Research Home, Active Research, Final Briefing,
                    Evidence Explorer, Research Graph, Research Timeline,
                    Source Viewer
main.py             backend launcher
package.json        monorepo scripts (build/lint/typecheck/test/verify)
```

## Running

Requires PostgreSQL 14+ (binaries in `pgsql/`, data dir `pgsql_data/`).

```bash
# 1. start PostgreSQL (if not running)
pgsql/pgsql/bin/pg_ctl.exe -D pgsql_data -l server.log start

# 2. configure (see .env)
#    DATABASE_URL=postgresql://USER@localhost:5432/evidence_research

# 3. start the backend (port 8000)
venv/Scripts/python.exe main.py        # or: npm run backend

# 4. start the frontend (port 3000)
cd frontend && npm run dev             # or: npm run frontend
```

The database schema and default user are created automatically on first request.

## Verification

```bash
npm run verify     # typecheck + lint + build + backend tests (incl. 7 E2E scenarios)
```

The end-to-end tests exercise the real workflow through the FastAPI application:
authoritative sources, multi-source corroboration, contradictory sources, unavailable
sources (retry policy, no fabrication), ambiguous entities (never merged), multi-tool
(GitHub + Web, parallel execution), and failure → resume → complete.

## Design notes

- **No LLM required to run.** The LLM provider is configurable (`LLM_PROVIDER`); when no
  provider is configured, planning/claim extraction/synthesis run on deterministic,
  extraction-based paths — the pipeline still works end-to-end and never fabricates
  evidence or citations.
- **Search snippets are never treated as evidence.** Only fetched page content becomes
  sources/documents; search results are stored on the task record for transparency only.
- **pgvector**: the installed PostgreSQL 14.8 build has no pgvector extension available,
  so embeddings are stored as `REAL[]` and cosine similarity is computed in the retrieval
  layer behind a swappable abstraction. (Documented deviation — no Neo4j introduced.)
- **Reliability**: per-connector token-bucket rate limiting, exponential backoff honoring
  `Retry-After`, persistent TTL cache (`data/cache/`), graceful partial failure, bounded
  automatic retry of transient task failures (permanent failures such as 404 are not retried).
- **Observability**: every state transition, tool call, retry, error and verification is
  recorded in a chronological timeline (flight recorder) reconstructable per run.
