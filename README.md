# Evidence

**Check a GitHub project before you use it, with a briefing that shows where each finding came from.**

Say you’re about to add FastAPI to a project and want to check its license. Ask **“What is FastAPI, and what license does it use?”** Evidence reports **MIT** and lets you open the GitHub source behind that finding. [See the completed example](https://ai-search-engine-five.vercel.app/runs/874e86e8-78e9-4951-846b-fabdbaf53066/briefing).

Use Evidence when you’d otherwise open a repo, its docs, and its release notes in separate tabs and piece the answers together. **Google** is handy for finding a page. **ChatGPT or Perplexity** can help with broad questions. **Evidence** is built for inspecting the sources behind a specific open-source project, one finding at a time.

The strongest questions name a public GitHub repo and ask about its license, releases, or repository activity. General-history questions depend on web search, and the app has no dedicated academic-paper search. If it finds no usable sources, it can’t produce a briefing.

**[Try the live demo](https://ai-search-engine-five.vercel.app/)** · No AI API key required. Demo history is shared, so use public questions only.

## What can I check?

- **Can I use it?** Find the license and open the source to read the terms.
- **Is it still active?** Look at recent commits and releases for signs of ongoing work.
- **What’s new?** Find the latest release notes and see what changed.

## How to use Evidence

1. Open the [live demo](https://ai-search-engine-five.vercel.app/).
2. Enter a question and select **Check project**. Include the GitHub repo name when possible, such as `fastapi/fastapi`. You can also select a question card, then swap in the project you want to check.
3. Open **Final briefing** to read the summary and findings. The page updates automatically while research runs.
4. Follow a citation to inspect the source, or open **Evidence explorer** to see how individual claims are supported.

A **partial** result means some sources could not be collected. You can still read the findings and check the available citations.

## Looking for a tool? Ask Evidence

[Open Evidence](https://ai-search-engine-five.vercel.app/), describe what you want to do, and select **Check project**. For example: **“Find a tool that copies text from photos on my Mac.”** [See a real search result](https://ai-search-engine-five.vercel.app/runs/607a0abe-823f-4b9f-9400-993bdb45f3f3/briefing), which includes a macOS command-line OCR tool. If you need a point-and-click app, say so and check the project’s installation instructions before choosing.

Try **“Find a Mac app that turns pictures into words.”** Evidence can search GitHub for OCR projects even if you don't use the term OCR. It recognizes common OCR requests in English, Malayalam (including mixed Malayalam-English), Hindi, and Spanish. The interface and briefings are still in English.

Different wording can lead to the same search. For example, “How do I copy the writing from a photograph on my Mac?” and “Find an OCR app for Mac” both look for Mac OCR projects. This works for supported patterns and does not guarantee equivalent results for every paraphrase.

Treat discovery results as candidates. Open the sources to check that a project is an installable app, supports your device, and works offline if you need it to. Evidence does not yet verify every requirement or guarantee a match.

## How it works

Evidence searches GitHub and the web, extracts claims from the material it retrieves, and links the briefing back to the original sources. The demo uses an extractive pipeline, so it can produce a briefing without a model API key.

## Repository layout

```
backend/            FastAPI + PostgreSQL engine (Python 3.12+)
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

## Local development

Requires Python 3.12+, Node.js 22+, and PostgreSQL 14+.

```bash
# 1. create the database with your PostgreSQL installation
createdb evidence_research

# 2. install and configure the backend
python -m venv .venv
.venv/bin/pip install -e ".[dev]"     # Windows: .venv\Scripts\pip
cp .env.example .env                   # then set DATABASE_URL

# 3. start the backend (port 8000)
python main.py                          # or: npm run backend

# 4. install and start the frontend (port 3000)
cd frontend && npm ci && npm run dev
```

The database schema is created automatically on first request. Liveness and database
readiness are exposed separately at `/api/health` and `/api/ready`.

## Production deployment

The app intentionally uses two services because research jobs run beyond the lifecycle of
a serverless request:

- **Frontend:** Vercel, with the project root set to `frontend/`.
- **API:** the root `Dockerfile` on a long-running host such as Render.
- **Database:** managed PostgreSQL connected through `DATABASE_URL`.

Set `NEXT_PUBLIC_API_BASE` on Vercel to the API's HTTPS URL. Set `CORS_ORIGINS` on the API
to the Vercel production domain (comma-separated when using multiple domains). The included
`render.yaml` provisions the API and database together; no LLM key is required.

## Verification

```bash
npm run verify     # typecheck + lint + build + backend tests (incl. 7 E2E scenarios)
```

For the fast deterministic gate without external network calls:

```bash
python -m pytest backend/tests/test_units.py -q
cd frontend && npx tsc --noEmit && npm run lint && npm run build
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
- **Runtime portability**: dependencies are declared in `pyproject.toml`; local scripts,
  tests, cache paths, CORS, connection-pool sizing, and container startup are configurable
  across Windows, Linux, CI, and production.

