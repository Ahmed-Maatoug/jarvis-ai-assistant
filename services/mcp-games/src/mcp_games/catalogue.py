"""Every game Jarvis can play, and what the rest of the system needs to know.

One place, because a game that is registered here and nowhere else should just
work: the API serves it, the hub lists it, the board draws it and the voice can
be told to play it. Anything that has to be updated in a second file when a
game is added is a place for the two to disagree.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .rules import checkers, connect4, gomoku, reversi, tictactoe


@dataclass(frozen=True, slots=True)
class Title:
    """A game, and how to present it."""

    id: str
    name: str
    glyph: str
    blurb: str
    rules: Any
    #: How a move is made on the board. The console needs to know before it can
    #: draw anything: a column game has no from-square, and a path game cannot
    #: be played by tapping one cell.
    #:   cell   - tap an empty square (Reversi, Gomoku, noughts and crosses)
    #:   column - tap a column and the piece falls (Connect Four)
    #:   path   - tap a piece and then where it goes (checkers)
    input: str
    #: How the board itself looks.
    #:   checker - alternating dark and light squares
    #:   grid    - stones on the intersections of drawn lines
    #:   lines   - marks inside cells, lines drawn between them
    #:   slots   - a standing frame with holes in it
    board: str
    #: What the two sides are called, in the order first player then second.
    sides: tuple[str, str]
    #: Roughly how long a game runs, for the hub.
    length: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "glyph": self.glyph,
            "blurb": self.blurb,
            "input": self.input,
            "board": self.board,
            "rows": self.rules.rows,
            "cols": self.rules.cols,
            "sides": list(self.sides),
            "length": self.length,
        }


TITLES: tuple[Title, ...] = (
    Title(
        id="checkers",
        name="CHECKERS",
        glyph="⛂",
        blurb="Captures are compulsory, which makes it far sharper than it looks. "
              "Jarvis names the jump you missed.",
        rules=checkers.RULES,
        input="path",
        board="checker",
        sides=("black", "red"),
        length="10-20 min",
    ),
    Title(
        id="reversi",
        name="REVERSI",
        glyph="◐",
        blurb="Taking the most discs is usually the worst move on the board. "
              "Jarvis explains why the corner mattered.",
        rules=reversi.RULES,
        input="cell",
        board="checker",
        sides=("black", "white"),
        length="10-15 min",
    ),
    Title(
        id="connect4",
        name="CONNECT FOUR",
        glyph="●",
        blurb="Four in a row, gravity included. Every mistake is one column "
              "you can point at.",
        rules=connect4.RULES,
        input="column",
        board="slots",
        sides=("red", "yellow"),
        length="3-6 min",
    ),
    Title(
        id="gomoku",
        name="GOMOKU",
        glyph="⬤",
        blurb="Five in a row on fifteen by fifteen. An open four cannot be "
              "stopped, and Jarvis will tell you the moment you allow one.",
        rules=gomoku.RULES,
        input="cell",
        board="grid",
        sides=("black", "white"),
        length="5-15 min",
    ),
    Title(
        id="tictactoe",
        name="NOUGHTS & CROSSES",
        glyph="✕",
        blurb="Solved, so the commentary is never guessing. The quickest way "
              "to see what a fork is.",
        rules=tictactoe.RULES,
        input="cell",
        # Marks go inside the cells, so the lines run between them. Gomoku's
        # stones go on the intersections, which is a different board.
        board="lines",
        sides=("crosses", "noughts"),
        length="under a minute",
    ),
)

BY_ID = {title.id: title for title in TITLES}


def get(game_id: str) -> Title | None:
    return BY_ID.get(game_id.strip().lower())


def rules_for(game_id: str) -> Any:
    title = get(game_id)
    return title.rules if title else None


def listing() -> list[dict[str, Any]]:
    """Everything the hub needs to draw its tiles.

    Chess is not here: it has its own engine, its own board and its own
    endpoint, and folding a Stockfish-backed game into the same shape as five
    minimax ones would mean pretending they are more alike than they are.
    """
    return [title.as_dict() for title in TITLES]
