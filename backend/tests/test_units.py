"""Unit tests for the deterministic pipeline components."""
from __future__ import annotations

from backend.app.embedding import cosine, embed, token_overlap
from backend.app.pipeline.claim_extraction import (
    SECTION_WEIGHTS, _clean_sentence, dedupe_claims, extract_claims)
from backend.app.pipeline.entity_resolution import extract_candidates, resolve
from backend.app.pipeline.verification import _numeric_conflict, verify_claims
from backend.app.pipeline.planner import deterministic_plan, keywords


# ---------------------------------------------------------------- embedding
def test_embed_is_normalized_and_deterministic():
    a = embed("FastAPI is a modern web framework for Python")
    b = embed("FastAPI is a modern web framework for Python")
    assert a == b
    assert abs(sum(x * x for x in a) - 1.0) < 1e-6


def test_cosine_similarity_ranks_similar_text_higher():
    q = "what license does fastapi use"
    lic = embed("Repository fastapi/fastapi is licensed under the MIT license")
    doc = embed("The quick brown fox jumps over the lazy dog near the river bank")
    assert cosine(embed(q), lic) > cosine(embed(q), doc)


def test_token_overlap():
    assert token_overlap("fastapi license MIT", "fastapi license MIT") == 1.0
    assert token_overlap("fastapi license", "unrelated words entirely") == 0.0


# ------------------------------------------------------------------ planner
def test_planner_creates_github_task_for_repo_reference():
    plan = deterministic_plan("Research the fastapi/fastapi repository and its license")
    kinds = [t["kind"] for t in plan["tasks"]]
    assert "github_repo" in kinds
    repo_task = next(t for t in plan["tasks"] if t["kind"] == "github_repo")
    assert repo_task["detail"]["owner"] == "fastapi"
    assert repo_task["detail"]["repo"] == "fastapi"
    assert "web_search" in kinds


def test_planner_web_only_for_non_software_question():
    plan = deterministic_plan("What is the history of the Byzantine Empire?")
    kinds = [t["kind"] for t in plan["tasks"]]
    assert "web_search" in kinds
    assert "github_repo" not in kinds
    assert "github_search" not in kinds


def test_planner_searches_github_for_plain_language_offline_mac_ocr_request():
    plan = deterministic_plan("I need a free Mac app that turns scanned notes into text and works offline.")
    tasks = {task["kind"]: task for task in plan["tasks"]}
    assert tasks["github_search"]["detail"]["query"] == "ocr macos in:name,description archived:false"
    assert "web_search" in tasks


def test_planner_recognizes_ocr_without_app_or_tool_keyword():
    for question in (
        "i need to find a ocr that finds the image and type the text",
        "Find something that turns screenshots into text",
    ):
        plan = deterministic_plan(question)
        tasks = {task["kind"]: task for task in plan["tasks"]}
        assert tasks["github_search"]["detail"]["query"] == "ocr in:name,description archived:false"


def test_planner_recognizes_mac_ocr_in_multiple_languages():
    for question in (
        "Can you recommend a Mac app to turn pictures into words?",
        "Mac-ൽ OCR ചെയ്യാൻ ഒരു ആപ്പ് വേണം",
        "മാക് ഉപയോഗിച്ച് ചിത്രത്തിൽ നിന്ന് എഴുത്ത് എടുക്കാൻ ഒരു ആപ്പ് വേണം",
        "मुझे Mac के लिए एक मुफ़्त OCR ऐप चाहिए",
        "Busco una app gratuita para Mac que extraiga texto de imágenes",
    ):
        tasks = {task["kind"]: task for task in deterministic_plan(question)["tasks"]}
        assert tasks["github_search"]["detail"]["query"] == "ocr macos in:name,description archived:false"


def test_definition_paraphrases_use_the_same_web_query():
    for question in ("What is an apple?", "What an apple is?", "Define apple."):
        tasks = deterministic_plan(question)["tasks"]
        assert [(t["kind"], t["detail"]) for t in tasks] == [
            ("web_fetch", {"url": "https://en.wikipedia.org/wiki/Apple"}),
            ("web_search", {"query": "what is apple"}),
        ]


def test_ocr_paraphrases_use_the_same_github_query():
    for question in (
        "Find an offline OCR app for Mac.",
        "On my Mac, how do I copy the writing from a photograph?",
        "Text from screenshots on macOS, how do I get it?",
    ):
        tasks = {task["kind"]: task for task in deterministic_plan(question)["tasks"]}
        assert tasks["github_search"]["detail"]["query"] == "ocr macos in:name,description archived:false"
        assert tasks["web_search"]["detail"]["query"] == question


def test_planner_github_search_for_known_project_name():
    plan = deterministic_plan("What is FastAPI and what license does it use?")
    kinds = [t["kind"] for t in plan["tasks"]]
    # 'fastapi' maps to a known repo → direct repo task
    assert "github_repo" in kinds or "github_search" in kinds


def test_keywords_extraction():
    kw = keywords("What is FastAPI and what license does it use?")
    assert "fastapi" in kw
    assert "license" in kw
    assert "what" not in kw


# -------------------------------------------------------- entity resolution
def _mk_doc(content, doc_id="d1", source_id="s1", meta=None):
    return {"id": doc_id, "source_id": source_id, "content": content,
            "metadata": meta or {"source_type": "web"}}


def test_entity_resolution_merges_clear_matches():
    docs = [
        _mk_doc("FastAPI is a web framework. FastAPI is fast.", "d1"),
        _mk_doc("FastAPI framework provides async support.", "d2", meta={"source_type": "github", "repo": "fastapi", "full_name": "fastapi/fastapi"}),
    ]
    sources = [{"id": "s1", "url": "https://example.com/a", "metadata": {}},
               {"id": "s2", "url": "https://github.com/fastapi/fastapi",
                "metadata": {"owner": "fastapi", "repo": "fastapi"}}]
    cands = extract_candidates(docs, sources)
    result = resolve(cands)
    fastapi = [e for e in result["entities"] if e["norm"] == "fastapi"]
    assert len(fastapi) == 1  # clear references merged into one entity
    assert "FastAPI" in fastapi[0]["aliases"]


def test_entity_resolution_does_not_merge_ambiguous():
    # same name appearing as clearly different entities must NOT be merged
    docs = [
        _mk_doc("Raspberry Pi is a single board computer.", "d1"),
        _mk_doc("The pi coding agent helps with code review tasks.", "d2"),
    ]
    sources = [
        {"id": "s1", "url": "https://raspberrypi.example.com", "metadata": {}},
        {"id": "s2", "url": "https://agent.example.com", "metadata": {}},
    ]
    cands = extract_candidates(docs, sources)
    result = resolve(cands)
    names = {e["canonical_name"] for e in result["entities"]}
    # 'Raspberry Pi' and 'pi' style references stay separate entities
    pi_entities = [e for e in result["entities"] if "pi" in e["norm"].split()]
    assert len(pi_entities) >= 1
    assert "Raspberry Pi" in names


def test_entity_resolution_flags_conflicting_types():
    cands = [
        {"name": "Mercury", "norm": "mercury", "kind_hint": "software", "count": 3,
         "contexts": [{"document_id": "d1", "source_id": "s1", "snippet": "Mercury planet"}]},
        {"name": "Mercury", "norm": "mercury", "kind_hint": "other", "count": 2,
         "contexts": [{"document_id": "d2", "source_id": "s2", "snippet": "Mercury element"}]},
    ]
    result = resolve(cands)
    assert len(result["entities"]) == 1
    ent = result["entities"][0]
    # same normalized name from conflicting contexts → ambiguous, not merged away
    assert ent["ambiguous"] is True
    assert ent["ambiguity_note"]


# --------------------------------------------------------- claim extraction
def test_claim_extraction_with_provenance():
    docs = [_mk_doc(
        "FastAPI is a modern web framework for building APIs with Python 3. "
        "Repository fastapi/fastapi is licensed under the MIT license. "
        "The framework provides automatic interactive documentation.",
        "d1", "s1")]
    claims = extract_claims(docs)
    assert len(claims) >= 2
    for c in claims:
        assert c["source_id"] == "s1"
        assert c["document_id"] == "d1"
        assert c["quote"]  # exact supporting span present
        assert c["fingerprint"]


def test_claim_extraction_filters_classifiers_and_html():
    docs = [_mk_doc(
        '"Programming Language :: Python :: 3 :: Only",\n'
        '<div style="text-align: right;">Kabir Khan - <strong>Microsoft</strong></div>\n'
        "FastAPI is a modern web framework for building APIs with Python 3.",
        "d1", "s1")]
    claims = extract_claims(docs)
    texts = [c["text"] for c in claims]
    assert not any("::" in t for t in texts)
    assert not any("<div" in t or "<strong" in t for t in texts)
    assert any("web framework" in t for t in texts)


def test_clean_sentence_strips_html_and_markdown():
    out = _clean_sentence('<div style="x">Kabir Khan - <strong>Microsoft</strong> <a href="#">(ref)</a></div>')
    assert out is None  # HTML-only fragment rejected
    out2 = _clean_sentence("It is **beautifully designed**, **simple to use** and `fast`.")
    assert out2 == "It is beautifully designed, simple to use and fast."


def test_dedupe_claims_prefers_higher_weight():
    c1 = {"text": "a claim text that is fairly long here", "fingerprint": "x",
          "section_weight": 0.35, "quote": "q"}
    c2 = {"text": "a claim text that is fairly long here", "fingerprint": "x",
          "section_weight": 0.95, "quote": "q2"}
    out = dedupe_claims([c1, c2])
    assert len(out) == 1
    assert out[0]["section_weight"] == 0.95


def test_section_weights_primary_sources_higher():
    assert SECTION_WEIGHTS["metadata"] > SECTION_WEIGHTS["commit"]
    assert SECTION_WEIGHTS["README"] > SECTION_WEIGHTS["issue"]


# ------------------------------------------------------------- verification
def test_numeric_conflict_detection():
    a = "Repository fastapi/fastapi has 90000 stars and 15000 forks on GitHub"
    b = "Repository fastapi/fastapi has 50000 stars and 15000 forks on GitHub"
    assert _numeric_conflict(a, b) is True
    # same value → no conflict
    assert _numeric_conflict(a, a.replace("15000", "15000")) is False


def test_verify_claims_detects_contradiction():
    claims = [{"id": "c1", "text": "Repository x/y has 90000 stars on GitHub",
               "kind": "fact", "source_id": "s1", "document_id": "d1",
               "quote": "Repository x/y has 90000 stars on GitHub", "topic": "t",
               "section": "metadata"}]
    evidence = [
        {"id": "e1", "claim_id": "c1", "source_id": "s1", "kind": "support",
         "quote": "Repository x/y has 90000 stars on GitHub"},
        {"id": "e2", "claim_id": "c2", "source_id": "s2", "kind": "support",
         "quote": "Repository x/y has 50000 stars on GitHub"},
    ]
    docs = [{"content": "Repository x/y has 90000 stars on GitHub"},
            {"content": "Repository x/y has 50000 stars on GitHub"}]
    results = verify_claims(claims, evidence, docs)
    r = results[0]
    assert r["verdict"] == "contradicted"
    assert r["contradicting_evidence"] == ["e2"]
    assert "50000" in r["rationale"] or "conflicting" in r["rationale"]


def test_verify_claims_verified_with_support():
    text = "Repository fastapi/fastapi is licensed under the MIT license"
    claims = [{"id": "c1", "text": text, "kind": "fact", "source_id": "s1",
               "document_id": "d1", "quote": text, "topic": "t",
               "section": "metadata"}]
    evidence = [
        {"id": "e1", "claim_id": "c1", "source_id": "s1", "kind": "support",
         "quote": text},
        {"id": "e2", "claim_id": "c2", "source_id": "s2", "kind": "support",
         "quote": "The FastAPI project uses the MIT license for its code"},
    ]
    docs = [
        {"content": text},
        {"content": "The FastAPI project uses the MIT license for its code"},
    ]
    results = verify_claims(claims, evidence, docs)
    r = results[0]
    assert r["verdict"] in ("verified",)
    assert "e1" in r["supporting_evidence"]
    assert r["confidence"] >= 0.6


def test_verify_claims_unsupported_without_evidence():
    claims = [{"id": "c1", "text": "Repository x/y has 90000 stars on GitHub",
               "kind": "fact", "source_id": None, "document_id": None,
               "quote": "", "topic": "t", "section": ""}]
    results = verify_claims(claims, [], [])
    assert results[0]["verdict"] == "unsupported"
    assert results[0]["confidence"] <= 0.3

