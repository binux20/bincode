from __future__ import annotations

import html
import re
from dataclasses import dataclass
from urllib.parse import unquote, urlparse

import httpx


@dataclass(slots=True)
class SearchResult:
    title: str
    url: str
    snippet: str | None = None
    source: str | None = None


class WebSearchError(RuntimeError):
    pass


class WebSearcher:
    def search(self, query: str, limit: int = 5) -> list[SearchResult]:
        results = self._search_instant(query=query, limit=limit)
        if results:
            return results[:limit]
        fallback = self._search_html(query=query, limit=limit)
        return fallback[:limit]

    def _search_instant(self, query: str, limit: int) -> list[SearchResult]:
        url = "https://api.duckduckgo.com/"
        params = {
            "q": query,
            "format": "json",
            "no_html": "1",
            "skip_disambig": "1",
        }
        try:
            response = httpx.get(url, params=params, timeout=20)
            response.raise_for_status()
        except httpx.HTTPError:
            return []

        payload = response.json()
        results: list[SearchResult] = []

        abstract_url = payload.get("AbstractURL")
        abstract = payload.get("AbstractText")
        heading = payload.get("Heading")
        if isinstance(abstract_url, str) and abstract_url:
            results.append(
                SearchResult(
                    title=heading if isinstance(heading, str) and heading else abstract_url,
                    url=abstract_url,
                    snippet=abstract if isinstance(abstract, str) and abstract else None,
                    source=self._domain(abstract_url),
                )
            )

        related = payload.get("RelatedTopics")
        if isinstance(related, list):
            for item in related:
                if len(results) >= limit:
                    break
                self._collect_related(item, results, limit)
        return results

    def _collect_related(self, item: object, results: list[SearchResult], limit: int) -> None:
        if len(results) >= limit:
            return
        if isinstance(item, dict):
            first_url = item.get("FirstURL")
            text = item.get("Text")
            if isinstance(first_url, str) and first_url:
                results.append(
                    SearchResult(
                        title=text if isinstance(text, str) and text else first_url,
                        url=first_url,
                        snippet=text if isinstance(text, str) and text else None,
                        source=self._domain(first_url),
                    )
                )
                return
            topics = item.get("Topics")
            if isinstance(topics, list):
                for sub in topics:
                    if len(results) >= limit:
                        break
                    self._collect_related(sub, results, limit)

    def _search_html(self, query: str, limit: int) -> list[SearchResult]:
        try:
            response = httpx.post("https://duckduckgo.com/html/", data={"q": query}, timeout=20)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise WebSearchError(f"Web search failed: {exc}") from exc

        page = response.text
        regex = re.compile(r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', re.IGNORECASE)
        results: list[SearchResult] = []
        for match in regex.finditer(page):
            if len(results) >= limit:
                break
            raw_href = html.unescape(match.group(1))
            title = html.unescape(re.sub(r"<.*?>", "", match.group(2))).strip()
            url = self._normalize_ddg_link(raw_href)
            if not url:
                continue
            results.append(SearchResult(title=title or url, url=url, source=self._domain(url)))
        return results

    @staticmethod
    def _normalize_ddg_link(value: str) -> str | None:
        if value.startswith("/l/?uddg="):
            encoded = value.split("uddg=", 1)[1].split("&", 1)[0]
            return unquote(encoded)
        if value.startswith("http://") or value.startswith("https://"):
            return value
        return None

    @staticmethod
    def _domain(url: str) -> str:
        try:
            return urlparse(url).netloc or "-"
        except Exception:
            return "-"
