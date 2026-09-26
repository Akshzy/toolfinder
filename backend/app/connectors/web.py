"""Web research connector — search + page fetch with content extraction.

Search uses DuckDuckGo's HTML endpoint (no API key required); page fetching
extracts main content, metadata and publication date with provenance.  The
connector is read-only.
"""
from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import quote, urlparse

import httpx
from bs4 import BeautifulSoup

from backend.app.connectors.base import Connector, ConnectorError
from backend.app.config import Settings

_SEARCH_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
# descriptive UA for page fetches (robot-policy compliant, e.g. Wikimedia)
_FETCH_UA = (
    "EvidenceResearchEngine/0.1 (evidence-based research tool; read-only; "
    "+https://github.com/evidence-research-engine)"
)


class WebConnector(Connector):
    name = "web"
    rate_per_sec = 1.0

    # -- search ------------------------------------------------------------
    _SEARCH_ENDPOINTS = (
        ("https://html.duckduckgo.com/html/?q=", "ddg_html"),
        ("https://lite.duckduckgo.com/lite/?q=", "ddg_lite"),
        ("https://www.mojeek.com/search?q=", "mojeek"),
        ("https://www.bing.com/search?q=", "bing"),
    )

    async def search(self, query: str) -> list[dict[str, str]]:
        """Return [{title, url, snippet}] via public search endpoints with
        per-endpoint parsing, challenge detection and backoff."""
        errors: list[str] = []
        for endpoint, kind in self._SEARCH_ENDPOINTS:
            try:
                resp = await self.request(
                    "GET", f"{endpoint}{quote(query)}",
                    headers={"User-Agent": _SEARCH_UA},
                    cache_key=f"web:search:{kind}:{query}",
                )
                if self._is_challenge(resp):
                    errors.append(f"{endpoint}: bot challenge (throttled)")
                    await asyncio.sleep(min(15, self.max_retry_wait))
                    continue
                results = self._parse_results(resp.text, kind)
                if results:
                    return results
                errors.append(f"{endpoint}: no results parsed")
            except ConnectorError as exc:
                errors.append(f"{endpoint}: {exc}")
        raise ConnectorError(
            f"web search failed for {query!r}: " + "; ".join(errors))

    def _is_challenge(self, resp: httpx.Response) -> bool:
        if resp.status_code in (202, 403, 429):
            return True
        low = resp.text[:4000].lower()
        return "anomaly" in low or "captcha" in low or "unusual traffic" in low

    def _cacheable(self, resp: httpx.Response) -> bool:
        return not self._is_challenge(resp)

    def _parse_results(self, html: str, endpoint: str) -> list[dict[str, str]]:
        soup = BeautifulSoup(html, "html.parser")
        results: list[dict[str, str]] = []
        if endpoint == "ddg_html":
            for row in soup.select("div.result")[:10]:
                link = row.select_one("a.result__a")
                snippet = row.select_one(".result__snippet")
                if not link or not link.get("href"):
                    continue
                url = self._clean_ddg_url(link["href"])
                if not url:
                    continue
                results.append({
                    "title": link.get_text(" ", strip=True),
                    "url": url,
                    "snippet": snippet.get_text(" ", strip=True) if snippet else "",
                })
        elif endpoint == "ddg_lite":  # table rows
            for a in soup.select("a.result-link")[:10]:
                url = self._clean_ddg_url(a.get("href", ""))
                if not url:
                    continue
                snippet_td = a.find_parent("tr")
                snippet = ""
                if snippet_td:
                    nxt = snippet_td.find_next_sibling("tr")
                    if nxt:
                        snippet = nxt.get_text(" ", strip=True)
                results.append({
                    "title": a.get_text(" ", strip=True),
                    "url": url,
                    "snippet": snippet,
                })
        elif endpoint == "mojeek":
            for li in soup.select("ul.results-standard li, ul.results li")[:10]:
                a = li.select_one("a.title") or li.select_one("h2 a") or li.find("a")
                if not a or not a.get("href"):
                    continue
                snippet = li.select_one("p.s") or li.select_one("p")
                results.append({
                    "title": a.get_text(" ", strip=True),
                    "url": a["href"],
                    "snippet": snippet.get_text(" ", strip=True) if snippet else "",
                })
        elif endpoint == "bing":
            for li in soup.select("li.b_algo")[:10]:
                a = li.select_one("h2 a")
                if not a or not a.get("href"):
                    continue
                url = self._decode_bing_url(a["href"]) or a["href"]
                snippet = li.select_one(".b_caption p") or li.select_one("p")
                results.append({
                    "title": a.get_text(" ", strip=True),
                    "url": url,
                    "snippet": snippet.get_text(" ", strip=True) if snippet else "",
                })
        return results

    def _decode_bing_url(self, href: str) -> str | None:
        """Decode Bing redirect URLs (bing.com/ck/a?...u=a1<base64url>) to
        the real target URL."""
        import base64
        if "bing.com/ck/" not in href:
            return None
        m = re.search(r"[?&]u=([^&]+)", href)
        if not m:
            return None
        u = m.group(1)
        if u.startswith("a1"):
            u = u[2:]
        padded = u + "=" * (-len(u) % 4)
        try:
            return base64.urlsafe_b64decode(padded).decode("utf-8", "ignore") or None
        except Exception:  # noqa: BLE001
            return None

    def _clean_ddg_url(self, href: str) -> str | None:
        if href.startswith("//duckduckgo.com/l/") or "/l/uddg=" in href:
            m = re.search(r"uddg=([^&]+)", href)
            if m:
                from urllib.parse import unquote
                return unquote(m.group(1))
            return None
        if href.startswith("//"):
            return "https:" + href
        if href.startswith("http://") or href.startswith("https://"):
            return href
        return None

    # -- page fetch + extraction -------------------------------------------
    async def fetch_page(self, url: str) -> dict[str, Any]:
        """Fetch a page and extract main content, title, publication date."""
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https"):
            raise ConnectorError(f"web: unsupported URL scheme: {url}")
        resp = await self.request(
            "GET", url,
            headers={"User-Agent": _FETCH_UA, "Accept-Language": "en"},
            cache_key=f"web:page:{url}",
        )
        ctype = resp.headers.get("content-type", "")
        if "html" not in ctype and "text" not in ctype and ctype:
            raise ConnectorError(f"web: unsupported content-type {ctype} for {url}")
        page = self.extract(resp.text, url)
        # provenance: record the final URL after redirects (the real page),
        # keeping the originally requested URL for transparency
        final_url = str(resp.url)
        if final_url != url:
            page["url"] = final_url
            page["requested_url"] = url
        return page

    def extract(self, html: str, url: str) -> dict[str, Any]:
        parsed = urlparse(url)
        soup = BeautifulSoup(html, "html.parser")
        for tag in soup(["script", "style", "noscript", "nav", "footer", "header",
                         "aside", "form", "iframe", "svg"]):
            tag.decompose()

        title = None
        og = soup.find("meta", attrs={"property": "og:title"})
        if og and og.get("content"):
            title = og["content"].strip()
        if not title and soup.title and soup.title.string:
            title = soup.title.string.strip()

        published_at = self._extract_date(soup)

        # main content: prefer <article>/<main>, else all paragraphs
        container = soup.find("article") or soup.find("main") or soup
        paragraphs = []
        for p in container.find_all(["p", "li", "h2", "h3", "pre", "blockquote"]):
            text = p.get_text(" ", strip=True)
            if len(text) >= 40:
                paragraphs.append(text)
        content = "\n\n".join(paragraphs)[: self.settings.max_document_chars]
        if not content:
            # last resort: body text
            body_text = soup.get_text(" ", strip=True)
            content = body_text[: self.settings.max_document_chars]

        description = None
        desc_tag = soup.find("meta", attrs={"name": "description"}) or \
            soup.find("meta", attrs={"property": "og:description"})
        if desc_tag and desc_tag.get("content"):
            description = desc_tag["content"].strip()

        return {
            "title": title or url,
            "url": url,
            "domain": parsed.netloc,
            "published_at": published_at,
            "description": description,
            "content": content,
            "char_count": len(content),
        }

    def _extract_date(self, soup: BeautifulSoup) -> str | None:
        for meta_name in ("article:published_time", "date", "dc.date",
                          "og:article:published_time"):
            tag = soup.find("meta", attrs={"property": meta_name}) or \
                soup.find("meta", attrs={"name": meta_name})
            if tag and tag.get("content"):
                return tag["content"].strip()
        for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
            try:
                data = json.loads(script.string or "{}")
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and item.get("datePublished"):
                        return str(item["datePublished"])
            except Exception:  # noqa: BLE001
                continue
        time_tag = soup.find("time")
        if time_tag:
            if time_tag.get("datetime"):
                return time_tag["datetime"].strip()
            return time_tag.get_text(" ", strip=True) or None
        return None

    def search_and_fetch(self, query: str, max_fetches: int = 3) -> dict[str, Any]:
        """Search, then fetch the top result pages (orchestrator awaits this)."""
        async def _run():
            results = await self.search(query)
            fetched: list[dict[str, Any]] = []
            fetch_errors: list[dict[str, str]] = []
            for r in results[: max(max_fetches, 0)]:
                try:
                    page = await self.fetch_page(r["url"])
                    page["snippet"] = r.get("snippet", "")
                    fetched.append(page)
                except ConnectorError as exc:
                    fetch_errors.append({"url": r["url"], "error": str(exc),
                                         "status": exc.status})
            return {"query": query, "results": results, "fetched": fetched,
                    "fetch_errors": fetch_errors}
        return _run()
