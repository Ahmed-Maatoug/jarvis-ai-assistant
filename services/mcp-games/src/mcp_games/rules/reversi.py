"""Reversi, which most people know as Othello.

The game punishes exactly the instinct beginners bring to it. Taking the most
discs is usually the worst move available, because discs flip and the thing
that does not flip is a corner. That gap between what looks good and what is
good is why it is worth commentary at all.
"""

from __future__ import annotations

from .base import Grid, GridRules, place

SIZE = 8

DIRECTIONS = ((-1, -1), (-1, 0), (-1, 1), (0, -1), (0, 1), (1, -1), (1, 0), (1, 1))

#: What a square is worth to hold. Corners are unflippable and therefore
#: permanent; the squares diagonally beside them are the worst on the board,
#: because occupying one is usually what lets the opponent take the corner.
WEIGHTS = (
    120, -20,  20,   5,   5,  20, -20, 120,
    -20, -40,  -5,  -5,  -5,  -5, -40, -20,
     20,  -5,  15,   3,   3,  15,  -5,  20,
      5,  -5,   3,   3,   3,   3,  -5,   5,
      5,  -5,   3,   3,   3,   3,  -5,   5,
     20,  -5,  15,   3,   3,  15,  -5,  20,
    -20, -40,  -5,  -5,  -5,  -5, -40, -20,
    120, -20,  20,   5,   5,  20, -20, 120,
)

CORNERS = (0, 7, 56, 63)

FILES = "abcdefgh"


class Reversi(GridRules):
    rows = SIZE
    cols = SIZE
    name = "reversi"
    #: How deep a verdict looks. Both sides of the comparison use it, so
    #: it trades directly against how long you wait between moves.
    comment_depth = 4
    scale = 60

    def start(self) -> Grid:
        cells = [0] * (SIZE * SIZE)
        # The standard opening four, black to move. d5 and e4 are black, d4
        # and e5 white -- the other diagonal is a different game whose opening
        # moves are the mirror of every book line.
        cells[27] = cells[36] = 1
        cells[28] = cells[35] = -1
        return Grid(cells=tuple(cells), turn=1, rows=SIZE, cols=SIZE)

    def _flips(self, state: Grid, row: int, col: int, side: int) -> list[int]:
        """Which discs a play here would turn over.

        Returned rather than counted, because `apply` needs the same list and
        computing it twice is most of the cost of a node.
        """
        if state.at(row, col) != 0:
            return []
        turned: list[int] = []
        for drow, dcol in DIRECTIONS:
            run: list[int] = []
            r, c = row + drow, col + dcol
            while state.inside(r, c):
                value = state.at(r, c)
                if value == 0:
                    run = []
                    break
                if (value > 0) == (side > 0):
                    break
                run.append(state.index(r, c))
                r, c = r + drow, c + dcol
            else:
                # Walked off the edge without finding one of ours: nothing to
                # bracket against, so nothing flips in this direction.
                run = []
            turned.extend(run)
        return turned

    def _moves_for(self, state: Grid, side: int) -> list[int]:
        found = []
        for row in range(SIZE):
            for col in range(SIZE):
                if self._flips(state, row, col, side):
                    found.append(state.index(row, col))
        return found

    def moves(self, state: Grid) -> list[int]:
        # Corners first: they end searches early and they are never wrong.
        return sorted(
            self._moves_for(state, state.turn),
            key=lambda i: -WEIGHTS[i],
        )

    def apply(self, state: Grid, move: int) -> Grid:
        row, col = divmod(move, SIZE)
        turned = self._flips(state, row, col, state.turn)
        if not turned:
            raise ValueError(f"{self.notation(move)} flips nothing, so it is not legal")
        changes = {index: state.turn for index in turned}
        changes[move] = state.turn
        return state.with_cells(place(state, changes), turn=-state.turn)

    def pass_turn(self, state: Grid) -> Grid:
        return state.with_cells(state.cells, turn=-state.turn)

    def winner(self, state: Grid) -> int | None:
        if self._moves_for(state, state.turn) or self._moves_for(state, -state.turn):
            return None
        mine = sum(1 for value in state.cells if value > 0)
        theirs = sum(1 for value in state.cells if value < 0)
        if mine == theirs:
            return 0
        return 1 if mine > theirs else -1

    def evaluate(self, state: Grid) -> int:
        """Position, mobility and -- only at the end -- disc count.

        Counting discs early is actively wrong. A player ahead on discs in the
        midgame is usually the one about to run out of moves, so the weight on
        material rises as the board fills and is near zero before that.
        """
        me = state.turn
        filled = sum(1 for value in state.cells if value)
        endgame = filled > 52

        positional = 0
        for index, value in enumerate(state.cells):
            if not value:
                continue
            positional += WEIGHTS[index] * (1 if (value > 0) == (me > 0) else -1)

        my_moves = len(self._moves_for(state, me))
        their_moves = len(self._moves_for(state, -me))
        mobility = 0
        if my_moves + their_moves:
            mobility = 100 * (my_moves - their_moves) // (my_moves + their_moves)

        discs = state.count(me) - state.count(-me)

        if endgame:
            # Once the board is nearly full the count is the game, and a
            # position that is one disc ahead with the last move is winning
            # however ugly it looks.
            return positional // 4 + mobility + discs * 12
        return positional + mobility * 6 + discs

    # -- talking about it -------------------------------------------------

    def notation(self, move: int) -> str:
        row, col = divmod(move, SIZE)
        return f"{FILES[col]}{SIZE - row}"

    def speak(self, move: int) -> str:
        row, col = divmod(move, SIZE)
        return f"{FILES[col]} {NUMBERS[SIZE - row]}"

    def parse(self, state: Grid, text: str) -> int | None:
        said = text.strip().lower().replace(" ", "")
        if len(said) != 2 or said[0] not in FILES or not said[1].isdigit():
            return None
        move = (SIZE - int(said[1])) * SIZE + FILES.index(said[0])
        return move if move in self.moves(state) else None

    def describe(self, before: Grid, move: int, after: Grid) -> str:
        """Why it was bad, in the terms the game is actually about."""
        mover = before.turn

        # The corner is the whole game, so it is the first thing checked in
        # both directions: one given away, or one that was there for free.
        for corner in CORNERS:
            if corner in self._moves_for(after, after.turn) and corner not in self._moves_for(before, -mover):
                return f"That opens the corner at {self.notation(corner)}"

        available = self._moves_for(before, mover)
        for corner in CORNERS:
            if corner in available and corner != move:
                return f"The corner at {self.notation(corner)} was there for the taking"

        # The squares diagonally beside a corner are the classic way to lose
        # one: taking an X-square is what gives the opponent the corner, and a
        # beginner reaches for them constantly because they flip well.
        if move in X_SQUARES:
            corner = X_SQUARES[move]
            if after.cells[corner] == 0:
                return (
                    f"That takes the square next to the corner -- it is usually "
                    f"what hands over {self.notation(corner)}"
                )

        mine_after = len(self._moves_for(after, mover))
        if mine_after <= 2:
            return f"That leaves you only {NUMBERS.get(mine_after, mine_after)} moves to choose from"

        flipped = len(self._flips(before, *divmod(move, SIZE), mover))
        if flipped >= 5:
            return "Flipping that many this early hands over mobility"
        return ""


#: Each X-square and the corner it tends to give away.
X_SQUARES = {9: 0, 14: 7, 49: 56, 54: 63}

NUMBERS = {
    0: "no", 1: "one", 2: "two", 3: "three", 4: "four",
    5: "five", 6: "six", 7: "seven", 8: "eight",
}

RULES = Reversi()
