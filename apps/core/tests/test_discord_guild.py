"""Tests for building out a Discord server.

The layout is applied against a real server Ahmed uses, so the properties that
matter are that a second run does not duplicate anything, that nothing is ever
deleted, and that a rate limit is waited out rather than abandoning a build
half-finished.

A fake Discord holds the state so the behaviour is tested rather than the
request shapes.
"""

from __future__ import annotations

import httpx
import pytest
from mcp_messaging import guild


def _as_discord_would(body: dict) -> dict:
    """Discord lowercases text channel names and turns spaces into hyphens.

    The fake has to do it too. Without it the test cannot catch a layout that
    asks for a name Discord will never store, which is exactly the bug that
    made every run report the same nineteen renames.
    """
    import re as _re
    made = dict(body)
    if made.get("type", 0) == 0 and "name" in made:
        made["name"] = _re.sub(r"\s+", "-", made["name"].strip().lower())
    return made


class FakeDiscord:
    """Just enough of the API to build a server against."""

    def __init__(self, channels=None, roles=None, rate_limit_first=0):
        self.channels = list(channels or [])
        self.roles = list(roles or [{"id": "0", "name": "@everyone", "position": 0}])
        self.next_id = 100
        self.rate_limit_first = rate_limit_first
        self.deletes = 0
        self.posts = 0
        self.patches = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.method == "DELETE":
            self.deletes += 1
            return httpx.Response(204)

        if self.rate_limit_first > 0 and request.method == "POST":
            self.rate_limit_first -= 1
            return httpx.Response(429, json={"retry_after": 0.01})

        path = request.url.path
        if request.method == "GET":
            if path.endswith("/channels"):
                return httpx.Response(200, json=self.channels)
            if path.endswith("/roles"):
                return httpx.Response(200, json=self.roles)
            if path.endswith("/guilds"):
                return httpx.Response(200, json=[{"id": "1", "name": "JARVIS"}])
            return httpx.Response(200, json={
                "name": "JARVIS", "owner_id": "42", "premium_tier": 0,
            })

        if request.method == "PATCH":
            # Renaming a drifted channel, which is how an emoji gets added to
            # an existing one instead of a duplicate appearing beside it.
            self.patches += 1
            import json as _json
            body = _json.loads(request.content)
            cid = path.rsplit("/", 1)[-1]
            for item in self.channels:
                if item["id"] == cid:
                    item.update(_as_discord_would({**body, "type": item.get("type", 0)}))
                    return httpx.Response(200, json=item)
            for item in self.roles:
                if item["id"] == cid:
                    item.update(body)
                    return httpx.Response(200, json=item)
            return httpx.Response(404, text="unknown id")

        if request.method == "POST":
            self.posts += 1
            import json as _json
            body = _json.loads(request.content)
            self.next_id += 1
            is_role = path.endswith("/roles")
            shaped = body if is_role else _as_discord_would(body)
            made = {**shaped, "id": str(self.next_id), "position": self.next_id}
            (self.roles if is_role else self.channels).append(made)
            return httpx.Response(201, json=made)

        return httpx.Response(405)


@pytest.fixture
def fake(monkeypatch):
    server = FakeDiscord()

    def client(token: str) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            base_url=guild.API, transport=httpx.MockTransport(server.handler), timeout=5.0
        )

    monkeypatch.setattr(guild, "_client", client)
    return server


# ------------------------------------------------------------------ building


@pytest.mark.asyncio
async def test_an_empty_server_gets_the_whole_layout(fake):
    actions = await guild.apply_layout("token", "1")
    wanted = sum(len(c.channels) for c in guild.JARVIS_LAYOUT) + len(guild.JARVIS_LAYOUT)
    assert len(actions) >= wanted
    names = {guild.slug(c["name"]) for c in fake.channels}
    assert {"talk-to-jarvis", "notifications", "audit", "trading", "lab"} <= names


@pytest.mark.asyncio
async def test_running_it_twice_changes_nothing_the_second_time(fake):
    await guild.apply_layout("token", "1")
    after_first = len(fake.channels)
    actions = await guild.apply_layout("token", "1")
    assert actions == []
    assert len(fake.channels) == after_first


@pytest.mark.asyncio
async def test_nothing_is_ever_deleted(fake):
    fake.channels.append({"id": "9", "name": "precious", "type": guild.TEXT, "position": 0})
    await guild.apply_layout("token", "1")
    assert fake.deletes == 0
    assert any(c["name"] == "precious" for c in fake.channels)


@pytest.mark.asyncio
async def test_an_existing_channel_is_left_alone(fake):
    # A channel already called "command" should not be duplicated just because
    # it sits outside the category the layout would put it in.
    fake.channels.append({"id": "9", "name": "notifications", "type": guild.TEXT, "position": 0})
    await guild.apply_layout("token", "1")
    matching = [c for c in fake.channels if guild.slug(c["name"]) == "notifications"]
    assert len(matching) == 1
    # It was renamed in place, so whatever history it holds survives.
    assert matching[0]["id"] == "9"
    assert matching[0]["name"] == "🔔-notifications"


@pytest.mark.asyncio
async def test_categories_are_matched_case_insensitively(fake):
    fake.channels.append({"id": "8", "name": "jarvis", "type": guild.CATEGORY, "position": 0})
    actions = await guild.apply_layout("token", "1")
    assert not any(a.startswith("created category") and "JARVIS" in a for a in actions)


@pytest.mark.asyncio
async def test_roles_are_created_once(fake):
    await guild.apply_layout("token", "1")
    await guild.apply_layout("token", "1")
    operators = [r for r in fake.roles if guild.slug(r["name"]) == "operator"]
    assert len(operators) == 1


@pytest.mark.asyncio
async def test_a_custom_layout_is_honoured(fake):
    layout = [guild.Category("MINE", [guild.Channel("only-this")])]
    await guild.apply_layout("token", "1", layout=layout, roles=[])
    names = {c["name"] for c in fake.channels}
    assert names == {"MINE", "only-this"}


# ---------------------------------------------------------------- rate limits


@pytest.mark.asyncio
async def test_a_rate_limit_is_waited_out_rather_than_abandoned(monkeypatch):
    # Half a built server is worse than a slow one.
    server = FakeDiscord(rate_limit_first=3)
    monkeypatch.setattr(guild, "_client", lambda t: httpx.AsyncClient(
        base_url=guild.API, transport=httpx.MockTransport(server.handler), timeout=5.0))
    actions = await guild.apply_layout("token", "1")
    assert actions
    assert {"talk-to-jarvis", "notifications"} <= {guild.slug(c["name"]) for c in server.channels}


@pytest.mark.asyncio
async def test_a_real_error_is_raised_rather_than_retried(monkeypatch):
    def deny(request):
        return httpx.Response(403, text="Missing Permissions")

    monkeypatch.setattr(guild, "_client", lambda t: httpx.AsyncClient(
        base_url=guild.API, transport=httpx.MockTransport(deny), timeout=5.0))
    with pytest.raises(guild.DiscordError, match="403"):
        await guild.apply_layout("token", "1")


# ------------------------------------------------------------------- lookups


@pytest.mark.asyncio
async def test_a_channel_is_found_by_name(fake):
    await guild.apply_layout("token", "1")
    found = await guild.find_channel("token", "1", "#notifications")
    assert found in {c["id"] for c in fake.channels}


@pytest.mark.asyncio
async def test_the_hash_is_optional(fake):
    await guild.apply_layout("token", "1")
    assert await guild.find_channel("token", "1", "audit") == \
        await guild.find_channel("token", "1", "#audit")


@pytest.mark.asyncio
async def test_a_missing_channel_says_so(fake):
    with pytest.raises(guild.DiscordError, match="no channel"):
        await guild.find_channel("token", "1", "#nope")


@pytest.mark.asyncio
async def test_a_category_is_not_returned_as_a_channel(fake):
    await guild.apply_layout("token", "1")
    with pytest.raises(guild.DiscordError):
        await guild.find_channel("token", "1", "#🧠 JARVIS")


# ------------------------------------------------------------------ overview


@pytest.mark.asyncio
async def test_the_overview_groups_channels_under_their_category(fake):
    await guild.apply_layout("token", "1")
    info = await guild.overview("token", "1")
    assert any(guild.slug(c) == "talk-to-jarvis" for c in info["tree"]["🧠 JARVIS"])
    assert any("trading" in c for c in info["tree"]["💹 EMPIRE"])
    assert info["channel_count"] == sum(len(c.channels) for c in guild.JARVIS_LAYOUT)


@pytest.mark.asyncio
async def test_a_channel_with_no_category_still_shows_up(fake):
    fake.channels.append({"id": "9", "name": "loose", "type": guild.TEXT, "position": 0})
    info = await guild.overview("token", "1")
    assert "loose" in info["tree"]["(no category)"]


# ------------------------------------------------------- private and read-only


def _rules(fake, channel_slug):
    for ch in fake.channels:
        if guild.slug(ch["name"]) == channel_slug:
            return ch.get("permission_overwrites", [])
    raise AssertionError(f"no channel {channel_slug}")


@pytest.mark.asyncio
async def test_a_secret_channel_is_hidden_from_everyone(fake):
    await guild.apply_layout("token", "1")
    rules = _rules(fake, "control-room")
    # The @everyone role always carries the guild's own id.
    everyone = [r for r in rules if r["id"] == "1"]
    assert everyone and int(everyone[0]["deny"]) & guild.VIEW_CHANNEL


@pytest.mark.asyncio
async def test_a_secret_channel_lets_the_operator_in(fake):
    await guild.apply_layout("token", "1")
    operator = next(r for r in fake.roles if guild.slug(r["name"]) == "operator")
    allowed = [r for r in _rules(fake, "vault") if r["id"] == operator["id"]]
    assert allowed and int(allowed[0]["allow"]) & guild.VIEW_CHANNEL


@pytest.mark.asyncio
async def test_a_readonly_channel_stops_people_posting_but_not_reading(fake):
    await guild.apply_layout("token", "1")
    rule = next(r for r in _rules(fake, "audit") if r["id"] == "1")
    assert int(rule["deny"]) & guild.SEND_MESSAGES
    assert int(rule["allow"]) & guild.VIEW_CHANNEL
    assert not int(rule["deny"]) & guild.VIEW_CHANNEL


@pytest.mark.asyncio
async def test_the_channel_people_talk_in_is_open(fake):
    # The whole point of it is that anyone can post, so it must carry no
    # restriction at all.
    await guild.apply_layout("token", "1")
    assert _rules(fake, guild.TALK_CHANNEL) == []


@pytest.mark.asyncio
async def test_the_talk_channel_exists_and_explains_itself(fake):
    await guild.apply_layout("token", "1")
    talk = next(c for c in fake.channels if guild.slug(c["name"]) == guild.TALK_CHANNEL)
    assert talk["topic"]


@pytest.mark.asyncio
async def test_roles_are_created_with_their_colour(fake):
    await guild.apply_layout("token", "1")
    operator = next(r for r in fake.roles if guild.slug(r["name"]) == "operator")
    assert operator["color"] == 0xFFB300
    assert operator["hoist"] is True


@pytest.mark.asyncio
async def test_voice_channels_are_made_as_voice(fake):
    await guild.apply_layout("token", "1")
    voice = [c for c in fake.channels if c.get("type") == guild.VOICE]
    assert len(voice) == 2


# ------------------------------------------------------------------- slugs


@pytest.mark.parametrize(
    "name,expected",
    [
        ("💬 talk to jarvis", "talk-to-jarvis"),
        ("talk-to-jarvis", "talk-to-jarvis"),
        ("💬-talk-to-jarvis", "talk-to-jarvis"),
        ("🔔 notifications", "notifications"),
        ("🧠 JARVIS", "jarvis"),
        ("⚗️ lab", "lab"),
    ],
)
def test_decoration_does_not_change_a_channels_identity(name, expected):
    assert guild.slug(name) == expected


@pytest.mark.asyncio
async def test_adding_an_emoji_renames_rather_than_duplicates(fake):
    # The first build made plain names. Re-running with emoji must not leave
    # two of everything and orphan the history in the originals.
    for plain in ("notifications", "audit", "trading", "lab"):
        fake.channels.append({"id": f"x{plain}", "name": plain, "type": guild.TEXT, "position": 0})
    await guild.apply_layout("token", "1")
    for plain in ("notifications", "audit", "trading", "lab"):
        matches = [c for c in fake.channels if guild.slug(c["name"]) == plain]
        assert len(matches) == 1, f"{plain} was duplicated"
        assert matches[0]["id"] == f"x{plain}"
