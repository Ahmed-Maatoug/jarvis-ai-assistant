"""Tests for the board the console draws.

The browser has no engine, so it must not decide anything: which moves are
legal, whether one was a blunder and what should have been played all come from
the server. Two opinions about a move is one too many.

What is tested here is that the state handed over is complete enough to draw
and to click, and that nothing about judging leaks into the client.
"""

from __future__ import annotations

import pytest
from jarvis_core.api import games as API
from mcp_games import chess_game as G


@pytest.fixture(autouse=True)
def games_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(G, "GAMES", tmp_path)


def test_no_game_reports_itself_as_not_started():
    import asyncio

    assert asyncio.run(API.chess_state()) == {"started": False}


def test_the_state_carries_everything_a_board_needs_to_draw():
    import asyncio

    G.start(human="white", level=4)
    state = asyncio.run(API.chess_state())
    for key in ("fen", "turn", "humans_turn", "legal", "outcome", "notes"):
        assert key in state, f"the board cannot draw without {key}"


def test_legal_moves_come_from_the_server_not_the_browser():
    # Twenty legal first moves. If the client had to work these out it would
    # need a chess engine, and then there would be two opinions about the rules.
    import asyncio

    G.start(human="white")
    state = asyncio.run(API.chess_state())
    assert len(state["legal"]) == 20
    assert {"from", "to"} == set(state["legal"][0])


def test_the_board_is_orientated_from_the_players_side():
    import asyncio

    G.start(human="black")
    assert asyncio.run(API.chess_state())["human"] == "black"


def test_a_diagram_line_is_not_mistaken_for_something_said():
    # The tool returns a text board alongside its commentary. Showing that in
    # the spoken panel would be nonsense.
    assert API._is_diagram("♜ ♞ ♝ ♛ ♚ ♝ ♞ ♜")
    assert API._is_diagram("· · · · · · · ·")
    assert not API._is_diagram("That leaves the knight on g5 hanging.")


def test_an_empty_move_is_refused():
    import asyncio

    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        asyncio.run(API.play({"move": "   "}))
