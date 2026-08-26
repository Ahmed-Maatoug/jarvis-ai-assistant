"""Building out a Discord server.

Jarvis has administrator on Ahmed's server, which means it can create the whole
structure rather than him clicking through it. The layout is data, not code, so
asking for a different one is a conversation rather than an edit.

Applying a layout is idempotent: it creates what is missing and leaves what is
already there alone. Running it twice does not produce two sets of channels,
and it never deletes anything — removing a channel is a decision a person makes
in the UI, where it asks them to confirm.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field

import httpx

API = "https://discord.com/api/v10"

CATEGORY, TEXT, VOICE = 4, 0, 2


@dataclass(slots=True)
class Channel:
    name: str
    topic: str = ""
    kind: int = TEXT


@dataclass(slots=True)
class Category:
    name: str
    channels: list[Channel] = field(default_factory=list)


# The default build. Channels follow what Jarvis actually does, so a
# notification has somewhere obvious to land instead of everything piling into
# #general.
JARVIS_LAYOUT: list[Category] = [
    Category("JARVIS", [
        Channel("command", "Talk to Jarvis here. Anything you would say out loud."),
        Channel("notifications", "Proactive alerts: finished jobs, things that need you."),
        Channel("audit", "Every tool call, approval and denial. Append-only record."),
    ]),
    Category("HOME", [
        Channel("home-assistant", "Device state changes from Home Assistant."),
        Channel("network", "Devices joining and leaving the network."),
        Channel("cameras", "Camera events and face recognition."),
    ]),
    Category("EMPIRE", [
        Channel("trading", "Freqtrade signals, entries and exits."),
        Channel("pnl", "Daily profit and loss across the sleeves."),
        Channel("killswitch", "Halts, breaches and anything that stopped a sleeve."),
    ]),
    Category("WORKSHOP", [
        Channel("builds", "CAD output, assemblies and rendered prototypes."),
        Channel("lab", "Chemistry: formulations, reactions, hazard notes."),
        Channel("video", "Rendered video and the scripts behind it."),
    ]),
    Category("SYSTEM", [
        Channel("errors", "Failures worth a human looking at."),
        Channel("logs", "Noisier detail when something needs digging into."),
    ]),
]

# A little colour so the roles are legible at a glance.
ROLES: list[tuple[str, int, bool]] = [
    ("Operator", 0x00B8D4, True),   # Ahmed
    ("Jarvis", 0x7C4DFF, True),     # the bot itself
]


class DiscordError(RuntimeError):
    pass


async def _request(client: httpx.AsyncClient, method: str, path: str, **kw) -> httpx.Response:
    """One call, honouring rate limits.

    Building a server is thirty-odd writes in a row, which is exactly the shape
    Discord throttles. It tells us how long to wait; the only sensible thing is
    to wait that long rather than hammer and fail halfway through a layout.
    """
    for attempt in range(6):
        response = await client.request(method, path, **kw)
        if response.status_code == 429:
            wait = float(response.json().get("retry_after", 1.0))
            await asyncio.sleep(wait + 0.1)
            continue
        if response.status_code >= 400:
            raise DiscordError(f"{method} {path} -> {response.status_code} {response.text[:200]}")
        return response
    raise DiscordError(f"{method} {path} kept hitting the rate limit")


def _client(token: str) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        base_url=API, headers={"Authorization": f"Bot {token}"}, timeout=30.0
    )


async def guilds(token: str) -> list[dict]:
    async with _client(token) as c:
        r = await _request(c, "GET", "/users/@me/guilds")
        return r.json()


async def overview(token: str, guild_id: str) -> dict:
    """What the server looks like right now."""
    async with _client(token) as c:
        guild = (await _request(c, "GET", f"/guilds/{guild_id}")).json()
        channels = (await _request(c, "GET", f"/guilds/{guild_id}/channels")).json()
        roles = (await _request(c, "GET", f"/guilds/{guild_id}/roles")).json()

    by_id = {ch["id"]: ch for ch in channels}
    tree: dict[str, list[str]] = {}
    for ch in sorted(channels, key=lambda c: c.get("position", 0)):
        if ch["type"] == CATEGORY:
            tree.setdefault(ch["name"], [])
    for ch in sorted(channels, key=lambda c: c.get("position", 0)):
        if ch["type"] == CATEGORY:
            continue
        parent = by_id.get(ch.get("parent_id") or "", {}).get("name", "(no category)")
        tree.setdefault(parent, []).append(ch["name"])

    return {
        "name": guild.get("name"),
        "owner_id": guild.get("owner_id"),
        "boost_tier": guild.get("premium_tier"),
        "tree": tree,
        "roles": [r["name"] for r in sorted(roles, key=lambda r: -r.get("position", 0))],
        "channel_count": len([c for c in channels if c["type"] != CATEGORY]),
    }


async def apply_layout(
    token: str, guild_id: str, layout: list[Category] | None = None,
    roles: list[tuple[str, int, bool]] | None = None,
) -> list[str]:
    """Create whatever the layout describes and does not already exist.

    Returns a line per action so the caller can report what actually changed,
    which matters when most of a second run is "already there".
    """
    layout = layout if layout is not None else JARVIS_LAYOUT
    roles = roles if roles is not None else ROLES
    done: list[str] = []

    async with _client(token) as c:
        existing = (await _request(c, "GET", f"/guilds/{guild_id}/channels")).json()
        cats = {ch["name"].lower(): ch["id"] for ch in existing if ch["type"] == CATEGORY}
        names = {ch["name"].lower() for ch in existing if ch["type"] != CATEGORY}

        for category in layout:
            parent_id = cats.get(category.name.lower())
            if parent_id is None:
                created = (await _request(
                    c, "POST", f"/guilds/{guild_id}/channels",
                    json={"name": category.name, "type": CATEGORY},
                )).json()
                parent_id = created["id"]
                cats[category.name.lower()] = parent_id
                done.append(f"created category {category.name}")

            for channel in category.channels:
                if channel.name.lower() in names:
                    continue
                payload = {
                    "name": channel.name,
                    "type": channel.kind,
                    "parent_id": parent_id,
                }
                if channel.topic and channel.kind == TEXT:
                    payload["topic"] = channel.topic
                await _request(c, "POST", f"/guilds/{guild_id}/channels", json=payload)
                names.add(channel.name.lower())
                done.append(f"  created #{channel.name}")

        have = {r["name"].lower() for r in
                (await _request(c, "GET", f"/guilds/{guild_id}/roles")).json()}
        for name, colour, hoist in roles:
            if name.lower() in have:
                continue
            await _request(
                c, "POST", f"/guilds/{guild_id}/roles",
                json={"name": name, "color": colour, "hoist": hoist, "mentionable": True},
            )
            done.append(f"created role {name}")

    return done


async def find_channel(token: str, guild_id: str, name: str) -> str:
    """The id of a channel by name, so callers can post by name."""
    async with _client(token) as c:
        channels = (await _request(c, "GET", f"/guilds/{guild_id}/channels")).json()
    wanted = name.lstrip("#").lower()
    for ch in channels:
        if ch["type"] != CATEGORY and ch["name"].lower() == wanted:
            return ch["id"]
    raise DiscordError(f"no channel called #{wanted} on this server")
