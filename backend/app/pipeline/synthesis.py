"""AI synthesis: produces the final cited briefing from VERIFIED research
context only.

Two paths:
  - LLM synthesis when a provider is configured — with a strict
    "use only the provided verified context" instruction and an
    anti-fabrication check on the output.
  - Deterministic extractive synthesis (used when no provider is
    configured): the briefing is composed directly from verified claims,
    their evidence and sources. Nothing is invented; unsupported claims
    are excluded from findings and counted.
"""
from __future__ import annotations

import json
from typing import Any

from backend.app.llm import LLMProvider

_BRIEFING_SYSTEM = (
    "You are a research analyst. Write a cited briefing using ONLY the "
    "verified research context provided. Never invent claims, evidence or "
    "citations. Preserve the chain: final claim -> evidence -> source. "
    'Respond with JSON only: {"summary": str, "sections": [{"title": str, '
    '"claim_ids": [str...]}]}. Section titles are short topic labels. Only '
    "reference claim ids that were provided."
)


def synthesize(
    question: str,
    claims: list[dict[str, Any]],
    verification: list[dict[str, Any]],
    evidence_items: list[dict[str, Any]],
    sources: list[dict[str, Any]],
    provider: LLMProvider | None = None,
) -> dict[str, Any]:
    verdict_by_claim = {v["claim_id"]: v for v in verification}
    evidence_by_id = {e["id"]: e for e in evidence_items}
    sources_by_id = {s["id"]: s for s in sources}

    included: list[dict[str, Any]] = []
    excluded_unsupported = 0
    for claim in claims:
        v = verdict_by_claim.get(claim["id"])
        verdict = v["verdict"] if v else "unsupported"
        if verdict in ("unsupported",):
            excluded_unsupported += 1
            continue
        if verdict in ("opinion", "uncertain", "inference", "verified", "contradicted"):
            included.append(claim)

    # verified context passed to any LLM (verified + inference + contradicted
    # claims; each with its evidence and source provenance)
    verified_context = _verified_context(included, verdict_by_claim, evidence_by_id, sources_by_id)

    if provider is not None:
        llm_briefing = _llm_briefing(question, verified_context, provider)
        if llm_briefing is not None:
            llm_briefing["excluded_unsupported"] = excluded_unsupported
            llm_briefing["verified_only"] = True
            llm_briefing["citations"] = _citations_for(claims, verdict_by_claim,
                                                       evidence_by_id, sources_by_id, included)
            return llm_briefing

    briefing = _extractive_briefing(
        question, included, verdict_by_claim, evidence_by_id, sources_by_id)
    briefing["excluded_unsupported"] = excluded_unsupported
    briefing["verified_only"] = True
    return briefing


def _evidence_cards(
    claim: dict[str, Any],
    verdict_by_claim: dict[str, Any],
    evidence_by_id: dict[str, Any],
    sources_by_id: dict[str, Any],
) -> list[dict[str, Any]]:
    v = verdict_by_claim.get(claim["id"], {})
    cards = []
    ev_ids = list(v.get("supporting_evidence", []) or [])
    # the claim's own provenance evidence always comes first
    own = [e for e in evidence_items_of(claim, evidence_by_id)]
    for ev in own + [evidence_by_id[i] for i in ev_ids if i in evidence_by_id]:
        if ev is None:
            continue
        if any(c.get("evidence_id") == ev.get("id") for c in cards):
            continue
        src = sources_by_id.get(ev.get("source_id"), {})
        cards.append({
            "evidence_id": ev.get("id"),
            "quote": ev.get("quote", ""),
            "kind": ev.get("kind", "support"),
            "source_id": ev.get("source_id"),
            "source_title": src.get("title"),
            "source_url": src.get("url"),
            "source_kind": src.get("kind"),
        })
    # contradicting evidence
    for eid in v.get("contradicting_evidence", []) or []:
        ev = evidence_by_id.get(eid)
        if not ev:
            continue
        src = sources_by_id.get(ev.get("source_id"), {})
        cards.append({
            "evidence_id": ev.get("id"),
            "quote": ev.get("quote", ""),
            "kind": "refute",
            "source_id": ev.get("source_id"),
            "source_title": src.get("title"),
            "source_url": src.get("url"),
            "source_kind": src.get("kind"),
        })
    return cards


def evidence_items_of(claim: dict[str, Any], evidence_by_id: dict[str, Any]) -> list[dict[str, Any]]:
    return [e for e in evidence_by_id.values() if e.get("claim_id") == claim["id"]]


def _verified_context(
    claims: list[dict[str, Any]],
    verdict_by_claim: dict[str, Any],
    evidence_by_id: dict[str, Any],
    sources_by_id: dict[str, Any],
) -> list[dict[str, Any]]:
    context = []
    for claim in claims:
        v = verdict_by_claim.get(claim["id"], {})
        context.append({
            "claim_id": claim["id"],
            "claim": claim["text"],
            "verdict": v.get("verdict", "unsupported"),
            "confidence": v.get("confidence", 0.5),
            "evidence": [
                {"quote": e.get("quote", ""), "source": sources_by_id.get(e.get("source_id"), {}).get("title"),
                 "url": sources_by_id.get(e.get("source_id"), {}).get("url")}
                for e in evidence_items_of(claim, evidence_by_id)
            ],
        })
    return context


def _citations_for(
    claims: list[dict[str, Any]],
    verdict_by_claim: dict[str, Any],
    evidence_by_id: dict[str, Any],
    sources_by_id: dict[str, Any],
    included: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Sources actually used by included claims — never fabricated."""
    used: dict[str, dict[str, Any]] = {}
    for claim in included:
        for card in _evidence_cards(claim, verdict_by_claim, evidence_by_id, sources_by_id):
            sid = card.get("source_id")
            if sid and sid in sources_by_id and sid not in used:
                used[sid] = {
                    "source_id": sid,
                    "title": sources_by_id[sid].get("title"),
                    "url": sources_by_id[sid].get("url"),
                    "kind": sources_by_id[sid].get("kind"),
                    "reliability": float(sources_by_id[sid].get("reliability", 0.5) or 0.5),
                }
    return sorted(used.values(), key=lambda c: -c["reliability"])


def _extractive_briefing(
    question: str,
    included: list[dict[str, Any]],
    verdict_by_claim: dict[str, Any],
    evidence_by_id: dict[str, Any],
    sources_by_id: dict[str, Any],
) -> dict[str, Any]:
    # rank included claims by relevance-to-question x confidence x section
    # weight x source reliability - the summary leads with what was asked
    from backend.app.embedding import cosine, embed, token_overlap
    from backend.app.pipeline.claim_extraction import SECTION_WEIGHTS
    q_vec = embed(question)

    def _relevance(c: dict[str, Any]) -> float:
        return (max(cosine(q_vec, embed(c["text"])), 0.0)
                + 2.0 * token_overlap(question, c["text"]))

    def _rank_key(c: dict[str, Any]) -> float:
        v = verdict_by_claim.get(c["id"], {})
        conf = float(v.get("confidence", 0.5) or 0.5)
        weight = float(SECTION_WEIGHTS.get(c.get("section"), 0.7))
        src = sources_by_id.get(c.get("source_id"), {})
        rel = float(src.get("reliability", 0.5) or 0.5)
        return (0.4 * _relevance(c) + 0.6 * conf) * weight * (0.5 + 0.5 * rel)

    ranked = sorted(included, key=_rank_key, reverse=True)

    verified = [c for c in ranked if verdict_by_claim.get(c["id"], {}).get("verdict") in ("verified", "inference")]
    contradicted = [c for c in ranked if verdict_by_claim.get(c["id"], {}).get("verdict") == "contradicted"]
    uncertain = [c for c in ranked if verdict_by_claim.get(c["id"], {}).get("verdict") in ("uncertain", "opinion")]

    n_sources = len({c.get("source_id") for c in verified if c.get("source_id")})
    summary_claims = [c["text"] for c in verified[:5]]
    summary = (
        f"Research briefing for: {question[:200]}\n\n"
        f"Based on {len(verified)} verified/inferred finding(s) from {n_sources} "
        f"distinct source(s). Key findings:\n" +
        "\n".join(f"- {t}" for t in summary_claims)
    ) if summary_claims else (
        f"Research briefing for: {question[:200]}\n\n"
        "No verified findings could be established from retrieved sources."
    )

    # group findings by topic
    sections: dict[str, dict[str, Any]] = {}
    for claim in ranked:
        v = verdict_by_claim.get(claim["id"], {})
        topic = claim.get("topic") or "general"
        section = sections.setdefault(topic, {"title": topic, "claims": []})
        section["claims"].append({
            "claim_id": claim["id"],
            "text": claim["text"],
            "verdict": v.get("verdict", "unsupported"),
            "confidence": v.get("confidence", 0.5),
            "rationale": v.get("rationale", ""),
            "evidence": _evidence_cards(claim, verdict_by_claim, evidence_by_id, sources_by_id),
        })

    contradictions = []
    for claim in contradicted:
        v = verdict_by_claim.get(claim["id"], {})
        cards = _evidence_cards(claim, verdict_by_claim, evidence_by_id, sources_by_id)
        supporting = [c for c in cards if c.get("kind") != "refute"]
        conflicting = [c for c in cards if c.get("kind") == "refute"]
        contradictions.append({
            "claim_id": claim["id"],
            "claim": claim["text"],
            "rationale": v.get("rationale", ""),
            "supporting_sources": supporting[:3],
            "conflicting_sources": conflicting[:3],
        })

    return {
        "summary": summary,
        "sections": list(sections.values()),
        "contradictions": contradictions,
        "uncertainties": [
            {
                "claim_id": c["id"],
                "claim": c["text"],
                "verdict": verdict_by_claim.get(c["id"], {}).get("verdict"),
                "rationale": verdict_by_claim.get(c["id"], {}).get("rationale", ""),
            }
            for c in uncertain
        ],
        "citations": _citations_for(claims=ranked, verdict_by_claim=verdict_by_claim,
                                    evidence_by_id=evidence_by_id,
                                    sources_by_id=sources_by_id, included=ranked),
        "generated_by": "extractive-synthesis (deterministic, verified context only)",
    }


def _llm_briefing(
    question: str,
    verified_context: list[dict[str, Any]],
    provider: LLMProvider,
) -> dict[str, Any] | None:
    """LLM synthesis with strict anti-fabrication validation."""
    try:
        import asyncio
        user = (
            f"Research question: {question}\n\n"
            f"Verified research context (JSON):\n"
            f"{json.dumps(verified_context, ensure_ascii=False, indent=1)}"
        )
        resp = asyncio.get_event_loop().run_until_complete(
            provider.complete(_BRIEFING_SYSTEM, user))
        data = json.loads(resp.text)
        provided_ids = {c["claim_id"] for c in verified_context}
        referenced = {cid for s in data.get("sections", []) for cid in s.get("claim_ids", [])}
        unknown = referenced - provided_ids
        if unknown:
            return None  # anti-fabrication: briefing references unknown claims
        sections = []
        for s in data.get("sections", []):
            claim_cards = []
            for c in verified_context:
                if c["claim_id"] in s.get("claim_ids", []):
                    claim_cards.append({
                        "claim_id": c["claim_id"], "text": c["claim"],
                        "verdict": c["verdict"], "confidence": c["confidence"],
                        "evidence": [
                            {"quote": e.get("quote", ""), "source_title": e.get("source"),
                             "source_url": e.get("url"), "source_id": None}
                            for e in c.get("evidence", [])
                        ],
                    })
            sections.append({"title": s.get("title", "Findings"), "claims": claim_cards})
        return {
            "summary": data.get("summary", ""),
            "sections": sections,
            "contradictions": [],
            "uncertainties": [],
            "generated_by": f"llm:{provider.name}",
        }
    except Exception:  # noqa: BLE001
        return None
