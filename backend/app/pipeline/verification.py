"""Claim verification.

Checks whether claims have supporting evidence, detects contradictory
evidence, and classifies every claim as verified, inference, opinion,
uncertainty or unsupported.  Verification works exclusively on retrieved
evidence — the LLM's prior knowledge is never treated as evidence and
nothing is fabricated.
"""
from __future__ import annotations

import re
from typing import Any

from backend.app.embedding import cosine, embed, document_frequencies, shared_rare_tokens

_SUPPORT_THRESHOLD = 0.45  # corroborating evidence similarity
_CORROBORATION_STRONG = 0.62

_NEGATION_RE = re.compile(
    r"\b(is not|are not|was not|were not|not |never|no longer|cannot|can't|"
    r"doesn't|does not|don't|did not|won't|will not|without)\b", re.IGNORECASE)

_NUMBER_RE = re.compile(
    r"\b(?P<value>\d[\d,]*(?:\.\d+)?)\s*(?P<unit>%|k|k\+|m|million|billion|thousand|stars|users|issues|forks|years?)?\b",
    re.IGNORECASE)

_VERDICTS = ("verified", "inference", "opinion", "uncertain", "unsupported", "contradicted")


def _unit_norm(unit: str | None) -> str:
    if not unit:
        return ""
    u = unit.lower().rstrip("+")
    if u in ("k", "thousand"):
        return "k"
    if u in ("m", "million"):
        return "m"
    if u in ("b", "billion"):
        return "b"
    return u


def _numeric_facts(text: str) -> list[tuple[str, float, str]]:
    """Extract (context, value, unit) triples from a sentence."""
    out = []
    toks = text.split()
    for m in _NUMBER_RE.finditer(text):
        value = m.group("value").replace(",", "")
        unit = _unit_norm(m.group("unit"))
        # context: up to 4 words before the number
        start = text[: m.start()].split()
        context = " ".join(start[-4:]).lower()
        try:
            v = float(value)
        except ValueError:
            continue
        out.append((context, v, unit))
    return out


def _numeric_conflict(a: str, b: str) -> bool:
    """True when a and b state different values for the same metric."""
    fa, fb = _numeric_facts(a), _numeric_facts(b)
    for ca, va, ua in fa:
        for cb, vb, ub in fb:
            if ua and ua == ub and va != vb:
                rel = abs(va - vb) / max(va, vb, 1)
                if rel > 0.15:
                    # same metric phrase context must overlap
                    ca_toks = set(ca.split())
                    cb_toks = set(cb.split())
                    if not ca_toks or not cb_toks:
                        return True
                    overlap = len(ca_toks & cb_toks) / max(len(ca_toks | cb_toks), 1)
                    if overlap >= 0.25:
                        return True
    return False


def _is_negated(text: str) -> bool:
    return bool(_NEGATION_RE.search(text))


def verify_claims(
    claims: list[dict[str, Any]],
    evidence_items: list[dict[str, Any]],
    all_docs: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Produce verification results for every claim.

    Each result: {claim_id, verdict, confidence, supporting_evidence,
    contradicting_evidence, rationale}.
    """
    doc_texts = [d.get("content", "") for d in all_docs]
    df = document_frequencies(doc_texts)
    total_docs = max(len(doc_texts), 1)
    # precompute evidence embeddings once (evidence rows carry no embedding)
    ev_vecs: dict[Any, list[float]] = {
        e["id"]: (e.get("embedding") or embed(e.get("quote", "")))
        for e in evidence_items
    }
    results: list[dict[str, Any]] = []

    for claim in claims:
        claim_id = claim["id"]
        text = claim["text"]
        own_ev = [e for e in evidence_items if e.get("claim_id") == claim_id]
        other_ev = [
            e for e in evidence_items
            if e.get("claim_id") != claim_id and e.get("kind") in ("support", "refute")
        ]
        claim_vec = embed(text)
        doc_id = claim.get("document_id")

        supporting: list[dict[str, Any]] = []
        contradicting: list[dict[str, Any]] = []
        best_corroboration = 0.0
        corroborating_sources: set[Any] = set()

        # the claim's own provenance evidence — the exact quote retrieved from
        # its source — is always first in the supporting set
        for ev in own_ev:
            supporting.append({
                "evidence_id": ev["id"], "quote": ev.get("quote", ""),
                "source_id": ev.get("source_id"),
                "similarity": 1.0,
            })

        for ev in other_ev:
            ev_vec = ev_vecs.get(ev["id"]) or embed(ev.get("quote", ""))
            sim = cosine(claim_vec, ev_vec)
            rare = shared_rare_tokens(text, ev.get("quote", ""), df, total_docs)
            adjusted = sim + 0.08 * min(len(rare), 3)
            is_refute_kind = ev.get("kind") == "refute"
            polarity_conflict = (
                _is_negated(text) != _is_negated(ev.get("quote", ""))
                and sim >= _SUPPORT_THRESHOLD
            )
            numeric_conflict = (
                _numeric_conflict(text, ev.get("quote", ""))
                and sim >= _SUPPORT_THRESHOLD * 0.8
            )
            if is_refute_kind or polarity_conflict or numeric_conflict:
                if sim >= _SUPPORT_THRESHOLD * 0.8:
                    contradicting.append({
                        "evidence_id": ev["id"], "quote": ev.get("quote", ""),
                        "source_id": ev.get("source_id"),
                        "reason": ("refuting evidence" if is_refute_kind else
                                   "negation conflict" if polarity_conflict else
                                   "conflicting values for the same metric"),
                        "similarity": round(sim, 3),
                    })
            elif adjusted >= _SUPPORT_THRESHOLD:
                supporting.append({
                    "evidence_id": ev["id"], "quote": ev.get("quote", ""),
                    "source_id": ev.get("source_id"),
                    "similarity": round(adjusted, 3),
                })
                if sim > best_corroboration:
                    best_corroboration = sim
                if ev.get("source_id") and ev.get("source_id") != claim.get("source_id"):
                    corroborating_sources.add(ev["source_id"])

        # verdict
        if contradicting:
            verdict = "contradicted"
            confidence = max(0.3, 0.6 - 0.1 * len(contradicting))
        elif not own_ev:
            verdict = "unsupported"
            confidence = 0.2
        else:
            # quote-backed claim retrieved from a real source
            if best_corroboration >= _CORROBORATION_STRONG:
                verdict = "verified"
                confidence = min(0.95, 0.72 + 0.05 * len(supporting) +
                                 (0.1 if corroborating_sources else 0.0))
            elif best_corroboration >= _SUPPORT_THRESHOLD:
                verdict = "verified"
                confidence = min(0.85, 0.6 + 0.05 * len(supporting))
            elif claim.get("kind") == "uncertainty":
                verdict = "uncertain"
                confidence = 0.45
            elif claim.get("kind") == "opinion":
                verdict = "opinion"
                confidence = 0.4
            elif claim.get("section") in ("metadata", "dependencies") or (
                claim.get("quote") and len(claim["quote"]) > 80
            ):
                # direct primary-source extraction (e.g. repository metadata)
                verdict = "verified"
                confidence = 0.62
            else:
                verdict = "inference"
                confidence = 0.5

        evidence_quote = own_ev[0]["quote"] if own_ev else claim.get("quote", "")
        if verdict == "contradicted":
            rationale = (
                f"Conflicting evidence found: {len(contradicting)} contradicting "
                f"item(s) vs {len(supporting)} supporting item(s). "
                f"Claim quote: \"{evidence_quote[:160]}\". "
                f"Conflicts: " + " | ".join(
                    f"[{c['reason']}] \"{c['quote'][:120]}\"" for c in contradicting[:3])
            )
        elif verdict == "verified":
            rationale = (
                f"Supported by retrieved evidence ({len(supporting)} corroborating "
                f"item(s){', from ' + str(len(corroborating_sources)) + ' additional source(s)' if corroborating_sources else ''}). "
                f"Claim quote: \"{evidence_quote[:160]}\"."
            )
        elif verdict == "unsupported":
            rationale = "No supporting evidence found in retrieved sources."
        elif verdict == "opinion":
            rationale = (
                f"Statement is opinion-style and lacks full factual corroboration "
                f"({len(supporting)} corroborating item(s)). "
                f"Quote: \"{evidence_quote[:160]}\".")
        elif verdict == "uncertain":
            rationale = (
                f"Statement is hedged/uncertain; evidence does not fully confirm it "
                f"({len(supporting)} corroborating item(s)). "
                f"Quote: \"{evidence_quote[:160]}\".")
        else:  # inference
            rationale = (
                f"Only weakly corroborated ({len(supporting)} item(s)); treated as "
                f"inference rather than verified fact. "
                f"Quote: \"{evidence_quote[:160]}\".")

        results.append({
            "claim_id": claim_id,
            "verdict": verdict,
            "confidence": round(confidence, 3),
            "supporting_evidence": [s["evidence_id"] for s in supporting],
            "contradicting_evidence": [c["evidence_id"] for c in contradicting],
            "rationale": rationale,
        })
    return results
