"""GitHub connector — official GitHub REST API, read-only.

Collects repository metadata, README, source structure, issues, releases,
commits and dependencies.  Handles rate limits with backoff and degrades
gracefully: a failing sub-call is recorded as a partial failure while the
rest of the research continues.
"""
from __future__ import annotations

import asyncio
import json
from typing import Any

from backend.app.connectors.base import Connector, ConnectorError
from backend.app.config import Settings

# well-known name → owner/repo hints for common projects (used only when the
# user does not write an explicit owner/repo reference; never credentials)
KNOWN_REPOS: dict[str, str] = {
    "fastapi": "fastapi/fastapi",
    "nextjs": "vercel/next.js",
    "next.js": "vercel/next.js",
    "react": "facebook/react",
    "vue": "vuejs/vue",
    "django": "django/django",
    "flask": "pallets/flask",
    "postgres": "postgres/postgres",
    "postgresql": "postgres/postgres",
    "kubernetes": "kubernetes/kubernetes",
    "docker": "moby/moby",
    "typescript": "microsoft/typescript",
    "tailwindcss": "tailwindlabs/tailwindcss",
    "langchain": "langchain-ai/langchain",
    "pydantic": "pydantic/pydantic",
    "typer": "tiangolo/typer",
    "httpx": "encode/httpx",
    "uvicorn": "encode/uvicorn",
}

DEPENDENCY_FILES = ("requirements.txt", "package.json", "pyproject.toml")


class GitHubConnector(Connector):
    name = "github"
    rate_per_sec = 1.5

    def __init__(self, settings: Settings):
        super().__init__(settings)
        self.base = settings.github_api_base.rstrip("/")
        self.headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if settings.github_token:
            self.headers["Authorization"] = f"Bearer {settings.github_token}"

    # -- helpers -----------------------------------------------------------
    async def _substep(self, coro, label: str, failures: list[dict]):
        """Run a research sub-step; record graceful partial failures."""
        try:
            return await coro
        except ConnectorError as exc:
            failures.append({"step": label, "error": str(exc), "status": exc.status})
            return None
        except Exception as exc:  # noqa: BLE001
            failures.append({"step": label, "error": f"{type(exc).__name__}: {exc}"})
            return None

    def _api(self, path: str, cache_key: str | None = None, **params: Any):
        return self.get_json(f"{self.base}{path}", headers=self.headers,
                             params=params or None, cache_key=cache_key)

    # -- research ----------------------------------------------------------
    async def research_repo(self, owner: str, repo: str) -> dict[str, Any]:
        """Full repository research. Returns {repo, sources, documents,
        partial_failures}. Sources/documents are plain dicts; the caller
        persists them."""
        failures: list[dict] = []
        repo_data, readme, contents, issues, releases, commits = await asyncio.gather(
            self._substep(self._api(f"/repos/{owner}/{repo}",
                                    cache_key=f"gh:repo:{owner}/{repo}"), "repo metadata", failures),
            self._substep(self._readme(owner, repo), "readme", failures),
            self._substep(self._api(f"/repos/{owner}/{repo}/contents",
                                    cache_key=f"gh:contents:{owner}/{repo}"), "source structure", failures),
            self._substep(self._api(f"/repos/{owner}/{repo}/issues", params={"state": "all", "per_page": 8},
                                    cache_key=f"gh:issues:{owner}/{repo}"), "issues", failures),
            self._substep(self._api(f"/repos/{owner}/{repo}/releases", params={"per_page": 5},
                                    cache_key=f"gh:releases:{owner}/{repo}"), "releases", failures),
            self._substep(self._api(f"/repos/{owner}/{repo}/commits", params={"per_page": 10},
                                    cache_key=f"gh:commits:{owner}/{repo}"), "commits", failures),
        )
        if repo_data is None and readme is None:
            raise ConnectorError(
                f"github: repository {owner}/{repo} could not be retrieved "
                f"({failures[0]['error'] if failures else 'unknown error'})")

        sources: list[dict[str, Any]] = []
        documents: list[dict[str, Any]] = []

        if repo_data is not None:
            license_info = repo_data.get("license") or {}
            meta = {
                "owner": owner,
                "repo": repo,
                "full_name": repo_data.get("full_name"),
                "description": repo_data.get("description"),
                "language": repo_data.get("language"),
                "stars": repo_data.get("stargazers_count"),
                "forks": repo_data.get("forks_count"),
                "open_issues": repo_data.get("open_issues_count"),
                "license": license_info.get("spdx_id") or license_info.get("name"),
                "topics": repo_data.get("topics") or [],
                "created_at": repo_data.get("created_at"),
                "pushed_at": repo_data.get("pushed_at"),
                "default_branch": repo_data.get("default_branch"),
                "archived": repo_data.get("archived"),
            }
            sources.append({
                "kind": "github_repo",
                "url": repo_data.get("html_url") or f"https://github.com/{owner}/{repo}",
                "title": f"GitHub repository: {repo_data.get('full_name', f'{owner}/{repo}')}",
                "metadata": meta,
                "reliability": 0.95,  # primary source: the repository itself
            })
            # human-readable factual sentences so claim extraction picks up
            # the primary facts (description, license, stars, activity)
            spdx = license_info.get("spdx_id") or license_info.get("name") or "an unspecified"
            readable = (
                f"Repository {owner}/{repo} is a {repo_data.get('language') or 'software'} project. "
                f"Repository {owner}/{repo} description: {repo_data.get('description') or 'not provided'}. "
                f"Repository {owner}/{repo} is licensed under the {spdx} license. "
                f"Repository {owner}/{repo} has {repo_data.get('stargazers_count')} stars "
                f"and {repo_data.get('forks_count')} forks on GitHub. "
                f"Repository {owner}/{repo} default branch is {repo_data.get('default_branch')}. "
                f"Repository {owner}/{repo} was created at {repo_data.get('created_at')} "
                f"and was last pushed at {repo_data.get('pushed_at')}."
            )
            documents.append({
                "url": repo_data.get("html_url") or f"https://github.com/{owner}/{repo}",
                "content": readable,
                "metadata": {"section": "metadata", "source_type": "github"},
            })

        if readme:
            sources.append({
                "kind": "github_readme",
                "url": readme["url"],
                "title": f"README — {owner}/{repo}",
                "metadata": {"owner": owner, "repo": repo, "source_type": "github"},
                "reliability": 0.9,
            })
            documents.append({
                "url": readme["url"],
                "content": readme["text"][: self.settings.max_document_chars],
                "metadata": {"section": "README", "source_type": "github"},
            })

        if contents is not None:
            structure = [
                {"name": item.get("name"), "type": item.get("type"), "size": item.get("size")}
                for item in contents[:60]
            ]
            if sources:
                sources[0]["metadata"]["structure"] = structure
            # dependency detection
            dep_names = [i for i in contents if i.get("name") in DEPENDENCY_FILES]
            if dep_names:
                dep_file = dep_names[0]
                dep_data_txt = await self._substep(
                    self._dep_file(owner, repo, dep_file["name"]), "dependencies", failures)
                if dep_data_txt is not None:
                    sources.append({
                        "kind": "github_file",
                        "url": dep_file.get("download_url") or
                               f"https://github.com/{owner}/{repo}/blob/HEAD/{dep_file['name']}",
                        "title": f"{dep_file['name']} — {owner}/{repo}",
                        "metadata": {"owner": owner, "repo": repo, "file": dep_file["name"],
                                     "source_type": "github"},
                        "reliability": 0.9,
                    })
                    documents.append({
                        "url": dep_file.get("download_url") or
                               f"https://github.com/{owner}/{repo}/blob/HEAD/{dep_file['name']}",
                        "content": dep_data_txt[: self.settings.max_document_chars],
                        "metadata": {"section": "dependencies",
                                     "file": dep_file["name"], "source_type": "github"},
                    })

        if issues is not None:
            for issue in issues if isinstance(issues, list) else []:
                if "pull_request" in issue:
                    continue  # skip PRs; issues only
                sources.append({
                    "kind": "github_issue",
                    "url": issue.get("html_url"),
                    "title": f"Issue #{issue.get('number')}: {issue.get('title')}",
                    "metadata": {"owner": owner, "repo": repo, "number": issue.get("number"),
                                 "state": issue.get("state"), "created_at": issue.get("created_at"),
                                 "labels": [l.get("name") for l in issue.get("labels", [])],
                                 "source_type": "github"},
                    "reliability": 0.7,
                })
                documents.append({
                    "url": issue.get("html_url"),
                    "content": f"Issue #{issue.get('number')}: {issue.get('title')}\n"
                               f"State: {issue.get('state')}\n"
                               f"{(issue.get('body') or '')[:2000]}",
                    "metadata": {"section": "issue", "number": issue.get("number"),
                                 "source_type": "github"},
                })

        if releases is not None:
            for rel in releases if isinstance(releases, list) else []:
                sources.append({
                    "kind": "github_release",
                    "url": rel.get("html_url"),
                    "title": f"Release {rel.get('tag_name')}: {rel.get('name') or rel.get('tag_name')}",
                    "metadata": {"owner": owner, "repo": repo, "tag": rel.get("tag_name"),
                                 "published_at": rel.get("published_at"),
                                 "source_type": "github"},
                    "reliability": 0.85,
                })
                documents.append({
                    "url": rel.get("html_url"),
                    "content": f"Release {rel.get('tag_name')} ({rel.get('name') or ''})\n"
                               f"Published: {rel.get('published_at')}\n"
                               f"{(rel.get('body') or '')[:2000]}",
                    "metadata": {"section": "release", "tag": rel.get("tag_name"),
                                 "source_type": "github"},
                })

        if commits is not None:
            for c in commits if isinstance(commits, list) else []:
                commit = c.get("commit") or {}
                sources.append({
                    "kind": "github_commit",
                    "url": c.get("html_url"),
                    "title": f"Commit {str(c.get('sha'))[:8]}: {commit.get('message', '')[:80]}",
                    "metadata": {"owner": owner, "repo": repo, "sha": c.get("sha"),
                                 "author": (commit.get("author") or {}).get("name"),
                                 "date": commit.get("author", {}).get("date"),
                                 "source_type": "github"},
                    "reliability": 0.8,
                })
                documents.append({
                    "url": c.get("html_url"),
                    "content": f"Commit {str(c.get('sha'))[:8]} by "
                               f"{(commit.get('author') or {}).get('name')}: "
                               f"{commit.get('message', '')[:300]}",
                    "metadata": {"section": "commit", "sha": c.get("sha"),
                                 "source_type": "github"},
                })

        return {
            "repo": f"{owner}/{repo}",
            "sources": sources,
            "documents": documents,
            "partial_failures": failures,
        }

    async def _readme(self, owner: str, repo: str) -> dict[str, str]:
        resp = await self.request(
            "GET", f"{self.base}/repos/{owner}/{repo}/readme",
            headers={**self.headers, "Accept": "application/vnd.github.raw"},
            cache_key=f"gh:readme:{owner}/{repo}",
        )
        return {"text": resp.text,
                "url": f"https://github.com/{owner}/{repo}/blob/HEAD/README.md"}

    async def _dep_file(self, owner: str, repo: str, name: str) -> str:
        return await self.get_text(
            f"{self.base}/repos/{owner}/{repo}/contents/{name}",
            headers={**self.headers, "Accept": "application/vnd.github.raw"},
            cache_key=f"gh:dep:{owner}/{repo}:{name}",
        )

    async def search_repositories(self, query: str) -> list[dict[str, Any]]:
        """Search repositories (returns lightweight summaries for planning)."""
        params = {"q": query, "per_page": self.settings.max_github_repos_per_search}
        if "in:name,description" not in query:
            params["sort"] = "stars"
        data = await self.get_json(
            f"{self.base}/search/repositories",
            headers=self.headers,
            params=params,
            cache_key=f"gh:search:{query}",
        )
        items = data.get("items", []) if isinstance(data, dict) else []
        return [
            {
                "owner": item.get("owner", {}).get("login"),
                "repo": item.get("name"),
                "full_name": item.get("full_name"),
                "description": item.get("description"),
                "stars": item.get("stargazers_count"),
                "language": item.get("language"),
                "url": item.get("html_url"),
            }
            for item in items
        ]

    def resolve_repo_reference(self, question: str) -> str | None:
        """Extract an owner/repo reference or map a known project name."""
        import re
        m = re.search(r"\b([A-Za-z0-9][A-Za-z0-9_.-]*)/([A-Za-z0-9][A-Za-z0-9_.-]*)\b", question)
        if m:
            candidate = f"{m.group(1)}/{m.group(2)}"
            blocked = {"http", "https", "www", "com", "org", "and", "the"}
            if m.group(1).lower() not in blocked and m.group(2).lower() not in blocked:
                return candidate
        lower = question.lower()
        for name, full in KNOWN_REPOS.items():
            if re.search(rf"\b{re.escape(name)}\b", lower):
                return full
        return None

