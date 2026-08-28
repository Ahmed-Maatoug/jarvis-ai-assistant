"""Gomoku -- five in a row, on a fifteen by fifteen board.

Two hundred and twenty-five squares is far too many to search naively, and it
does not need to be searched: every move that matters is near a stone already
played. Restricting the candidates to the neighbourhood of the existing shape
turns an impossible branching factor into a manageable one, and costs nothing,
because a stone alone in an empty corner has never been the best move.

The game is about threats. An open four cannot be stopped, an open three
becomes one, and almost every loss is failing to answer a three.
"""

from __future__ import annotations

from .base import Grid, GridRules, empty, place

SIZE = 15
NEED = 5

#: How far from an existing stone a move is still considered. Two is enough to
#: build and to block; three roughly triples the branching factor to find moves
#: that a search this shallow will not use anyway.
REACH = 2

DIRECTIONS = ((0, 1), (1, 0), (1, 1), (1, -1))

#: What a run of stones is worth, and what it is worth if the opponent has
#: already closed one end. An open three is a genuine threat; a closed three is
#: nearly nothing, and scoring them alike makes the engine defend phantoms.
OPEN = {1: 1, 2: 12, 3: 180, 4: 12_000}
CLOSED = {1: 0, 2: 2, 3: 20, 4: 900}


class Gomoku(GridRules):
    rows = SIZE
    cols = SIZE
    name = "gomoku"
    #: How deep a verdict looks. Both sides of the comparison use it, so
    #: it trades directly against how long you wait between moves.
    comment_depth = 3
    scale = 300

    def start(self) -> Grid:
        return empty(SIZE, SIZE)

    def _runs(self, state: Grid, side: int) -> int:
        """Score every line of stones this side has.

        Walks each direction once from the cells that begin a run, so a run of
        four is counted as one four rather than as two threes and a four.
        """
        total = 0
        for row in range(SIZE):
            for col in range(SIZE):
                value = state.at(row, col)
                if not value or (value > 0) != (side > 0):
                    continue
                for drow, dcol in DIRECTIONS:
                    before_r, before_c = row - drow, col - dcol
                    if state.inside(before_r, before_c) and self._same(state, before_r, before_c, side):
                        continue  # not the start of the run
                    length = 0
                    r, c = row, col
                    while state.inside(r, c) and self._same(state, r, c, side):
                        length += 1
                        r, c = r + drow, c + dcol
                    if length < 2:
                        continue
                    ends = 0
                    if state.inside(before_r, before_c) and state.at(before_r, before_c) == 0:
                        ends += 1
                    if state.inside(r, c) and state.at(r, c) == 0:
                        ends += 1
                    if ends == 0:
                        continue
                    length = min(length, 4)
                    total += OPEN[length] if ends == 2 else CLOSED[length]
        return total

    def _same(self, state: Grid, row: int, col: int, side: int) -> bool:
        value = state.at(row, col)
        return bool(value) and (value > 0) == (side > 0)

    def _reach(self, state: Grid, row: int, col: int, side: int) -> int:
        """How long a run this cell would join or make, in its best direction.

        Local: it looks at the four cells either side in each of four
        directions, not the whole board. Ordering used to score candidates by
        rebuilding the entire board's run table, which cost about thirty times
        more per node than the search it was supposed to be helping.
        """
        best = 0
        for drow, dcol in DIRECTIONS:
            length = 1
            open_ends = 0
            for sign in (1, -1):
                r, c = row + drow * sign, col + dcol * sign
                while state.inside(r, c) and self._same(state, r, c, side):
                    length += 1
                    r, c = r + drow * sign, c + dcol * sign
                if state.inside(r, c) and state.at(r, c) == 0:
                    open_ends += 1
            if open_ends == 0 and length < NEED:
                continue
            best = max(best, length * 10 + open_ends)
        return best

    def _wins_for(self, state: Grid, side: int) -> list[int]:
        """Cells where `side` completes five immediately."""
        found = []
        for index in self._neighbourhood(state):
            trial = state.with_cells(place(state, {index: side}))
            if self._five(trial) == (1 if side > 0 else -1):
                found.append(index)
        return found

    def _neighbourhood(self, state: Grid) -> list[int]:
        """Empty cells within REACH of a stone.

        A stone alone in an empty corner has never been the best move, so the
        rest of the board is not worth generating.
        """
        near: set[int] = set()
        for row in range(SIZE):
            for col in range(SIZE):
                if not state.at(row, col):
                    continue
                for drow in range(-REACH, REACH + 1):
                    for dcol in range(-REACH, REACH + 1):
                        r, c = row + drow, col + dcol
                        if state.inside(r, c) and state.at(r, c) == 0:
                            near.add(state.index(r, c))
        return sorted(near)

    def moves(self, state: Grid) -> list[int]:
        """Candidates, narrowed hard when the position is forcing.

        The narrowing is what makes the search tactically honest rather than
        merely fast. A five available now is the only move worth considering,
        and a five the opponent threatens is the only kind that has to be
        answered -- generating the other sixty quiet moves alongside them lets
        the search spend its budget discovering that they all lose.

        It also fixes the horizon: an open four gives two winning cells, only
        one of which can be blocked, so restricting to blocks collapses the
        branching and the forced mate becomes reachable in three ply instead
        of being pushed past the depth limit.
        """
        if not any(state.cells):
            return [state.index(SIZE // 2, SIZE // 2)]

        mine = self._wins_for(state, state.turn)
        if mine:
            return mine[:1]

        theirs = self._wins_for(state, -state.turn)
        if theirs:
            # If they threaten in more than one place it is already lost, but
            # blocking one is still the best try and picking none is not.
            return theirs

        candidates = self._neighbourhood(state)

        def promise(index: int) -> int:
            row, col = divmod(index, SIZE)
            # Our own shape and theirs both matter: the best cell is very often
            # the one that builds and blocks with the same stone.
            return -(
                self._reach(state, row, col, state.turn) * 2
                + self._reach(state, row, col, -state.turn)
            )

        candidates.sort(key=promise)
        # A wide search of weak moves is worse than a narrow search of strong
        # ones: past the first dozen they are all a stone in open space, and
        # none of them decide anything.
        return candidates[:12]

    def apply(self, state: Grid, move: int) -> Grid:
        if state.cells[move] != 0:
            raise ValueError(f"{self.notation(move)} is already taken")
        return state.with_cells(place(state, {move: state.turn}), turn=-state.turn)

    def _five(self, state: Grid) -> int | None:
        for row in range(SIZE):
            for col in range(SIZE):
                value = state.at(row, col)
                if not value:
                    continue
                for drow, dcol in DIRECTIONS:
                    length = 0
                    r, c = row, col
                    while state.inside(r, c) and state.at(r, c) == value:
                        length += 1
                        if length >= NEED:
                            return 1 if value > 0 else -1
                        r, c = r + drow, c + dcol
        return None

    def winner(self, state: Grid) -> int | None:
        line = self._five(state)
        if line is not None:
            return line
        if all(state.cells):
            return 0
        return None

    def evaluate(self, state: Grid) -> int:
        me = state.turn
        # Weighted against us: the opponent moves next, so their shape is one
        # move closer to finishing than ours is.
        return self._runs(state, me) - int(self._runs(state, -me) * 1.15)

    # -- talking about it -------------------------------------------------

    def notation(self, move: int) -> str:
        row, col = divmod(move, SIZE)
        return f"{FILES[col]}{SIZE - row}"

    def speak(self, move: int) -> str:
        row, col = divmod(move, SIZE)
        # Spelled out: a letter and a digit run together are heard as one
        # noise, which is the whole reason the chess speech exists.
        return f"{FILES[col]} {NUMBERS[SIZE - row]}"

    def parse(self, state: Grid, text: str) -> int | None:
        said = text.strip().lower().replace(" ", "")
        if len(said) < 2 or said[0] not in FILES or not said[1:].isdigit():
            return None
        rank = int(said[1:])
        if not 1 <= rank <= SIZE:
            return None
        move = (SIZE - rank) * SIZE + FILES.index(said[0])
        return move if state.cells[move] == 0 else None

    def describe(self, before: Grid, move: int, after: Grid) -> str:
        mover = before.turn

        # An unanswered open three becomes a four, and a four is the game. If
        # the opponent now has one, that is what went wrong, whatever else did.
        threat = self._open_threat(after, -mover)
        if threat:
            return f"That leaves an open {threat} -- it has to be answered now"

        mine = self._open_threat(before, mover)
        if mine and not self._open_threat(after, mover):
            return f"You had an open {mine} and let it go"

        return ""

    def _open_threat(self, state: Grid, side: int) -> str:
        """The biggest open run this side has, named rather than scored."""
        score = self._runs(state, side)
        if score >= OPEN[4]:
            return "four"
        if score >= OPEN[3]:
            return "three"
        return ""


FILES = "abcdefghijklmno"

NUMBERS = {
    1: "one", 2: "two", 3: "three", 4: "four", 5: "five", 6: "six",
    7: "seven", 8: "eight", 9: "nine", 10: "ten", 11: "eleven",
    12: "twelve", 13: "thirteen", 14: "fourteen", 15: "fifteen",
}

RULES = Gomoku()
