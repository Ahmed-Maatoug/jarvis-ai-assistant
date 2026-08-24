"""Telling the console what to do, from a tool server.

Tool servers are separate processes with no socket to the browser, so they ask
core to relay instead. It lives in the shared package because two servers need
it — the UI server, so Jarvis can navigate deliberately, and the assembly
server, so a finished build shows itself without being asked.

Failure here is never fatal. Nothing a tool does should break because a browser
tab was closed; the work still happened and the result still returns.
"""

from __future__ import annotations

import logging
import os

import httpx

log = logging.getLogger(__name__)

# The plain HTTP port first, then TLS. Core serves both, and the plain listener
# has been seen to die on Windows while the TLS one keeps running.
_ENDPOINTS = (
    os.environ.get("JARVIS_CORE_URL", "http://127.0.0.1:8765"),
    "https://127.0.0.1:8766",
)


async def navigate(view: str, timeout: float = 4.0) -> bool:
    """Switch every connected console to a view. True if one accepted."""
    for base in _ENDPOINTS:
        try:
            async with httpx.AsyncClient(timeout=timeout, verify=False) as client:
                response = await client.post(f"{base}/api/ui/navigate", json={"view": view})
            if response.status_code == 200:
                return True
            log.debug("console navigate rejected by %s: %s", base, response.status_code)
        except httpx.HTTPError as exc:
            log.debug("console navigate failed against %s: %s", base, exc)
    return False
