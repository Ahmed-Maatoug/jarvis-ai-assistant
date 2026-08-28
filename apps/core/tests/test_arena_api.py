"""Tests for the shared game endpoints and the verdicts behind them.

The console draws five games with one board, so the shape of what comes back
matters as much as the contents: a response missing `squares` is a board that
cannot light up a legal move, whatever else is right about it.

The verdict tests are the important ones. A commentator that calls a good move
a blunder is worse than one that says nothing, and unlike most opinions this
is one that can actually be checked.
"""

from __future__ import annotations

import asyncio

import pytest
from jarvis_core.api import arena as API
from mcp_games import arena, catalogue
from mcp_games.verdict import judge, winning_chance

GAMES = [t.id for t in catalogue.TITLES]


@pytest.fixture(autouse=True)
def games_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(arena, "GAMES", tmp_path)


def run(coro):
    return asyncio.run(coro)


def test_the_catalogue_lists_every_game_with_what_the_hub_needs():
    titles = run(API.catalogue_listing())["titles"]
    assert titles, "an empty catalogue means an empty hub"
    for title in titles:
        for key in ("id", "name", "glyph", "blurb", "input", "board", "rows", "cols"):
            assert key in title, f"{title.get('id')} cannot be drawn without {key}"


@pytest.mark.parametrize("game", GAMES)
def test_a_new_game_carries_everything_the_board_needs(game):
    state = run(API.new(game, {"side": "first", "level": 3}))
    for key in ("cells", "rows", "cols", "input", "board", "legal", "humans_turn"):
        assert key in state, f"{game} cannot be drawn without {key}"
    assert len(state["cells"]) == state["rows"] * state["cols"]


@pytest.mark.parametrize("game", GAMES)
def test_legal_moves_arrive_as_squares_the_browser_can_light_up(game):
    # The browser has no rules engine. If a move does not say where it happens
    # there is nothing to highlight and nothing to click.
    state = run(API.new(game, {"side": "first", "level": 3}))
    assert state["legal"], f"{game} started with no legal moves"
    for move in state["legal"]:
        assert move["squares"], f"{game}: {move['notation']} has no squares"
        assert all(0 <= s < state["rows"] * state["cols"] for s in move["squares"])


@pytest.mark.parametrize("game", GAMES)
def test_playing_a_move_returns_a_position_and_something_said(game):
    state = run(API.new(game, {"side": "first", "level": 2}))
    played = run(API.move(game, {"move": state["legal"][0]["move"]}))
    assert played["said"], "a move with no commentary is a silent assistant"
    assert played["verdict"]["label"], "every move gets a judgement"
    assert played["cells"] != state["cells"], "the board did not change"


@pytest.mark.parametrize("game", GAMES)
def test_a_hint_says_where_as_well_as_what(game):
    # A hint that only names a move leaves you hunting the board for it, which
    # is most of the work it was meant to save.
    run(API.new(game, {"side": "first", "level": 2}))
    hint = run(API.hint(game))
    assert hint["said"]
    assert hint["squares"], "a hint with no squares cannot be shown on the board"


@pytest.mark.parametrize("game", GAMES)
def test_an_illegal_move_is_refused_rather_than_played(game):
    from fastapi import HTTPException

    run(API.new(game, {"side": "first", "level": 2}))
    with pytest.raises(HTTPException) as raised:
        run(API.move(game, {"move": "this is not a move"}))
    assert raised.value.status_code == 400


def test_an_unknown_game_is_a_404_not_a_crash():
    from fastapi import HTTPException

    with pytest.raises(HTTPException) as raised:
        run(API.show("backgammon"))
    assert raised.value.status_code == 404


@pytest.mark.parametrize("game", GAMES)
def test_a_game_survives_being_saved_and_loaded(game):
    # Three processes share one game through the disk. A move list that does
    # not round-trip is a game that changes when you open another window.
    state = run(API.new(game, {"side": "first", "level": 2}))
    run(API.move(game, {"move": state["legal"][0]["move"]}))
    first = run(API.show(game))
    again = run(API.show(game))
    assert first["cells"] == again["cells"]
    assert first["moves"] == again["moves"]


# -- the verdicts ---------------------------------------------------------


def test_a_winning_chance_is_a_probability_and_moves_the_right_way():
    assert winning_chance(0, 100) == pytest.approx(0.5)
    assert winning_chance(500, 100) > 0.9
    assert winning_chance(-500, 100) < 0.1
    assert winning_chance(10 ** 6, 100) == 1.0


@pytest.mark.parametrize("game", GAMES)
def test_the_best_move_is_never_called_a_blunder(game):
    """The bug this exists to prevent, in every game.

    Judging compares the position before a move with the position after it. If
    those two searches ran to different depths the difference measures the
    thinking rather than the move, and the engine's own preferred move gets
    reported as a mistake — while being named as its own fix in the same
    sentence, which is how it was noticed.
    """
    from mcp_games.search import Search

    rules = catalogue.get(game).rules
    state = rules.start()
    depth = getattr(rules, "comment_depth", 4)
    _, line, _ = Search(rules, budget=2.0).at_depth(state, depth)
    assert line, f"{game} produced no best move to check"

    verdict = judge(rules, state, line[0])
    assert verdict.label in ("best", "fine", "win"), (
        f"{game} called its own best move {line[0]!r} a {verdict.label}"
    )
    assert not (verdict.best and verdict.best == verdict.move
                and verdict.label in ("blunder", "mistake", "inaccuracy")), (
        "a move was named as the fix for itself"
    )


def test_a_verdict_explains_itself_in_terms_of_the_board():
    # "That was a blunder" helps nobody. Which square, and what happens next,
    # is the part that transfers to the next game.
    rules = catalogue.get("tictactoe").rules
    state = rules.start()
    state = rules.apply(state, 4)   # centre
    state = rules.apply(state, 0)   # a corner
    state = rules.apply(state, 8)   # threatening the long diagonal
    # Anything that is not the block at square 4's diagonal loses outright.
    losing = next(m for m in rules.moves(state) if m != 0)
    verdict = judge(rules, state, losing)
    assert verdict.why, "a blunder with no explanation teaches nothing"


def test_an_illegal_move_is_refused_before_it_can_corrupt_the_position():
    # Pushing an illegal move produces a position no search can reason about,
    # and every later call fails somewhere that does not point back here.
    rules = catalogue.get("connect4").rules
    state = rules.start()
    with pytest.raises(ValueError):
        judge(rules, state, 99)
