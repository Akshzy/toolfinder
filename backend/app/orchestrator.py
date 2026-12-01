"""Research run orchestrator.

Owns the task graph execution (parallel where independent), graceful partial
failure, resume/retry, the pipeline stages (context engineering, entity
resolution, claim extraction, evidence graph, verification, synthesis) and
the chronological timeline (flight recorder).
"""
from __future__ import annotations

import asyncio
import time
import uuid
from typing import Any

from backend.app.config import get_settings
from backend.app.connectors.github import GitHubConnector
from backend.app.connectors.web import WebConnector
from backend.app.db import J, execute, fetch_all, fetch_one
from backend.app.embedding import embed
from backend.app.llm import get_provider
from backend.app.pipeline import planner
from backend.app.pipeline.claim_extraction import dedupe_claims, extract_claims
from backend.app.pipeline.context_engine import build_context, rank_evidence
from backend.app.pipeline.entity_resolution import (
    _normalize, extract_candidates, resolve)
from backend.app.pipeline.synthesis import synthesize
from backend.app.pipeline.verification import verify_claims

RESEARCH_TASK_KINDS = ("github_repo", "github_search", "web_search", "web_fetch")


def _normalize_name(name: str) -> str:
    import re as _re
    return _re.sub(r"[^a-z0-9]+", " ", (name or "").lower()).strip()


def _question_ambiguities(question: str) -> list[dict]:
    """Detect explicit ambiguity enumerations in the research question:
    patterns like 'What is X: the A, the B, or the C?' or 'X vs Y'."""
    import re as _re
    out: list[dict] = []
    m = _re.search(r"\b([A-Z][a-zA-Z0-9]{1,20})\s*:\s*([^.?!]+)", question)
    if m:
        term = m.group(1)
        rest = m.group(2)
        alts = _re.split(r",|\bor\b|\band\b", rest)
        alts = [a.strip() for a in alts if a.strip() and len(a.strip()) > 3]
        if len(alts) >= 2:
            out.append({"term": term, "alternatives": alts})
    m2 = _re.search(r"\b([A-Za-z0-9][A-Za-z0-9 .]{0,30}?)\s+vs\.?\s+([A-Za-z0-9][A-Za-z0-9 .]{0,30})", question)
    if m2 and not any(a["term"].lower() == m2.group(1).lower() for a in out):
        out.append({"term": m2.group(1).strip(),
                    "alternatives": [m2.group(2).strip()]})
    return out


class Orchestrator:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.github = GitHubConnector(self.settings)
        self.web = WebConnector(self.settings)
        self.provider = get_provider(self.settings)
        self._background: set[asyncio.Task] = set()

    # ------------------------------------------------------------------ core
    def _spawn(self, coro) -> None:
        task = asyncio.create_task(coro)
        self._background.add(task)
        task.add_done_callback(self._background.discard)

    async def log(self, run_id, task_id, kind: str, message: str,
                  data: dict | None = None, latency_ms: int | None = None) -> None:
        """Append a timeline event. Observability must never break the run."""
        try:
            await execute(
                "INSERT INTO timeline_events (run_id, task_id, kind, message, data, latency_ms) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (run_id, task_id, kind, message, J(data or {}), latency_ms))
        except Exception:  # noqa: BLE001
            pass

    async def set_status(self, run_id, status: str, error: str | None = None) -> None:
        await execute(
            "UPDATE research_runs SET status=%s, error=%s, updated_at=now() WHERE id=%s",
            (status, error, run_id))
        await self.log(run_id, None, "state_transition",
                       f"Run status: {status}", {"status": status, "error": error})

    async def create_run(self, question: str) -> str:
        """Create a run, plan it, and start execution in the background."""
        run_id = await execute(
            "INSERT INTO research_runs (question, status) VALUES (%s, 'planning') RETURNING id",
            (question,))
        plan = planner.plan(question, self.provider)
        await execute("UPDATE research_runs SET goal=%s, updated_at=now() WHERE id=%s",
                      (plan["goal"], run_id))
        for t in plan["tasks"]:
            await execute(
                "INSERT INTO tasks (run_id, kind, title, detail, depends_on, seq) "
                "VALUES (%s, %s, %s, %s, %s, %s)",
                (run_id, t["kind"], t["title"], J(t["detail"]),
                 t.get("depends_on", []), t.get("seq", 0)))
        await self.log(run_id, None, "planning",
                       f"Research plan created with {len(plan['tasks'])} task(s) "
                       f"(planner: {plan.get('planner')})", {"plan": plan})
        await self._update_progress(run_id)
        await self.set_status(run_id, "searching")
        self._spawn(self.execute_run(run_id))
        return str(run_id)

    # ------------------------------------------------------------- execution
    async def execute_run(self, run_id) -> None:
        try:
            await self._execute_tasks(run_id)
            await self._run_pipeline(run_id)
        except Exception as exc:  # noqa: BLE001
            await self.set_status(run_id, "failed", error=f"{type(exc).__name__}: {exc}")
            await self.log(run_id, None, "error", f"Run failed: {exc}")

    async def rerun_pipeline(self, run_id) -> None:
        try:
            await self._run_pipeline(run_id)
        except Exception as exc:  # noqa: BLE001
            await self.set_status(run_id, "failed", error=f"{type(exc).__name__}: {exc}")
            await self.log(run_id, None, "error", f"Run failed: {exc}")

    async def _runnable_tasks(self, run_id) -> list[dict[str, Any]]:
        return await fetch_all(
            """SELECT t.* FROM tasks t
               WHERE t.run_id = %s AND t.status = 'pending'
                 AND NOT EXISTS (
                   SELECT 1 FROM tasks d
                   WHERE d.run_id = t.run_id AND d.id::text = ANY(t.depends_on)
                     AND d.status IN ('pending','running','failed'))
               ORDER BY t.seq""",
            (run_id,))

    async def _execute_tasks(self, run_id) -> None:
        semaphore = asyncio.Semaphore(self.settings.task_concurrency)
        while True:
            runnable = await self._runnable_tasks(run_id)
            if not runnable:
                running = await fetch_all(
                    "SELECT id FROM tasks WHERE run_id=%s AND status='running'", (run_id,))
                if not running:
                    break
                await asyncio.sleep(0.4)
                continue
            done = await asyncio.gather(
                *[self._run_task(run_id, t, semaphore) for t in runnable])
            for t in done:
                if not t:
                    continue
                if t.get("status") == "failed" and self._retryable(t):
                    # retry policy: transient/rate-limit failures are retried
                    # automatically (bounded by max_attempts); permanent
                    # failures (e.g. 404) are not retried
                    await execute(
                        "UPDATE tasks SET status='pending', updated_at=now() WHERE id=%s",
                        (t["id"],))
                    await self.log(run_id, t["id"], "retry",
                                   f"Retrying task (attempt {(t.get('attempts') or 0) + 1}): "
                                   f"{t['title']}",
                                   {"kind": t["kind"],
                                    "previous_error": (t.get("error") or "")[:200]})
                elif t.get("status") == "completed" and t.get("kind") in ("web_search", "github_search"):
                    await self._spawn_followups(run_id, t)

    def _retryable(self, task: dict[str, Any]) -> bool:
        """Whether a failed task should be retried: bounded by max_attempts,
        and permanent failures (resource not found, invalid input) are not."""
        if (task.get("attempts") or 0) >= (task.get("max_attempts") or 3):
            return False
        error = (task.get("error") or "").lower()
        if not error:
            return True
        permanent = (error.startswith("timeouterror:") or "404" in error or "410" in error or "not found" in error
                     or "unsupported" in error or "invalid" in error
                     or "unknown task kind" in error)
        return not permanent

    async def _run_task(self, run_id, task: dict[str, Any],
                        semaphore: asyncio.Semaphore) -> dict[str, Any] | None:
        async with semaphore:
            task_id = task["id"]
            await execute(
                "UPDATE tasks SET status='running', started_at=now(), attempts=attempts+1, "
                "error=NULL, updated_at=now() WHERE id=%s", (task_id,))
            await self.log(run_id, task_id, "tool_call",
                           f"Started: {task['title']}", {"kind": task["kind"]})
            started = time.monotonic()
            try:
                # Bound optional web work so GitHub evidence can still reach synthesis.
                if task["kind"] in {"web_search", "web_fetch"}:
                    async with asyncio.timeout(25):
                        result = await self._dispatch(run_id, task)
                else:
                    result = await self._dispatch(run_id, task)
                latency = int((time.monotonic() - started) * 1000)
                await execute(
                    "UPDATE tasks SET status='completed', result=%s, finished_at=now(), "
                    "updated_at=now() WHERE id=%s", (J(result or {}), task_id))
                summary = self._task_summary(task["kind"], result or {})
                await self.log(run_id, task_id, "research",
                               f"Completed: {task['title']}" + (f" — {summary}" if summary else ""),
                               {"kind": task["kind"]}, latency_ms=latency)
            except Exception as exc:  # noqa: BLE001
                latency = int((time.monotonic() - started) * 1000)
                error_msg = (
                    "TimeoutError: web task exceeded 25 seconds"
                    if isinstance(exc, TimeoutError)
                    else f"{type(exc).__name__}: {exc}"
                )
                await execute(
                    "UPDATE tasks SET status='failed', error=%s, finished_at=now(), "
                    "updated_at=now() WHERE id=%s", (error_msg, task_id))
                data = {"kind": task["kind"], "attempts": task.get("attempts", 0) + 1}
                # connector retry observability (retries are tracked per connector)
                if task["kind"].startswith("web"):
                    data["connector_retries"] = self.web.retries
                    data["connector_calls"] = self.web.calls
                elif task["kind"].startswith("github"):
                    data["connector_retries"] = self.github.retries
                    data["connector_calls"] = self.github.calls
                await self.log(run_id, task_id, "error",
                               f"Failed: {task['title']} — {error_msg}", data,
                               latency_ms=latency)
            return await fetch_one("SELECT * FROM tasks WHERE id=%s", (task_id,))

    def _task_summary(self, kind: str, result: dict) -> str:
        persisted = result.get("persisted") or {}
        if kind == "github_repo":
            n = persisted.get("sources", 0)
            f = len(result.get("partial_failures", []) or [])
            return f"{n} source(s) collected" + (f", {f} partial failure(s)" if f else "")
        if kind in ("web_search", "github_search"):
            return f"{len(result.get('results', []))} result(s)"
        if kind == "web_fetch":
            return f"{result.get('char_count', 0)} chars extracted"
        return ""

    async def _dispatch(self, run_id, task: dict[str, Any]) -> dict[str, Any]:
        kind = task["kind"]
        detail = task.get("detail") or {}
        if kind == "github_repo":
            out = await self.github.research_repo(detail["owner"], detail["repo"])
            persisted = await self._persist_research(run_id, out["sources"], out["documents"])
            return {"persisted": persisted, "repo": out["repo"],
                    "partial_failures": out["partial_failures"]}
        if kind == "github_search":
            results = await self.github.search_repositories(detail["query"])
            return {"query": detail["query"], "results": results}
        if kind == "web_search":
            results = await self.web.search(detail["query"])
            # search snippets are NOT stored as evidence sources; only the
            # fetched pages below become sources (anti-snippet rule)
            return {"query": detail["query"], "results": results}
        if kind == "web_fetch":
            page = await self.web.fetch_page(detail["url"])
            source = {
                "kind": "web_page",
                "url": page["url"],
                "title": page.get("title"),
                "metadata": {
                    "domain": page.get("domain"),
                    "published_at": page.get("published_at"),
                    "description": page.get("description"),
                    "source_type": "web",
                },
                "reliability": self._web_reliability(page),
            }
            document = {
                "url": page["url"],
                "content": page.get("content", ""),
                "metadata": {"section": "page", "source_type": "web",
                             "domain": page.get("domain"),
                             "published_at": page.get("published_at")},
            }
            persisted = await self._persist_research(run_id, [source], [document])
            return {"persisted": persisted, "url": page["url"],
                    "char_count": page.get("char_count", 0)}
        raise ValueError(f"unknown task kind: {kind}")

    def _web_reliability(self, page: dict[str, Any]) -> float:
        """Heuristic source ranking for web pages (primary/official > blogs)."""
        domain = (page.get("domain") or "").lower()
        if any(domain.endswith(d) for d in (".gov", ".edu", ".int")):
            return 0.9
        if any(domain.endswith(d) for d in (".org",)) or "docs." in domain or \
            domain in ("developer.mozilla.org", "en.wikipedia.org"):
            return 0.8
        if "github.io" in domain or "readthedocs" in domain:
            return 0.75
        return 0.55

    async def _persist_research(self, run_id, sources: list[dict],
                                documents: list[dict]) -> dict[str, int]:
        """Persist sources and documents with dedup (by run + url / content)."""
        source_ids: dict[str, Any] = {}
        for s in sources:
            url = s.get("url")
            if not url:
                continue
            existing = await fetch_one(
                "SELECT id FROM sources WHERE run_id=%s AND url=%s", (run_id, url))
            if existing:
                source_ids[url] = existing["id"]
                continue
            sid = await execute(
                "INSERT INTO sources (run_id, kind, url, title, metadata, reliability, fetched_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, now()) RETURNING id",
                (run_id, s["kind"], url, s.get("title"), J(s.get("metadata", {})),
                 float(s.get("reliability", 0.5))))
            source_ids[url] = sid
        doc_count = 0
        for d in documents:
            url = d.get("url")
            sid = source_ids.get(url)
            if sid is None:
                continue
            content = d.get("content", "")
            if not content:
                continue
            existing_doc = await fetch_one(
                "SELECT id FROM documents WHERE run_id=%s AND source_id=%s AND content=%s",
                (run_id, sid, content[:5000]))
            if existing_doc:
                continue
            await execute(
                "INSERT INTO documents (run_id, source_id, content, metadata, embedding) "
                "VALUES (%s, %s, %s, %s, %s)",
                (run_id, sid, content, J(d.get("metadata", {})), embed(content)))
            doc_count += 1
        return {"sources": len(source_ids), "documents": doc_count}

    async def _spawn_followups(self, run_id, task: dict[str, Any]) -> None:
        """After a search completes, spawn fetch/repo tasks for its results."""
        detail = task.get("detail") or {}
        result = task.get("result") or {}
        seq_row = await fetch_one(
            "SELECT COALESCE(MAX(seq), 0) + 1 AS seq FROM tasks WHERE run_id=%s", (run_id,))
        seq = int(seq_row["seq"]) if seq_row else 1
        if task["kind"] == "web_search":
            existing = {
                r["url"] for r in await fetch_all(
                    "SELECT detail->>'url' AS url FROM tasks WHERE run_id=%s AND kind='web_fetch'",
                    (run_id,)) if r.get("url")
            }
            n = 0
            for r in result.get("results", [])[: self.settings.max_web_fetches_per_search]:
                url = r.get("url")
                if not url or url in existing:
                    continue
                await execute(
                    "INSERT INTO tasks (run_id, kind, title, detail, depends_on, seq) "
                    "VALUES (%s, 'web_fetch', %s, %s, '{}', %s)",
                    (run_id, f"Fetch web page: {url[:90]}",
                     J({"url": url, "query": detail.get("query")}), seq + n))
                n += 1
            if n:
                await self.log(run_id, task["id"], "planning",
                               f"Spawned {n} web fetch task(s) from search results")
        elif task["kind"] == "github_search":
            existing = {
                f"{r['owner']}/{r['repo']}" for r in await fetch_all(
                    "SELECT detail->>'repo' AS repo, detail->>'owner' AS owner FROM tasks "
                    "WHERE run_id=%s AND kind='github_repo'", (run_id,))
                if r.get("owner") and r.get("repo")
            }
            n = 0
            for r in result.get("results", [])[: self.settings.max_github_repos_per_search]:
                key = f"{r.get('owner')}/{r.get('repo')}"
                if not r.get("owner") or not r.get("repo") or key in existing:
                    continue
                await execute(
                    "INSERT INTO tasks (run_id, kind, title, detail, depends_on, seq) "
                    "VALUES (%s, 'github_repo', %s, %s, '{}', %s)",
                    (run_id, f"Research GitHub repository {key}",
                     J({"owner": r["owner"], "repo": r["repo"]}), seq + n))
                n += 1
            if n:
                await self.log(run_id, task["id"], "planning",
                               f"Spawned {n} GitHub repository task(s) from search results")

    # --------------------------------------------------------------- pipeline
    async def _run_pipeline(self, run_id) -> None:
        await self.set_status(run_id, "processing")
        docs = await fetch_all(
            """SELECT d.id, d.run_id, d.source_id, d.content, d.metadata, d.embedding,
                      s.kind AS source_kind, s.reliability, s.url AS source_url,
                      s.title AS source_title
               FROM documents d JOIN sources s ON s.id = d.source_id
               WHERE d.run_id = %s""", (run_id,))
        if not docs:
            await self.set_status(
                run_id, "failed",
                error="No evidence could be collected: all research tasks failed "
                      "or returned no content. Nothing was fabricated.")
            return

        # 1. Context engineering — task-specific context per research task
        research_tasks = await fetch_all(
            "SELECT * FROM tasks WHERE run_id=%s AND kind = ANY(%s) ORDER BY seq",
            (run_id, list(RESEARCH_TASK_KINDS)))
        contexts: dict[str, int] = {}
        run_question = (await fetch_one(
            "SELECT question FROM research_runs WHERE id=%s", (run_id,)))["question"]
        for t in research_tasks:
            detail = t.get("detail") or {}
            focus = detail.get("query") or detail.get("repo") or \
                f"{detail.get('owner', '')}/{detail.get('repo', '')}" or run_question
            ctx = build_context(focus, docs, k=8)
            contexts[str(t["id"])] = len(ctx)
        await execute(
            "INSERT INTO research_state (run_id, stage, state) VALUES (%s, 'context_engine', %s)",
            (run_id, J({"contexts_per_task": contexts, "documents": len(docs)})))
        await self.log(run_id, None, "research",
                       f"Context Engine assembled task-specific context "
                       f"({len(docs)} document(s), {len(contexts)} task focus(es))")

        # 2. Entity resolution
        sources = await fetch_all("SELECT * FROM sources WHERE run_id=%s", (run_id,))
        cands = extract_candidates(docs, sources)
        resolved = resolve(cands)
        entity_ids: dict[str, Any] = {}
        ambiguous_count = 0
        for ent in resolved["entities"]:
            existing = await fetch_one(
                "SELECT id FROM entities WHERE run_id=%s AND canonical_name=%s",
                (run_id, ent["canonical_name"]))
            if existing:
                entity_ids[ent["canonical_name"]] = existing["id"]
                if existing.get("ambiguous"):
                    ambiguous_count += 1
                continue
            eid = await execute(
                "INSERT INTO entities (run_id, canonical_name, type, aliases, ambiguous, "
                "ambiguity_note, mention_count) VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING id",
                (run_id, ent["canonical_name"], ent["type"], ent["aliases"],
                 ent["ambiguous"], ent["ambiguity_note"], ent["mention_count"]))
            entity_ids[ent["canonical_name"]] = eid
            if ent["ambiguous"]:
                ambiguous_count += 1
        # entity → document (mentioned_in) and entity → entity (related_to)
        for link in resolved["links"]:
            eid = entity_ids.get(link["entity"])
            if eid is None:
                continue
            await execute(
                "INSERT INTO relationships (run_id, subject_type, subject_id, predicate, "
                "object_type, object_id, confidence) VALUES (%s, 'entity', %s, 'mentioned_in', "
                "'document', %s, %s) ON CONFLICT (run_id, subject_id, predicate, object_id) DO NOTHING",
                (run_id, eid, link["document_id"], 0.8))
        for pair in resolved["related"][:200]:
            a_id, b_id = entity_ids.get(pair["a"]), entity_ids.get(pair["b"])
            if not a_id or not b_id:
                continue
            await execute(
                "INSERT INTO relationships (run_id, subject_type, subject_id, predicate, "
                "object_type, object_id, confidence) VALUES (%s, 'entity', %s, 'related_to', "
                "'entity', %s, %s) ON CONFLICT (run_id, subject_id, predicate, object_id) DO NOTHING",
                (run_id, a_id, b_id, 0.5))
        await execute(
            "INSERT INTO research_state (run_id, stage, state) VALUES (%s, 'entity_resolution', %s)",
            (run_id, J({"entities": len(entity_ids), "ambiguous": ambiguous_count})))
        await self.log(run_id, None, "research",
                       f"Entity resolution: {len(entity_ids)} entit(ies), "
                       f"{ambiguous_count} ambiguous (not merged)")

        # question-level ambiguity: when the request itself enumerates multiple
        # possible referents for a term ("X: the A, the B, or the C"), mark the
        # term ambiguous and never merge its references
        for amb in _question_ambiguities(run_question):
            term_norm = _normalize_name(amb["term"])
            matched = [(name, eid) for name, eid in entity_ids.items()
                       if term_norm == _normalize_name(name)
                       or term_norm in [_normalize_name(a) for a in
                                        (next((e["aliases"] for e in resolved["entities"]
                                               if e["canonical_name"] == name), []) or [])]
                       or term_norm in _normalize_name(name)]
            # at minimum, record the ambiguity even if no entity matched yet
            note = (f"The research question explicitly lists multiple possible "
                    f"referents for '{amb['term']}': " + "; ".join(amb["alternatives"]) +
                    ". References were NOT merged; additional evidence or "
                    "uncertainty is required.")
            targets = matched if matched else []
            for name, eid in targets:
                await execute(
                    "UPDATE entities SET ambiguous=true, ambiguity_note=%s WHERE id=%s",
                    (note, eid))
                ambiguous_count += 1
            if not targets:
                await execute(
                    "INSERT INTO entities (run_id, canonical_name, type, aliases, ambiguous, "
                    "ambiguity_note, mention_count) VALUES (%s, %s, 'other', '{}', true, %s, 1)",
                    (run_id, amb["term"], note))
                ambiguous_count += 1
            await self.log(run_id, None, "research",
                           f"Ambiguity detected for '{amb['term']}' "
                           f"({len(amb['alternatives'])} possible referents)",
                           {"alternatives": amb["alternatives"]})

        # 3. Claim extraction with claim-level provenance
        claims_raw = dedupe_claims(extract_claims(docs))
        claims: list[dict[str, Any]] = []
        for c in claims_raw:
            cid = await execute(
                "INSERT INTO claims (run_id, text, kind, source_id, document_id, quote, topic, "
                "section, fingerprint) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT (run_id, fingerprint) DO NOTHING RETURNING id",
                (run_id, c["text"], c["kind"], c["source_id"], c["document_id"],
                 c["quote"], c["topic"], c.get("section"), c["fingerprint"]))
            if cid is None:
                continue  # already extracted (resume) — reuse existing evidence
            claims.append({**c, "id": cid})
            # claim-level provenance: evidence row for the claim's own quote
            existing_ev = await fetch_one(
                "SELECT id FROM evidence WHERE claim_id=%s AND kind='support'", (cid,))
            if not existing_ev:
                await execute(
                    "INSERT INTO evidence (run_id, claim_id, source_id, document_id, kind, "
                    "quote, strength) VALUES (%s, %s, %s, %s, 'support', %s, %s)",
                    (run_id, cid, c["source_id"], c["document_id"], c["quote"], 0.8))
        # claim → evidence (supported_by) and evidence → source (from_source)
        for c in claims:
            ev = await fetch_one(
                "SELECT id, source_id FROM evidence WHERE claim_id=%s AND kind='support'",
                (c["id"],))
            if not ev:
                continue
            await execute(
                "INSERT INTO relationships (run_id, subject_type, subject_id, predicate, "
                "object_type, object_id, confidence) VALUES (%s, 'claim', %s, 'supported_by', "
                "'evidence', %s, %s) ON CONFLICT (run_id, subject_id, predicate, object_id) DO NOTHING",
                (run_id, c["id"], ev["id"], 0.9))
            if ev.get("source_id"):
                await execute(
                    "INSERT INTO relationships (run_id, subject_type, subject_id, predicate, "
                    "object_type, object_id, confidence) VALUES (%s, 'evidence', %s, "
                    "'from_source', 'source', %s, %s) ON CONFLICT (run_id, subject_id, "
                    "predicate, object_id) DO NOTHING",
                    (run_id, ev["id"], ev["source_id"], 1.0))
        await execute(
            "INSERT INTO research_state (run_id, stage, state) VALUES (%s, 'claim_extraction', %s)",
            (run_id, J({"claims": len(claims)})))
        await self.log(run_id, None, "research",
                       f"Claim extraction: {len(claims)} claim(s) with provenance")

        # 4. Verification (supporting + contradictory evidence)
        await self.set_status(run_id, "verifying")
        evidence_items = await fetch_all("SELECT * FROM evidence WHERE run_id=%s", (run_id,))
        all_claims = await fetch_all("SELECT * FROM claims WHERE run_id=%s", (run_id,))
        results = verify_claims(all_claims, evidence_items, docs)
        # verification is re-runnable: latest results replace previous ones
        await execute("DELETE FROM verification_results WHERE run_id=%s", (run_id,))
        for v in results:
            await execute(
                "INSERT INTO verification_results (run_id, claim_id, verdict, confidence, "
                "supporting_evidence, contradicting_evidence, rationale) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (run_id, v["claim_id"], v["verdict"], v["confidence"],
                 [uuid.UUID(str(e)) for e in v["supporting_evidence"]],
                 [uuid.UUID(str(e)) for e in v["contradicting_evidence"]],
                 v["rationale"]))
            # claim → refuting evidence relationships
            for eid in v["contradicting_evidence"]:
                await execute(
                    "INSERT INTO relationships (run_id, subject_type, subject_id, predicate, "
                    "object_type, object_id, confidence) VALUES (%s, 'claim', %s, 'refuted_by', "
                    "'evidence', %s, %s) ON CONFLICT (run_id, subject_id, predicate, object_id) "
                    "DO NOTHING",
                    (run_id, v["claim_id"], uuid.UUID(str(eid)), 0.7))
        verdicts: dict[str, int] = {}
        for v in results:
            verdicts[v["verdict"]] = verdicts.get(v["verdict"], 0) + 1
        await execute(
            "INSERT INTO research_state (run_id, stage, state) VALUES (%s, 'verification', %s)",
            (run_id, J(verdicts)))
        await self.log(run_id, None, "verification",
                       f"Verification: " + ", ".join(f"{k}={n}" for k, n in sorted(verdicts.items())))

        # 5. AI synthesis from verified context
        await self.set_status(run_id, "synthesizing")
        run_row = await fetch_one("SELECT * FROM research_runs WHERE id=%s", (run_id,))
        progress = run_row.get("progress") or {}
        followups = progress.get("followups") or []
        synthesis_question = run_row["question"]
        if followups:
            synthesis_question = f"{synthesis_question} — follow-up: {followups[-1]}"
        briefing = synthesize(
            synthesis_question, all_claims, results, evidence_items, sources,
            provider=self.provider)
        await execute("UPDATE research_runs SET briefing=%s, updated_at=now() WHERE id=%s",
                      (J(briefing), run_id))
        await self.log(run_id, None, "synthesis",
                       f"Final briefing generated ({briefing.get('generated_by')})",
                       {"sections": len(briefing.get("sections", [])),
                        "contradictions": len(briefing.get("contradictions", []))})

        # 6. finalize
        failed = await fetch_one(
            "SELECT COUNT(*) AS n FROM tasks WHERE run_id=%s AND status='failed'", (run_id,))
        if failed and int(failed["n"]) > 0:
            await self.set_status(
                run_id, "partial",
                error=f"{failed['n']} research task(s) failed; partial results retained.")
        else:
            await self.set_status(run_id, "completed")
        await self._update_progress(run_id)

    # ------------------------------------------------------- resume / retry
    async def resume_run(self, run_id) -> dict[str, Any]:
        run = await fetch_one("SELECT * FROM research_runs WHERE id=%s", (run_id,))
        if not run:
            raise ValueError("run not found")
        if run["status"] == "completed":
            return {"status": "completed", "message": "Run already completed; use follow-up to continue."}
        if run["status"] in ("running", "verifying", "synthesizing", "processing", "searching"):
            return {"status": run["status"], "message": "Run is already in progress."}
        await execute(
            "UPDATE tasks SET status='pending', error=NULL, started_at=NULL, finished_at=NULL, "
            "updated_at=now() WHERE run_id=%s AND status IN ('failed','pending')", (run_id,))
        await execute("DELETE FROM verification_results WHERE run_id=%s", (run_id,))
        await execute(
            "UPDATE research_runs SET briefing=NULL, status='running', error=NULL, "
            "updated_at=now() WHERE id=%s", (run_id,))
        await self.log(run_id, None, "state_transition",
                       "Run resumed: re-executing failed/pending tasks and pipeline stages")
        self._spawn(self.execute_run(run_id))
        return {"status": "running"}

    async def retry_task(self, run_id, task_id) -> dict[str, Any]:
        task = await fetch_one("SELECT * FROM tasks WHERE id=%s AND run_id=%s", (task_id, run_id))
        if not task:
            raise ValueError("task not found")
        if task["status"] == "running":
            return {"status": "running", "message": "Task is already running."}
        await execute(
            "UPDATE tasks SET status='pending', error=NULL, started_at=NULL, finished_at=NULL, "
            "updated_at=now() WHERE id=%s", (task_id,))
        await execute("DELETE FROM verification_results WHERE run_id=%s", (run_id,))
        await execute(
            "UPDATE research_runs SET briefing=NULL, status='running', error=NULL, "
            "updated_at=now() WHERE id=%s", (run_id,))
        await self.log(run_id, task_id, "retry", f"Task retry requested: {task['title']}")
        self._spawn(self.execute_run(run_id))
        return {"status": "running"}

    # -------------------------------------------------------------- followup
    async def followup(self, run_id, question: str) -> dict[str, Any]:
        run = await fetch_one("SELECT * FROM research_runs WHERE id=%s", (run_id,))
        if not run:
            raise ValueError("run not found")
        if run["status"] in ("running", "verifying", "synthesizing", "processing", "searching"):
            return {"status": run["status"], "message": "Run is still in progress; wait for it to finish."}
        docs = await fetch_all(
            """SELECT d.id, d.run_id, d.source_id, d.content, d.metadata, d.embedding,
                      s.kind AS source_kind, s.reliability, s.url AS source_url, s.title AS source_title
               FROM documents d JOIN sources s ON s.id = d.source_id
               WHERE d.run_id = %s""", (run_id,))
        ranked = rank_evidence(question, docs) if docs else []
        top_score = ranked[0][1] if ranked else 0.0
        # reuse existing evidence when it already covers the follow-up
        sufficient = top_score >= 0.55 and len(ranked) >= 2
        await self.log(run_id, None, "planning",
                       f"Follow-up question received: {question[:160]}",
                       {"top_context_score": top_score, "reuse_existing_evidence": sufficient,
                        "documents_available": len(docs)})
        await execute(
            "UPDATE research_runs SET progress = jsonb_set(COALESCE(progress, '{}'::jsonb), "
            "'{followups}', COALESCE(progress->'followups', '[]'::jsonb) || %s, true), "
            "updated_at=now() WHERE id=%s", (J([question]), run_id))
        if sufficient:
            await self.log(run_id, None, "research",
                           "Existing evidence covers the follow-up; re-verifying and "
                           "re-synthesizing without new research")
            await execute("DELETE FROM verification_results WHERE run_id=%s", (run_id,))
            await self.set_status(run_id, "verifying")
            self._spawn(self.rerun_pipeline(run_id))
        else:
            plan = planner.deterministic_plan(question)
            seq_row = await fetch_one(
                "SELECT COALESCE(MAX(seq), 0) + 1 AS seq FROM tasks WHERE run_id=%s", (run_id,))
            seq = int(seq_row["seq"]) if seq_row else 1
            added = 0
            for t in plan["tasks"]:
                await execute(
                    "INSERT INTO tasks (run_id, kind, title, detail, depends_on, seq) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (run_id, t["kind"], f"[follow-up] {t['title']}", J(t["detail"]),
                     t.get("depends_on", []), seq + added))
                added += 1
            await self.log(run_id, None, "planning",
                           f"Planned {added} additional task(s) for missing information")
            await execute(
                "UPDATE research_runs SET status='running', briefing=NULL, error=NULL, "
                "updated_at=now() WHERE id=%s", (run_id,))
            await self.set_status(run_id, "searching")
            self._spawn(self.execute_run(run_id))
        return {"status": "running", "reused_existing_evidence": sufficient}

    # -------------------------------------------------------------- progress
    async def _update_progress(self, run_id) -> None:
        counts = await fetch_one(
            """SELECT
                 (SELECT COUNT(*) FROM sources WHERE run_id=%s) AS sources,
                 (SELECT COUNT(*) FROM documents WHERE run_id=%s) AS documents,
                 (SELECT COUNT(*) FROM entities WHERE run_id=%s) AS entities,
                 (SELECT COUNT(*) FROM claims WHERE run_id=%s) AS claims,
                 (SELECT COUNT(*) FROM evidence WHERE run_id=%s) AS evidence,
                 (SELECT COUNT(*) FROM verification_results WHERE run_id=%s
                    AND verdict IN ('verified','inference')) AS verified,
                 (SELECT COUNT(*) FROM verification_results WHERE run_id=%s
                    AND verdict='contradicted') AS contradictions,
                 (SELECT COUNT(*) FROM tasks WHERE run_id=%s AND status='completed') AS tasks_done,
                 (SELECT COUNT(*) FROM tasks WHERE run_id=%s) AS tasks_total""",
            (run_id,) * 9)
        await execute("UPDATE research_runs SET progress=%s, updated_at=now() WHERE id=%s",
                      (J(counts), run_id))


_orchestrator: Orchestrator | None = None


def get_orchestrator() -> Orchestrator:
    """Process-wide orchestrator: connector caches persist across runs."""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = Orchestrator()
    return _orchestrator

