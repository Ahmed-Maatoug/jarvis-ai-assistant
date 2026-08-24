"""Fetching pages safely, and turning them into something worth reading.

Two concerns live here. The first is that a tool which fetches arbitrary URLs
on this machine can reach this machine: `http://127.0.0.1:8080` is the
Freqtrade API, and `169.254.169.254` is the cloud metadata address. A model
that can be talked into fetching those has been handed the local network, so
the address check is not optional and happens after DNS resolution, because a
hostname can resolve to a private address.

The second is that raw HTML is mostly navigation. Stripping it down to prose
is what makes a page usable as an answer rather than as noise.
"""

from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

import httpx

USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)

# Tags whose contents are never the thing you wanted to read.
_STRIP_TAGS = ("script", "style", "nav", "header", "footer", "aside", "noscript", "form", "svg")


class UnsafeURL(ValueError):
    """The URL points somewhere a web tool has no business going."""


def assert_public_url(url: str) -> None:
    """Reject anything not a public http(s) address.

    Checks the *resolved* address, not the hostname: `internal.example.com`
    can resolve to 127.0.0.1, and blocking only on literal IPs would miss it.
    """
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise UnsafeURL(f"only http and https are allowed, got {parsed.scheme or 'nothing'!r}")
    host = parsed.hostname
    if not host:
        raise UnsafeURL("no host in URL")

    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror as exc:
        raise UnsafeURL(f"could not resolve {host}: {exc}") from exc

    for info in infos:
        address = info[4][0]
        try:
            ip = ipaddress.ip_address(address)
        except ValueError:
            continue
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local          # 169.254.x — cloud metadata
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            raise UnsafeURL(
                f"{host} resolves to {ip}, which is not a public address. "
                "Web tools may not reach this machine or the local network."
            )


def readable_text(html: str, limit: int = 6000) -> str:
    """Strip a page down to the prose a reader would actually keep."""
    from bs4 import BeautifulSoup

    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(list(_STRIP_TAGS)):
        tag.decompose()

    # Prefer the semantic content root when a page provides one; falling back
    # to <body> keeps this working on pages that do not.
    root = soup.find("article") or soup.find("main") or soup.body or soup
    text = root.get_text("\n", strip=True)

    lines = [ln.strip() for ln in text.splitlines()]
    kept = [ln for ln in lines if len(ln) > 1]
    out = "\n".join(kept)
    if len(out) > limit:
        out = out[:limit].rsplit("\n", 1)[0] + "\n\n[truncated]"
    return out or "(no readable text on this page)"


async def get(url: str, timeout: float = 25.0) -> tuple[str, str]:
    """Fetch a public URL. Returns (final_url, body)."""
    assert_public_url(url)
    async with httpx.AsyncClient(
        follow_redirects=True,
        timeout=timeout,
        headers={"User-Agent": USER_AGENT},
    ) as client:
        response = await client.get(url)
        # A redirect can land somewhere private, so the destination is checked
        # too rather than trusting the address we started from.
        assert_public_url(str(response.url))
        response.raise_for_status()
        return str(response.url), response.text
