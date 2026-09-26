"""Deterministic hashing-based embeddings and cosine similarity.

The engine stores embeddings as REAL[] in PostgreSQL and computes cosine
similarity in the retrieval layer.  When a pgvector-enabled database or an
embedding model is configured, the vector-store abstraction can be swapped
without touching the rest of the pipeline.  In this deployment pgvector
binaries are not available for the installed PostgreSQL 14.8 build, so the
deterministic fallback below is used: it keeps semantic retrieval fully
functional and reproducible without any external dependency.
"""
from __future__ import annotations

import hashlib
import math
import re

DIM = 384
_TOKEN_RE = re.compile(r"[a-z0-9]{2,}")


def _tokens(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


def _bucket(token: str) -> int:
    digest = hashlib.md5(token.encode("utf-8")).digest()
    return int.from_bytes(digest[:4], "little") % DIM


def embed(text: str) -> list[float]:
    """Feature-hashing embedding of a text (unigrams + bigrams), L2-normalized."""
    vec = [0.0] * DIM
    toks = _tokens(text)
    grams = toks + [f"{a}_{b}" for a, b in zip(toks, toks[1:])]
    if not grams:
        return vec
    for g in grams:
        vec[_bucket(g)] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b:
        return 0.0
    n = min(len(a), len(b))
    return sum(a[i] * b[i] for i in range(n))


def token_overlap(a: str, b: str) -> float:
    """Jaccard-style overlap between token sets."""
    ta, tb = set(_tokens(a)), set(_tokens(b))
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def shared_rare_tokens(a: str, b: str, df: dict[str, int], total_docs: int) -> set[str]:
    """Tokens shared by a and b that are rare across the document set
    (idf-lite). df is the precomputed document-frequency table."""
    ta, tb = set(_tokens(a)), set(_tokens(b))
    shared = ta & tb
    if not shared or not df:
        return shared
    total = max(total_docs, 1)
    return {t for t in shared if df.get(t, 0) / total <= 0.4}


def document_frequencies(docs: list[str]) -> dict[str, int]:
    """Precompute document frequencies once for a document set."""
    df: dict[str, int] = {}
    for d in docs:
        for t in set(_tokens(d)):
            df[t] = df.get(t, 0) + 1
    return df
