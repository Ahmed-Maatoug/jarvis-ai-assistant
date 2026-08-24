"""Where search results come from.

DuckDuckGo's HTML endpoint is the default because it needs no key and no
account, so search works the moment the server starts. It is scraped rather
than an API, which means it can change shape without warning — hence Brave and
Tavily as drop-in upgrades the moment a key exists in the environment.

Selection is by which key is present, not by configuration, so adding a key is
the entire upgrade process.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import httpx

from .fetch import USER_AGENT


@dataclass(slots=True)
class Result:
    title: str
    url: str
    snippet: str


def active_provider() -> str:
    if os.environ.get("TAVILY_API_KEY"):
        return "tavily"
    if os.environ.get("BRAVE_API_KEY"):
        return "brave"
    return "duckduckgo"


async def search(query: str, count: int = 6) -> list[Result]:
    provider = active_provider()
    if provider == "tavily":
        return await _tavily(query, count)
    if provider == "brave":
        return await _brave(query, count)
    return await _duckduckgo(query, count)


async def _duckduckgo(query: str, count: int) -> list[Result]:
    from bs4 import BeautifulSoup

    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        response = await client.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
            headers={"User-Agent": USER_AGENT},
        )
        response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    out: list[Result] = []
    for block in soup.select(".result")[: count * 2]:
        link = block.select_one("a.result__a")
        if not link:
            continue
        href = link.get("href", "")
        # DDG wraps outbound links in a redirector; unwrap so callers get the
        # real destination and the SSRF check sees where it is actually going.
        if "uddg=" in href:
            from urllib.parse import parse_qs, unquote, urlparse

            wrapped = parse_qs(urlparse(href).query).get("uddg")
            if wrapped:
                href = unquote(wrapped[0])
        snippet_el = block.select_one(".result__snippet")
        out.append(
            Result(
                title=link.get_text(" ", strip=True),
                url=href,
                snippet=snippet_el.get_text(" ", strip=True) if snippet_el else "",
            )
        )
        if len(out) >= count:
            break
    return out


async def _brave(query: str, count: int) -> list[Result]:
    async with httpx.AsyncClient(timeout=25.0) as client:
        response = await client.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": count},
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": os.environ["BRAVE_API_KEY"],
            },
        )
        response.raise_for_status()
        payload = response.json()

    return [
        Result(
            title=item.get("title", ""),
            url=item.get("url", ""),
            snippet=item.get("description", ""),
        )
        for item in payload.get("web", {}).get("results", [])[:count]
    ]


async def _tavily(query: str, count: int) -> list[Result]:
    async with httpx.AsyncClient(timeout=30.0) as client:
        response = await client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": os.environ["TAVILY_API_KEY"],
                "query": query,
                "max_results": count,
            },
        )
        response.raise_for_status()
        payload = response.json()

    return [
        Result(
            title=item.get("title", ""),
            url=item.get("url", ""),
            snippet=item.get("content", ""),
        )
        for item in payload.get("results", [])[:count]
    ]
