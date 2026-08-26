"""Building out a Discord server.

Jarvis has administrator on Ahmed's server, so it can create the whole
structure rather than him clicking through it. The layout is data, not code, so
asking for a different one is a conversation rather than an edit.

Applying a layout is idempotent and additive. It creates what is missing,
renames what has drifted, and never deletes — removing a channel stays a
decision made in the UI, where it asks first.

Channels are matched on a slug rather than their display name, so adding an
emoji to a name renames the existing channel instead of creating a second one
beside it and orphaning the history.
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass, field

import httpx

API = "https://discord.com/api/v10"

CATEGORY, TEXT, VOICE = 4, 0, 2

# Discord permission bits. Only the handful the layout actually reasons about.
VIEW_CHANNEL = 1 << 10
SEND_MESSAGES = 1 << 11
READ_HISTORY = 1 << 16
CONNECT = 1 << 20

ROLE_OVERWRITE = 0


@dataclass(slots=True)
class Channel:
    name: str
    topic: str = ""
    kind: int = TEXT
    #: Hidden from @everyone; only the roles named here can see it.
    secret: tuple[str, ...] = ()
    #: Everyone can read, only Jarvis writes.
    readonly: bool = False


@dataclass(slots=True)
class Category:
    name: str
    channels: list[Channel] = field(default_factory=list)


@dataclass(slots=True)
class Role:
    name: str
    colour: int
    hoist: bool = True
    mentionable: bool = True


# Ordered from most to least privileged. Discord positions roles bottom-up, so
# this list is applied in reverse to land in the right order in the sidebar.
JARVIS_ROLES: list[Role] = [
    Role("👑 Operator", 0xFFB300),
    Role("🛡️ Trusted", 0x00E5FF),
    Role("🔧 Engineer", 0x00C853),
    Role("🎓 Guest", 0x90A4AE),
    Role("🔇 Muted", 0x37474F, hoist=False, mentionable=False),
]

# The channels follow what Jarvis actually does, so a notification has
# somewhere obvious to land instead of everything piling into #general.
JARVIS_LAYOUT: list[Category] = [
    Category("🧠 JARVIS", [
        Channel(
            "💬 talk to jarvis",
            "Talk to Jarvis here. Plain language — anything you would say out loud. "
            "He reads this channel and answers in it.",
        ),
        Channel("🔔 notifications", "Finished jobs, alerts, things that want you.", readonly=True),
        Channel("📋 audit", "Every tool call, approval and denial. Append-only.", readonly=True),
        Channel(
            "🎛️ control room",
            "Operator only. Confirmations, killswitch, anything privileged.",
            secret=("👑 Operator",),
        ),
    ]),
    Category("🏠 HOME", [
        Channel("🏡 home assistant", "Device state changes.", readonly=True),
        Channel("📡 network", "Devices joining and leaving.", readonly=True),
        Channel("📷 cameras", "Camera events and face recognition.", readonly=True),
        Channel("🚪 door events", "Arrivals and departures.", readonly=True),
    ]),
    Category("💹 EMPIRE", [
        Channel("📈 trading", "Freqtrade signals, entries and exits.", readonly=True),
        Channel("💰 pnl", "Daily profit and loss across the sleeves.", readonly=True),
        Channel("🛑 killswitch", "Halts, breaches, anything that stopped a sleeve.", readonly=True),
        Channel(
            "🔐 vault",
            "Operator only. Balances, keys rotation notes, anything that should not "
            "be casually visible.",
            secret=("👑 Operator",),
        ),
    ]),
    Category("🔬 WORKSHOP", [
        Channel("🛠️ builds", "CAD output, assemblies, rendered prototypes."),
        Channel("⚗️ lab", "Formulations, reactions, hazard notes."),
        Channel("🎬 video", "Rendered video and the scripts behind it."),
        Channel("📐 cad drops", "Raw STL and SCAD files."),
    ]),
    Category("🖥️ SYSTEM", [
        Channel("⚠️ errors", "Failures worth a human looking at.", readonly=True),
        Channel("📜 logs", "Noisier detail for when something needs digging into.", readonly=True),
        Channel(
            "🔒 ops",
            "Operator only. Tokens, credentials handling, machine access.",
            secret=("👑 Operator",),
        ),
    ]),
    Category("🎙️ VOICE", [
        Channel("🔊 Jarvis Voice", kind=VOICE),
        Channel("🎧 Focus Room", kind=VOICE),
    ]),
]

#: The channel people are meant to talk to Jarvis in.
TALK_CHANNEL = "talk-to-jarvis"


class DiscordError(RuntimeError):
    pass


def stored_name(name: str, kind: int = TEXT) -> str:
    """What Discord will actually save, given what we asked for.

    Text channel names are lowercased and have their spaces turned into
    hyphens; categories and voice channels are kept verbatim. Comparing against
    the name we asked for rather than the one Discord stores made every run
    report the same renames again, forever.
    """
    if kind == TEXT:
        return re.sub(r"\s+", "-", name.strip().lower())
    return name


def slug(name: str) -> str:
    """A stable key for a channel or category, ignoring decoration.

    '💬 talk to jarvis', 'talk-to-jarvis' and '💬-talk-to-jarvis' are the same
    channel. Matching on the display name instead would mean that adding an
    emoji creates a second channel and abandons the first one's history.
    """
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


async def _request(client: httpx.AsyncClient, method: str, path: str, **kw) -> httpx.Response:
    """One call, honouring rate limits.

    Building a server is forty-odd writes in a row, which is exactly the shape
    Discord throttles. It tells us how long to wait; the only sensible thing is
    to wait rather than hammer and fail halfway through a layout.
    """
    for _ in range(8):
        response = await client.request(method, path, **kw)
        if response.status_code == 429:
            await asyncio.sleep(float(response.json().get("retry_after", 1.0)) + 0.1)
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
        return (await _request(c, "GET", "/users/@me/guilds")).json()


def _overwrites(channel: Channel, guild_id: str, roles: dict[str, str]) -> list[dict]:
    """Who can see and speak in a channel.

    The @everyone role always shares the guild's id, which is what makes a
    'deny everyone, allow one role' pair expressible without looking anything
    up.
    """
    rules: list[dict] = []
    if channel.secret:
        rules.append({"id": guild_id, "type": ROLE_OVERWRITE, "deny": str(VIEW_CHANNEL)})
        for role_name in channel.secret:
            role_id = roles.get(slug(role_name))
            if role_id:
                rules.append({
                    "id": role_id, "type": ROLE_OVERWRITE,
                    "allow": str(VIEW_CHANNEL | SEND_MESSAGES | READ_HISTORY | CONNECT),
                })
    elif channel.readonly:
        # Readable by all, written by Jarvis. Administrator bypasses channel
        # overwrites, so the bot needs no explicit allow here.
        rules.append({
            "id": guild_id, "type": ROLE_OVERWRITE,
            "deny": str(SEND_MESSAGES), "allow": str(VIEW_CHANNEL | READ_HISTORY),
        })
    return rules


async def overview(token: str, guild_id: str) -> dict:
    """What the server looks like right now."""
    async with _client(token) as c:
        guild = (await _request(c, "GET", f"/guilds/{guild_id}")).json()
        channels = (await _request(c, "GET", f"/guilds/{guild_id}/channels")).json()
        roles = (await _request(c, "GET", f"/guilds/{guild_id}/roles")).json()

    by_id = {ch["id"]: ch for ch in channels}
    tree: dict[str, list[str]] = {}
    ordered = sorted(channels, key=lambda c: c.get("position", 0))
    for ch in ordered:
        if ch["type"] == CATEGORY:
            tree.setdefault(ch["name"], [])
    for ch in ordered:
        if ch["type"] == CATEGORY:
            continue
        parent = by_id.get(ch.get("parent_id") or "", {}).get("name", "(no category)")
        mark = ""
        if any(o.get("deny") and int(o["deny"]) & VIEW_CHANNEL for o in ch.get("permission_overwrites", [])):
            mark = "  (private)"
        elif any(o.get("deny") and int(o["deny"]) & SEND_MESSAGES for o in ch.get("permission_overwrites", [])):
            mark = "  (read-only)"
        if ch["type"] == VOICE:
            mark = "  (voice)" + mark
        tree.setdefault(parent, []).append(f"{ch['name']}{mark}")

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
    roles: list[Role] | None = None,
) -> list[str]:
    """Create or correct everything the layout describes.

    Returns a line per action so the caller can report what actually changed,
    which matters when most of a second run is "already right".
    """
    layout = layout if layout is not None else JARVIS_LAYOUT
    roles = roles if roles is not None else JARVIS_ROLES
    done: list[str] = []

    async with _client(token) as c:
        # Roles first: a secret channel needs the id of the role allowed into it.
        existing_roles = (await _request(c, "GET", f"/guilds/{guild_id}/roles")).json()
        role_ids = {slug(r["name"]): r["id"] for r in existing_roles}

        by_slug = {slug(r["name"]): r for r in existing_roles}
        for role in reversed(roles):
            already = by_slug.get(slug(role.name))
            if already is not None:
                if already["name"] != role.name or already.get("color") != role.colour:
                    await _request(
                        c, "PATCH", f"/guilds/{guild_id}/roles/{already['id']}",
                        json={"name": role.name, "color": role.colour, "hoist": role.hoist},
                    )
                    done.append(f"updated role {already['name']} -> {role.name}")
                continue
            made = (await _request(
                c, "POST", f"/guilds/{guild_id}/roles",
                json={
                    "name": role.name, "color": role.colour,
                    "hoist": role.hoist, "mentionable": role.mentionable,
                },
            )).json()
            role_ids[slug(role.name)] = made["id"]
            done.append(f"created role {role.name}")

        channels = (await _request(c, "GET", f"/guilds/{guild_id}/channels")).json()
        cats = {slug(ch["name"]): ch for ch in channels if ch["type"] == CATEGORY}
        others = {slug(ch["name"]): ch for ch in channels if ch["type"] != CATEGORY}

        for category in layout:
            key = slug(category.name)
            found = cats.get(key)
            if found is None:
                made = (await _request(
                    c, "POST", f"/guilds/{guild_id}/channels",
                    json={"name": category.name, "type": CATEGORY},
                )).json()
                cats[key] = made
                parent_id = made["id"]
                done.append(f"created category {category.name}")
            else:
                parent_id = found["id"]
                if found["name"] != category.name:
                    await _request(c, "PATCH", f"/channels/{parent_id}",
                                   json={"name": category.name})
                    done.append(f"renamed category {found['name']} -> {category.name}")

            for channel in category.channels:
                ckey = slug(channel.name)
                rules = _overwrites(channel, guild_id, role_ids)
                found = others.get(ckey)

                if found is None:
                    payload: dict = {
                        "name": channel.name, "type": channel.kind, "parent_id": parent_id,
                    }
                    if channel.topic and channel.kind == TEXT:
                        payload["topic"] = channel.topic
                    if rules:
                        payload["permission_overwrites"] = rules
                    made = (await _request(
                        c, "POST", f"/guilds/{guild_id}/channels", json=payload
                    )).json()
                    others[ckey] = made
                    label = " (private)" if channel.secret else " (read-only)" if channel.readonly else ""
                    done.append(f"  created {channel.name}{label}")
                    continue

                patch: dict = {}
                wanted = stored_name(channel.name, channel.kind)
                if found["name"] != wanted:
                    patch["name"] = channel.name
                if found.get("parent_id") != parent_id:
                    patch["parent_id"] = parent_id
                if channel.topic and found.get("topic") != channel.topic and channel.kind == TEXT:
                    patch["topic"] = channel.topic
                if rules and not found.get("permission_overwrites"):
                    patch["permission_overwrites"] = rules
                if patch:
                    await _request(c, "PATCH", f"/channels/{found['id']}", json=patch)
                    what = "renamed" if "name" in patch else "updated"
                    done.append(f"  {what} {found['name']} -> {wanted}")

    return done


async def find_channel(token: str, guild_id: str, name: str) -> str:
    """The id of a channel by name, so callers can post by name.

    Matched on the slug, so '#notifications' finds '🔔 notifications' — nobody
    should have to type an emoji to send a message.
    """
    async with _client(token) as c:
        channels = (await _request(c, "GET", f"/guilds/{guild_id}/channels")).json()
    wanted = slug(name)
    for ch in channels:
        if ch["type"] != CATEGORY and slug(ch["name"]) == wanted:
            return ch["id"]
    raise DiscordError(f"no channel called #{wanted} on this server")
