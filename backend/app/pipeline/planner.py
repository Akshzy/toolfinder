"""Research planner: decomposes a natural-language request into a structured
task graph.  Deterministic rules do the decomposition; when an LLM provider
is configured it may refine the plan, and any LLM failure falls back to the
deterministic plan.
"""
from __future__ import annotations

import json
import re
from typing import Any
from urllib.parse import quote

from backend.app.connectors.github import KNOWN_REPOS
from backend.app.llm import LLMProvider

SOFTWARE_HINTS = (
    "github", "repository", "repo", "framework", "library", "library",
    "package", "python", "javascript", "typescript", "rust", "golang", "go ",
    "open source", "open-source", "api", "sdk", "cli", "database",
)

_STOP = {
    "what", "which", "who", "whom", "the", "a", "an", "is", "are", "was",
    "were", "of", "in", "on", "for", "to", "and", "or", "about", "with",
    "how", "does", "do", "did", "research", "investigate", "tell", "me",
    "please", "it", "its", "that", "this", "there", "use", "using", "used",
    "between", "from", "by", "at", "as", "can", "could", "should", "would",
    "vs", "versus", "compare", "compare's", "current", "latest", "recent",
}


def keywords(question: str, limit: int = 8) -> list[str]:
    toks = re.findall(r"[a-zA-Z0-9+#.]{2,}", question.lower())
    toks = [t.strip(".#") for t in toks]
    toks = [t for t in toks if t and t not in _STOP and len(t) > 1]
    seen: list[str] = []
    for t in toks:
        if t not in seen:
            seen.append(t)
    return seen[:limit]


def focus_phrase(question: str) -> str:
    return " ".join(keywords(question, 12)) or question


def definition_subject(question: str) -> str | None:
    """Extract the same subject from direct and inverted definition questions."""
    prompt = question.strip().rstrip("?.!").strip()
    match = re.fullmatch(r"what (?:is (.+)|(.+) is)|define (.+)", prompt, re.IGNORECASE)
    if not match:
        return None
    subject = next(group for group in match.groups() if group is not None)
    if re.search(r"\b(?:and|or|but)\b|[:;,]", subject, re.IGNORECASE):
        return None
    return re.sub(r"^(?:an?|the)\s+", "", subject, flags=re.IGNORECASE).casefold() or None


def tool_discovery_query(question: str) -> str | None:
    """Translate a plain-language tool request into GitHub search terms."""
    prompt = question.lower()
    image_to_text = (
        bool(re.search(r"\b(?:scanned|scans?|images?|pictures?|photos?|photographs?|screenshots?|imágenes|imagen|fotos?)\b|ചിത്ര|ഫോട്ടോ|चित्र|फ़ोटो|फोटो", prompt))
        and bool(re.search(r"\b(?:text|words|writing|letters|texto)\b|എഴുത്ത്|ടെക്സ്റ്റ്|टेक्स्ट|पाठ", prompt))
    )
    mentions_ocr = image_to_text or bool(re.search(r"\b(?:ocr|optical character recognition)\b", prompt))
    if not mentions_ocr and not re.search(r"\b(?:app|tool|software|utility|program)\b", prompt):
        return None
    if not image_to_text and not re.search(r"\b(?:need|find|recommend|looking for|free|open[- ]source|offline|busco|buscar|gratuit[ao])\b|വേണം|തിരയു|ചെയ്യാൻ|चाहिए|ढूँढ|मुफ़्त", prompt):
        return None
    if mentions_ocr:
        terms = ["ocr"]
        if re.search(r"\b(?:mac|macos|macbook)\b|മാക്|मैक", prompt):
            terms.append("macos")
    else:
        filler = {"need", "find", "recommend", "looking", "free", "offline", "open",
                  "source", "app", "tool", "software", "utility", "program", "works",
                  "want", "best", "turns", "helps"}
        terms = [word for word in keywords(prompt, 32) if word not in filler][:4]
    return " ".join(terms + ["in:name,description", "archived:false"]) if terms else None


def plan(question: str, provider: Any | None = None) -> dict[str, Any]:
    """Produce {goal, subject, tasks:[{kind,title,detail,depends_on}]}.

    Task kinds: github_repo | github_search | web_search.
    Follow-up fetch tasks (web_fetch) are spawned by the orchestrator once
    the search tasks complete, so they depend on actual results.
    """
    if provider is not None:
        llm_plan = _llm_plan(question, provider)
        if llm_plan is not None:
            return llm_plan
    return deterministic_plan(question)


def deterministic_plan(question: str) -> dict[str, Any]:
    from backend.app.connectors.github import GitHubConnector
    from backend.app.config import get_settings
    settings = get_settings()
    gh = GitHubConnector(settings)

    subject = focus_phrase(question)
    definition = definition_subject(question)
    tasks: list[dict[str, Any]] = []
    seq = 0

    # explicit URLs in the request → fetch them directly (parallel, independent)
    url_pattern = re.compile(r"https?://[^\s)\]>'\"]+")
    for m in url_pattern.finditer(question):
        url = m.group(0).rstrip(".,;:!?")
        tasks.append({
            "kind": "web_fetch",
            "title": f"Fetch provided source: {url[:90]}",
            "detail": {"url": url},
            "depends_on": [],
            "seq": seq,
        })
        seq += 1

    # GitHub research: explicit owner/repo, known project name, or search
    repo_ref = gh.resolve_repo_reference(question)
    discovery = tool_discovery_query(question) if not repo_ref else None
    wants_github = bool(repo_ref or discovery) or any(h in question.lower() for h in SOFTWARE_HINTS)
    if repo_ref:
        owner, _, repo = repo_ref.partition("/")
        tasks.append({
            "kind": "github_repo",
            "title": f"Research GitHub repository {owner}/{repo}",
            "detail": {"owner": owner, "repo": repo},
            "depends_on": [],
            "seq": seq,
        })
        seq += 1
    elif wants_github:
        tasks.append({
            "kind": "github_search",
            "title": "Find candidate tools on GitHub" if discovery else f"Search GitHub for repositories matching '{subject}'",
            "detail": {"query": discovery or subject or question},
            "depends_on": [],
            "seq": seq,
        })
        seq += 1

    # An independent reference lookup can still succeed if web search times out.
    if definition and not wants_github and re.fullmatch(r"[a-z0-9][a-z0-9 -]{0,79}", definition):
        article = quote(definition[0].upper() + definition[1:].replace(" ", "_"), safe="")
        tasks.append({
            "kind": "web_fetch",
            "title": f"Look up {definition} in Wikipedia",
            "detail": {"url": f"https://en.wikipedia.org/wiki/{article}"},
            "depends_on": [],
            "seq": seq,
        })
        seq += 1

    # Web research: always, so claims can be corroborated across sources
    tasks.append({
        "kind": "web_search",
        "title": f"Search the web for: {question[:120]}",
        "detail": {"query": f"what is {definition}" if definition else question},
        "depends_on": [],
        "seq": seq,
    })
    seq += 1

    goal = (
        f"Investigate '{question[:160]}' using "
        f"{'GitHub and web sources' if wants_github else 'web sources'}, "
        f"collect evidence, verify claims and produce a cited briefing."
    )
    return {"goal": goal, "subject": subject, "tasks": tasks, "planner": "deterministic"}


def _llm_plan(question: str, provider: LLMProvider) -> dict[str, Any] | None:
    """LLM-refined planning; strict validation, deterministic fallback."""
    system = (
        "You are a research planner. Decompose the user's research question "
        "into tasks. Available task kinds: github_repo (detail: owner, repo), "
        "github_search (detail: query), web_search (detail: query). "
        'Respond with JSON only: {"goal": str, "subject": str, "tasks": '
        '[{"kind": "github_repo"|"github_search"|"web_search", "title": str, '
        '"detail": {...}}]}. Independent tasks must not depend on each other.'
    )
    try:
        import asyncio
        resp = asyncio.get_event_loop().run_until_complete(
            provider.complete(system, question, max_tokens=800))
        data = json.loads(resp.text)
        tasks = []
        for i, t in enumerate(data.get("tasks", [])):
            kind = t.get("kind")
            if kind not in ("github_repo", "github_search", "web_search"):
                continue
            detail = t.get("detail") or {}
            if kind == "github_repo" and not (detail.get("owner") and detail.get("repo")):
                continue
            if kind in ("github_search", "web_search") and not detail.get("query"):
                continue
            tasks.append({"kind": kind, "title": t.get("title", kind),
                          "detail": detail, "depends_on": [], "seq": i})
        if not tasks:
            return None
        return {"goal": data.get("goal") or question, "subject": data.get("subject") or question,
                "tasks": tasks, "planner": provider.name}
    except Exception:  # noqa: BLE001
        return None

