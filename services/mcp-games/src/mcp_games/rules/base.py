"""The shape every board game here shares.

All of these are pieces on a rectangular grid with two sides taking turns, so
they share one state type rather than five nearly-identical ones. The parts
that genuinely differ -- what a move is, what a position is worth -- stay in
the individual games.

Cells hold 0 for empty, a positive number for the first player and a negative
one for the second. Sign is the player and magnitude is the kind of piece, so
"is this mine" is a comparison against zero in every game, and checkers gets
kings for free by using 2 instead of 1.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator

#: Both players, in the sign convention above.
FIRST = 1
SECOND = -1


@dataclass(frozen=True, slots=True)
class Grid:
    """A board and whose turn it is.

    Frozen because the search hands the same position to several branches and
    a mutable board would let one of them corrupt the others. Copying a tuple
    of a few dozen ints is cheaper than the bugs that alternative produces.
    """

    cells: tuple[int, ...]
    turn: int
    rows: int
    cols: int
    #: Anything else a particular game needs to remember, such as the number of
    #: moves since the last capture. Kept opaque so the shared code never has
    #: to know which game it is looking at.
    extra: tuple[Any, ...] = ()

    def at(self, row: int, col: int) -> int:
        return self.cells[row * self.cols + col]

    def index(self, row: int, col: int) -> int:
        return row * self.cols + col

    def inside(self, row: int, col: int) -> bool:
        return 0 <= row < self.rows and 0 <= col < self.cols

    def with_cells(self, cells: tuple[int, ...], *, turn: int | None = None,
                   extra: tuple[Any, ...] | None = None) -> Grid:
        return Grid(
            cells=cells,
            turn=self.turn if turn is None else turn,
            rows=self.rows,
            cols=self.cols,
            extra=self.extra if extra is None else extra,
        )

    def squares(self) -> Iterator[tuple[int, int, int]]:
        """Every (row, col, value) on the board."""
        for row in range(self.rows):
            for col in range(self.cols):
                yield row, col, self.cells[row * self.cols + col]

    def count(self, side: int) -> int:
        return sum(1 for value in self.cells if value and (value > 0) == (side > 0))


def empty(rows: int, cols: int) -> Grid:
    return Grid(cells=(0,) * (rows * cols), turn=FIRST, rows=rows, cols=cols)


def place(grid: Grid, changes: dict[int, int]) -> tuple[int, ...]:
    """The cell tuple with some indices replaced.

    A helper rather than a method because it returns cells rather than a Grid:
    most moves change the board and the turn together, and building the Grid
    once is clearer than building it twice.
    """
    cells = list(grid.cells)
    for index, value in changes.items():
        cells[index] = value
    return tuple(cells)


class GridRules:
    """Defaults that hold for every grid game, so each one states less.

    Games override what differs. `pass_turn` raises by default because in most
    of these a side with no move has lost or drawn, and silently passing the
    turn would hide a rules bug behind an engine that plays odd moves.
    """

    rows: int = 8
    cols: int = 8
    #: How much of a lead counts as decisive, used to turn a score into
    #: something that can be talked about as winning rather than as a number.
    scale: int = 100

    def to_move(self, state: Grid) -> int:
        return state.turn

    def key(self, state: Grid) -> Any:
        return (state.cells, state.turn, state.extra)

    def squares(self, state: Grid, move: Any) -> list[int]:
        """Which board cells a move touches, in order.

        The console draws every game with one board component, so it needs one
        answer to "where does this move happen" whether the move is a tapped
        cell, a dropped column or a three-square jump chain.
        """
        if isinstance(move, tuple):
            return list(move)
        return [move]

    def pass_turn(self, state: Grid) -> Grid:
        raise RuntimeError(
            f"{type(self).__name__} has no legal move but is not over, which "
            "means the rules disagree with themselves"
        )
