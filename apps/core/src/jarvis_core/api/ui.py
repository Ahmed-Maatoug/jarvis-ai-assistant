"""Letting Jarvis drive the console.

Without this he can talk about the interface but not touch it, which produced
exactly the wrong behaviour: asked to assemble something he replied that it was
"currently open in your 3D Viewer" — a claim about a screen he cannot see and
did not change. Giving him a real way to switch views means the statement
becomes true because he made it true, rather than being a guess.

A tool server cannot reach the browser itself, so it posts here and core
broadcasts over the socket the console is already holding open.

Restricted to loopback deliberately. The console is served on the LAN so a
phone can use it, and without this check any device on the network could drive
somebody else's screen.
"""

from __future__ import annotations

import ipaddress

from fastapi import APIRouter, Body, HTTPException, Request

from .. import logging as jlog
from .ws import clients

log = jlog.get(__name__)
router = APIRouter(prefix="/api/ui")

# Keep in step with the console's own view switcher.
VIEWS = ("console", "workshop", "assembly", "chemicals", "lab", "video", "games", "skills")

def _is_loopback(host: str) -> bool:
    """Whether an address is this machine.

    Parsed rather than string-matched, because core binds dual-stack: an IPv4
    loopback connection arrives as ::ffff:127.0.0.1, which no list of literals
    is going to catch. Mapped addresses are unwrapped before the check.
    """
    if not host:
        return False
    if host == "localhost":
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    if (mapped := getattr(ip, "ipv4_mapped", None)) is not None:
        ip = mapped
    return ip.is_loopback


def _require_local(request: Request) -> None:
    host = request.client.host if request.client else ""
    if not _is_loopback(host):
        raise HTTPException(status_code=403, detail="ui control is local-only")


@router.post("/navigate")
async def navigate(request: Request, payload: dict = Body(...)) -> dict[str, object]:
    """Switch the console to a view, on every connected client."""
    _require_local(request)

    view = str(payload.get("view", "")).strip().lower()
    if view not in VIEWS:
        raise HTTPException(
            status_code=400, detail=f"unknown view {view!r}; expected one of {list(VIEWS)}"
        )

    await clients.broadcast({"type": "navigate", "view": view})
    log.info("ui.navigate", view=view, clients=len(clients.roles))
    return {"ok": True, "view": view, "clients": len(clients.roles)}


@router.get("/state")
async def state(request: Request) -> dict[str, object]:
    """What the console can be told to do, and whether anyone is listening."""
    _require_local(request)
    return {"views": list(VIEWS), "connected_clients": len(clients.roles)}
