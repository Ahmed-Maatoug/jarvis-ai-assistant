"""Noughts and crosses.

Solved, and small enough to search exhaustively in a few milliseconds, which
makes it the one game here where the commentary can be completely certain: not
"this looks worse" but "this is now a loss, and here is the move that drew".

That certainty is the reason it earns a place. It is also the game where the
useful concept -- a fork, one move making two threats -- can be pointed at
directly, and once seen it transfers to everything else in the catalogue.
"""

from __future__ import annotations

from .base import Grid, GridRules, empty, place

SIZE = 3

LINES = (
    (0, 1, 2), (3, 4, 5), (6, 7, 8),
    (0, 3, 6), (1, 4, 7), (2, 5, 8),
    (0, 4, 8), (2, 4, 6),
)


class TicTacToe(GridRules):
    rows = SIZE
    cols = SIZE
    name = "tictactoe"
    #: How deep a verdict looks. Both sides of the comparison use it, so
    #: it trades directly against how long you wait between moves.
    comment_depth = 9
    scale = 10

    def start(self) -> Grid:
        return empty(SIZE, SIZE)

    def moves(self, state: Grid) -> list[int]:
        # Centre, then corners, then edges. The board is searched to the end
        # regardless, but the ordering still cuts the tree by a good margin.
        order = (4, 0, 2, 6, 8, 1, 3, 5, 7)
        return [i for i in order if state.cells[i] == 0]

    def apply(self, state: Grid, move: int) -> Grid:
        if state.cells[move] != 0:
            raise ValueError(f"square {move + 1} is taken")
        return state.with_cells(place(state, {move: state.turn}), turn=-state.turn)

    def _three(self, state: Grid) -> int | None:
        for a, b, c in LINES:
            first = state.cells[a]
            if first and state.cells[b] == first and state.cells[c] == first:
                return 1 if first > 0 else -1
        return None

    def winner(self, state: Grid) -> int | None:
        line = self._three(state)
        if line is not None:
            return line
        return 0 if all(state.cells) else None

    def evaluate(self, state: Grid) -> int:
        # Only ever reached if a depth limit bites, which at nine squares it
        # does not. Kept honest anyway rather than returning zero.
        me = state.turn
        score = 0
        for line in LINES:
            values = [state.cells[i] for i in line]
            mine = sum(1 for v in values if v and (v > 0) == (me > 0))
            theirs = sum(1 for v in values if v and (v > 0) != (me > 0))
            if mine and theirs:
                continue
            score += mine * mine - theirs * theirs
        return score

    # -- talking about it -------------------------------------------------

    def notation(self, move: int) -> str:
        row, col = divmod(move, SIZE)
        return f"{'abc'[col]}{SIZE - row}"

    def speak(self, move: int) -> str:
        row, col = divmod(move, SIZE)
        return NAMES[row * SIZE + col]

    def parse(self, state: Grid, text: str) -> int | None:
        said = text.strip().lower().replace(" ", "")
        for index, name in enumerate(NAMES):
            if said == name.replace(" ", ""):
                return index if state.cells[index] == 0 else None
        if len(said) == 2 and said[0] in "abc" and said[1] in "123":
            move = (SIZE - int(said[1])) * SIZE + "abc".index(said[0])
            return move if state.cells[move] == 0 else None
        return None

    def describe(self, before: Grid, move: int, after: Grid) -> str:
        mover = before.turn

        won = self._winning_square(before, mover)
        if won is not None and won != move:
            return f"{self.speak(won)} was three in a row"

        blocked = self._winning_square(before, -mover)
        if blocked is not None and blocked != move:
            return f"You had to block {self.speak(blocked)}"

        if self._forks(after, -mover) >= 2:
            return "That gives a fork -- two threats at once, and only one can be answered"
        return ""

    def _winning_square(self, state: Grid, side: int) -> int | None:
        for line in LINES:
            values = [state.cells[i] for i in line]
            owned = [v for v in values if v and (v > 0) == (side > 0)]
            if len(owned) == 2 and any(v == 0 for v in values):
                return line[values.index(0)]
        return None

    def _forks(self, state: Grid, side: int) -> int:
        """How many separate lines this side is one move from completing."""
        count = 0
        for line in LINES:
            values = [state.cells[i] for i in line]
            owned = sum(1 for v in values if v and (v > 0) == (side > 0))
            theirs = sum(1 for v in values if v and (v > 0) != (side > 0))
            if owned == 2 and theirs == 0:
                count += 1
        return count


#: Spoken as positions rather than co-ordinates. Nobody says "b2" playing this.
NAMES = (
    "top left", "top middle", "top right",
    "middle left", "the centre", "middle right",
    "bottom left", "bottom middle", "bottom right",
)

RULES = TicTacToe()
