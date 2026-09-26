"""Entity resolution.

Extracts candidate entities from retrieved content and resolves references.
Clear matches are merged; ambiguous references are NEVER silently merged —
they are kept as separate entities and surfaced with an ambiguity note.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import Any
from urllib.parse import urlparse

from backend.app.embedding import _tokens, token_overlap

_CODE_RE = re.compile(r"`([^`]{2,60})`")
_CAPS_RE = re.compile(r"\b([A-Z][a-zA-Z0-9]{1,30}(?:\s+[A-Z][a-zA-Z0-9]{1,30}){0,3})\b")
_VERSION_RE = re.compile(r"\b[vV]?\d+\.\d+(?:\.\d+)?\b")

_KNOWN_TYPES: dict[str, str] = {
    "python": "language", "javascript": "language", "typescript": "language",
    "rust": "language", "golang": "language", "java": "language", "go": "language",
    "fastapi": "software", "flask": "software", "django": "software",
    "react": "software", "vue": "software", "kubernetes": "software",
    "docker": "software", "postgresql": "software", "postgres": "software",
    "github": "platform", "gitlab": "platform",
}

_BLOCKED = {
    "the", "this", "that", "there", "these", "those", "then", "than",
    "when", "where", "which", "while", "with", "without", "will",
    "github", "readme", "issue", "issues", "release", "releases", "commit",
    "commits", "license", "star", "stars", "fork", "forks", "commit",
    "december", "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "state",
    "published", "author", "written", "mit", "apache", "gpl", "bsd",
}

# common sentence-start words that are not entities when standing alone
_SENTENCE_START_STOP = {
    "in", "it", "here", "we", "to", "for", "draw", "when", "while",
    "you", "your", "they", "their", "then", "if", "as", "at", "by",
    "an", "a", "and", "or", "but", "not", "no", "yes", "he", "she",
    "his", "her", "its", "our", "us", "me", "my", "i", "so", "on",
    "do", "does", "did", "has", "have", "had", "was", "were", "is",
    "are", "be", "been", "can", "could", "should", "would", "this",
}


def _normalize(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", name.lower()).strip()


def extract_candidates(docs: list[dict[str, Any]], sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Extract entity candidates with contexts. Returns [{name, kind_hint,
    contexts: [{document_id, source_id, snippet}], count}]."""
    bag: dict[str, dict[str, Any]] = {}

    def add(name: str, kind_hint: str | None, doc_id: Any, source_id: Any, snippet: str) -> None:
        name = name.strip().strip(".,:;!?()[]")
        if not name or len(name) < 2:
            return
        norm = _normalize(name)
        if not norm or norm in _BLOCKED or all(t in _BLOCKED for t in norm.split()):
            return
        if norm.isdigit():
            return
        # single common sentence-start words are not entities
        if len(norm.split()) == 1 and norm in _SENTENCE_START_STOP:
            return
        key = norm
        entry = bag.setdefault(key, {"name": name, "norm": norm, "kind_hint": kind_hint,
                                     "contexts": [], "count": 0})
        entry["count"] += 1
        entry["contexts"].append({"document_id": doc_id, "source_id": source_id,
                                  "snippet": snippet[:300]})

    for d in docs:
        content = d.get("content", "")
        doc_id, source_id = d.get("id"), d.get("source_id")
        for m in _CODE_RE.finditer(content[:6000]):
            add(m.group(1), None, doc_id, source_id, m.group(0))
        for m in _CAPS_RE.finditer(content[:12000]):
            add(m.group(1), None, doc_id, source_id, m.group(0))
        meta = d.get("metadata") or {}
        if meta.get("source_type") == "github":
            for field_name in ("full_name", "repo", "owner", "language", "file"):
                if meta.get(field_name):
                    add(str(meta[field_name]), "software", doc_id, source_id,
                        f"{field_name}: {meta[field_name]}")

    for s in sources:
        meta = s.get("metadata") or {}
        if meta.get("owner") and meta.get("repo"):
            add(f"{meta['owner']}/{meta['repo']}", "software", None, s.get("id"),
                f"repository {meta['owner']}/{meta['repo']}")
        domain = None
        url = s.get("url") or ""
        if url.startswith("http"):
            domain = re.sub(r"^www\.", "", urlparse(url).netloc)
        if domain and domain not in ("github.com", "duckduckgo.com"):
            add(domain, "organization", None, s.get("id"), f"domain {domain}")

    return list(bag.values())


def resolve(candidates: list[dict[str, Any]]) -> dict[str, Any]:
    """Resolve candidates into entities.

    Rules:
      - exact normalized match → merge into one entity (aliases kept)
      - high-similarity names with compatible context → merge with alias
      - same/similar name with CONFLICTING context (different types, or a
        name that maps to clearly different entities) → NOT merged; both
        entities are kept and marked ambiguous with a note.
    """
    entities: list[dict[str, Any]] = []
    by_norm: dict[str, dict[str, Any]] = {}

    for cand in sorted(candidates, key=lambda c: -c["count"]):
        norm, name = cand["norm"], cand["name"]
        hint = cand["kind_hint"]
        target = by_norm.get(norm)
        if target is None:
            # fuzzy merge against existing entities with compatible hint
            for ent in entities:
                sim = token_overlap(norm, ent["norm"])
                if sim >= 0.8 and (hint is None or ent["type"] in (None, hint, "unknown")):
                    target = ent
                    break
        if target is not None:
            if name not in target["aliases"] and name != target["canonical_name"]:
                target["aliases"].append(name)
            target["mention_count"] += cand["count"]
            target["contexts"].extend(cand["contexts"])
            # conflicting kind hints on merge → ambiguous, never silently merged
            if (hint is not None and target["type"] not in (None, "unknown")
                    and hint != target["type"]):
                target["ambiguous"] = True
                if not target["ambiguity_note"]:
                    target["ambiguity_note"] = (
                        f"Conflicting entity types detected ({target['type']} vs {hint}); "
                        "references were kept under one entry and flagged for review.")
            continue

        entity = {
            "canonical_name": name,
            "norm": norm,
            "type": hint or _KNOWN_TYPES.get(norm.split()[0], None) or "other",
            "aliases": [name],
            "ambiguous": False,
            "ambiguity_note": None,
            "mention_count": cand["count"],
            "contexts": list(cand["contexts"]),
        }
        entities.append(entity)
        by_norm[norm] = entity

    # ambiguity detection: same normalized name appearing as distinct entities
    seen_norms: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ent in entities:
        seen_norms[ent["norm"]].append(ent)
    for norm, group in seen_norms.items():
        if len(group) > 1:
            names = [g["canonical_name"] for g in group]
            for g in group:
                g["ambiguous"] = True
                g["ambiguity_note"] = (
                    f"'{norm}' could refer to multiple distinct entities "
                    f"({', '.join(names)}); references were NOT merged.")
        # conflicting types for merged aliases
        for g in group:
            types = {g["type"]} | {_KNOWN_TYPES.get(_normalize(a).split()[0])
                                   for a in g["aliases"] if _normalize(a).split()}
            types.discard(None)
            if len(types) > 1 and not g["ambiguous"]:
                g["ambiguous"] = True
                g["ambiguity_note"] = (
                    f"Conflicting entity types detected ({', '.join(sorted(types))}); "
                    "references were kept separate.")

    # context-conflict ambiguity: one entity whose contexts come from clearly
    # different domains with disjoint vocabularies (e.g. 'pi' constant vs a
    # software product) — surface as uncertain, do not merge anything.
    for ent in entities:
        if ent["ambiguous"] or len(ent["contexts"]) < 2:
            continue
        domains = {c.get("source_id") for c in ent["contexts"] if c.get("source_id")}
        if len(domains) >= 2 and ent["type"] in ("other", None):
            snippets = [c["snippet"].lower() for c in ent["contexts"][:6]]
            base = set(_tokens(snippets[0]))
            disjoint = 0
            for sn in snippets[1:]:
                st = set(_tokens(sn))
                if st and base and len(base & st) / max(len(base | st), 1) < 0.08:
                    disjoint += 1
            if disjoint >= 2:
                ent["ambiguous"] = True
                ent["ambiguity_note"] = (
                    "References to this name appear in unrelated contexts; "
                    "the entity was NOT merged and requires disambiguation.")

    links = []
    seen_doc_for_entity: dict[str, set] = {}
    for ent in entities:
        seen_docs: set = set()
        for c in ent["contexts"]:
            did = c.get("document_id")
            if did and did not in seen_docs:
                seen_docs.add(did)
                links.append({"entity": ent["canonical_name"],
                              "document_id": did,
                              "source_id": c.get("source_id")})
        ent.pop("contexts", None)

    # entity co-occurrence within the same document → related_to links
    by_doc = defaultdict(set)
    for l in links:
        by_doc[l["document_id"]].add(l["entity"])
    related = []
    for _doc, ents in by_doc.items():
        ordered = sorted(ents)
        for i in range(len(ordered)):
            for j in range(i + 1, len(ordered)):
                related.append({"a": ordered[i], "b": ordered[j]})

    return {"entities": entities, "links": links, "related": related}
