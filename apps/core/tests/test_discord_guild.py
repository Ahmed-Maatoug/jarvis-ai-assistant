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


class FakeDiscord:
    """Just enough of the API to build a server against."""

    def __init__(self, channels=None, roles=None, rate_limit_first=0):
        self.channels = list(channels or [])
        self.roles = list(roles or [{"id": "0", "name": "@everyone", "position": 0}])
        self.next_id = 100
        self.rate_limit_first = rate_limit_first
        self.deletes = 0
        self.posts = 0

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

        if request.method == "POST":
            self.posts += 1
            import json as _json
            body = _json.loads(request.content)
            self.next_id += 1
            made = {**body, "id": str(self.next_id), "position": self.next_id}
            (self.roles if path.endswith("/roles") else self.channels).append(made)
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
    names = {c["name"] for c in fake.channels}
    assert {"command", "notifications", "audit", "trading", "lab"} <= names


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
    fake.channels.append({"id": "9", "name": "command", "type": guild.TEXT, "position": 0})
    await guild.apply_layout("token", "1")
    assert len([c for c in fake.channels if c["name"] == "command"]) == 1


@pytest.mark.asyncio
async def test_categories_are_matched_case_insensitively(fake):
    fake.channels.append({"id": "8", "name": "jarvis", "type": guild.CATEGORY, "position": 0})
    actions = await guild.apply_layout("token", "1")
    assert not any("created category JARVIS" in a for a in actions)


@pytest.mark.asyncio
async def test_roles_are_created_once(fake):
    await guild.apply_layout("token", "1")
    await guild.apply_layout("token", "1")
    operators = [r for r in fake.roles if r["name"] == "Operator"]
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
    assert {"command", "notifications"} <= {c["name"] for c in server.channels}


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
        await guild.find_channel("token", "1", "#JARVIS")


# ------------------------------------------------------------------ overview


@pytest.mark.asyncio
async def test_the_overview_groups_channels_under_their_category(fake):
    await guild.apply_layout("token", "1")
    info = await guild.overview("token", "1")
    assert "command" in info["tree"]["JARVIS"]
    assert "trading" in info["tree"]["EMPIRE"]
    assert info["channel_count"] == sum(len(c.channels) for c in guild.JARVIS_LAYOUT)


@pytest.mark.asyncio
async def test_a_channel_with_no_category_still_shows_up(fake):
    fake.channels.append({"id": "9", "name": "loose", "type": guild.TEXT, "position": 0})
    info = await guild.overview("token", "1")
    assert "loose" in info["tree"]["(no category)"]
