"""Connect Four.

Seven columns, six rows, gravity. The whole game is a race between two threats
and the thing beginners lose to is building a three that the opponent completes
first, which makes it unusually easy to explain a mistake in words: there is
always exactly one column to point at.
"""

from __future__ import annotations

from .base import FIRST, Grid, GridRules, empty, place

ROWS = 6
COLS = 7

#: Every line of four on the board, precomputed once. Scoring walks these on
#: every evaluated node, and rebuilding the list each time was most of the
#: search's cost before it was hoisted out.
def _windows() -> tuple[tuple[int, ...], ...]:
    found: list[tuple[int, ...]] = []
    for row in range(ROWS):
        for col in range(COLS):
            for drow, dcol in ((0, 1), (1, 0), (1, 1), (1, -1)):
                cells = []
                for step in range(4):
                    r, c = row + drow * step, col + dcol * step
                    if not (0 <= r < ROWS and 0 <= c < COLS):
                        break
                    cells.append(r * COLS + c)
                if len(cells) == 4:
                    found.append(tuple(cells))
    return tuple(found)


WINDOWS = _windows()

#: Centre columns are worth more because more winning lines pass through them.
#: This is the whole of the positional understanding the game needs.
COLUMN_VALUE = (1, 2, 3, 4, 3, 2, 1)


class Connect4(GridRules):
    rows = ROWS
    cols = COLS
    name = "connect4"
    #: How deep a verdict looks. Both sides of the comparison use it, so
    #: it trades directly against how long you wait between moves.
    comment_depth = 7
    scale = 40

    def start(self) -> Grid:
        return empty(ROWS, COLS)

    def _landing(self, state: Grid, col: int) -> int | None:
        """The row a disc dropped in this column comes to rest on."""
        for row in range(ROWS - 1, -1, -1):
            if state.at(row, col) == 0:
                return row
        return None

    def moves(self, state: Grid) -> list[int]:
        # Centre-out, so alpha-beta meets the strong moves first. On an empty
        # board this alone is worth a couple of ply.
        order = sorted(range(COLS), key=lambda c: -COLUMN_VALUE[c])
        return [c for c in order if self._landing(state, c) is not None]

    def apply(self, state: Grid, move: int) -> Grid:
        row = self._landing(state, move)
        if row is None:
            raise ValueError(f"column {move + 1} is full")
        cells = place(state, {state.index(row, move): state.turn})
        return state.with_cells(cells, turn=-state.turn)

    def _four(self, state: Grid) -> int | None:
        for window in WINDOWS:
            first = state.cells[window[0]]
            if first and all(state.cells[i] == first for i in window[1:]):
                return 1 if first > 0 else -1
        return None

    def winner(self, state: Grid) -> int | None:
        line = self._four(state)
        if line is not None:
            return line
        if all(state.cells):
            return 0
        return None

    def evaluate(self, state: Grid) -> int:
        """Count threats, from the mover's point of view.

        A window is only worth anything if the opponent is absent from it: a
        line with both colours in it can never be completed, and counting it
        was the bug that made early versions defend threats that did not exist.
        """
        me = state.turn
        score = 0
        for window in WINDOWS:
            mine = them = 0
            for index in window:
                value = state.cells[index]
                if value > 0:
                    mine += 1 if me > 0 else 0
                    them += 0 if me > 0 else 1
                elif value < 0:
                    mine += 1 if me < 0 else 0
                    them += 0 if me < 0 else 1
            if mine and them:
                continue
            if mine == 3:
                score += 50
            elif mine == 2:
                score += 10
            elif mine == 1:
                score += 1
            if them == 3:
                # Slightly more than the mirror: the opponent moves next, so
                # their three is closer to being a four than ours is.
                score -= 60
            elif them == 2:
                score -= 12
            elif them == 1:
                score -= 1

        for col in range(COLS):
            for row in range(ROWS):
                value = state.at(row, col)
                if value:
                    score += COLUMN_VALUE[col] * (1 if (value > 0) == (me > 0) else -1)
        return score

    # -- talking about it -------------------------------------------------

    def notation(self, move: int) -> str:
        return str(move + 1)

    def speak(self, move: int) -> str:
        return f"column {NUMBERS[move + 1]}"

    def parse(self, state: Grid, text: str) -> int | None:
        """Accept "4", "column 4", or "c4"."""
        digits = "".join(ch for ch in text if ch.isdigit())
        if not digits:
            return None
        col = int(digits) - 1
        return col if col in self.moves(state) else None

    def describe(self, before: Grid, move: int, after: Grid) -> str:
        """Why a move was bad, in terms of the actual board.

        Two things account for nearly every Connect Four mistake, and both are
        checkable rather than felt: handing the opponent a four, and missing
        one of your own.
        """
        mover = before.turn

        # Did this hand over an immediate win?
        for col in self.moves(after):
            row = self._landing(after, col)
            if row is None:
                continue
            trial = self.apply(after, col)
            if self._four(trial) == (1 if after.turn > 0 else -1):
                return (
                    f"That opens column {NUMBERS[col + 1]} -- dropping there "
                    "completes four"
                )

        # Was there a win available that was not taken?
        for col in self.moves(before):
            trial = self.apply(before, col)
            if self._four(trial) == (1 if mover > 0 else -1) and col != move:
                return f"Column {NUMBERS[col + 1]} was four in a row"

        return ""

    def squares(self, state: Grid, move: int) -> list[int]:
        """Where the disc actually lands, not the column it was dropped in.

        The board animates a piece falling, so it needs the destination cell;
        the column is what was clicked, which is a different thing.
        """
        row = self._landing(state, move)
        return [] if row is None else [state.index(row, move)]

    def threats(self, state: Grid, side: int) -> list[int]:
        """Columns where `side` would complete a four right now."""
        found = []
        for col in self.moves(state):
            probe = Grid(cells=state.cells, turn=side, rows=state.rows,
                         cols=state.cols, extra=state.extra)
            if self._four(self.apply(probe, col)) == (1 if side > 0 else -1):
                found.append(col)
        return found


#: Spelled out, because these get read aloud and "column 7" is heard as one
#: noise while "column seven" is heard as a column and a number.
NUMBERS = {
    1: "one", 2: "two", 3: "three", 4: "four",
    5: "five", 6: "six", 7: "seven",
}

RULES = Connect4()
