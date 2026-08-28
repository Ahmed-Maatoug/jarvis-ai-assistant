"""Tests for a tool result that is a picture rather than words.

Screen awareness lives or dies here. mcp-pc-control already returns a real
image block, and the provider already forwards structured content — but the
MCP client in between fell through to `str(c)`, which turns a screenshot into
a Python repr of its own base64. The model then reads roughly a quarter of a
million tokens of characters and still cannot see the screen.

That failure is expensive and quiet: it looks like the model being bad at
reading screenshots rather than like a bug.
"""

from __future__ import annotations

import asyncio
import types

from jarvis_core.mcp.client import MCPClient
from jarvis_core.orchestrator import _preview


class Block:
    """Stands in for an MCP content block, which is a plain attribute bag."""

    def __init__(self, **fields):
        self.__dict__.update(fields)


def client_returning(content):
    client = MCPClient.__new__(MCPClient)

    class Session:
        async def call_tool(self, name, args):
            return types.SimpleNamespace(content=content, isError=False)

    client._session = Session()
    return client


def call(client):
    return asyncio.run(client.call("whatever", {}))


def test_a_text_tool_still_returns_a_plain_string():
    # Nearly every tool is this, and nothing downstream should have to learn
    # that content blocks exist.
    result, is_error = call(client_returning([Block(type="text", text="hello")]))
    assert result == "hello"
    assert is_error is False


def test_several_text_blocks_join_into_one_string():
    result, _ = call(client_returning([
        Block(type="text", text="first"),
        Block(type="text", text="second"),
    ]))
    assert result == "first\nsecond"


def test_an_image_survives_as_something_the_model_can_see():
    result, _ = call(client_returning([
        Block(type="image", data="AAAABBBB", mimeType="image/png"),
    ]))
    assert isinstance(result, list), "an image flattened to text cannot be looked at"
    assert result[0] == {
        "type": "image",
        "source": {"type": "base64", "media_type": "image/png", "data": "AAAABBBB"},
    }


def test_an_image_is_never_stringified_into_its_own_base64():
    """The specific bug, asserted directly.

    `str(block)` produces something like "type='image' data='iVBORw0...'",
    which is both unreadable and enormous.
    """
    result, _ = call(client_returning([
        Block(type="image", data="iVBORw0KGgoAAAANS", mimeType="image/png"),
    ]))
    assert not isinstance(result, str), "the screenshot came back as text"


def test_a_caption_and_a_picture_both_arrive():
    # who_is_there answers with a sentence and an annotated frame; losing
    # either half loses most of the point.
    result, _ = call(client_returning([
        Block(type="text", text="1 face detected: Ahmed 0.72."),
        Block(type="image", data="Zm9v", mimeType="image/jpeg"),
    ]))
    assert [b["type"] for b in result] == ["text", "image"]
    assert result[0]["text"] == "1 face detected: Ahmed 0.72."


def test_an_unknown_block_degrades_to_text_rather_than_vanishing():
    result, _ = call(client_returning([Block(type="resource", uri="file://x")]))
    assert isinstance(result, str) and result, "an unknown block should still say something"


def test_the_audit_log_records_that_there_was_an_image_not_the_image():
    # The audit database is read by a person. Slicing raw content would put
    # half a megabyte of base64 in it on every screenshot.
    preview = _preview([
        {"type": "text", "text": "here it is"},
        {"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                     "data": "x" * 400_000}},
    ])
    assert "here it is" in preview
    assert "image/png" in preview
    assert len(preview) <= 500
    assert "xxxxxxxxxx" not in preview, "the base64 leaked into the audit log"


def test_a_plain_string_result_is_still_previewed_the_old_way():
    assert _preview("a" * 900) == "a" * 500
