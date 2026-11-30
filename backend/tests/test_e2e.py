"""End-to-end verification of the research workflow through the real API.

Covers the required scenarios from BUILD_REQUEST.md section 10:
  Test 1 — Authoritative source (GitHub primary source, provenance, citation)
  Test 2 — Multiple agreeing sources (multi-source corroboration)
  Test 3 — Contradictory sources (contradiction detected and surfaced)
  Test 4 — Unavailable source (failure recorded, retry policy, no fabrication)
  Test 5 — Ambiguous entity (not silently merged, uncertainty surfaced)
  Test 6 — Multi-tool research (GitHub + Web, parallel, full pipeline)
  Test 7 — Failure and resume (persist state, resume, continue, complete)
"""
from __future__ import annotations

import asyncio
import time
import uuid

import pytest

from backend.tests.conftest import wait_for_run

pytestmark = [pytest.mark.e2e, pytest.mark.usefixtures("_postgres")]


async def _start(client, question: str) -> str:
    resp = await client.post("/api/research", json={"question": question})
    assert resp.status_code == 200, f"POST /api/research failed: {resp.status_code} {resp.text[:300]}"
    data = resp.json()
    assert data["run_id"]
    assert data["tasks"], "planner produced no tasks"
    return data["run_id"]


def _db(query: str, params: tuple = ()):
    """Run a synchronous DB query for verification (own connection)."""
    import psycopg
    from backend.app.config import get_settings
    conninfo = get_settings().database_url
    if "client_encoding" not in conninfo:
        conninfo += ("&" if "?" in conninfo else "?") + "client_encoding=utf8"
    with psycopg.connect(conninfo) as conn:
        cur = conn.execute(query, params)
        if cur.description is None:
            return []
        cols = [d.name for d in cur.description]
        return [dict(zip(cols, row)) for row in cur.fetchall()]


# =====================================================================
# Test 1 — Authoritative Source
# =====================================================================
@pytest.mark.e2e
async def test_1_authoritative_source(client):
    question = "What is FastAPI and what license does it use?"
    run_id = await _start(client, question)
    data = await wait_for_run(client, run_id)

    # run completed and produced a briefing from verified context
    assert data["run"]["status"] in ("completed", "partial"), data["run"].get("error")
    assert data["briefing"], "no briefing produced"
    assert data["briefing"]["summary"]
    assert data["briefing"]["generated_by"]

    # GitHub primary source retrieved
    gh_sources = [s for s in data["sources"] if s["kind"].startswith("github")]
    assert gh_sources, "no GitHub sources retrieved"
    assert any(s["url"] and "github.com/fastapi/fastapi" in s["url"] for s in gh_sources)

    # claims extracted with provenance
    assert data["claims"], "no claims extracted"
    for c in data["claims"][:10]:
        assert c["quote"], "claim without supporting quote"
        assert c["source_id"], "claim without source provenance"

    # claim -> evidence -> source chain exists in the database
    chains = _db(
        """SELECT c.id AS claim_id, e.id AS evidence_id, s.id AS source_id, s.url
           FROM claims c
           JOIN evidence e ON e.claim_id = c.id
           JOIN sources s ON s.id = e.source_id
           WHERE c.run_id = %s LIMIT 5""", (run_id,))
    assert chains, "no claim->evidence->source chains in the database"

    # the license fact is verified and cited to its original source
    license_claims = [c for c in data["claims"]
                      if "license" in c["text"].lower() and c.get("verdict") == "verified"]
    assert license_claims, "license claim not verified"

    # final briefing citations include real source urls
    citations = data["briefing"].get("citations") or []
    assert citations, "briefing has no citations"
    assert all(c.get("url") for c in citations), "citation without url"


# =====================================================================
# Test 2 — Multiple Agreeing Sources
# =====================================================================
@pytest.mark.e2e
async def test_2_multiple_agreeing_sources(client):
    question = "What is FastAPI? Is it a modern Python web framework for building APIs?"
    run_id = await _start(client, question)
    data = await wait_for_run(client, run_id)
    assert data["run"]["status"] in ("completed", "partial")

    # at least one claim corroborated by evidence from >= 2 distinct sources
    multi = _db(
        """SELECT c.id, c.text, COUNT(DISTINCT e.source_id) AS n_sources
           FROM claims c
           JOIN verification_results v ON v.claim_id = c.id
           JOIN evidence e ON e.id = ANY(v.supporting_evidence)
           WHERE c.run_id = %s AND v.verdict IN ('verified', 'inference')
           GROUP BY c.id, c.text
           HAVING COUNT(DISTINCT e.source_id) >= 2
           LIMIT 3""", (run_id,))
    assert multi, "no claim with supporting evidence from 2+ distinct sources"

    # the briefing represents the agreeing claims (with their sources)
    b = data["briefing"]
    assert b and b["sections"], "briefing has no sections"
    cited = {c.get("url") for c in (b.get("citations") or [])}
    assert len(cited) >= 2, "briefing cites fewer than 2 sources"


# =====================================================================
# Test 3 — Contradictory Sources
# =====================================================================
@pytest.mark.e2e
async def test_3_contradictory_sources(client):
    question = "How many stars does the fastapi GitHub repository have?"
    run_id = await _start(client, question)
    data = await wait_for_run(client, run_id)
    assert data["run"]["status"] in ("completed", "partial")

    stars_claims = [c for c in data["claims"] if "stars" in c["text"].lower()]
    assert stars_claims, "no stars claim extracted"

    # simulate a conflicting source (stale page reporting a different count)
    conflicting_text = "Repository fastapi/fastapi has 50000 stars and 15000 forks on GitHub"
    _db(
        """INSERT INTO sources (run_id, kind, url, title, metadata, reliability, fetched_at)
           VALUES (%s, 'web_page', 'https://stale-blog.example.com/fastapi-stars',
                   'Stale blog: FastAPI star count (simulated conflict)', '{}'::jsonb, 0.5, now())""",
        (run_id,))
    src = _db("SELECT id FROM sources WHERE run_id=%s AND url LIKE %s",
              (run_id, '%stale-blog%'))[0]
    _db(
        """INSERT INTO documents (run_id, source_id, content, metadata)
           VALUES (%s, %s, %s, '{}'::jsonb)""", (run_id, src["id"], conflicting_text))

    # resume: verification re-runs on the merged evidence
    resp = await client.post(f"/api/runs/{run_id}/resume")
    assert resp.status_code == 200
    data = await wait_for_run(client, run_id)
    assert data["run"]["status"] in ("completed", "partial")

    # contradiction detected and surfaced
    contradicted = _db(
        """SELECT v.claim_id, c.text, v.verdict, v.rationale
           FROM verification_results v JOIN claims c ON c.id = v.claim_id
           WHERE v.run_id = %s AND v.verdict = 'contradicted'""", (run_id,))
    assert contradicted, "contradiction not detected after merging conflicting evidence"

    # conflicting evidence retained (both sides present in the run)
    conflicting_kept = _db(
        """SELECT COUNT(*) AS n FROM documents d JOIN sources s ON s.id=d.source_id
           WHERE d.run_id=%s AND s.url LIKE %s""", (run_id, '%stale-blog%'))
    assert conflicting_kept[0]["n"] >= 1

    # the briefing does not silently choose one side: contradictions surfaced
    b = data["briefing"]
    assert b, "no briefing after resume"
    assert (b.get("contradictions") or []), "briefing hides the contradiction"


# =====================================================================
# Test 4 — Unavailable Source
# =====================================================================
@pytest.mark.e2e
async def test_4_unavailable_source(client):
    question = ("Research the GitHub repository fastapi/fastapi and the nonexistent "
                "repository definitely-not-a-real-org-9x8/nonexistent-repo-abc, and fetch "
                "the page http://127.0.0.1:9/unreachable for its documentation")
    run_id = await _start(client, question)
    data = await wait_for_run(client, run_id)

    events = (await client.get(f"/api/runs/{run_id}/timeline")).json()["events"]
    tasks = data["tasks"]
    failed_tasks = [t for t in tasks if t["status"] == "failed"]
    assert failed_tasks, "unavailable sources did not produce recorded task failures"

    # failure recorded with a meaningful error
    assert any(t.get("error") for t in failed_tasks)

    # retry policy operated: the unreachable URL was retried (transient error
    # → connector-level retries with backoff); the nonexistent repo is a
    # permanent 404 (correctly NOT retried)
    unreachable = [t for t in tasks if (t.get("detail") or {}).get("url", "").startswith("http://127.0.0.1:9")]
    assert unreachable, "unreachable URL task missing"
    t0 = unreachable[0]
    err_events = [e for e in events if e["kind"] == "error"
                  and e.get("task_id") == str(t0["id"])]
    retry_ok = (
        t0["attempts"] >= 2
        or any((e.get("data") or {}).get("connector_retries", 0) >= 1 for e in err_events)
        or ("attempt" in (t0.get("error") or "")))
    assert retry_ok, (f"retry policy did not operate (attempts={t0['attempts']}, "
                      f"error={t0.get('error')}, events={err_events})")
    # permanent 404s are not retried (correct behavior)
    fake_repo = [t for t in tasks if t["kind"] == "github_repo"
                 and "definitely-not-a-real-org" in ((t.get("detail") or {}).get("owner", ""))]
    if fake_repo:
        assert fake_repo[0]["status"] == "failed"
        assert ("404" in (fake_repo[0].get("error") or "")
                or "not found" in (fake_repo[0].get("error") or "")
                or "could not be retrieved" in (fake_repo[0].get("error") or ""))

    # remaining research continued: web_search/web_fetch on real sources ran
    completed = [t for t in tasks if t["status"] == "completed"]
    assert completed, "research did not continue after partial failure"

    # no fabricated source for the missing repository
    fabricated = _db(
        """SELECT COUNT(*) AS n FROM sources
           WHERE run_id=%s AND (url LIKE %s OR url LIKE %s)""",
        (run_id, '%definitely-not-a-real-org%', '%nonexistent-repo%'))
    assert fabricated[0]["n"] == 0, "a source was fabricated for the unavailable repository"

    # timeline records the failures
    assert any(e["kind"] == "error" for e in events), "timeline has no error events"

    # partial results clearly identified
    assert data["run"]["status"] in ("partial", "completed")
    if data["run"]["status"] == "partial":
        assert data["run"].get("error"), "partial run does not explain itself"


# =====================================================================
# Test 5 — Ambiguous Entity
# =====================================================================
@pytest.mark.e2e
async def test_5_ambiguous_entity(client):
    question = ("What is Pi: the mathematical constant, the Raspberry Pi "
                "single-board computer, or the pi command-line coding agent?")
    run_id = await _start(client, question)
    data = await wait_for_run(client, run_id)
    assert data["run"]["status"] in ("completed", "partial", "failed")

    entities = await client.get(f"/api/runs/{run_id}/entities")
    ents = entities.json()["entities"]
    assert ents, "no entities discovered"

    # ambiguity is detected: an entity flagged ambiguous with a note
    ambiguous = [e for e in ents if e.get("ambiguous")]
    assert ambiguous, "ambiguity was not detected for the ambiguous entity"
    assert any(e.get("ambiguity_note") for e in ambiguous), "ambiguous entity has no note"

    # ambiguous references were NOT silently merged: distinct entities exist
    # for the different referents (e.g. Raspberry Pi vs the constant/agent)
    piish = [e for e in ents if "pi" in e["norm"].split() or "raspberry" in e["norm"]]
    assert len(piish) >= 2 or len(ambiguous) >= 2, \
        "distinct referents were merged into a single entity"

    # uncertainty surfaced in the briefing
    data2 = await client.get(f"/api/runs/{run_id}")
    b = data2.json().get("briefing")
    if b:
        assert b.get("uncertainties") or b.get("sections"), \
            "briefing neither surfaces uncertainty nor any findings"


# =====================================================================
# Test 6 — Multi-Tool Research (GitHub + Web, parallel)
# =====================================================================
@pytest.mark.e2e
async def test_6_multi_tool_research(client):
    question = ("Research the FastAPI project on GitHub and what the official "
                "web documentation says about it")
    run_id = await _start(client, question)
    data = await wait_for_run(client, run_id)
    assert data["run"]["status"] in ("completed", "partial")

    tasks = data["tasks"]
    kinds = {t["kind"] for t in tasks}
    assert "github_repo" in kinds or "github_search" in kinds, "no GitHub research task"
    assert "web_search" in kinds, "no web research task"

    sources = data["sources"]
    gh = [s for s in sources if s["kind"].startswith("github")]
    web = [s for s in sources if s["kind"] == "web_page"]
    assert gh, "no GitHub sources"
    assert web, "no web sources"

    # independent tasks executed in parallel (overlapping execution windows)
    research = [t for t in tasks if t["kind"] in ("github_repo", "github_search", "web_search")]
    windows = [(t["started_at"], t["finished_at"]) for t in research
               if t["started_at"] and t["finished_at"]]
    overlaps = any(
        a[0] < b[1] and b[0] < a[1]
        for i, a in enumerate(windows) for j, b in enumerate(windows) if i < j)
    assert overlaps, "independent research tasks did not execute in parallel"

    # full pipeline: evidence -> context -> entities -> claims -> verification -> synthesis
    assert data["claims"], "no claims"
    assert data["entities"], "no entities"
    assert data["briefing"], "no briefing"
    chains = _db(
        """SELECT c.id, e.id AS evidence_id, s.id AS source_id
           FROM claims c
           JOIN evidence e ON e.claim_id = c.id
           JOIN sources s ON s.id = e.source_id
           WHERE c.run_id = %s LIMIT 3""", (run_id,))
    assert chains, "no provenance chains"

    # evidence graph stores relationships
    graph = await client.get(f"/api/runs/{run_id}/graph")
    g = graph.json()
    assert g["nodes"] and g["edges"], "evidence graph is empty"
    types = {n["type"] for n in g["nodes"]}
    assert {"claim", "evidence", "source"} <= types or {"entity", "claim", "source"} <= types


# =====================================================================
# Test 7 — Failure and Resume
# =====================================================================
@pytest.mark.e2e
async def test_7_failure_and_resume(client):
    """Failure → Persist State → Resume → Retrieve Missing Information →
    Continue → Verify → Complete."""
    from backend.app.connectors import web as web_module

    question = "What is FastAPI and what are its main features?"
    run_id = await _start(client, question)

    # inject a transient failure into the web page fetcher
    original = web_module.WebConnector.fetch_page
    call_count = {"n": 0}

    async def failing_fetch_page(self, url):
        call_count["n"] += 1
        from backend.app.connectors.base import TransientError
        raise TransientError("simulated network failure (test injection)")

    web_module.WebConnector.fetch_page = failing_fetch_page
    try:
        data = await wait_for_run(client, run_id)
    finally:
        web_module.WebConnector.fetch_page = original

    # state persisted with the failure
    assert data["run"]["status"] in ("partial", "failed"), data["run"].get("error")
    failed_tasks = [t for t in data["tasks"] if t["status"] == "failed"]
    assert failed_tasks, "failure was not persisted as failed tasks"
    assert call_count["n"] > 0, "injected failure never executed"
    events = (await client.get(f"/api/runs/{run_id}/timeline")).json()["events"]
    assert any(e["kind"] == "error" for e in events)

    # resume: retrieve the missing information and continue
    resp = await client.post(f"/api/runs/{run_id}/resume")
    assert resp.status_code == 200, resp.text[:200]
    data = await wait_for_run(client, run_id)

    # run completes after resume
    assert data["run"]["status"] in ("completed", "partial"), data["run"].get("error")
    assert data["briefing"], "no briefing after resume"
    assert data["claims"], "no claims after resume"

    # verification ran again (fresh results exist)
    verification = _db(
        "SELECT COUNT(*) AS n FROM verification_results WHERE run_id=%s", (run_id,))
    assert verification[0]["n"] > 0


# =====================================================================
# Persistence & resume API surface
# =====================================================================
@pytest.mark.e2e
async def test_persistence_across_restart(client):
    """Research state persists: a fresh application instance (new pool)
    still sees the runs, tasks, sources, claims and briefing."""
    runs = (await client.get("/api/runs")).json()["runs"]
    assert runs, "no runs found"
    run_id = runs[0]["id"]

    # simulate an application restart: close the pool, re-open fresh
    from backend.app.db import close_pool
    await close_pool()

    resp = await client.get(f"/api/runs/{run_id}")
    assert resp.status_code == 200
    data = resp.json()
    assert data["run"]["question"]
    assert data["tasks"], "tasks did not persist"
    assert data["sources"], "sources did not persist"
    assert data["claims"], "claims did not persist"

    resp = await client.get(f"/api/runs/{run_id}/timeline")
    events = resp.json()["events"]
    assert events, "timeline did not persist"

