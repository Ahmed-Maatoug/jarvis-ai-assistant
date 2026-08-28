"""Tests for the games that share one search.

Rules first, because everything else is built on them. A search bug makes a
weak opponent; a rules bug makes a game that is not the game — and the
commentary will confidently explain moves in it.

Every case here is checked against something known to be true independently of
this code: the standard opening squares, the compulsory-capture rule, the fact
that noughts and crosses is a draw with best play. An engine tested only
against itself agrees with itself.
"""

from __future__ import annotations

import random

import pytest
from mcp_games import catalogue
from mcp_games.rules import checkers, connect4, gomoku, reversi, tictactoe
from mcp_games.rules.base import Grid
from mcp_games.search import WIN, best

ALL = [t.rules for t in catalogue.TITLES]


@pytest.mark.parametrize("rules", ALL, ids=lambda r: r.name)
def test_a_random_game_always_reaches_an_ending(rules):
    # Any rule set that can deadlock, loop or produce an illegal position shows
    # up here long before it shows up in front of a player.
    random.seed(4)
    state = rules.start()
    for _ in range(400):
        if rules.winner(state) is not None:
            return
        moves = rules.moves(state)
        state = rules.apply(state, random.choice(moves)) if moves else rules.pass_turn(state)
    pytest.fail(f"{rules.name} never finished")


@pytest.mark.parametrize("rules", ALL, ids=lambda r: r.name)
def test_applying_a_move_leaves_the_original_position_untouched(rules):
    # The search hands one position to many branches. A rules module that
    # mutates in place corrupts siblings, which presents as an engine that
    # plays well except when it does not.
    state = rules.start()
    before = state.cells
    rules.apply(state, rules.moves(state)[0])
    assert state.cells == before


@pytest.mark.parametrize("rules", ALL, ids=lambda r: r.name)
def test_every_game_can_talk_about_its_own_moves(rules):
    state = rules.start()
    for move in rules.moves(state)[:5]:
        assert rules.notation(move), "a move with no notation cannot be shown"
        assert rules.speak(move), "a move with no words cannot be read aloud"
        assert rules.squares(state, move), "a move with no squares cannot be drawn"


@pytest.mark.parametrize("rules", ALL, ids=lambda r: r.name)
def test_spoken_moves_never_run_a_letter_into_a_digit(rules):
    # "c5" read aloud is one noise. The whole point of the spoken form is that
    # a listener can tell the file from the rank.
    state = rules.start()
    for move in rules.moves(state)[:6]:
        said = rules.speak(move)
        for i in range(len(said) - 1):
            assert not (said[i].isalpha() and said[i + 1].isdigit()), (
                f"{rules.name} says {said!r}, which is heard as a single word"
            )


# -- the specific rules that are easy to get wrong ------------------------


def test_reversi_opens_on_the_four_squares_the_books_name():
    rules = reversi.RULES
    assert sorted(rules.notation(m) for m in rules.moves(rules.start())) == [
        "c4", "d3", "e6", "f5",
    ]


def test_checkers_understands_the_notation_everybody_writes():
    rules = checkers.RULES
    state = rules.start()
    assert rules.parse(state, "11-15") is not None
    assert rules.parse(state, "11 to 15") is not None


def test_checkers_forces_a_capture_when_one_exists():
    # Compulsory capture is the rule that makes draughts sharp. A position
    # with both a jump and a quiet move must offer only the jump.
    rules = checkers.RULES
    cells = [0] * 64
    cells[3 * 8 + 2] = 1     # ours, able to jump
    cells[4 * 8 + 3] = -1    # theirs, jumpable
    cells[6 * 8 + 1] = 1     # ours, with quiet moves available
    state = Grid(cells=tuple(cells), turn=1, rows=8, cols=8)
    moves = rules.moves(state)
    assert moves, "the position has moves"
    assert all(rules._is_jump(m) for m in moves), (
        f"a quiet move was offered alongside a jump: {[rules.notation(m) for m in moves]}"
    )


def test_checkers_stops_a_jump_chain_when_the_piece_is_crowned():
    # A man that reaches the far row mid-jump stops there. It does not carry
    # on as a king, and implementations routinely get this wrong.
    rules = checkers.RULES
    cells = [0] * 64
    cells[5 * 8 + 2] = 1
    cells[6 * 8 + 3] = -1
    cells[6 * 8 + 1] = -1
    state = Grid(cells=tuple(cells), turn=1, rows=8, cols=8)
    for chain in rules.moves(state):
        assert len(chain) == 2, f"{rules.notation(chain)} kept jumping after crowning"


def test_connect_four_takes_a_win_that_is_one_move_away():
    rules = connect4.RULES
    state = rules.start()
    for col in (3, 0, 4, 0, 5, 0):
        state = rules.apply(state, col)
    _, line = best(rules, state, budget=1.5)
    assert line[0] in (2, 6), f"played column {line[0] + 1} with four available"


def test_connect_four_blocks_a_win_that_is_one_move_away():
    rules = connect4.RULES
    state = rules.start()
    for col in (3, 0, 4, 6, 5):
        state = rules.apply(state, col)
    _, line = best(rules, state, budget=1.5)
    assert line[0] == 2, f"played column {line[0] + 1} instead of blocking"


def test_gomoku_only_considers_blocks_when_five_is_threatened():
    # Generating the other sixty quiet moves lets the search spend its whole
    # budget discovering that they all lose.
    rules = gomoku.RULES
    state = rules.start()
    for move in (0, 3 * 15 + 3, 1, 3 * 15 + 4, 2, 3 * 15 + 5, 30, 3 * 15 + 6):
        state = rules.apply(state, move)
    assert sorted(rules.notation(m) for m in rules.moves(state)) == ["c12", "h12"]


def test_gomoku_plays_the_four_now_rather_than_later():
    # The horizon: an open four evaluates high, but the opponent's block drops
    # it again, so a search that cannot see past the reply learns to postpone.
    rules = gomoku.RULES
    state = rules.start()
    for move in (7 * 15 + 5, 0, 7 * 15 + 6, 1, 7 * 15 + 7, 2):
        state = rules.apply(state, move)
    score, line = best(rules, state, budget=3.0)
    assert rules.notation(line[0]) in ("e8", "i8"), (
        f"played {rules.notation(line[0])} with a forced win on the board"
    )
    assert score > WIN - 1000, "a forced win was not reported as one"


def test_a_forced_move_is_still_scored_honestly():
    # With one legal move the search has nothing to choose, but the commentary
    # reads the score, and a forced move that wins must not report as losing.
    rules = gomoku.RULES
    state = rules.start()
    for move in (7 * 15 + 5, 3 * 15 + 3, 7 * 15 + 6, 3 * 15 + 4,
                 7 * 15 + 7, 3 * 15 + 5, 7 * 15 + 8, 3 * 15 + 6):
        state = rules.apply(state, move)
    score, line = best(rules, state, budget=2.0)
    assert len(rules.moves(state)) == 1, "this position is meant to be forced"
    assert score > WIN - 1000, f"a winning forced move scored {score}"


def test_noughts_and_crosses_is_never_lost_by_the_engine():
    # It is a solved draw. An engine that loses one has a bug, and this is the
    # only game in the catalogue where that can be asserted absolutely.
    rules = tictactoe.RULES
    random.seed(9)
    for game in range(30):
        state = rules.start()
        engine = 1 if game % 2 == 0 else -1
        while rules.winner(state) is None:
            if rules.to_move(state) == engine:
                _, line = best(rules, state, budget=0.5)
                move = line[0]
            else:
                move = random.choice(rules.moves(state))
            state = rules.apply(state, move)
        assert rules.winner(state) != -engine, "lost a solved game"


@pytest.mark.parametrize(
    "rules", [connect4.RULES, reversi.RULES, checkers.RULES], ids=lambda r: r.name
)
def test_every_engine_beats_random_play(rules):
    # A weak eval is invisible in unit tests and obvious over a few games. If
    # an engine cannot beat random moves, its scores are noise and every
    # verdict built on them is invention.
    random.seed(2)
    won = 0
    for game in range(6):
        state = rules.start()
        engine = 1 if game % 2 == 0 else -1
        guard = 0
        while rules.winner(state) is None and guard < 300:
            guard += 1
            moves = rules.moves(state)
            if not moves:
                state = rules.pass_turn(state)
                continue
            if rules.to_move(state) == engine:
                _, line = best(rules, state, budget=0.3)
                move = line[0] if line else random.choice(moves)
            else:
                move = random.choice(moves)
            state = rules.apply(state, move)
        if rules.winner(state) == engine:
            won += 1
    assert won >= 5, f"{rules.name} won only {won} of 6 against random moves"
