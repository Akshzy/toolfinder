"""Claim extraction with claim-level provenance.

Claims are extracted from retrieved documents only — never from model
prior knowledge.  Every claim keeps the exact supporting quote, its source
and document ids so the chain Claim → Evidence → Source stays inspectable.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from backend.app.embedding import _tokens

_FACT_HINTS = re.compile(
    r"\b(is|are|was|were|has|have|had|supports|supports|written|built|released|"
    r"published|created|provides|provides|uses|uses|runs|runs|includes|"
    r"consists|means|refers|developed|maintained|licensed|version|"
    r"\d+(\.\d+)?|%|million|thousand|billion)\b", re.IGNORECASE)
_OPINION_HINTS = re.compile(
    r"\b(i think|in my opinion|in my view|should|should be|must be|arguably|"
    r"best|worst|great|excellent|terrible|overrated|underrated)\b", re.IGNORECASE)
_HEDGE_HINTS = re.compile(
    r"\b(maybe|might|may|could|possibly|appears|seems|reportedly|allegedly|"
    r"unclear|uncertain|not clear|likely)\b", re.IGNORECASE)

_MIN_LEN, _MAX_LEN = 40, 400

# section weights: primary-source sections rank higher in briefings
SECTION_WEIGHTS = {
    "metadata": 1.0, "README": 0.95, "dependencies": 0.9, "page": 0.8,
    "release": 0.6, "issue": 0.6, "commit": 0.35,
}

# classifier/list fragments from config files (setup.cfg, pyproject.toml)
_CLASSIFIER_RE = re.compile(r"\w+\s*::\s*\w+")
_LIST_ITEM_RE = re.compile(r"^[-*\"'\s]+")
_HTML_TAG_RE = re.compile(r"<[^>]{1,300}>")
_MD_ARTIFACT_RE = re.compile(r"\*{1,3}|_{1,3}|^\"|\"$|`", re.MULTILINE)
_BINARY_DIFF_RE = re.compile(r"Binary file not shown|^BIN\s+\+|^\d+ \+\s*\d+ -")


def _sentences(text: str) -> list[str]:
    parts = re.split(r"(?<=[.!?])\s+|\n{1,}", text)
    return [p.strip() for p in parts if p.strip()]


def _fingerprint(text: str) -> str:
    norm = " ".join(sorted(set(_tokens(text))))
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


def _clean_sentence(sent: str) -> str | None:
    """Strip HTML tags and markdown artifacts; reject HTML-only fragments."""
    if _HTML_TAG_RE.search(sent):
        residue = _HTML_TAG_RE.sub(" ", sent)
        residue = re.sub(r"\s+", " ", residue).strip()
        if len(residue) < _MIN_LEN:
            return None
        sent = residue
    return _MD_ARTIFACT_RE.sub("", sent).strip()


def extract_claims(docs: list[dict[str, Any]], max_per_doc: int = 12) -> list[dict[str, Any]]:
    """Extract claims from documents. Returns [{text, kind, source_id,
    document_id, quote, topic, section, section_weight, fingerprint}]."""
    claims: list[dict[str, Any]] = []
    seen: set[str] = set()

    for d in docs:
        content = d.get("content", "")
        source_id, doc_id = d.get("source_id"), d.get("id")
        meta = d.get("metadata") or {}
        section = meta.get("section", "")
        # commit messages are low-value for claim extraction
        doc_limit = 2 if section == "commit" else max_per_doc
        doc_claims = 0
        for sent in _sentences(content):
            if doc_claims >= doc_limit:
                break
            if not (_MIN_LEN <= len(sent) <= _MAX_LEN):
                continue
            if not _FACT_HINTS.search(sent):
                continue
            if _CLASSIFIER_RE.search(sent) or _LIST_ITEM_RE.match(sent):
                continue
            if _BINARY_DIFF_RE.search(sent):
                continue
            cleaned = _clean_sentence(sent)
            if cleaned is None or not (_MIN_LEN <= len(cleaned) <= _MAX_LEN):
                continue
            sent = cleaned
            fp = _fingerprint(sent)
            if fp in seen:
                continue
            seen.add(fp)
            kind = "fact"
            if _OPINION_HINTS.search(sent) and not _FACT_HINTS.search(sent[: len(sent) // 2]):
                kind = "opinion"
            elif _HEDGE_HINTS.search(sent):
                kind = "uncertainty"
            topic = _topic_for(sent, meta)
            claims.append({
                "text": sent,
                "kind": kind,
                "source_id": source_id,
                "document_id": doc_id,
                "quote": sent,
                "topic": topic,
                "section": section,
                "section_weight": SECTION_WEIGHTS.get(section, 0.7),
                "fingerprint": fp,
            })
            doc_claims += 1
    return claims


def _topic_for(sent: str, meta: dict[str, Any]) -> str:
    """Topic label used to group findings in the briefing.

    Deterministic: metadata-based (repo/domain) when available — never
    capitalized-token guesses, which pick up author names and noise."""
    repo = meta.get("repo") or meta.get("full_name")
    if repo:
        return f"github:{repo}"
    domain = meta.get("domain")
    if domain:
        return f"web:{domain}"
    source_type = meta.get("source_type") or ""
    section = meta.get("section") or ""
    if section and source_type:
        return f"{source_type}:{section}"
    return source_type or "general"


_CAPS_TOPIC = re.compile(r"\b([A-Z][a-zA-Z0-9]{2,}(?:\.[A-Za-z0-9]+)?)\b")


def dedupe_claims(claims: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Remove duplicate claims within a run (same fingerprint), preferring
    the copy from the higher-weighted section."""
    by_fp: dict[str, dict[str, Any]] = {}
    for c in claims:
        fp = c["fingerprint"]
        if fp not in by_fp or c.get("section_weight", 0.7) > by_fp[fp].get("section_weight", 0.7):
            by_fp[fp] = c
    return list(by_fp.values())
