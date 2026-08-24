"""Where search results come from — all of it free, none of it keyed.

No API keys anywhere, deliberately. Keys mean accounts, quotas and a monthly
ceiling on how much Jarvis is allowed to know, and the point of this is that
there is no ceiling.

The cost of that choice is that these are scraped endpoints, which can change
shape or rate-limit without notice. So it is a chain rather than one source:
each engine is tried in turn and the first that actually returns results wins.
Two independent DuckDuckGo endpoints with different markup means a change to
one does not take search down, and Wikipedia backs the whole thing up for
factual questions because its API is stable and genuinely unlimited.

Mojeek and the public SearXNG instances were tried and rejected: Mojeek returns
403 to this client, and the open SearXNG instances answer 429 or a challenge
page. Shipping an endpoint that fails on the first real query is worse than not
shipping it.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import httpx

from .fetch import USER_AGENT

log = logging.getLogger(__name__)


@dataclass(slots=True)
class Result:
    title: str
    url: str
    snippet: str
    source: str = ""


def _unwrap(href: str) -> str:
    """DuckDuckGo wraps outbound links in a redirector; return the real target.

    Matters beyond tidiness: read_page's address check has to see where a link
    actually goes, not where the redirector lives.
    """
    if "uddg=" not in href:
        return href
    from urllib.parse import parse_qs, unquote, urlparse

    wrapped = parse_qs(urlparse(href).query).get("uddg")
    return unquote(wrapped[0]) if wrapped else href


async def _ddg_html(query: str, count: int) -> list[Result]:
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
        snippet = block.select_one(".result__snippet")
        out.append(
            Result(
                title=link.get_text(" ", strip=True),
                url=_unwrap(link.get("href", "")),
                snippet=snippet.get_text(" ", strip=True) if snippet else "",
                source="duckduckgo",
            )
        )
        if len(out) >= count:
            break
    return out


async def _ddg_lite(query: str, count: int) -> list[Result]:
    """The lite endpoint. Different markup, so it survives changes to the other."""
    from bs4 import BeautifulSoup

    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        response = await client.post(
            "https://lite.duckduckgo.com/lite/",
            data={"q": query},
            headers={"User-Agent": USER_AGENT},
        )
        response.raise_for_status()

    soup = BeautifulSoup(response.text, "html.parser")
    out: list[Result] = []
    for link in soup.select("a.result-link")[:count]:
        out.append(
            Result(
                title=link.get_text(" ", strip=True),
                url=_unwrap(link.get("href", "")),
                snippet="",
                source="duckduckgo-lite",
            )
        )
    return out


async def _wikipedia(query: str, count: int) -> list[Result]:
    """Last resort, and the only one here with a documented stable API."""
    async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
        response = await client.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": query,
                "srlimit": count,
                "format": "json",
            },
            headers={"User-Agent": USER_AGENT},
        )
        response.raise_for_status()
        payload = response.json()

    import re

    out: list[Result] = []
    for item in payload.get("query", {}).get("search", [])[:count]:
        title = item.get("title", "")
        out.append(
            Result(
                title=title,
                url="https://en.wikipedia.org/wiki/" + title.replace(" ", "_"),
                snippet=re.sub(r"<[^>]+>", "", item.get("snippet", "")),
                source="wikipedia",
            )
        )
    return out


# Order matters: broad web coverage first, encyclopedia last.
_CHAIN = (
    ("duckduckgo", _ddg_html),
    ("duckduckgo-lite", _ddg_lite),
    ("wikipedia", _wikipedia),
)


def engine_names() -> list[str]:
    return [name for name, _ in _CHAIN]


async def search(query: str, count: int = 6) -> tuple[list[Result], list[str]]:
    """Try each free engine until one returns something.

    Returns the results and a note of anything that failed, so a degraded
    search is visibly degraded rather than quietly thin.
    """
    problems: list[str] = []
    for name, engine in _CHAIN:
        try:
            results = await engine(query, count)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            problems.append(f"{name}: {type(exc).__name__}")
            log.warning("search engine %s failed: %s", name, exc)
            continue
        if results:
            return results, problems
        problems.append(f"{name}: no results")
    return [], problems
