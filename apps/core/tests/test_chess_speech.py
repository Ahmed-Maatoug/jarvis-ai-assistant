"""Tests for reading chess notation aloud.

"Qxc5" is four characters a reader takes in at a glance and a listener cannot
parse at all — spoken literally it is "kyoo ex see five", which is not a move.
Somebody trying to learn from the commentary gets nothing from it.

So these check the expansion says what a person would say, and that the written
notation is left alone: the move list wants it dense.
"""

from __future__ import annotations

import pytest
from mcp_games.speech import say_move, say_square, spoken


@pytest.mark.parametrize(
    "san,expected",
    [
        ("e4", "pawn to e four"),
        ("Nf3", "Knight to f three"),
        ("Qxc5", "Queen takes c five"),
        ("Bxf5", "Bishop takes f five"),
        ("Rxe8+", "Rook takes e eight check"),
        ("Qh4#", "Queen to h four checkmate"),
        ("exd5", "pawn on e takes d five"),
        ("e8=Q", "pawn to e eight promoting to Queen"),
        ("Nbd7", "Knight from b to d seven"),
    ],
)
def test_a_move_is_said_the_way_a_person_would_say_it(san, expected):
    assert say_move(san) == expected


@pytest.mark.parametrize(
    "san,expected",
    [("O-O", "castles kingside"), ("O-O-O", "castles queenside"),
     ("0-0", "castles kingside"), ("0-0-0", "castles queenside")],
)
def test_castling_has_no_squares_to_read(san, expected):
    assert say_move(san) == expected


def test_a_square_is_split_so_it_is_not_one_syllable():
    # "c5" run together is heard as a single noise, and the listener has to
    # work out which half was the file.
    assert say_square("c5") == "c five"
    assert say_square("h8") == "h eight"


def test_notation_inside_a_sentence_is_expanded_in_place():
    said = spoken("That leaves the knight on g5 hanging — Qxg5 wins the knight.")
    assert "g five" in said
    assert "Queen takes g five" in said
    assert "Qxg5" not in said


def test_a_bare_square_is_read_as_a_square_not_as_a_pawn_move():
    # "the knight on g5" is a location, not a move, and calling it "pawn to g
    # five" would be actively wrong.
    assert "pawn" not in spoken("the knight on g5")
    assert "g five" in spoken("the knight on g5")


def test_the_capture_phrasing_does_not_say_takes_twice():
    # "Qxg5 takes the knight" expanded to "Queen takes g five takes the
    # knight". The commentary says "wins" for exactly this reason.
    from mcp_games import commentary as C

    import inspect
    source = inspect.getsource(C._describe_loss)
    assert "wins the" in source
    assert "takes the {name}" not in source


def test_ordinary_prose_is_left_alone():
    assert spoken("That was a blunder.") == "That was a blunder."
    assert spoken("") == ""


def test_something_that_is_not_notation_is_not_mangled():
    assert say_move("banana") == "banana"
    assert say_move("") == ""
