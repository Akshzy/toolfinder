"""Context Engine — hybrid retrieval (keyword + semantic + metadata) and
task-specific context assembly.

Every piece of context carries provenance: document id, source id, the exact
passage and its score components.
"""
from __future__ import annotations

import math
import re
from typing import Any

from backend.app.embedding import cosine, embed, _tokens


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n{2,}", text)
    return [p.strip() for p in parts if len(p.strip()) >= 20]


def keyword_scores(focus: str, docs: list[dict[str, Any]]) -> list[float]:
    """idf-lite keyword scoring of every document against the focus text."""
    ft = set(_tokens(focus))
    if not docs:
        return []
    df: dict[str, int] = {}
    for d in docs:
        for t in set(_tokens(d.get("content", ""))):
            df[t] = df.get(t, 0) + 1
    total = max(len(docs), 1)
    scores = []
    for d in docs:
        toks = set(_tokens(d.get("content", "")))
        if not toks or not ft:
            scores.append(0.0)
            continue
        score = 0.0
        for t in ft & toks:
            idf = math.log(1 + total / (1 + df.get(t, 0)))
            score += idf
        scores.append(score)
    top = max(scores) or 1.0
    return [s / top for s in scores]


def semantic_scores(focus: str, docs: list[dict[str, Any]]) -> list[float]:
    fv = embed(focus)
    scores = []
    for d in docs:
        emb = d.get("embedding")
        if emb is None:
            emb = embed(d.get("content", ""))
        scores.append(cosine(fv, emb))
    top = max(scores) or 1.0
    return [s / top for s in scores]


def metadata_scores(docs: list[dict[str, Any]]) -> list[float]:
    """Source reliability and recency preference."""
    scores = []
    now = None
    import datetime
    now = datetime.datetime.now(datetime.timezone.utc)
    for d in docs:
        meta = d.get("meta") or d.get("metadata") or {}
        rel = float(d.get("reliability", 0.5) or 0.5)
        recency = 0.5
        published = meta.get("published_at") or meta.get("date")
        if published:
            try:
                dt = datetime.datetime.fromisoformat(str(published).replace("Z", "+00:00"))
                age_days = max((now - dt).days, 0)
                recency = max(0.0, 1.0 - age_days / 730.0)
            except Exception:  # noqa: BLE001
                recency = 0.5
        scores.append(0.7 * rel + 0.3 * recency)
    return scores


def rank_evidence(focus: str, docs: list[dict[str, Any]]) -> list[tuple[dict[str, Any], float]]:
    """Hybrid ranking: 45% keyword + 35% semantic + 20% metadata."""
    if not docs:
        return []
    kw = keyword_scores(focus, docs)
    sem = semantic_scores(focus, docs)
    met = metadata_scores(docs)
    ranked = []
    for i, d in enumerate(docs):
        score = 0.45 * kw[i] + 0.35 * sem[i] + 0.20 * met[i]
        ranked.append((d, round(score, 4)))
    ranked.sort(key=lambda pair: pair[1], reverse=True)
    return ranked


def best_passage(focus: str, content: str, window: int = 3) -> str:
    """Select the window of sentences most similar to the focus."""
    sents = _sentences(content)
    if not sents:
        return content[:400]
    fv = embed(focus)
    best, best_score = content[:400], -1.0
    for i in range(0, len(sents), max(1, window - 1)):
        chunk = " ".join(sents[i:i + window])
        score = cosine(fv, embed(chunk))
        if score > best_score:
            best, best_score = chunk, score
    return best


def build_context(focus: str, docs: list[dict[str, Any]], k: int = 8) -> list[dict[str, Any]]:
    """Task-specific context: top-k ranked evidence chunks with provenance."""
    ranked = rank_evidence(focus, docs)
    context = []
    for d, score in ranked[:k]:
        passage = best_passage(focus, d.get("content", ""))
        context.append({
            "document_id": d.get("id"),
            "source_id": d.get("source_id"),
            "source_kind": d.get("source_kind"),
            "passage": passage,
            "score": score,
        })
    return context
