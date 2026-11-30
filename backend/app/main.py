"""Evidence-Driven AI Research Engine — FastAPI application."""
from __future__ import annotations

import re
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from backend.app.config import get_settings
from backend.app.db import close_pool, fetch_all, fetch_one
from backend.app.orchestrator import get_orchestrator

app = FastAPI(title="Evidence-Driven AI Research Engine", version="0.1.0")
settings = get_settings()

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def serialize(value: Any) -> Any:
    """JSON-safe serialization of DB rows (UUID, datetime, Decimal)."""
    if isinstance(value, dict):
        return {k: serialize(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [serialize(v) for v in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


class ResearchRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)


class FollowupRequest(BaseModel):
    question: str = Field(min_length=3, max_length=2000)


@app.get("/api/health")
async def health() -> dict:
    return {"status": "healthy"}


@app.get("/api/ready")
async def ready() -> dict:
    try:
        await fetch_one("SELECT 1 AS ok")
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=503, detail="database unavailable") from exc
    return {"status": "ready", "database": "connected"}


@app.post("/api/research")
async def start_research(body: ResearchRequest) -> dict:
    orchestrator = get_orchestrator()
    run_id = await orchestrator.create_run(body.question.strip())
    run = await fetch_one("SELECT * FROM research_runs WHERE id=%s", (run_id,))
    tasks = await fetch_all(
        "SELECT * FROM tasks WHERE run_id=%s ORDER BY seq", (run_id,))
    return {"run_id": run_id, "run": serialize(run),
            "tasks": [serialize(t) for t in tasks]}


@app.get("/api/runs")
async def list_runs() -> dict:
    runs = await fetch_all(
        """SELECT r.id, r.question, r.goal, r.status, r.progress, r.error,
                  r.created_at, r.updated_at
           FROM research_runs r ORDER BY r.created_at DESC LIMIT 100""")
    return {"runs": [serialize(r) for r in runs]}


async def _load_run_or_404(run_id: str) -> dict:
    try:
        rid = uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="run not found")
    run = await fetch_one("SELECT * FROM research_runs WHERE id=%s", (rid,))
    if not run:
        raise HTTPException(status_code=404, detail="run not found")
    return run


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str) -> dict:
    run = await _load_run_or_404(run_id)
    rid = uuid.UUID(run_id)
    tasks = await fetch_all(
        "SELECT * FROM tasks WHERE run_id=%s ORDER BY seq, created_at", (rid,))
    sources = await fetch_all(
        """SELECT s.*, (SELECT COUNT(*) FROM documents d WHERE d.source_id=s.id) AS document_count
           FROM sources s WHERE s.run_id=%s ORDER BY s.reliability DESC, s.created_at""", (rid,))
    entities = await fetch_all(
        "SELECT * FROM entities WHERE run_id=%s ORDER BY mention_count DESC", (rid,))
    claims = await fetch_all(
        """SELECT c.*, v.verdict, v.confidence, v.rationale, v.supporting_evidence,
                  v.contradicting_evidence, s.title AS source_title, s.url AS source_url,
                  s.kind AS source_kind
           FROM claims c
           LEFT JOIN verification_results v ON v.claim_id = c.id
           LEFT JOIN sources s ON s.id = c.source_id
           WHERE c.run_id=%s ORDER BY v.confidence DESC NULLS LAST, c.created_at""", (rid,))
    verification = await fetch_all(
        "SELECT * FROM verification_results WHERE run_id=%s", (rid,))
    return {
        "run": serialize(run),
        "tasks": [serialize(t) for t in tasks],
        "sources": [serialize(s) for s in sources],
        "entities": [serialize(e) for e in entities],
        "claims": [serialize(c) for c in claims],
        "verification": [serialize(v) for v in verification],
        "briefing": serialize(run.get("briefing")),
    }


@app.get("/api/runs/{run_id}/timeline")
async def get_timeline(run_id: str) -> dict:
    rid = uuid.UUID(_run_id_or_404_id(run_id))
    events = await fetch_all(
        """SELECT e.*, t.title AS task_title, t.kind AS task_kind
           FROM timeline_events e LEFT JOIN tasks t ON t.id = e.task_id
           WHERE e.run_id=%s ORDER BY e.created_at, e.id""", (rid,))
    return {"events": [serialize(e) for e in events]}


def _run_id_or_404_id(run_id: str) -> str:
    try:
        uuid.UUID(run_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="run not found")
    return run_id


@app.get("/api/runs/{run_id}/claims")
async def get_claims(run_id: str) -> dict:
    rid = uuid.UUID(_run_id_or_404_id(run_id))
    claims = await fetch_all(
        """SELECT c.*, v.verdict, v.confidence, v.rationale, v.supporting_evidence,
                  v.contradicting_evidence, s.title AS source_title, s.url AS source_url,
                  s.kind AS source_kind
           FROM claims c
           LEFT JOIN verification_results v ON v.claim_id = c.id
           LEFT JOIN sources s ON s.id = c.source_id
           WHERE c.run_id=%s ORDER BY v.confidence DESC NULLS LAST""", (rid,))
    return {"claims": [serialize(c) for c in claims]}


@app.get("/api/runs/{run_id}/evidence")
async def get_evidence(run_id: str) -> dict:
    rid = uuid.UUID(_run_id_or_404_id(run_id))
    evidence = await fetch_all(
        """SELECT e.*, c.text AS claim_text, c.kind AS claim_kind,
                  s.title AS source_title, s.url AS source_url, s.kind AS source_kind,
                  s.reliability AS source_reliability
           FROM evidence e
           LEFT JOIN claims c ON c.id = e.claim_id
           LEFT JOIN sources s ON s.id = e.source_id
           WHERE e.run_id=%s
           ORDER BY e.strength DESC, e.created_at""", (rid,))
    return {"evidence": [serialize(e) for e in evidence]}


@app.get("/api/runs/{run_id}/sources")
async def get_run_sources(run_id: str) -> dict:
    rid = uuid.UUID(_run_id_or_404_id(run_id))
    sources = await fetch_all(
        """SELECT s.*, (SELECT COUNT(*) FROM documents d WHERE d.source_id=s.id) AS document_count
           FROM sources s WHERE s.run_id=%s ORDER BY s.reliability DESC, s.created_at""", (rid,))
    return {"sources": [serialize(s) for s in sources]}


@app.get("/api/runs/{run_id}/entities")
async def get_entities(run_id: str) -> dict:
    rid = uuid.UUID(_run_id_or_404_id(run_id))
    entities = await fetch_all(
        "SELECT * FROM entities WHERE run_id=%s ORDER BY mention_count DESC", (rid,))
    out = []
    for e in entities:
        row = serialize(e)
        # expose the normalized name used for resolution decisions
        row["norm"] = re.sub(r"[^a-z0-9]+", " ", (row.get("canonical_name") or "").lower()).strip()
        out.append(row)
    return {"entities": out}


@app.get("/api/runs/{run_id}/graph")
async def get_graph(run_id: str) -> dict:
    rid = uuid.UUID(_run_id_or_404_id(run_id))
    rels = await fetch_all(
        "SELECT * FROM relationships WHERE run_id=%s", (rid,))
    # collect all referenced node ids by type
    nodes_by_type: dict[str, dict[str, dict]] = {"entity": {}, "claim": {},
                                                 "evidence": {}, "document": {}, "source": {}}
    node_meta = {
        "entity": ("SELECT id, canonical_name AS label, type, ambiguous, ambiguity_note "
                   "FROM entities WHERE run_id=%s AND id = ANY(%s)"),
        "claim": ("SELECT id, text AS label, kind, topic FROM claims "
                  "WHERE run_id=%s AND id = ANY(%s)"),
        "evidence": ("SELECT id, kind, quote AS label FROM evidence "
                     "WHERE run_id=%s AND id = ANY(%s)"),
        "document": ("SELECT d.id, s.title AS label, d.metadata FROM documents d "
                     "JOIN sources s ON s.id=d.source_id WHERE d.run_id=%s AND d.id = ANY(%s)"),
        "source": ("SELECT id, title AS label, kind, url FROM sources "
                   "WHERE run_id=%s AND id = ANY(%s)"),
    }
    ids_by_type: dict[str, list] = {}
    for r in rels:
        for side in ("subject", "object"):
            ntype = r[f"{side}_type"]
            nid = r[f"{side}_id"]
            if ntype in node_meta:
                ids_by_type.setdefault(ntype, {})
                ids_by_type[ntype][str(nid)] = uuid.UUID(str(nid))
    for ntype, idmap in ids_by_type.items():
        if not idmap:
            continue
        rows = await fetch_all(node_meta[ntype], (rid, list(idmap.values())))
        for row in rows:
            nodes_by_type[ntype][str(row["id"])] = serialize(row)
    nodes = []
    for ntype, nodes_map in nodes_by_type.items():
        for nid, node in nodes_map.items():
            nodes.append({"id": nid, "type": ntype, **node})
    edges = [
        {
            "id": str(r["id"]),
            "source": str(r["subject_id"]),
            "target": str(r["object_id"]),
            "predicate": r["predicate"],
            "confidence": float(r["confidence"]),
        }
        for r in rels
        if str(r["subject_id"]) in {n["id"] for n in nodes}
        and str(r["object_id"]) in {n["id"] for n in nodes}
    ]
    return {"nodes": nodes, "edges": edges}


@app.get("/api/sources/{source_id}")
async def get_source(source_id: str) -> dict:
    try:
        sid = uuid.UUID(source_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="source not found")
    source = await fetch_one("SELECT * FROM sources WHERE id=%s", (sid,))
    if not source:
        raise HTTPException(status_code=404, detail="source not found")
    documents = await fetch_all(
        "SELECT id, content, metadata, created_at FROM documents WHERE source_id=%s", (sid,))
    claims = await fetch_all(
        """SELECT c.id, c.text, c.kind, c.quote, v.verdict, v.confidence
           FROM claims c
           LEFT JOIN verification_results v ON v.claim_id = c.id
           WHERE c.source_id=%s ORDER BY v.confidence DESC NULLS LAST""", (sid,))
    evidence = await fetch_all(
        """SELECT e.id, e.kind, e.quote, c.id AS claim_id, c.text AS claim_text
           FROM evidence e LEFT JOIN claims c ON c.id = e.claim_id
           WHERE e.source_id=%s""", (sid,))
    return {"source": serialize(source), "documents": [serialize(d) for d in documents],
            "claims": [serialize(c) for c in claims],
            "evidence": [serialize(e) for e in evidence]}


@app.post("/api/runs/{run_id}/resume")
async def resume_run(run_id: str) -> dict:
    await _load_run_or_404(run_id)
    try:
        result = await get_orchestrator().resume_run(run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return result


@app.post("/api/runs/{run_id}/tasks/{task_id}/retry")
async def retry_task(run_id: str, task_id: str) -> dict:
    await _load_run_or_404(run_id)
    try:
        result = await get_orchestrator().retry_task(run_id, task_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return result


@app.post("/api/runs/{run_id}/followup")
async def followup(run_id: str, body: FollowupRequest) -> dict:
    await _load_run_or_404(run_id)
    try:
        result = await get_orchestrator().followup(run_id, body.question.strip())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return result


@app.on_event("shutdown")
async def shutdown() -> None:
    await close_pool()

