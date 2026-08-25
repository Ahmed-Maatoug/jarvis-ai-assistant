"""Tests for Discord and WhatsApp messaging.

Nothing here touches the network. What matters is the behaviour around the
send: that an unconfigured channel says which token is missing instead of
crashing, that one channel failing does not swallow the other, and that a
failure explains itself in terms of what to do next — because these tools run
when Ahmed is away from the machine and cannot read a stack trace.
"""

from __future__ import annotations

import httpx
import pytest
from mcp_messaging import channels
from mcp_messaging.server import call_tool, explain

ALL_KEYS = [
    "DISCORD_TOKEN",
    "DISCORD_OWNER_ID",
    "WHATSAPP_ACCESS_TOKEN",
    "WHATSAPP_TOKEN",
    "WHATSAPP_PHONE_ID",
    "WHATSAPP_TO",
]


@pytest.fixture
def clean_env(monkeypatch):
    for key in ALL_KEYS:
        monkeypatch.delenv(key, raising=False)
    return monkeypatch


@pytest.fixture
def configured(clean_env):
    clean_env.setenv("DISCORD_TOKEN", "bot-token")
    clean_env.setenv("DISCORD_OWNER_ID", "1234")
    clean_env.setenv("WHATSAPP_ACCESS_TOKEN", "wa-token")
    clean_env.setenv("WHATSAPP_PHONE_ID", "5678")
    clean_env.setenv("WHATSAPP_TO", "212600000000")
    return clean_env


def text_of(result) -> str:
    return "\n".join(block.text for block in result)


# ------------------------------------------------------------------- config


def test_nothing_is_configured_by_default(clean_env):
    assert not any(c.configured for c in channels.status())


def test_a_half_configured_channel_does_not_count(clean_env):
    # A token with no owner id cannot DM anyone, so claiming "ready" would be
    # a promise the send cannot keep.
    clean_env.setenv("DISCORD_TOKEN", "bot-token")
    discord = next(c for c in channels.status() if c.name == "discord")
    assert not discord.configured
    assert "DISCORD_OWNER_ID" in discord.detail


def test_both_read_as_ready_once_filled_in(configured):
    assert all(c.configured for c in channels.status())


def test_the_short_whatsapp_token_name_is_accepted(clean_env):
    # .env shipped WHATSAPP_ACCESS_TOKEN; a token under the shorter name should
    # work rather than sit there doing nothing.
    clean_env.setenv("WHATSAPP_TOKEN", "wa-token")
    clean_env.setenv("WHATSAPP_PHONE_ID", "5678")
    clean_env.setenv("WHATSAPP_TO", "212600000000")
    assert next(c for c in channels.status() if c.name == "whatsapp").configured


def test_whitespace_is_not_a_credential(clean_env):
    clean_env.setenv("DISCORD_TOKEN", "   ")
    clean_env.setenv("DISCORD_OWNER_ID", "1234")
    assert not next(c for c in channels.status() if c.name == "discord").configured


@pytest.mark.asyncio
async def test_sending_unconfigured_explains_instead_of_failing(clean_env):
    out = text_of(await call_tool("send_message", {"text": "hello"}))
    assert "No channel is configured" in out
    assert "developers.facebook.com" in out  # the setup steps come with it


@pytest.mark.asyncio
async def test_status_includes_setup_when_something_is_missing(clean_env):
    out = text_of(await call_tool("messaging_status", {}))
    assert "not configured" in out
    assert "DISCORD_OWNER_ID" in out


# -------------------------------------------------------------------- sending


@pytest.mark.asyncio
async def test_a_dm_goes_to_the_owner(configured, monkeypatch):
    sent = {}

    async def fake_dm(text):
        sent["text"] = text
        return "sent to Discord DM"

    monkeypatch.setattr("mcp_messaging.server.discord_dm", fake_dm)
    out = text_of(await call_tool("send_message", {"text": "render done", "channel": "discord"}))
    assert sent["text"] == "render done"
    assert "sent to Discord DM" in out


@pytest.mark.asyncio
async def test_naming_a_channel_id_posts_there_instead_of_dming(configured, monkeypatch):
    seen = {}

    async def fake_send(channel_id, text):
        seen["channel"] = channel_id
        return f"sent to Discord channel {channel_id}"

    async def fail_dm(text):
        raise AssertionError("should not have opened a DM")

    monkeypatch.setattr("mcp_messaging.server.discord_send", fake_send)
    monkeypatch.setattr("mcp_messaging.server.discord_dm", fail_dm)
    await call_tool("send_message", {"text": "hi", "channel": "discord", "to": "999"})
    assert seen["channel"] == "999"


@pytest.mark.asyncio
async def test_both_reaches_both(configured, monkeypatch):
    hit = []
    monkeypatch.setattr(
        "mcp_messaging.server.discord_dm", lambda t: _ok(hit, "discord")
    )
    monkeypatch.setattr(
        "mcp_messaging.server.whatsapp_send", lambda t, to: _ok(hit, "whatsapp")
    )
    await call_tool("send_message", {"text": "hi", "channel": "both"})
    assert hit == ["discord", "whatsapp"]


async def _ok(log: list, name: str) -> str:
    log.append(name)
    return f"sent to {name}"


@pytest.mark.asyncio
async def test_one_channel_failing_does_not_stop_the_other(configured, monkeypatch):
    async def broken(text):
        raise httpx.ConnectError("no route")

    monkeypatch.setattr("mcp_messaging.server.discord_dm", broken)
    monkeypatch.setattr(
        "mcp_messaging.server.whatsapp_send", lambda t, to: _ok([], "whatsapp")
    )
    out = text_of(await call_tool("send_message", {"text": "hi", "channel": "both"}))
    assert "NETWORK" in out
    assert "sent to whatsapp" in out


@pytest.mark.asyncio
async def test_notify_skips_channels_that_are_not_set_up(clean_env, monkeypatch):
    clean_env.setenv("DISCORD_TOKEN", "bot-token")
    clean_env.setenv("DISCORD_OWNER_ID", "1234")
    monkeypatch.setattr("mcp_messaging.server.discord_dm", lambda t: _ok([], "discord"))

    async def fail(text, to):
        raise AssertionError("WhatsApp is not configured and should be skipped")

    monkeypatch.setattr("mcp_messaging.server.whatsapp_send", fail)
    out = text_of(await call_tool("notify_me", {"text": "job finished"}))
    assert "sent to discord" in out


@pytest.mark.asyncio
async def test_an_empty_message_is_not_sent(configured, monkeypatch):
    async def fail(text):
        raise AssertionError("nothing should be sent")

    monkeypatch.setattr("mcp_messaging.server.discord_dm", fail)
    out = text_of(await call_tool("send_message", {"text": "   "}))
    assert "empty" in out


# ------------------------------------------------------------------ failures


def _http_error(code: int) -> httpx.HTTPStatusError:
    request = httpx.Request("POST", "https://example.test")
    response = httpx.Response(code, text="nope", request=request)
    return httpx.HTTPStatusError("boom", request=request, response=response)


@pytest.mark.parametrize(
    "code,expected",
    [
        (401, "expired"),
        (403, "expired"),
        (404, "does not share a server"),
        (429, "RATE LIMITED"),
        (500, "FAILED (500)"),
    ],
)
def test_failures_say_what_to_do_about_them(code, expected):
    assert expected in explain(_http_error(code))


def test_a_missing_token_names_itself(clean_env):
    with pytest.raises(channels.NotConfigured, match="WHATSAPP_PHONE_ID"):
        channels._require("WHATSAPP_ACCESS_TOKEN", "WHATSAPP_PHONE_ID")


def test_whatsapp_without_a_recipient_refuses(configured, monkeypatch):
    # Configured to send, but with nobody to send to — that has to say so
    # rather than post a message into the void.
    monkeypatch.delenv("WHATSAPP_TO")
    import asyncio

    with pytest.raises(channels.NotConfigured, match="recipient"):
        asyncio.run(channels.whatsapp_send("hi"))


# -------------------------------------------------------------------- reading


@pytest.mark.asyncio
async def test_reading_a_channel_lists_who_said_what(configured, monkeypatch):
    async def fake_read(channel_id, limit):
        return [
            {"author": "ahmed", "content": "status?", "at": ""},
            {"author": "jarvis", "content": "all good", "at": ""},
        ]

    monkeypatch.setattr("mcp_messaging.server.discord_read", fake_read)
    out = text_of(await call_tool("read_discord", {"channel_id": "42"}))
    assert "ahmed: status?" in out
    assert "jarvis: all good" in out


# ------------------------------------------------------------- env plumbing


def test_env_values_reach_the_servers_that_need_them(monkeypatch):
    """MCP servers are subprocesses that inherit os.environ.

    pydantic-settings reads .env into the Env object and stops there, so
    without this export a token sat in .env while the server that needed it
    reported itself unconfigured.
    """
    from jarvis_core.settings import Env, _export

    monkeypatch.delenv("DISCORD_TOKEN", raising=False)
    _export(Env(DISCORD_TOKEN="from-dotenv"))
    import os

    assert os.environ["DISCORD_TOKEN"] == "from-dotenv"
    assert channels._env("DISCORD_TOKEN") == "from-dotenv"


def test_a_real_environment_variable_wins_over_the_file(monkeypatch):
    from jarvis_core.settings import Env, _export

    monkeypatch.setenv("DISCORD_TOKEN", "from-shell")
    _export(Env(DISCORD_TOKEN="from-dotenv"))
    import os

    assert os.environ["DISCORD_TOKEN"] == "from-shell"


def test_empty_values_are_not_exported(monkeypatch):
    from jarvis_core.settings import Env, _export

    monkeypatch.delenv("WHATSAPP_TO", raising=False)
    _export(Env(WHATSAPP_TO=""))
    import os

    assert "WHATSAPP_TO" not in os.environ
